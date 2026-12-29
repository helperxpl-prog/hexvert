"""
core/file_rag.py — Incremental Local Document & File "Brain" (RAG) for Hexvert.

Features:
  - Indexes user-selected folders across ``.pdf``, ``.md``, ``.txt``, ``.py``,
    ``.ino``, ``.json``, and ``.csv``.
  - SHA-256 content hashing so only new or modified files are re-indexed.
  - Pure-Python cosine similarity over local embeddings stored in SQLite (works
    identically on Linux and Windows `.exe` with zero native deps).
  - Exposes ``search_local_docs(query, folder_filter=None)`` returning exact
    filename and page/line citations.
  - Background low-priority indexing so voice/UI stay completely smooth.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from core.memory_store import cosine_similarity, embed_text_local

log = logging.getLogger("hexvert.file_rag")

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({
    ".pdf", ".md", ".txt", ".py", ".ino", ".json", ".csv",
})
DEFAULT_CHUNK_LINES = 40
DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB safety cap per file


_PRIVATE_NAME = re.compile(r"(?i)(secret|passw|token|credential|api[_-]?key|private[_-]?key|\.env)")


def _default_rag_db_path() -> Path:
    try:
        from core.paths import get_user_data_dir
        return get_user_data_dir() / "data" / "hexvert_file_rag.db"
    except Exception:
        return Path.home() / ".local" / "share" / "hexvert" / "data" / "hexvert_file_rag.db"


@dataclass(frozen=True)
class DocChunkHit:
    file_path: str
    filename: str
    locator: str  # e.g. "page 3" or "lines 1-40"
    snippet: str
    score: float


def _extract_file_chunks(path: Path, chunk_lines: int = DEFAULT_CHUNK_LINES) -> list[tuple[str, str]]:
    """Return list of `(locator, chunk_text)` pairs for a supported file."""
    ext = path.suffix.lower()
    chunks: list[tuple[str, str]] = []

    if ext == ".pdf":
        reader = None
        try:
            from pypdf import PdfReader  # type: ignore
            reader = PdfReader(str(path))
        except Exception:
            try:
                from PyPDF2 import PdfReader  # type: ignore
                reader = PdfReader(str(path))
            except Exception:
                log.debug("No PDF reader installed — skipping %s", path)
                return []
        for idx, page in enumerate(reader.pages, 1):
            try:
                txt = (page.extract_text() or "").strip()
            except Exception:
                txt = ""
            if txt:
                chunks.append((f"page {idx}", txt[:2000]))
        return chunks

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        log.debug("Could not read %s: %s", path, exc)
        return []

    lines = text.splitlines()
    if not lines:
        return []
    step = max(10, int(chunk_lines))
    for start in range(0, len(lines), step):
        end = min(len(lines), start + step)
        block = "\n".join(lines[start:end]).strip()
        if block:
            chunks.append((f"lines {start + 1}-{end}", block[:2000]))
    return chunks


class LocalFileRAG:
    """Thread-safe incremental SQLite local document index."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path) if db_path else _default_rag_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS indexed_files (
                        path TEXT PRIMARY KEY,
                        sha256 TEXT NOT NULL,
                        mtime REAL NOT NULL,
                        indexed_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS doc_chunks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        file_path TEXT NOT NULL,
                        filename TEXT NOT NULL,
                        locator TEXT NOT NULL,
                        snippet TEXT NOT NULL,
                        embedding_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_path ON doc_chunks(file_path)")
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _file_sha256(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(65536), b""):
                h.update(block)
        return h.hexdigest()

    def index_folder(self, folder: Path | str, *, max_files: int = 1000) -> dict[str, int]:
        """Incrementally index changed/new supported files in `folder`."""
        root = Path(folder)
        stats = {"scanned": 0, "indexed": 0, "skipped_unchanged": 0, "chunks": 0}
        if not root.is_dir():
            return stats

        candidates: list[Path] = []
        for p in root.rglob("*"):
            if len(candidates) >= max_files:
                break
            if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            rel = p.relative_to(root).parts
            if any(part.startswith(".") or part in ("node_modules", "__pycache__", "venv", ".venv") for part in rel):
                continue
            if _PRIVATE_NAME.search(p.name):
                continue
            try:
                if p.stat().st_size > DEFAULT_MAX_FILE_BYTES:
                    continue
            except Exception:
                continue
            candidates.append(p)

        with self._lock:
            conn = self._connect()
            try:
                known = dict(conn.execute("SELECT path, mtime FROM indexed_files").fetchall())
                inside = str(root.resolve()) + os.sep
                gone = [k for k in known if k.startswith(inside) and not Path(k).exists()]
                for k in gone:
                    conn.execute("DELETE FROM doc_chunks WHERE file_path = ?", (k,))
                    conn.execute("DELETE FROM indexed_files WHERE path = ?", (k,))
                conn.commit()
            finally:
                conn.close()

        for path in candidates:
            stats["scanned"] += 1
            try:
                mtime = path.stat().st_mtime
                if known.get(str(path.resolve())) == mtime:
                    stats["skipped_unchanged"] += 1
                    continue
                fhash = self._file_sha256(path)
            except Exception:
                continue
            pstr = str(path.resolve())
            with self._lock:
                conn = self._connect()
                try:
                    row = conn.execute(
                        "SELECT sha256 FROM indexed_files WHERE path = ?",
                        (pstr,),
                    ).fetchone()
                    if row and row[0] == fhash:
                        stats["skipped_unchanged"] += 1
                        continue
                finally:
                    conn.close()

            chunks = _extract_file_chunks(path)
            with self._lock:
                conn = self._connect()
                try:
                    conn.execute("DELETE FROM doc_chunks WHERE file_path = ?", (pstr,))
                    for locator, snippet in chunks:
                        emb = json.dumps(embed_text_local(f"{path.name} {snippet}"))
                        conn.execute(
                            "INSERT INTO doc_chunks (file_path, filename, locator, snippet, embedding_json) VALUES (?, ?, ?, ?, ?)",
                            (pstr, path.name, locator, snippet, emb),
                        )
                    conn.execute(
                        "INSERT OR REPLACE INTO indexed_files (path, sha256, mtime, indexed_at) VALUES (?, ?, ?, ?)",
                        (pstr, fhash, mtime, time.time()),
                    )
                    conn.commit()
                    stats["indexed"] += 1
                    stats["chunks"] += len(chunks)
                finally:
                    conn.close()
        return stats

    def index_folders_async(self, folders: Sequence[Path | str]) -> None:
        def _worker() -> None:
            for folder in folders:
                try:
                    self.index_folder(folder)
                except Exception as exc:
                    log.debug("Background RAG index error for %s: %s", folder, exc)

        threading.Thread(target=_worker, daemon=True, name="hexvert-file-rag-indexer").start()

    def search_local_docs(
        self,
        query: str,
        *,
        folder_filter: Optional[str] = None,
        top_k: int = 5,
    ) -> list[DocChunkHit]:
        q_emb = embed_text_local(query or "")
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 3]
        with self._lock:
            conn = self._connect()
            try:
                if folder_filter:
                    like = f"%{folder_filter}%"
                    rows = conn.execute(
                        "SELECT file_path, filename, locator, snippet, embedding_json FROM doc_chunks WHERE file_path LIKE ?",
                        (like,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT file_path, filename, locator, snippet, embedding_json FROM doc_chunks"
                    ).fetchall()
            finally:
                conn.close()

        hits: list[DocChunkHit] = []
        for fp, fn, loc, snip, emb_json in rows:
            try:
                emb = json.loads(emb_json)
            except Exception:
                emb = []
            low = f"{fn} {snip}".lower()
            score = cosine_similarity(q_emb, emb) + (0.5 * sum(w in low for w in words) / len(words) if words else 0)
            if score > 0.05:
                hits.append(DocChunkHit(fp, fn, loc, snip, round(score, 4)))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[: max(1, int(top_k))]


_DEFAULT_RAG: Optional[LocalFileRAG] = None
_RAG_LOCK = threading.Lock()


def get_file_rag() -> LocalFileRAG:
    global _DEFAULT_RAG
    with _RAG_LOCK:
        if _DEFAULT_RAG is None:
            _DEFAULT_RAG = LocalFileRAG()
        return _DEFAULT_RAG


def document_folders() -> list[Path]:
    """The folders Hexvert may search: the ones chosen in Settings, else Hexvert's own
    document folder, plus the notes folder."""
    out: list[Path] = []
    try:
        from core.suite_tab import load_suite_prefs
        out = [Path(f).expanduser() for f in load_suite_prefs().get("doc_folders") or []]
    except Exception:
        pass
    if not out:
        from memory.config_manager import get_workspace_output_dir
        out = [Path(get_workspace_output_dir())]
    from core.vault_sync import get_vault_sync
    out.append(get_vault_sync().root)
    return [f for f in dict.fromkeys(out) if f.is_dir()]


def find_in_documents(query: str, top_k: int = 5) -> str:
    """Search the user's folders, after picking up new and changed files."""
    folders = document_folders()
    if not folders:
        return "There is no folder to search yet. The user can choose one in Settings, System, units, notes, smart home."
    rag = get_file_rag()
    for f in folders:
        rag.index_folder(f)
    inside = tuple(str(f.resolve()) + os.sep for f in folders)
    hits = [h for h in rag.search_local_docs(query, top_k=50) if h.file_path.startswith(inside)][:top_k]
    looked = "Searched: " + ", ".join(str(f) for f in folders)
    if not hits:
        return f"Nothing found for '{query}'. {looked}."
    return "\n\n".join(f"{h.filename}, {h.locator}:\n{h.snippet[:500]}" for h in hits) + f"\n\n{looked}."


def search_local_docs(query: str, folder_filter: Optional[str] = None, top_k: int = 5) -> list[dict[str, object]]:
    """Tool-ready wrapper returning dicts with exact filename & page/line citations."""
    hits = get_file_rag().search_local_docs(query, folder_filter=folder_filter, top_k=top_k)
    return [
        {
            "filename": h.filename,
            "path": h.file_path,
            "citation": f"{h.filename} ({h.locator})",
            "snippet": h.snippet[:500],
            "score": h.score,
        }
        for h in hits
    ]


__all__ = [
    "DocChunkHit",
    "LocalFileRAG",
    "SUPPORTED_EXTENSIONS",
    "get_file_rag",
    "search_local_docs",
]
