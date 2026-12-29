"""
core/chat_store.py — Past conversations, kept on this computer.

What you said and what the assistant answered goes into `data/hexvert_chats.db`, so
it can be searched and exported later. Status lines are not stored. Saving can
be turned off in the History window, and everything can be deleted there.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger("hexvert.chats")


def _default_db_path() -> Path:
    from core.paths import get_user_data_dir
    return get_user_data_dir() / "data" / "hexvert_chats.db"


@dataclass(frozen=True)
class ChatMessage:
    id: int
    session: str
    role: str        # "you" | "ai"
    name: str
    text: str
    at: datetime


@dataclass(frozen=True)
class ChatSession:
    id: str
    started: datetime
    count: int
    title: str


def _like(query: str) -> str:
    q = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{q}%"


class ChatStore:
    """One conversation per app start. Safe to call from any thread."""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        self._path = Path(path) if path else _default_db_path()
        self._lock = threading.RLock()
        self._db: Optional[sqlite3.Connection] = None
        self.session = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

    def _conn(self) -> sqlite3.Connection:
        if self._db is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self._path), check_same_thread=False, timeout=5.0)
            db.execute("PRAGMA secure_delete=ON")       # deleted means gone from the file
            db.execute(
                "CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, session TEXT NOT NULL,"
                " role TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session)")
            db.commit()
            try:
                os.chmod(self._path, 0o600)
            except OSError:
                pass
            self._db = db
        return self._db

    @staticmethod
    def _row(r) -> ChatMessage:
        return ChatMessage(r[0], r[1], r[2], r[3], r[4], datetime.fromisoformat(r[5]))

    def add(self, role: str, name: str, text: str) -> None:
        text = (text or "").strip()
        if role not in ("you", "ai") or not text:
            return
        try:
            with self._lock:
                db = self._conn()
                db.execute("INSERT INTO messages(session, role, name, text, at) VALUES (?,?,?,?,?)",
                           (self.session, role, name, text, datetime.now().isoformat(timespec="seconds")))
                db.commit()
        except Exception as exc:            # history must never break the chat
            log.warning("Chat not saved: %s", exc)

    def sessions(self, query: str = "", limit: int = 300) -> list[ChatSession]:
        """Newest first; with a query, only conversations that contain it."""
        where, args = "", []
        if query.strip():
            where = ("WHERE session IN (SELECT session FROM messages WHERE text LIKE ? ESCAPE '\\')")
            args.append(_like(query.strip()))
        with self._lock:
            rows = self._conn().execute(
                f"SELECT session, MIN(at), COUNT(*), MIN(id) FROM messages {where} "
                "GROUP BY session ORDER BY MIN(id) DESC LIMIT ?", (*args, limit)).fetchall()
            out = []
            for sid, at, count, first in rows:
                t = self._conn().execute(
                    "SELECT text FROM messages WHERE session=? ORDER BY role='you' DESC, id LIMIT 1",
                    (sid,)).fetchone()
                title = " ".join((t[0] if t else "").split())[:80]
                out.append(ChatSession(sid, datetime.fromisoformat(at), count, title))
        return out

    def messages(self, session: str) -> list[ChatMessage]:
        with self._lock:
            return [self._row(r) for r in self._conn().execute(
                "SELECT id, session, role, name, text, at FROM messages WHERE session=? ORDER BY id",
                (session,))]

    def recent_prompts(self, limit: int = 6) -> list[str]:
        """The last different things you typed or said, newest first."""
        with self._lock:
            rows = self._conn().execute(
                "SELECT text FROM messages WHERE role='you' AND length(text) <= 80 "
                "GROUP BY text ORDER BY MAX(id) DESC LIMIT ?", (limit,)).fetchall()
        return [r[0] for r in rows if "\n" not in r[0]]

    def delete(self, session: str) -> None:
        with self._lock:
            self._conn().execute("DELETE FROM messages WHERE session=?", (session,))
            self._conn().commit()

    def delete_all(self) -> None:
        with self._lock:
            self._conn().execute("DELETE FROM messages")
            self._conn().commit()

    def export(self, session: str, path: Path | str) -> Path:
        """Write one conversation as Markdown."""
        from core.chat_history import export_chat_markdown
        msgs = self.messages(session)
        lines = [f"**{'You' if m.role == 'you' else m.name}** · {m.at:%H:%M}\n\n{m.text}" for m in msgs]
        when = f" {msgs[0].at:%d %B %Y}" if msgs else ""
        return export_chat_markdown(lines, path, title=f"Conversation{when}")

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None


_store: Optional[ChatStore] = None


def get_chat_store() -> ChatStore:
    global _store
    if _store is None:
        _store = ChatStore()
    return _store


def saving_enabled() -> bool:
    try:
        from memory.config_manager import load_api_keys
        return bool(load_api_keys().get("save_chats", True))
    except Exception:
        return True


def set_saving_enabled(on: bool) -> None:
    from memory.config_manager import change_settings
    change_settings(save_chats=bool(on))


__all__ = ["ChatMessage", "ChatSession", "ChatStore", "get_chat_store",
           "saving_enabled", "set_saving_enabled"]
