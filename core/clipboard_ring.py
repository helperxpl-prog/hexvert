"""
core/clipboard_ring.py — In-Memory Privacy-Filtered Clipboard History Ring (Max 15).

Never written to disk. Automatically skips API keys, Bearer tokens, passwords,
private keys, and `.env` patterns using `core/privacy.redact_secrets()`.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

from core.privacy import PrivacyMode, redact_secrets

DEFAULT_MAX_ITEMS = 15


@dataclass(frozen=True)
class ClipboardEntry:
    text: str
    captured_at: float


class ClipboardRing:
    """Thread-safe RAM-only ring buffer rejecting sensitive clipboard entries."""

    def __init__(self, max_items: int = DEFAULT_MAX_ITEMS) -> None:
        self._max_items = max(1, int(max_items))
        self._items: deque[ClipboardEntry] = deque(maxlen=self._max_items)
        self._lock = threading.Lock()

    def push(self, text: str) -> bool:
        """Record `text` if non-empty, not a duplicate of top, and contains zero secrets.

        Returns True if stored, False if empty/duplicate/rejected as sensitive.
        """
        raw = str(text or "").strip()
        if not raw:
            return False
        check = redact_secrets(raw, PrivacyMode.GUARDED)
        if check.redacted_count > 0:
            return False
        with self._lock:
            if self._items and self._items[0].text == raw:
                return False
            self._items.appendleft(ClipboardEntry(text=raw, captured_at=time.time()))
            return True

    def list_entries(self) -> list[ClipboardEntry]:
        with self._lock:
            return list(self._items)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


__all__ = ["ClipboardEntry", "ClipboardRing", "DEFAULT_MAX_ITEMS"]
