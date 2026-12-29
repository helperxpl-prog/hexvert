"""
core/tasks/todo_store.py — Local SQLite To-Do List & Recurring Reminder Engine.

Stored strictly on-device in ``data/hexvert_tasks.db`` (cross-OS safe on Linux & Windows).
Supports:
  - Priority levels: ``low``, ``normal``, ``high``, ``critical``
  - Statuses: ``pending``, ``done``, ``snoozed``
  - Recurrence rollover on completion: ``none``, ``daily``, ``weekdays``,
    ``weekly``, ``monthly``, or custom interval (e.g. ``every 3d``, ``every 2h``, ``every 30m``)
  - Natural lookup by numeric ID or fuzzy title substring
  - Thread-safe background reminder polling (`can_speak_now()` + OS notification)
"""
from __future__ import annotations

import calendar
import json
import logging
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional, Sequence

log = logging.getLogger("hexvert.tasks.todo")

VALID_PRIORITIES: tuple[str, ...] = ("low", "normal", "high", "critical")
VALID_STATUSES: tuple[str, ...] = ("pending", "done", "snoozed")
_CUSTOM_REC_RE = re.compile(r"^\s*(?:every\s+)?(\d+)\s*([mhdw])\s*$", re.I)


def _default_tasks_db_path() -> Path:
    try:
        from core.paths import get_user_data_dir
        return get_user_data_dir() / "data" / "hexvert_tasks.db"
    except Exception:
        return Path.home() / ".local" / "share" / "hexvert" / "data" / "hexvert_tasks.db"


@dataclass(frozen=True)
class TaskItem:
    id: int
    title: str
    notes: str
    priority: str
    status: str
    due_at: Optional[str]
    recurrence: str
    tags: tuple[str, ...]
    linked_unit: str
    created_at: str
    completed_at: Optional[str]
    reminded_at: Optional[str]

    def due_datetime(self) -> Optional[datetime]:
        if not self.due_at:
            return None
        try:
            return datetime.fromisoformat(self.due_at)
        except Exception:
            return None


_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_due(text: Optional[str], *, now: Optional[datetime] = None) -> Optional[str]:
    """A due time as people write it ("18:30", "tomorrow 9am", "fri 7pm",
    "in 20 min", or ISO) as local ISO text. ValueError when it makes no sense."""
    raw = " ".join(str(text or "").strip().split())
    if not raw:
        return None
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    try:
        iso = datetime.fromisoformat(raw.replace("Z", "+00:00") if raw.endswith("Z") else raw)
        if iso.tzinfo is not None:
            iso = iso.astimezone().replace(tzinfo=None)
        if len(raw) <= 10:
            iso = iso.replace(hour=9)
        return iso.isoformat(timespec="seconds")
    except ValueError:
        pass
    low = raw.lower()
    m = re.fullmatch(r"(?:in )?(\d{1,4}) ?(m|min|mins|minutes?|h|hrs?|hours?|d|days?)", low)
    if m:
        unit = {"m": "minutes", "h": "hours", "d": "days"}[m.group(2)[0]]
        return (now + timedelta(**{unit: int(m.group(1))})).isoformat(timespec="seconds")
    m = re.fullmatch(r"(?:(today|tomorrow|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*)\b ?)?"
                     r"(?:at )?(?:(\d{1,2})(?:[:.](\d{2}))? ?(am|pm)?)?", low)
    bad = ValueError(f"'{raw}' is not a time. Try 18:30, tomorrow 9am or in 20 min")
    if not m or not (m.group(1) or m.group(2)):
        raise bad
    day, hour, minute = m.group(1), int(m.group(2) or 9), int(m.group(3) or 0)
    if m.group(4):
        if not 1 <= hour <= 12:
            raise bad
        hour = hour % 12 + (12 if m.group(4) == "pm" else 0)
    if hour > 23 or minute > 59:
        raise bad
    due = now.replace(hour=hour, minute=minute)
    if day == "tomorrow":
        due += timedelta(days=1)
    elif day and day != "today":
        index = next((i for i, d in enumerate(_DAYS) if d.startswith(day)), None)
        if index is None:
            raise bad
        due += timedelta(days=(index - now.weekday()) % 7)
        if due <= now:
            due += timedelta(days=7)
    elif not day and due <= now:
        due += timedelta(days=1)
    return due.isoformat(timespec="seconds")


def compute_next_due(base_iso: Optional[str], recurrence: str, *, now: Optional[datetime] = None) -> Optional[str]:
    """Roll forward an ISO timestamp according to `recurrence`."""
    rec = (recurrence or "none").strip().lower()
    if not rec or rec == "none":
        return None
    ref = now or datetime.now()
    dt = None
    if base_iso:
        try:
            dt = datetime.fromisoformat(base_iso)
        except Exception:
            dt = None
    if dt is None:
        dt = ref

    if rec == "daily":
        nxt = dt + timedelta(days=1)
        while nxt <= ref:
            nxt += timedelta(days=1)
        return nxt.isoformat(timespec="seconds")

    if rec == "weekdays":
        nxt = dt + timedelta(days=1)
        while nxt.weekday() >= 5 or nxt <= ref:
            nxt += timedelta(days=1)
        return nxt.isoformat(timespec="seconds")

    if rec == "weekly":
        nxt = dt + timedelta(weeks=1)
        while nxt <= ref:
            nxt += timedelta(weeks=1)
        return nxt.isoformat(timespec="seconds")

    if rec == "monthly":
        year = dt.year
        month = dt.month + 1
        if month > 12:
            year += 1
            month = 1
        day = min(dt.day, calendar.monthrange(year, month)[1])
        nxt = dt.replace(year=year, month=month, day=day)
        while nxt <= ref:
            month += 1
            if month > 12:
                year += 1
                month = 1
            day = min(dt.day, calendar.monthrange(year, month)[1])
            nxt = nxt.replace(year=year, month=month, day=day)
        return nxt.isoformat(timespec="seconds")

    m = _CUSTOM_REC_RE.match(rec)
    if m:
        amt = max(1, int(m.group(1)))
        unit = m.group(2).lower()
        delta = (
            timedelta(minutes=amt) if unit == "m"
            else timedelta(hours=amt) if unit == "h"
            else timedelta(days=amt) if unit == "d"
            else timedelta(weeks=amt)
        )
        nxt = dt + delta
        while nxt <= ref:
            nxt += delta
        return nxt.isoformat(timespec="seconds")
    return None


def cycle_priority(current: str) -> str:
    cur = (current or "normal").strip().lower()
    if cur not in VALID_PRIORITIES:
        return "normal"
    return VALID_PRIORITIES[(VALID_PRIORITIES.index(cur) + 1) % len(VALID_PRIORITIES)]


class TodoStore:
    """Thread-safe SQLite To-Do & Reminder Store with background polling."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        *,
        on_remind_fn: Optional[Callable[[TaskItem], None]] = None,
        can_speak_fn: Optional[Callable[[], bool]] = None,
        now_fn: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._db_path = Path(db_path) if db_path else _default_tasks_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._on_remind_fn = on_remind_fn
        self._can_speak_fn = can_speak_fn
        self._now = now_fn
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
                    CREATE TABLE IF NOT EXISTS tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        notes TEXT NOT NULL DEFAULT '',
                        priority TEXT NOT NULL DEFAULT 'normal',
                        status TEXT NOT NULL DEFAULT 'pending',
                        due_at TEXT,
                        recurrence TEXT NOT NULL DEFAULT 'none',
                        tags_json TEXT NOT NULL DEFAULT '[]',
                        linked_unit TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        completed_at TEXT,
                        reminded_at TEXT
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _row_to_item(row: tuple) -> TaskItem:
        try:
            tags = tuple(str(t) for t in json.loads(row[7] or "[]") if str(t).strip())
        except Exception:
            tags = ()
        return TaskItem(
            id=int(row[0]),
            title=str(row[1]),
            notes=str(row[2] or ""),
            priority=str(row[3] or "normal"),
            status=str(row[4] or "pending"),
            due_at=row[5],
            recurrence=str(row[6] or "none"),
            tags=tags,
            linked_unit=str(row[8] or ""),
            created_at=str(row[9]),
            completed_at=row[10],
            reminded_at=row[11],
        )

    def add_task(
        self,
        title: str,
        *,
        due_at: Optional[str] = None,
        priority: str = "normal",
        recurrence: str = "none",
        tags: Optional[Sequence[str]] = None,
        notes: Optional[str] = None,
        linked_unit: str = "",
    ) -> TaskItem:
        clean_title = str(title or "").strip()
        if not clean_title:
            raise ValueError("Task title cannot be empty.")
        prio = str(priority or "normal").strip().lower()
        if prio not in VALID_PRIORITIES:
            prio = "normal"
        rec = str(recurrence or "none").strip().lower() or "none"
        tag_list = [str(t).strip().lower() for t in (tags or ()) if str(t).strip()]
        created = self._now().isoformat(timespec="seconds")
        due_clean = parse_due(due_at, now=self._now())

        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO tasks (title, notes, priority, status, due_at, recurrence, tags_json, linked_unit, created_at)
                    VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?)
                    """,
                    (clean_title, str(notes or ""), prio, due_clean, rec, json.dumps(tag_list), str(linked_unit or ""), created),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
                return self._row_to_item(row)
            finally:
                conn.close()

    def _resolve_task_id(self, conn: sqlite3.Connection, task_id_or_title: int | str) -> Optional[int]:
        if isinstance(task_id_or_title, int):
            row = conn.execute("SELECT id FROM tasks WHERE id = ?", (task_id_or_title,)).fetchone()
            return int(row[0]) if row else None
        raw = str(task_id_or_title or "").strip()
        if raw.isdigit():
            row = conn.execute("SELECT id FROM tasks WHERE id = ?", (int(raw),)).fetchone()
            if row:
                return int(row[0])
        like = f"%{raw.lower()}%"
        row = conn.execute(
            "SELECT id FROM tasks WHERE lower(title) LIKE ? AND status != 'done' ORDER BY id DESC LIMIT 1",
            (like,),
        ).fetchone()
        if row:
            return int(row[0])
        row = conn.execute(
            "SELECT id FROM tasks WHERE lower(title) LIKE ? ORDER BY id DESC LIMIT 1",
            (like,),
        ).fetchone()
        return int(row[0]) if row else None

    def list_tasks(
        self,
        filter_mode: str = "active",
        *,
        due_before: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> list[TaskItem]:
        fm = (filter_mode or "active").strip().lower()
        now = self._now()
        end_of_today = now.replace(hour=23, minute=59, second=59, microsecond=0)

        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
            finally:
                conn.close()

        items = [self._row_to_item(r) for r in rows]
        out: list[TaskItem] = []
        tag_q = (tag or "").strip().lower()
        due_lim = datetime.fromisoformat(due_before) if due_before else None

        for it in items:
            if tag_q and tag_q not in it.tags:
                continue
            dt = it.due_datetime()
            if due_lim is not None and (dt is None or dt > due_lim):
                continue

            if fm in ("active", "pending"):
                if it.status == "done":
                    continue
            elif fm == "done":
                if it.status != "done":
                    continue
            elif fm == "overdue":
                if it.status == "done" or dt is None or dt >= now:
                    continue
            elif fm == "today":
                if it.status == "done":
                    continue
                if dt is not None and dt > end_of_today:
                    continue
            elif fm == "upcoming":
                if it.status == "done" or dt is None or dt <= end_of_today:
                    continue
            elif fm != "all":
                pass
            out.append(it)

        prio_rank = {"critical": 0, "high": 1, "normal": 2, "low": 3}
        out.sort(key=lambda t: (prio_rank.get(t.priority, 2), t.due_at or "9999", t.id))
        return out

    def complete_task(self, task_id_or_title: int | str) -> Optional[TaskItem]:
        """Mark task done; if recurring, automatically roll due_at forward and keep pending."""
        now = self._now()
        now_iso = now.isoformat(timespec="seconds")
        with self._lock:
            conn = self._connect()
            try:
                tid = self._resolve_task_id(conn, task_id_or_title)
                if tid is None:
                    return None
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
                item = self._row_to_item(row)
                next_due = compute_next_due(item.due_at, item.recurrence, now=now)
                if next_due is not None:
                    conn.execute(
                        "UPDATE tasks SET status = 'pending', due_at = ?, completed_at = ?, reminded_at = NULL WHERE id = ?",
                        (next_due, now_iso, tid),
                    )
                else:
                    conn.execute(
                        "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?",
                        (now_iso, tid),
                    )
                conn.commit()
                updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
                return self._row_to_item(updated)
            finally:
                conn.close()

    def snooze_task(self, task_id_or_title: int | str, minutes: int = 15) -> Optional[TaskItem]:
        mins = max(1, int(minutes))
        new_due = (self._now() + timedelta(minutes=mins)).isoformat(timespec="seconds")
        with self._lock:
            conn = self._connect()
            try:
                tid = self._resolve_task_id(conn, task_id_or_title)
                if tid is None:
                    return None
                conn.execute(
                    "UPDATE tasks SET status = 'snoozed', due_at = ?, reminded_at = NULL WHERE id = ?",
                    (new_due, tid),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
                return self._row_to_item(row)
            finally:
                conn.close()

    def set_priority(self, task_id: int, priority: str) -> Optional[TaskItem]:
        prio = (priority or "normal").strip().lower()
        if prio not in VALID_PRIORITIES:
            prio = "normal"
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("UPDATE tasks SET priority = ? WHERE id = ?", (prio, int(task_id)))
                conn.commit()
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (int(task_id),)).fetchone()
                return self._row_to_item(row) if row else None
            finally:
                conn.close()

    def get_task(self, task_id_or_title: int | str) -> Optional[TaskItem]:
        with self._lock:
            conn = self._connect()
            try:
                tid = self._resolve_task_id(conn, task_id_or_title)
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone() if tid else None
                return self._row_to_item(row) if row else None
            finally:
                conn.close()

    def delete_task(self, task_id_or_title: int | str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                tid = self._resolve_task_id(conn, task_id_or_title)
                if tid is None:
                    return False
                cur = conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def clear_completed(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM tasks WHERE status = 'done'")
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()

    def counts(self) -> dict[str, int]:
        pending = len(self.list_tasks("active"))
        overdue = len(self.list_tasks("overdue"))
        today = len(self.list_tasks("today"))
        done = len(self.list_tasks("done"))
        return {"pending": pending, "overdue": overdue, "today": today, "done": done}

    def poll_reminders(self) -> list[TaskItem]:
        """Fire reminders for tasks whose `due_at <= now` and haven't been reminded yet."""
        now = self._now()
        now_iso = now.isoformat(timespec="seconds")
        due: list[TaskItem] = []
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status IN ('pending', 'snoozed') AND due_at IS NOT NULL AND reminded_at IS NULL"
                ).fetchall()
                for row in rows:
                    item = self._row_to_item(row)
                    dt = item.due_datetime()
                    if dt is not None and dt <= now:
                        conn.execute("UPDATE tasks SET reminded_at = ?, status = 'pending' WHERE id = ?", (now_iso, item.id))
                        due.append(item)
                if due:
                    conn.commit()
            finally:
                conn.close()

        for item in due:
            if self._on_remind_fn is not None:
                try:
                    self._on_remind_fn(item)
                except Exception as exc:
                    log.debug("Reminder callback error for task %d: %s", item.id, exc)
        return due

    def _run_loop(self, poll_s: float) -> None:
        while not self._stop_ev.wait(poll_s):
            try:
                self.poll_reminders()
            except Exception as exc:
                log.debug("Todo reminder poll isolated: %s", exc)

    def start(self, poll_s: float = 20.0) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_ev.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(max(1.0, float(poll_s)),),
                daemon=True,
                name="hexvert-todo-reminders",
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_ev.set()
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=1.0)
        self._thread = None


_DEFAULT_TODO: Optional[TodoStore] = None
_TODO_LOCK = threading.Lock()


def get_todo_store() -> TodoStore:
    global _DEFAULT_TODO
    with _TODO_LOCK:
        if _DEFAULT_TODO is None:
            _DEFAULT_TODO = TodoStore()
        return _DEFAULT_TODO


# ── AI Tool-ready wrappers ───────────────────────────────────────────────────

def add_task(title: str, due_at=None, priority="normal", recurrence="none", tags=None, notes=None) -> dict:
    item = get_todo_store().add_task(title, due_at=due_at, priority=priority, recurrence=recurrence, tags=tags, notes=notes)
    return {"ok": True, "id": item.id, "title": item.title, "due_at": item.due_at, "priority": item.priority, "recurrence": item.recurrence}


def list_tasks(filter="active", due_before=None, tag=None) -> list[dict]:
    items = get_todo_store().list_tasks(filter_mode=filter, due_before=due_before, tag=tag)
    return [
        {"id": t.id, "title": t.title, "priority": t.priority, "status": t.status, "due_at": t.due_at, "recurrence": t.recurrence, "tags": list(t.tags)}
        for t in items
    ]


def complete_task(task_id_or_title) -> dict:
    item = get_todo_store().complete_task(task_id_or_title)
    if item is None:
        return {"ok": False, "error": f"Task '{task_id_or_title}' not found."}
    return {"ok": True, "id": item.id, "title": item.title, "status": item.status, "next_due_at": item.due_at}


def snooze_task(task_id_or_title, minutes: int = 15) -> dict:
    item = get_todo_store().snooze_task(task_id_or_title, minutes=minutes)
    if item is None:
        return {"ok": False, "error": f"Task '{task_id_or_title}' not found."}
    return {"ok": True, "id": item.id, "title": item.title, "due_at": item.due_at, "status": item.status}


def delete_task(task_id_or_title) -> dict:
    store = get_todo_store()
    item = store.get_task(task_id_or_title)
    if item is None or not store.delete_task(item.id):
        return {"ok": False, "error": f"Task '{task_id_or_title}' not found."}
    from core.undo import push_undo

    def _bring_back() -> str:
        store.add_task(item.title, due_at=item.due_at, priority=item.priority, recurrence=item.recurrence,
                       tags=item.tags, notes=item.notes, linked_unit=item.linked_unit)
        return f"Task '{item.title}' is back."

    push_undo(f"deleted the task '{item.title}'", _bring_back)
    return {"ok": True, "title": item.title, "error": None}


__all__ = [
    "TaskItem",
    "TodoStore",
    "VALID_PRIORITIES",
    "VALID_STATUSES",
    "add_task",
    "complete_task",
    "compute_next_due",
    "cycle_priority",
    "delete_task",
    "get_todo_store",
    "list_tasks",
    "snooze_task",
]
