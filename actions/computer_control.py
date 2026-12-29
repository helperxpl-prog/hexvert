"""actions/computer_control.py — Mouse, keyboard and clipboard, step by step."""
from __future__ import annotations

import re
import secrets
import string
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from core import keyboard
from core.platform import get_platform_adapter
from core.tool_host import ToolError
from core.user_folders import allowed, find_path, folder


def _mouse():
    from core import desktop_input
    if not desktop_input.available():
        raise ToolError("The mouse cannot be moved on this desktop.")
    return desktop_input


# ── Mouse ────────────────────────────────────────────────────────────────────

def _point(p: dict, x: str = "x", y: str = "y") -> tuple[int, int]:
    try:
        return int(float(p[x])), int(float(p[y]))
    except (KeyError, TypeError, ValueError):
        raise ToolError(f"Give {x} and {y}, or use screen_click with a description of what to click.") from None


def _click(button: str = "left", clicks: int = 1) -> Callable[[dict], str]:
    def go(p: dict) -> str:
        which = str(p.get("button") or button)
        where = () if p.get("x") is None and p.get("y") is None else _point(p)
        _mouse().click(*where, button=which, clicks=clicks)
        return f"{'Double-clicked' if clicks == 2 else 'Clicked'} the {which} button " + (
            f"at {where[0]}, {where[1]}." if where else "where the pointer is.")
    return go


def _move(p: dict) -> str:
    x, y = _point(p)
    _mouse().moveTo(x, y, duration=0.2)
    return f"The pointer is at {x}, {y}."


def _drag(p: dict) -> str:
    start, end = _point(p, "x1", "y1"), _point(p, "x2", "y2")
    mouse = _mouse()
    mouse.moveTo(*start, duration=0.2)
    mouse.dragTo(*end, duration=0.5)
    return f"Dragged from {start} to {end}."


def _scroll(p: dict) -> str:
    direction = str(p.get("direction") or "down").lower()
    steps = max(1, min(100, int(p.get("amount") or 3)))
    if direction not in ("up", "down", "left", "right"):
        raise ToolError("Scroll up, down, left or right.")
    sideways = direction in ("left", "right")
    (_mouse().hscroll if sideways else _mouse().scroll)(steps if direction in ("up", "right") else -steps)
    return f"Scrolled {direction} by {steps}."


# ── Keyboard and clipboard ───────────────────────────────────────────────────

def _type(p: dict) -> str:
    text = str(p.get("text") or "")
    if p.get("action") == "smart_type" and str(p.get("clear_first", True)).lower() not in ("false", "0", "no"):
        _clear({})
    keyboard.type_text(text)
    return f"Typed {len(text)} characters into the program in front."


def _clear(_p: dict) -> str:
    keyboard.shortcut("ctrl+a")
    keyboard.press("delete")
    return "Emptied the field."


def _keys(p: dict) -> str:
    keys = p.get("keys") or p.get("key") or ("enter" if p.get("action") == "press" else "")
    combo = "+".join(map(str, keys)) if isinstance(keys, (list, tuple)) else str(keys)
    times = max(1, min(50, int(p.get("amount") or 1)))
    keyboard.press(combo, times)
    return f"Pressed {combo}{f' {times} times' if times > 1 else ''}."


def _copy(_p: dict) -> str:
    text = get_platform_adapter().get_clipboard_text()
    return f"The clipboard holds:\n{text[:4000]}" if text else "The clipboard is empty."


def _paste(p: dict) -> str:
    if p.get("text"):
        keyboard.paste_text(str(p["text"]))
    else:
        keyboard.shortcut("ctrl+v")
    return "Pasted into the program in front."


# ── Screen ───────────────────────────────────────────────────────────────────

def save_screenshot(where: str = "") -> str:
    name = f"Screenshot {datetime.now():%Y-%m-%d %H-%M-%S}.png"
    path = allowed(find_path(where)) if where else folder("desktop") / name
    if path.is_dir():
        path = path / name
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        path = path.with_name(path.name + ".png")
    from io import BytesIO

    from PIL import Image
    data, _mime = get_platform_adapter().capture_screen("fullscreen")
    if not data:
        raise ToolError("The screen could not be captured.")
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.open(BytesIO(data)).convert("RGB").save(path)
    return f"The screenshot is saved as {path}."


def _locate(description: str) -> tuple[int, int]:
    """Ask Gemini where something is on the screen; the answer is in screen pixels."""
    if not description:
        raise ToolError("Describe what to look for on the screen.")
    from google.genai import types

    from core import gemini
    data, mime = get_platform_adapter().capture_screen("fullscreen")
    if not data:
        raise ToolError("The screen could not be captured.")
    answer = gemini.text(
        [types.Part.from_bytes(data=data, mime_type=mime),
         f"Find this on the screenshot: {description}\n"
         'Answer with JSON only: {"box_2d": [top, left, bottom, right]} with numbers from 0 to 1000, '
         "or null if it is not there."],
        tier=gemini.FAST, timeout_ms=20_000)
    if not answer:
        raise ToolError("Looking at the screen timed out. Try again.")
    found = re.search(r"\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]", answer)
    if not found:
        raise ToolError(f"'{description}' is not visible on the screen right now.")
    top, left, bottom, right = map(int, found.groups())
    width, height = _mouse().size()
    return round((left + right) / 2000 * width), round((top + bottom) / 2000 * height)


def _screen_find(p: dict) -> str:
    x, y = _locate(str(p.get("description") or ""))
    return f"It is at x={x}, y={y}."


def _screen_click(p: dict) -> str:
    what = str(p.get("description") or "")
    x, y = _locate(what)
    _mouse().click(x, y)
    return f"Clicked '{what}' at {x}, {y}. Use screen_process if you need to see what happened."


def _focus(p: dict) -> str:
    result = get_platform_adapter().window_action("focus", target=str(p.get("title") or ""))
    if not result.ok:
        raise ToolError(result.message)
    return result.message


def _wait(p: dict) -> str:
    seconds = max(0.0, min(30.0, float(p.get("seconds") or 1)))
    time.sleep(seconds)
    return f"Waited {seconds:g} seconds."


# ── Text for forms ───────────────────────────────────────────────────────────

_FIRST = "Alma Bruno Chen Dalia Emil Farah Goran Hana Ivo Jun Kira Leon Mina Nils Olga Pia Ravi Sara Timo Uma".split()
_LAST = "Adler Brandt Costa Diaz Eriksen Fischer Gupta Haas Ito Jansen Khan Lund Moreau Novak Okafor Patel Rossi".split()
_CITIES = "Bergen Porto Leipzig Kyoto Pune Toronto Turin Austin Gdansk Perth".split()


def _made_up(p: dict) -> str:
    kind = str(p.get("type") or "name").strip().lower().replace(" ", "_")
    pick, number = secrets.choice, lambda low, high: low + secrets.randbelow(high - low + 1)
    first, last = pick(_FIRST), pick(_LAST)
    if kind == "password":
        sets = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%-_")
        letters = [pick(s) for s in sets] + [pick("".join(sets)) for _ in range(12)]
        secrets.SystemRandom().shuffle(letters)
        return "".join(letters)
    makers = {
        "name": lambda: f"{first} {last}", "first_name": lambda: first, "last_name": lambda: last,
        "username": lambda: f"{first}{last}{number(10, 999)}".lower(),
        "email": lambda: f"{first}.{last}{number(10, 999)}@example.com".lower(),
        "phone": lambda: f"+1 {number(201, 989)} 555 01{number(0, 99):02}",
        "birthday": lambda: f"{number(1970, 2004)}-{number(1, 12):02}-{number(1, 28):02}",
        "address": lambda: f"{number(1, 250)} {last} Street", "city": lambda: pick(_CITIES),
        "zip_code": lambda: str(number(10000, 99999)),
    }
    if kind not in makers:
        raise ToolError(f"Can make up: password, {', '.join(makers)}.")
    return makers[kind]()


def _about_user(p: dict) -> str:
    from memory.memory_manager import load_memory
    field = str(p.get("field") or "name").strip().lower()
    entry = (load_memory().get("identity") or {}).get(field)
    value = entry.get("value") if isinstance(entry, dict) else entry
    if not value:
        raise ToolError(f"The user's {field} is not stored. Ask them for it.")
    return str(value)


_DO: dict[str, Callable[[dict], str]] = {
    "type": _type, "smart_type": _type, "press": _keys, "hotkey": _keys, "clear_field": _clear,
    "click": _click(), "double_click": _click(clicks=2), "right_click": _click("right"), "move": _move, "drag": _drag,
    "scroll": _scroll, "copy": _copy, "paste": _paste, "focus_window": _focus, "wait": _wait,
    "screenshot": lambda p: save_screenshot(str(p.get("path") or "")), "screen_find": _screen_find,
    "screen_click": _screen_click, "random_data": _made_up, "user_data": _about_user,
}


def computer_control(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "").strip().lower().replace(" ", "_")
    action = {"left_click": "click", "type_text": "type", "press_key": "press"}.get(action, action)
    if action not in _DO:
        raise ToolError(f"There is no action '{action}'. Choose one of: {', '.join(_DO)}.")
    if player:
        player.write_log(f"[Computer] {action.replace('_', ' ')}")
    return _DO[action]({**parameters, "action": action})


def _number(text: str) -> dict:
    return {"type": "INTEGER", "description": text}


TOOL = {
    "name": "computer_control",
    "description": "Works the mouse, keyboard and clipboard in the program in front: keys and shortcuts, typing, clicking "
                   "something you describe, dragging, scrolling, screenshots to a file.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_DO)},
            "text": {"type": "STRING", "description": "For type, smart_type (replaces what is there) and paste"},
            "keys": {"type": "STRING", "description": "For hotkey or press, such as ctrl+n or enter"},
            "amount": _number("How often to press, or how far to scroll"),
            "description": {"type": "STRING", "description": "For screen_click and screen_find: what it looks like"},
            "x": _number("For click and move"), "y": _number("For click and move"),
            "x1": _number("For drag"), "y1": _number("For drag"), "x2": _number("For drag"), "y2": _number("For drag"),
            "direction": {"type": "STRING", "enum": ["up", "down", "left", "right"]},
            "title": {"type": "STRING", "description": "For focus_window"},
            "seconds": {"type": "NUMBER", "description": "For wait"},
            "path": {"type": "STRING", "description": "For screenshot; the desktop by default"},
            "type": {"type": "STRING", "description": "For random_data: name, email, password, ..."},
            "field": {"type": "STRING", "description": "For user_data: name, city, ..."},
        },
        "required": ["action"],
    },
    "handler": computer_control,
}
