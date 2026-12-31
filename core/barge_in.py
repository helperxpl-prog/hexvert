"""
core/barge_in.py — Interrupting Hexvert by talking over it.

`core.echo.EchoGuard` tells a person's voice from Hexvert's own coming back through
the microphone, one block at a time. This decides when enough blocks agree to
stop Hexvert, and keeps the last moments of sound so the first words are not lost.

Off by default and meant for headphones: when the room's echo is too strong to
tell the two voices apart, it does nothing rather than cut Hexvert off at random.
"""
from __future__ import annotations

from collections import deque
from typing import Optional

_PREROLL = 14        # blocks (~0.9 s) kept from just before the interruption

_enabled: Optional[bool] = None


def enabled() -> bool:
    """The saved setting, read once: this is asked for every block of sound."""
    global _enabled
    if _enabled is None:
        from memory.config_manager import get_barge_in_enabled
        _enabled = get_barge_in_enabled()
    return _enabled


def set_enabled(on: bool) -> None:
    global _enabled
    from memory.config_manager import save_barge_in_enabled
    _enabled = bool(on)
    save_barge_in_enabled(_enabled)


class BargeIn:
    """Fed from the microphone callback only while Hexvert is speaking."""

    def __init__(self, guard) -> None:
        self._guard = guard
        self._run = 0
        self._kept: deque = deque(maxlen=_PREROLL)
        self._fired = False

    def feed(self, pcm, sr: int, level: float) -> bool:
        """True exactly once, when the user has clearly started talking."""
        if self._fired:
            self._kept.append(pcm.tobytes())
            return False
        if not self._guard.playing():       # a voice we cannot compare with
            self._run = 0
            return False
        self._kept.append(pcm.tobytes())
        if not self._guard.is_user_speech(pcm, sr, level):
            self._run = 0
            return False
        self._run += 1
        if self._run < self._guard.required_blocks or not self._guard.reliable:
            return False
        self._fired = True
        return True

    def begun(self) -> list[bytes]:
        """What sounds like the user starting to talk in the last moment of our own voice, too short to interrupt for."""
        return list(self._kept)[-self._run:] if not self._fired and self._run >= 3 and self._guard.reliable else []

    def take(self) -> list[bytes]:
        """Hexvert is quiet again: what the user said while interrupting, else []."""
        said = list(self._kept) if self._fired else []
        self._kept.clear()
        self._run, self._fired = 0, False
        return said


__all__ = ["BargeIn", "enabled", "set_enabled"]
