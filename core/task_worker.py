"""
core/task_worker.py — Non-Blocking Multi-Step Background Task Queue & Audit Trail.

Multi-step jobs (deep web research, multi-file scans, report generation) run on
background worker threads so the live voice loop and PyQt6 UI never block.
Provides:
  - Immediate spoken ack (`"Copy that, Pilot. Running that in the background."`)
  - Live task status, progress step (0.0–1.0), and cooperative cancellation
  - Searchable audit trail of executed tool calls
  - Completion announcements routed through `speech_stack` / `can_speak_now()`
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

log = logging.getLogger("bt7274.task_worker")

BG_ACK_LINE = "Copy that, Pilot. Running that in the background."


class TaskStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class AuditEntry:
    timestamp: float
    tool_name: str
    summary: str
    ok: bool
    task_id: str = ""


@dataclass
class BackgroundTask:
    task_id: str
    title: str
    status: TaskStatus = TaskStatus.QUEUED
    progress: float = 0.0
    step_label: str = "Queued"
    result: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0


class TaskContext:
    """Handle passed into background job callables for progress & cancellation."""

    def __init__(self, task: BackgroundTask, cancel_ev: threading.Event, lock: threading.RLock) -> None:
        self._task = task
        self._cancel_ev = cancel_ev
        self._lock = lock

    @property
    def cancelled(self) -> bool:
        return self._cancel_ev.is_set()

    def update(self, progress: float, step_label: str) -> None:
        with self._lock:
            self._task.progress = max(0.0, min(1.0, float(progress)))
            self._task.step_label = str(step_label or "")


class BackgroundTaskWorker:
    """Thread-safe async task queue + searchable tool-call audit log."""

    def __init__(
        self,
        *,
        announce_fn: Optional[Callable[[str], None]] = None,
        can_speak_fn: Optional[Callable[[], bool]] = None,
        max_audit_entries: int = 500,
    ) -> None:
        self._lock = threading.RLock()
        self._tasks: dict[str, BackgroundTask] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._audit: deque[AuditEntry] = deque(maxlen=max(50, int(max_audit_entries)))
        self._announce_fn = announce_fn
        self._can_speak_fn = can_speak_fn

    def submit(
        self,
        title: str,
        fn: Callable[[TaskContext], Any],
        *,
        announce_done: bool = True,
    ) -> tuple[str, str]:
        """Queue `fn(ctx)` in the background and return `(task_id, BG_ACK_LINE)`."""
        tid = uuid.uuid4().hex[:8]
        task = BackgroundTask(task_id=tid, title=str(title or "Background Task"))
        cancel_ev = threading.Event()
        with self._lock:
            self._tasks[tid] = task
            self._cancel_events[tid] = cancel_ev

        ctx = TaskContext(task, cancel_ev, self._lock)

        def _runner() -> None:
            with self._lock:
                if cancel_ev.is_set():
                    task.status = TaskStatus.CANCELLED
                    task.step_label = "Cancelled"
                    task.finished_at = time.time()
                    return
                task.status = TaskStatus.RUNNING
                task.step_label = "Starting"

            try:
                res = fn(ctx)
                with self._lock:
                    if cancel_ev.is_set():
                        task.status = TaskStatus.CANCELLED
                        task.step_label = "Cancelled"
                    else:
                        task.status = TaskStatus.DONE
                        task.progress = 1.0
                        task.step_label = "Complete"
                        task.result = str(res or "Done.")
                    task.finished_at = time.time()
            except Exception as exc:
                log.debug("Background task %s failed: %s", tid, exc)
                with self._lock:
                    task.status = TaskStatus.FAILED
                    task.error = str(exc)
                    task.step_label = "Failed"
                    task.finished_at = time.time()

            if announce_done and self._announce_fn is not None:
                try:
                    can = self._can_speak_fn() if self._can_speak_fn is not None else True
                    if can:
                        with self._lock:
                            st = task.status
                            tname = task.title
                        if st == TaskStatus.DONE:
                            self._announce_fn(f"{tname} finished in the background.")
                        elif st == TaskStatus.FAILED:
                            self._announce_fn(f"{tname} hit an error in the background.")
                except Exception:
                    pass

        threading.Thread(target=_runner, daemon=True, name=f"bt-bg-task-{tid}").start()
        return tid, BG_ACK_LINE

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            ev = self._cancel_events.get(task_id)
            task = self._tasks.get(task_id)
            if ev is None or task is None:
                return False
            ev.set()
            if task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                task.status = TaskStatus.CANCELLED
                task.step_label = "Cancelled"
                task.finished_at = time.time()
            return True

    def get_task(self, task_id: str) -> Optional[BackgroundTask]:
        with self._lock:
            return self._tasks.get(task_id)

    def list_tasks(self) -> list[BackgroundTask]:
        with self._lock:
            return sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)

    def record_tool_call(self, tool_name: str, summary: str, *, ok: bool = True, task_id: str = "") -> None:
        with self._lock:
            self._audit.append(
                AuditEntry(time.time(), str(tool_name), str(summary)[:300], bool(ok), str(task_id))
            )

    def search_audit(self, query: str = "", *, limit: int = 100) -> list[AuditEntry]:
        q = (query or "").strip().lower()
        with self._lock:
            items = list(self._audit)
        items.reverse()
        if q:
            items = [e for e in items if q in e.tool_name.lower() or q in e.summary.lower()]
        return items[: max(1, int(limit))]


_DEFAULT_WORKER: Optional[BackgroundTaskWorker] = None
_WORKER_LOCK = threading.Lock()


def get_task_worker() -> BackgroundTaskWorker:
    global _DEFAULT_WORKER
    with _WORKER_LOCK:
        if _DEFAULT_WORKER is None:
            _DEFAULT_WORKER = BackgroundTaskWorker()
        return _DEFAULT_WORKER


__all__ = [
    "AuditEntry",
    "BG_ACK_LINE",
    "BackgroundTask",
    "BackgroundTaskWorker",
    "TaskContext",
    "TaskStatus",
    "get_task_worker",
]
