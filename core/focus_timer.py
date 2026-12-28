"""
core/focus_timer.py — Task-Linked Focus / Pomodoro Timer for BT-7274.

Drives a subtle progress arc around the Titan optic or compact header pill
(never replaces the live Media Player widget) and optionally activates DND.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class FocusSnapshot:
    active: bool
    phase: str  # "idle" | "focus" | "break" | "done"
    task_id: Optional[int]
    task_title: str
    remaining_s: float
    total_s: float
    progress: float  # 0.0 -> 1.0


class FocusTimer:
    """Thread-safe Pomodoro / custom focus timer linked to an optional task."""

    def __init__(self, *, clock_fn: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.RLock()
        self._clock = clock_fn
        self._phase: str = "idle"
        self._task_id: Optional[int] = None
        self._task_title: str = ""
        self._duration_s: float = 0.0
        self._break_s: float = 0.0
        self._started_at: float = 0.0
        self._dnd_active: bool = False

    def start(
        self,
        minutes: float = 25.0,
        *,
        break_minutes: float = 5.0,
        task_id: Optional[int] = None,
        task_title: str = "",
        enable_dnd: bool = True,
    ) -> FocusSnapshot:
        with self._lock:
            self._phase = "focus"
            self._task_id = task_id
            self._task_title = str(task_title or "")
            self._duration_s = max(1.0, float(minutes) * 60.0)
            self._break_s = max(0.0, float(break_minutes) * 60.0)
            self._started_at = self._clock()
            self._dnd_active = bool(enable_dnd)
            return self._snapshot_locked()

    def stop(self) -> FocusSnapshot:
        with self._lock:
            self._phase = "idle"
            self._task_id = None
            self._task_title = ""
            self._duration_s = 0.0
            self._break_s = 0.0
            self._started_at = 0.0
            self._dnd_active = False
            return self._snapshot_locked()

    @property
    def dnd_active(self) -> bool:
        with self._lock:
            self._advance_locked()
            return self._dnd_active and self._phase == "focus"

    def _advance_locked(self) -> None:
        if self._phase == "idle" or self._phase == "done":
            return
        elapsed = self._clock() - self._started_at
        if self._phase == "focus" and elapsed >= self._duration_s:
            if self._break_s > 0:
                self._phase = "break"
                self._started_at = self._clock()
                self._dnd_active = False
            else:
                self._phase = "done"
                self._dnd_active = False
        elif self._phase == "break" and elapsed >= self._break_s:
            self._phase = "done"
            self._dnd_active = False

    def _snapshot_locked(self) -> FocusSnapshot:
        self._advance_locked()
        if self._phase == "idle":
            return FocusSnapshot(False, "idle", None, "", 0.0, 0.0, 0.0)
        if self._phase == "done":
            return FocusSnapshot(False, "done", self._task_id, self._task_title, 0.0, self._duration_s, 1.0)
        total = self._duration_s if self._phase == "focus" else self._break_s
        elapsed = max(0.0, self._clock() - self._started_at)
        rem = max(0.0, total - elapsed)
        prog = min(1.0, elapsed / total) if total > 0 else 1.0
        return FocusSnapshot(True, self._phase, self._task_id, self._task_title, rem, total, prog)

    def snapshot(self) -> FocusSnapshot:
        with self._lock:
            return self._snapshot_locked()


__all__ = ["FocusSnapshot", "FocusTimer"]
