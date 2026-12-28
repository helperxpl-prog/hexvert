"""
core/notif_radar.py — Cross-Platform Notification Awareness & Missed-Alert Digest.

Buffers incoming notifications (from D-Bus/toast hooks or programmatic ingest),
applies priority filtering & quiet hours, and produces crisp catch-up digests
("what did I miss?") with zero chat-feed spam.
"""
from __future__ import annotations

import datetime as _dt
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

_URGENT_WORDS = ("urgent", "error", "failed", "overdue", "alert", "deadline", "security", "call")


@dataclass(frozen=True)
class NotificationItem:
    app: str
    title: str
    body: str
    priority: str  # "low" | "normal" | "high"
    timestamp: float = field(default_factory=time.time)
    read: bool = False


class NotificationRadar:
    """Ring-buffer notification collector with quiet hours & catch-up summaries."""

    def __init__(self, *, maxlen: int = 100, quiet_hours: Optional[tuple[int, int]] = None) -> None:
        self._buf: deque[NotificationItem] = deque(maxlen=max(10, int(maxlen)))
        self._quiet_hours = quiet_hours  # e.g., (23, 7)
        self._lock = threading.RLock()

    def is_quiet_now(self, now: Optional[_dt.datetime] = None) -> bool:
        if not self._quiet_hours:
            return False
        start_h, end_h = self._quiet_hours
        h = (now or _dt.datetime.now()).hour
        if start_h <= end_h:
            return start_h <= h < end_h
        return h >= start_h or h < end_h

    def ingest(self, app: str, title: str, body: str = "", *, priority: str = "") -> NotificationItem:
        p = str(priority or "").strip().lower()
        if p not in ("low", "normal", "high"):
            hay = f"{title} {body}".lower()
            p = "high" if any(w in hay for w in _URGENT_WORDS) else "normal"
        item = NotificationItem(
            app=str(app or "System").strip(),
            title=str(title or "").strip(),
            body=str(body or "").strip()[:300],
            priority=p,
        )
        with self._lock:
            self._buf.append(item)
        return item

    def should_speak(self, item: NotificationItem, now: Optional[_dt.datetime] = None) -> bool:
        if self.is_quiet_now(now) and item.priority != "high":
            return False
        return item.priority == "high"

    def missed_items(self, *, min_priority: str = "normal", limit: int = 10) -> list[NotificationItem]:
        rank = {"low": 0, "normal": 1, "high": 2}
        floor = rank.get(min_priority, 1)
        with self._lock:
            items = [it for it in reversed(self._buf) if not it.read and rank.get(it.priority, 1) >= floor]
        return items[: max(1, int(limit))]

    def summarize_missed(self, *, mark_read: bool = True) -> str:
        items = self.missed_items(limit=8)
        if not items:
            return "No missed notifications."
        lines = [f"{len(items)} missed notification(s):"]
        for it in items:
            tag = "[!] " if it.priority == "high" else ""
            lines.append(f"- {tag}{it.app}: {it.title}")
        if mark_read:
            self.mark_all_read()
        return "\n".join(lines)

    def mark_all_read(self) -> None:
        with self._lock:
            updated = [
                NotificationItem(it.app, it.title, it.body, it.priority, it.timestamp, read=True)
                for it in self._buf
            ]
            self._buf.clear()
            self._buf.extend(updated)


_DEFAULT_RADAR: Optional[NotificationRadar] = None
_RADAR_LOCK = threading.Lock()


def get_notification_radar() -> NotificationRadar:
    global _DEFAULT_RADAR
    with _RADAR_LOCK:
        if _DEFAULT_RADAR is None:
            _DEFAULT_RADAR = NotificationRadar()
        return _DEFAULT_RADAR


__all__ = ["NotificationItem", "NotificationRadar", "get_notification_radar"]
