"""
core/platform/ydotool_keys.py — Key strokes for Linux, handed to ydotool's service.

A desktop repeats a letter when its key seems to stay down. The `ydotool`
command waits between pressing and letting go, and if the desktop is busy at that
moment ("servo" typed into a window that is just opening) the letter comes out
several times. Here the press and the release go out together, and the pause
comes after them.
"""
from __future__ import annotations

import socket
import struct
import time

PAUSE_S = 0.005          # after each stroke, so that nothing is lost on a slow computer
SHIFT, ENTER, TAB = 42, 28, 15

_EVENT = struct.Struct("llHHi")
_KEY, _SYNC = 1, 0

_ROWS = ((2, "1234567890-=", "!@#$%^&*()_+"), (16, "qwertyuiop[]", "QWERTYUIOP{}"),
         (30, "asdfghjkl;'`", 'ASDFGHJKL:"~'), (43, "\\zxcvbnm,./", "|ZXCVBNM<>?"))
CHARACTERS: dict[str, tuple[int, bool]] = {" ": (57, False), "\n": (ENTER, False), "\t": (TAB, False)}
for _first, _plain, _shifted in _ROWS:
    CHARACTERS.update({ch: (_first + i, False) for i, ch in enumerate(_plain)})
    CHARACTERS.update({ch: (_first + i, True) for i, ch in enumerate(_shifted)})


class Keys:
    """One connection to the service. Leaving the `with` block lets go of every key it pressed."""

    def __init__(self, address: str) -> None:
        self._used: set[int] = set()
        self._to = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._to.settimeout(2.0)
        try:
            self._to.connect(address)
        except OSError:
            self._to.close()
            raise

    def __enter__(self) -> "Keys":
        return self

    def __exit__(self, *_error) -> None:
        try:
            for code in self._used:         # does nothing for a key that is already up
                self._set(code, False)
        finally:
            self._to.close()

    def _set(self, code: int, down: bool) -> None:
        self._to.send(_EVENT.pack(0, 0, _KEY, code, int(down)))
        self._to.send(_EVENT.pack(0, 0, _SYNC, 0, 0))

    def stroke(self, *codes: int) -> None:
        """Press the keys in order and let go in reverse, without a pause in between."""
        self._used.update(codes)
        for code in codes:
            self._set(code, True)
        for code in reversed(codes):
            self._set(code, False)
        time.sleep(PAUSE_S)

    def character(self, ch: str) -> None:
        code, shifted = CHARACTERS[ch]
        self.stroke(*((SHIFT, code) if shifted else (code,)))
