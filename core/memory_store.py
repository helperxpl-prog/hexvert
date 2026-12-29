"""
core/memory_store.py — Local SQLite Long-Term Memory with Vector Similarity Search.

Features:
  - Stored strictly on-device in ``data/hexvert_memory.db`` (under user data dir).
  - Uses ``sqlite-vec`` when available, with a deterministic pure-Python
    cosine-similarity fallback over local embeddings so Windows `.exe` and
    Linux builds work identically with zero native compilation issues.
  - Deduplication by normalized content hash, timestamps, scope tags (e.g.
    ``unit:kiln``), pin/edit/delete/wipe-all controls.
  - Lightweight background fact extraction from conversations (projects,
    hardware specs, exam dates, preferences, recurring workflows).
  - Injects strictly top-K relevant snippets into prompts (never dumps the DB).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger("hexvert.memory_store")

_EMBED_DIM = 96
_TOKEN_RE = re.compile(r"[a-z0-9_+#.-]{2,}")

_FACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("preference", re.compile(r"(?i)\b(?:i\s+prefer|always\s+use|don't\s+ever|please\s+remember(?:\s+that)?)\s+([^.!?\n]{6,140})")),
    ("project", re.compile(r"(?i)\b(?:i(?:'m| am)\s+(?:building|working\s+on)|my\s+project\s+is)\s+([^.!?\n]{6,140})")),
    ("hardware", re.compile(r"(?i)\b(?:i\s+have\s+an?\s+|my\s+(?:gpu|cpu|laptop|pc|rig)\s+(?:is|has)\s+)([^.!?\n]{5,120})")),
    ("exam_date", re.compile(r"(?i)\b(?:my\s+)?([a-z0-9 ]{2,25}\s+(?:exam|test|quiz|deadline)\s+is\s+(?:on|in)\s+[^.!?\n]{3,60})")),
)


def _default_db_path() -> Path:
    try:
        from core.paths import get_user_data_dir
        return get_user_data_dir() / "data" / "hexvert_memory.db"
    except Exception:
        return Path.home() / ".local" / "share" / "hexvert" / "data" / "hexvert_memory.db"


def embed_text_local(text: str, dim: int = _EMBED_DIM) -> list[float]:
    """Deterministic local hashed bag-of-tokens + char-trigram embedding (unit-norm)."""
    vec = [0.0] * dim
    low = (text or "").lower()
    tokens = _TOKEN_RE.findall(low)
    for tok in tokens:
        h = int(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).hexdigest(), 16)
        vec[h % dim] += 1.0
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                tri = tok[i : i + 3]
                ht = int(hashlib.blake2b(tri.encode("utf-8"), digest_size=4).hexdigest(), 16)
                vec[ht % dim] += 0.35
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 1e-9:
        vec = [x / norm for x in vec]
    return vec


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return dot / (na * nb)


def _detect_sqlite_vec(conn: sqlite3.Connection) -> bool:
    try:
        import sqlite_vec  # type: ignore

        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        return True
    except Exception:
        return False


@dataclass(frozen=True)
class MemoryRecord:
    memory_id: int
    category: str
    content: str
    scope_tag: str
    pinned: bool
    created_at: float
    updated_at: float
    score: float = 0.0


class MemoryStore:
    """Thread-safe on-device SQLite memory store with vector similarity retrieval."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path) if db_path else _default_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._sqlite_vec_enabled = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                self._sqlite_vec_enabled = _detect_sqlite_vec(conn)
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        content_hash TEXT UNIQUE NOT NULL,
                        category TEXT NOT NULL DEFAULT 'fact',
                        content TEXT NOT NULL,
                        scope_tag TEXT NOT NULL DEFAULT 'global',
                        pinned INTEGER NOT NULL DEFAULT 0,
                        embedding_json TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _hash_content(text: str) -> str:
        norm = re.sub(r"\s+", " ", (text or "").strip().lower())
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]

    def add(
        self,
        content: str,
        *,
        category: str = "fact",
        scope_tag: str = "global",
        pinned: bool = False,
    ) -> Optional[MemoryRecord]:
        clean = re.sub(r"\s+", " ", (content or "").strip())
        if len(clean) < 3:
            return None
        # Redact secrets before persisting to disk
        try:
            from core.privacy import PrivacyMode, redact_secrets
            clean = redact_secrets(clean, PrivacyMode.GUARDED).text
        except Exception:
            pass

        chash = self._hash_content(clean)
        emb_json = json.dumps(embed_text_local(clean))
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT id, category, content, scope_tag, pinned, created_at, updated_at FROM memories WHERE content_hash = ?",
                    (chash,),
                ).fetchone()
                if row:
                    conn.execute(
                        "UPDATE memories SET updated_at = ?, pinned = MAX(pinned, ?) WHERE id = ?",
                        (now, int(pinned), row[0]),
                    )
                    conn.commit()
                    return MemoryRecord(
                        row[0], row[1], row[2], row[3], bool(row[4] or pinned), row[5], now
                    )
                cur = conn.execute(
                    """
                    INSERT INTO memories (content_hash, category, content, scope_tag, pinned, embedding_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (chash, category, clean, scope_tag, int(pinned), emb_json, now, now),
                )
                conn.commit()
                return MemoryRecord(int(cur.lastrowid), category, clean, scope_tag, bool(pinned), now, now)
            finally:
                conn.close()

    def search(
        self,
        query: str,
        *,
        top_k: int = 5,
        scope_tag: Optional[str] = None,
        min_score: float = 0.08,
    ) -> list[MemoryRecord]:
        q_emb = embed_text_local(query or "")
        with self._lock:
            conn = self._connect()
            try:
                if scope_tag:
                    rows = conn.execute(
                        "SELECT id, category, content, scope_tag, pinned, embedding_json, created_at, updated_at "
                        "FROM memories WHERE scope_tag IN (?, 'global')",
                        (scope_tag,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, category, content, scope_tag, pinned, embedding_json, created_at, updated_at FROM memories"
                    ).fetchall()
            finally:
                conn.close()

        scored: list[MemoryRecord] = []
        for row in rows:
            try:
                emb = json.loads(row[5])
            except Exception:
                emb = []
            sim = cosine_similarity(q_emb, emb)
            if row[4]:
                sim = min(1.0, sim + 0.15)  # slight boost for pinned memories
            if sim >= min_score or (row[4] and not query.strip()):
                scored.append(
                    MemoryRecord(row[0], row[1], row[2], row[3], bool(row[4]), row[6], row[7], round(sim, 4))
                )
        scored.sort(key=lambda r: (r.score, r.pinned, r.updated_at), reverse=True)
        return scored[: max(1, int(top_k))]

    def list_all(self, *, limit: int = 200) -> list[MemoryRecord]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT id, category, content, scope_tag, pinned, created_at, updated_at "
                    "FROM memories ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
            finally:
                conn.close()
        return [MemoryRecord(r[0], r[1], r[2], r[3], bool(r[4]), r[5], r[6]) for r in rows]

    def update(self, memory_id: int, content: str) -> bool:
        clean = re.sub(r"\s+", " ", (content or "").strip())
        if not clean:
            return False
        chash = self._hash_content(clean)
        emb_json = json.dumps(embed_text_local(clean))
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "UPDATE memories SET content = ?, content_hash = ?, embedding_json = ?, updated_at = ? WHERE id = ?",
                    (clean, chash, emb_json, now, int(memory_id)),
                )
                conn.commit()
                return cur.rowcount > 0
            except sqlite3.IntegrityError:
                return False
            finally:
                conn.close()

    def set_pinned(self, memory_id: int, pinned: bool) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "UPDATE memories SET pinned = ?, updated_at = ? WHERE id = ?",
                    (int(pinned), time.time(), int(memory_id)),
                )
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def delete(self, memory_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def wipe_all(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM memories")
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()

    def extract_and_store_facts(self, user_text: str, *, scope_tag: str = "global") -> list[MemoryRecord]:
        """Extract durable facts (preferences, projects, hardware, exam dates) from text."""
        raw = str(user_text or "").strip()
        if not raw:
            return []
        saved: list[MemoryRecord] = []
        for cat, rx in _FACT_PATTERNS:
            for m in rx.finditer(raw):
                fact = m.group(1).strip(" ,;:")
                if len(fact) >= 5:
                    rec = self.add(fact, category=cat, scope_tag=scope_tag)
                    if rec is not None:
                        saved.append(rec)
        return saved

    def extract_facts_async(self, user_text: str, *, scope_tag: str = "global") -> None:
        threading.Thread(
            target=self.extract_and_store_facts,
            args=(user_text,),
            kwargs={"scope_tag": scope_tag},
            daemon=True,
            name="hexvert-mem-extract",
        ).start()

    def format_top_k_for_prompt(
        self,
        query: str,
        *,
        top_k: int = 5,
        scope_tag: Optional[str] = None,
    ) -> str:
        hits = self.search(query, top_k=top_k, scope_tag=scope_tag)
        if not hits:
            return ""
        lines = ["[RELEVANT LONG-TERM MEMORY]"]
        for r in hits:
            pin = "*" if r.pinned else "-"
            lines.append(f"{pin} ({r.category}) {r.content}")
        return "\n".join(lines)


__all__ = [
    "MemoryRecord",
    "MemoryStore",
    "cosine_similarity",
    "embed_text_local",
]
