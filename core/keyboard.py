"""
core/keyboard.py — Pressing keys and typing text for the tools, the same way everywhere.

`press("ctrl+shift+t")` and `type_text("...")` raise ToolError when nothing
could be sent. Shortcuts are written the Linux and Windows way; `shortcut()`
turns them into the usual ones on macOS.
"""
from __future__ import annotations

import re
import sys
import time

from core.platform import get_platform_adapter
from core.tool_host import ToolError

_NAMES = {"control": "ctrl", "strg": "ctrl", "cmd": "command", "option": "alt", "opt": "alt", "windows": "win",
          "super": "win", "meta": "win", "return": "enter", "escape": "esc", "del": "delete", "ins": "insert",
          "page_up": "pageup", "pgup": "pageup", "page_down": "pagedown", "pgdn": "pagedown", "spacebar": "space",
          "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
          "prtsc": "printscreen", "print_screen": "printscreen", "+": "plus"}

# Shortcuts that are more than "command instead of ctrl" on a Mac.
_ON_MAC = {
    "alt+f4": "command+q", "alt+tab": "command+tab", "f5": "command+r", "f11": "ctrl+command+f",
    "alt+left": "command+[", "alt+right": "command+]", "ctrl+home": "command+up", "ctrl+end": "command+down",
    "ctrl+tab": "ctrl+tab", "ctrl+shift+tab": "ctrl+shift+tab", "ctrl+y": "command+shift+z", "win+d": "command+f3",
}


def split(combo: str) -> list[str]:
    """'Ctrl + Shift+T' -> ['ctrl', 'shift', 't']; a lone '+' is the plus key."""
    parts = [p.strip().lower() for p in re.split(r"(?<=[^+\s])\s*\+\s*", str(combo).strip()) if p.strip()]
    return [_NAMES.get(p.replace(" ", ""), p.replace(" ", "")) for p in parts]


def press(combo: str, times: int = 1) -> None:
    keys = split(combo)
    if not keys:
        raise ToolError("Nothing was pressed: say which key.")
    for n in range(max(1, min(50, times))):
        if n:
            time.sleep(0.06)
        result = get_platform_adapter().send_keys(*keys)
        if not result.ok:
            raise ToolError(f"{combo} could not be pressed: {result.message}")


def shortcut(combo: str, times: int = 1) -> None:
    if sys.platform == "darwin":
        combo = _ON_MAC.get(combo) or combo.replace("ctrl", "command")
    press(combo, times)


def type_text(text: str) -> None:
    if not text:
        raise ToolError("Nothing was typed: the text is missing.")
    result = get_platform_adapter().type_text(str(text).replace("\r\n", "\n").replace("\r", "\n"))
    if not result.ok:
        raise ToolError(f"The text could not be typed: {result.message}")


def paste_text(text: str) -> None:
    """Put the text on the clipboard and paste it."""
    if not get_platform_adapter().set_clipboard_text(text):
        raise ToolError("The clipboard cannot be used right now.")
    time.sleep(0.08)
    shortcut("ctrl+v")
