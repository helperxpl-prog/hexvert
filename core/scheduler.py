"""
core/scheduler.py — Persistent Local SQLite Reminders & Routine Scheduler.

Zero required external dependency (uses a lightweight daemon timer loop over
SQLite so it works identically on Linux and Windows `.exe` builds).
Supports:
  - One-off reminders (`add_reminder_in(minutes, message)` / `add_reminder_at(ts, message)`)
  - Recurring daily routines (`add_daily_routine(hh_mm, message)`)
  - Natural due-polling (`poll_due()`) gated cleanly by caller / `can_speak_now()`
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("hexvert.scheduler")


def _default_sched_db_path() -> Path:
    try:
        from core.paths import get_user_data_dir
        return get_user_data_dir() / "data" / "hexvert_scheduler.db"
    except Exception:
        return Path.home() / ".local" / "share" / "hexvert" / "data" / "hexvert_scheduler.db"


@dataclass(frozen=True)
class ReminderItem:
    item_id: int
    message: str
    due_at: float
    repeat_daily_hhmm: str  # "" for one-off, else "HH:MM"
    fired: bool


class LocalScheduler:
    """Thread-safe persistent reminder & daily-routine scheduler."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        *,
        on_due_fn: Optional[Callable[[ReminderItem], None]] = None,
        clock_fn: Callable[[], float] = time.time,
    ) -> None:
        self._db_path = Path(db_path) if db_path else _default_sched_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._on_due_fn = on_due_fn
        self._clock = clock_fn
        self._lock = threading.RLock()
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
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
                    CREATE TABLE IF NOT EXISTS reminders (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        message TEXT NOT NULL,
                        due_at REAL NOT NULL,
                        repeat_daily_hhmm TEXT NOT NULL DEFAULT '',
                        fired INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def add_reminder_at(self, due_at: float, message: str, *, repeat_daily_hhmm: str = "") -> ReminderItem:
        clean = str(message or "").strip() or "Reminder."
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "INSERT INTO reminders (message, due_at, repeat_daily_hhmm, fired) VALUES (?, ?, ?, 0)",
                    (clean, float(due_at), str(repeat_daily_hhmm or "")),
                )
                conn.commit()
                return ReminderItem(int(cur.lastrowid), clean, float(due_at), str(repeat_daily_hhmm or ""), False)
            finally:
                conn.close()

    def add_reminder_in(self, minutes: float, message: str) -> ReminderItem:
        return self.add_reminder_at(self._clock() + max(0.0, float(minutes)) * 60.0, message)

    def add_daily_routine(self, hh_mm: str, message: str) -> ReminderItem:
        hh, mm = (int(p) for p in hh_mm.strip().split(":", 1))
        now_dt = datetime.fromtimestamp(self._clock())
        target = now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target.timestamp() <= self._clock():
            target += timedelta(days=1)
        return self.add_reminder_at(target.timestamp(), message, repeat_daily_hhmm=f"{hh:02d}:{mm:02d}")

    def list_pending(self) -> list[ReminderItem]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT id, message, due_at, repeat_daily_hhmm, fired FROM reminders WHERE fired = 0 ORDER BY due_at ASC"
                ).fetchall()
            finally:
                conn.close()
        return [ReminderItem(r[0], r[1], r[2], r[3], bool(r[4])) for r in rows]

    def delete(self, item_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM reminders WHERE id = ?", (int(item_id),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def poll_due(self) -> list[ReminderItem]:
        now = self._clock()
        due_items: list[ReminderItem] = []
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT id, message, due_at, repeat_daily_hhmm, fired FROM reminders WHERE fired = 0 AND due_at <= ? ORDER BY due_at ASC",
                    (now,),
                ).fetchall()
                for rid, msg, due_at, daily, _ in rows:
                    item = ReminderItem(rid, msg, due_at, daily, True)
                    due_items.append(item)
                    if daily:
                        next_due = float(due_at) + 86400.0
                        while next_due <= now:
                            next_due += 86400.0
                        conn.execute("UPDATE reminders SET due_at = ? WHERE id = ?", (next_due, rid))
                    else:
                        conn.execute("UPDATE reminders SET fired = 1 WHERE id = ?", (rid,))
                if rows:
                    conn.commit()
            finally:
                conn.close()

        for item in due_items:
            if self._on_due_fn is not None:
                try:
                    self._on_due_fn(item)
                except Exception as exc:
                    log.debug("Reminder callback error: %s", exc)
        return due_items

    def _run_loop(self, poll_s: float) -> None:
        while not self._stop_ev.wait(poll_s):
            try:
                self.poll_due()
            except Exception as exc:
                log.debug("Scheduler poll error isolated: %s", exc)

    def start(self, poll_s: float = 5.0) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_ev.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(max(0.5, float(poll_s)),),
                daemon=True,
                name="hexvert-scheduler",
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_ev.set()
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=1.0)
        self._thread = None


__all__ = [
    "LocalScheduler",
    "ReminderItem",
]
