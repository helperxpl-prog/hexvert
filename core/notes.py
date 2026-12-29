"""
core/notes.py — Quick Local SQLite Scratchpad / Voice Note Dump with Markdown Export.
"""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional


def _default_notes_db_path() -> Path:
    try:
        from core.paths import get_user_data_dir
        return get_user_data_dir() / "data" / "hexvert_notes.db"
    except Exception:
        return Path.home() / ".local" / "share" / "hexvert" / "data" / "hexvert_notes.db"


@dataclass(frozen=True)
class NoteItem:
    id: int
    content: str
    created_at: str


class ScratchpadStore:
    """Thread-safe local Markdown scratchpad store."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path) if db_path else _default_notes_db_path()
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
                    CREATE TABLE IF NOT EXISTS notes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        content TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def add_note(self, content: str) -> NoteItem:
        clean = str(content or "").strip()
        if not clean:
            raise ValueError("Note content cannot be empty.")
        ts = datetime.now().isoformat(timespec="seconds")
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("INSERT INTO notes (content, created_at) VALUES (?, ?)", (clean, ts))
                conn.commit()
                return NoteItem(int(cur.lastrowid), clean, ts)
            finally:
                conn.close()

    def search_notes(self, query: str = "", *, limit: int = 50) -> list[NoteItem]:
        q = (query or "").strip().lower()
        with self._lock:
            conn = self._connect()
            try:
                if q:
                    rows = conn.execute(
                        "SELECT id, content, created_at FROM notes WHERE lower(content) LIKE ? ORDER BY id DESC LIMIT ?",
                        (f"%{q}%", max(1, int(limit))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, content, created_at FROM notes ORDER BY id DESC LIMIT ?",
                        (max(1, int(limit)),),
                    ).fetchall()
            finally:
                conn.close()
        return [NoteItem(int(r[0]), str(r[1]), str(r[2])) for r in rows]

    def export_markdown(self, output_path: Path | str) -> Path:
        notes = self.search_notes(limit=1000)
        lines = ["# Hexvert Scratchpad Notes", ""]
        for n in reversed(notes):
            lines.append(f"## {n.created_at}")
            lines.append(n.content)
            lines.append("")
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines), encoding="utf-8")
        return out


__all__ = ["NoteItem", "ScratchpadStore"]
