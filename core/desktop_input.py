"""
core/desktop_input.py — Hexvert's own mouse and keyboard control.

    from core import desktop_input
    desktop_input.hotkey("ctrl", "s")

One small driver per system does the work: XTest on Linux, SendInput on
Windows, Quartz events on macOS. The functions below only sort out names,
timing and the emergency stop. Importing the module never fails; without a
desktop to control, the first call raises InputUnavailable.
"""
from __future__ import annotations

import sys
import time
from typing import Iterable, Optional, Union

PAUSE = 0.1        # seconds to wait after each call, unless _pause=False
FAILSAFE = True    # pushing the pointer into a screen corner stops automation


class InputUnavailable(RuntimeError):
    """There is no desktop session this process can control."""


class FailSafeException(Exception):
    """The user pushed the pointer into a corner to stop Hexvert."""


# Other spellings the assistant or a caller may use for a key.
_SAME_KEY = {
    "control": "ctrl", "ctl": "ctrl", "ctrlleft": "ctrl", "ctrlright": "ctrl",
    "option": "alt", "altleft": "alt", "altright": "alt",
    "shiftleft": "shift", "shiftright": "shift",
    "windows": "win", "super": "win", "meta": "win", "winleft": "win", "winright": "win",
    "return": "enter", "\n": "enter", "\r": "enter", "escape": "esc", "\t": "tab",
    "del": "delete", "ins": "insert", "pgup": "pageup", "pgdn": "pagedown",
    "page_up": "pageup", "page_down": "pagedown", "arrowleft": "left", "arrowright": "right",
    "arrowup": "up", "arrowdown": "down", " ": "space", "spacebar": "space",
    "prtsc": "printscreen", "prtscr": "printscreen", "print": "printscreen", "plus": "+", "minus": "-",
}


def key_name(key: str) -> str:
    """The one spelling the drivers know for `key`."""
    text = str(key)
    if len(text) == 1 and text not in _SAME_KEY:
        return text
    low = text.lower() if text.strip() else text
    if low in ("command", "cmd"):
        return "command" if sys.platform == "darwin" else "win"
    return _SAME_KEY.get(low, low)


_FKEYS = [f"f{n}" for n in range(1, 25)]


# ── Linux ────────────────────────────────────────────────────────────────────

class _X11Driver:
    """XTest through python-xlib. Under Wayland this reaches XWayland windows."""

    _SYMS = {
        "ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "win": "Super_L", "command": "Super_L",
        "enter": "Return", "esc": "Escape", "tab": "Tab", "space": "space", "backspace": "BackSpace",
        "delete": "Delete", "insert": "Insert", "home": "Home", "end": "End",
        "pageup": "Page_Up", "pagedown": "Page_Down", "up": "Up", "down": "Down", "left": "Left",
        "right": "Right", "capslock": "Caps_Lock", "numlock": "Num_Lock", "scrolllock": "Scroll_Lock",
        "printscreen": "Print", "pause": "Pause", "apps": "Menu", "menu": "Menu",
        "volumeup": "XF86_AudioRaiseVolume", "volumedown": "XF86_AudioLowerVolume",
        "volumemute": "XF86_AudioMute", "playpause": "XF86_AudioPlay",
        "nexttrack": "XF86_AudioNext", "prevtrack": "XF86_AudioPrev", "stop": "XF86_AudioStop",
        **{f: f.upper() for f in _FKEYS},
    }
    _BUTTONS = {"left": 1, "middle": 2, "right": 3}

    def __init__(self) -> None:
        import os
        if not os.environ.get("DISPLAY"):
            raise InputUnavailable("no X11 or XWayland display")
        from Xlib import X, XK, display
        from Xlib.ext import xtest
        XK.load_keysym_group("xf86")
        self._X, self._XK, self._xtest = X, XK, xtest
        self._d = display.Display()
        self._borrowed: dict[int, int] = {}      # keysym -> keycode
        self._free: list[int] = []

    def _send(self, kind: int, detail: int = 0, **kw) -> None:
        self._xtest.fake_input(self._d, kind, detail, **kw)
        self._d.sync()

    def _keysym(self, name: str) -> int:
        if len(name) == 1:
            point = ord(name)
            return point if 0x20 <= point <= 0x7E or 0xA0 <= point <= 0xFF else 0x01000000 | point
        return self._XK.string_to_keysym(self._SYMS.get(name, name))

    def _find(self, name: str) -> tuple[int, bool]:
        """(keycode, needs shift). A character the layout lacks borrows a free key."""
        sym = self._keysym(name)
        if not sym:
            raise ValueError(f"unknown key: {name}")
        for code, level in self._d.keysym_to_keycodes(sym):
            if level in (0, 1):
                return code, level == 1
        return self._borrow(sym), False

    def _borrow(self, sym: int) -> int:
        """Put `sym` on an unused key. Each character keeps its own key while there
        are enough, because programs look the key up only when the press arrives."""
        if sym in self._borrowed:
            return self._borrowed[sym]
        if not self._free:
            low, high = self._d.display.info.min_keycode, self._d.display.info.max_keycode
            table = self._d.get_keyboard_mapping(low, high - low + 1)
            self._free = [low + i for i, syms in enumerate(table) if not any(syms)][-40:]
            if not self._free:
                raise ValueError("the keyboard layout has no key for this character")
        if len(self._borrowed) >= len(self._free):
            time.sleep(0.15)             # let everything typed so far arrive
            self._borrowed.clear()
        code = self._free[len(self._borrowed)]
        self._d.change_keyboard_mapping(code, [[sym] * 2])
        self._d.sync()
        time.sleep(0.03)
        self._borrowed[sym] = code
        return code

    def key(self, name: str, down: bool) -> None:
        self._send(self._X.KeyPress if down else self._X.KeyRelease, self._find(name)[0])

    def char(self, ch: str) -> None:
        code, shifted = self._find(key_name(ch))
        if shifted:
            self.key("shift", True)
        try:
            # Sent together: a key that seems to stay down makes the desktop repeat the letter
            self._xtest.fake_input(self._d, self._X.KeyPress, code)
            self._send(self._X.KeyRelease, code)
        finally:
            if shifted:
                self.key("shift", False)

    def position(self) -> tuple[int, int]:
        at = self._d.screen().root.query_pointer()
        return at.root_x, at.root_y

    def size(self) -> tuple[int, int]:
        screen = self._d.screen()
        return screen.width_in_pixels, screen.height_in_pixels

    def move(self, x: int, y: int) -> None:
        self._send(self._X.MotionNotify, x=x, y=y)

    def button(self, name: str, down: bool) -> None:
        self._send(self._X.ButtonPress if down else self._X.ButtonRelease, self._BUTTONS[name])

    def _wheel(self, button: int, count: int) -> None:
        for _ in range(count):
            self._send(self._X.ButtonPress, button)
            self._send(self._X.ButtonRelease, button)

    def scroll(self, amount: int, sideways: bool) -> None:
        up, down = (7, 6) if sideways else (4, 5)
        self._wheel(up if amount > 0 else down, abs(amount))


# ── Windows ──────────────────────────────────────────────────────────────────

class _WindowsDriver:
    _VK = {
        "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "command": 0x5B, "enter": 0x0D,
        "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
        "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28,
        "left": 0x25, "right": 0x27, "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
        "printscreen": 0x2C, "pause": 0x13, "apps": 0x5D, "menu": 0x5D, "volumemute": 0xAD,
        "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0, "prevtrack": 0xB1, "stop": 0xB2,
        "playpause": 0xB3, **{f: 0x70 + i for i, f in enumerate(_FKEYS)},
    }
    # Keys on the extended part of the keyboard need a flag, or Shift+arrow and friends misbehave.
    _EXTENDED = {"win", "delete", "insert", "home", "end", "pageup", "pagedown", "up", "down",
                 "left", "right", "apps", "menu", "printscreen"}
    _BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes as w
        size_t = ctypes.c_size_t

        class Mouse(ctypes.Structure):
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD),
                        ("flags", w.DWORD), ("time", w.DWORD), ("extra", size_t)]

        class Key(ctypes.Structure):
            _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                        ("time", w.DWORD), ("extra", size_t)]

        class Either(ctypes.Union):
            _fields_ = [("mouse", Mouse), ("key", Key)]

        class Input(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", Either)]

        self._ct, self._w = ctypes, w
        self._Mouse, self._Key, self._Either, self._Input = Mouse, Key, Either, Input
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)

    def _send(self, item) -> None:
        if self._user32.SendInput(1, self._ct.byref(item), self._ct.sizeof(self._Input)) != 1:
            raise InputUnavailable("Windows refused the input; the window in front may run as administrator")

    def _send_key(self, vk: int, scan: int, flags: int) -> None:
        self._send(self._Input(1, self._Either(key=self._Key(vk, scan, flags, 0, 0))))

    def _send_mouse(self, flags: int, data: int = 0) -> None:
        self._send(self._Input(0, self._Either(mouse=self._Mouse(0, 0, data & 0xFFFFFFFF, flags, 0, 0))))

    def key(self, name: str, down: bool) -> None:
        vk = self._VK.get(name)
        if vk is None:
            if len(name) != 1:
                raise ValueError(f"unknown key: {name}")
            vk = self._user32.VkKeyScanW(self._w.WCHAR(name)) & 0xFF
            if vk == 0xFF:
                raise ValueError(f"the keyboard layout has no key for {name!r}")
        scan = self._user32.MapVirtualKeyW(vk, 0)
        self._send_key(vk, scan, (0 if down else 2) | (1 if name in self._EXTENDED else 0))

    def char(self, ch: str) -> None:
        if key_name(ch) in ("enter", "tab"):
            self.key(key_name(ch), True)
            self.key(key_name(ch), False)
            return
        raw = ch.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            unit = int.from_bytes(raw[i:i + 2], "little")
            self._send_key(0, unit, 4)
            self._send_key(0, unit, 4 | 2)

    def position(self) -> tuple[int, int]:
        at = self._w.POINT()
        self._user32.GetCursorPos(self._ct.byref(at))
        return at.x, at.y

    def size(self) -> tuple[int, int]:
        return self._user32.GetSystemMetrics(0), self._user32.GetSystemMetrics(1)

    def move(self, x: int, y: int) -> None:
        self._user32.SetCursorPos(int(x), int(y))

    def button(self, name: str, down: bool) -> None:
        self._send_mouse(self._BUTTONS[name][0 if down else 1])

    def scroll(self, amount: int, sideways: bool) -> None:
        self._send_mouse(0x1000 if sideways else 0x0800, int(amount))


# ── macOS ────────────────────────────────────────────────────────────────────

class _MacDriver:
    _CODES = {
        "enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "command": 55, "win": 55,
        "shift": 56, "capslock": 57, "alt": 58, "ctrl": 59, "delete": 117, "home": 115, "end": 119,
        "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
        "volumeup": 72, "volumedown": 73, "volumemute": 74,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
        "f9": 101, "f10": 109, "f11": 103, "f12": 111,
        **dict(zip("asdfghzxcv", range(10))), **dict(zip("bqweryt", range(11, 18))),
        **dict(zip("123465=97-80]ou[ip", range(18, 36))), "l": 37, "j": 38, "'": 39, "k": 40,
        ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50, "+": 24,
    }
    _FLAGS = {"command": 1 << 20, "win": 1 << 20, "alt": 1 << 19, "ctrl": 1 << 18, "shift": 1 << 17}
    # (down, up, dragged, button number)
    _BUTTONS = {"left": (1, 2, 6, 0), "right": (3, 4, 7, 1), "middle": (25, 26, 27, 2)}

    def __init__(self) -> None:
        import ctypes as c

        class Point(c.Structure):
            _fields_ = [("x", c.c_double), ("y", c.c_double)]

        self._c, self._Point = c, Point
        cg = c.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGEventCreate.restype = cg.CGEventCreateMouseEvent.restype = c.c_void_p
        cg.CGEventCreateKeyboardEvent.restype = cg.CGEventCreateScrollWheelEvent2.restype = c.c_void_p
        cg.CGEventCreate.argtypes = [c.c_void_p]
        cg.CGEventCreateMouseEvent.argtypes = [c.c_void_p, c.c_uint32, Point, c.c_uint32]
        cg.CGEventCreateKeyboardEvent.argtypes = [c.c_void_p, c.c_uint16, c.c_bool]
        cg.CGEventCreateScrollWheelEvent2.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32,
                                                      c.c_int32, c.c_int32, c.c_int32]
        cg.CGEventKeyboardSetUnicodeString.argtypes = [c.c_void_p, c.c_ulong, c.c_void_p]
        cg.CGEventSetFlags.argtypes = [c.c_void_p, c.c_uint64]
        cg.CGEventSetIntegerValueField.argtypes = [c.c_void_p, c.c_uint32, c.c_int64]
        cg.CGEventPost.argtypes = [c.c_uint32, c.c_void_p]
        cg.CGEventGetLocation.argtypes, cg.CGEventGetLocation.restype = [c.c_void_p], Point
        cg.CGDisplayPixelsWide.argtypes = cg.CGDisplayPixelsHigh.argtypes = [c.c_uint32]
        cg.CGDisplayPixelsWide.restype = cg.CGDisplayPixelsHigh.restype = c.c_size_t
        cf.CFRelease.argtypes = [c.c_void_p]
        self._cg, self._cf = cg, cf
        self._mods = 0
        self._held: Optional[str] = None
        self._last_click = (0.0, 0, 0, 0)       # when, x, y, count

    def _post(self, event) -> None:
        if not event:
            raise InputUnavailable("macOS did not create the event; allow Hexvert under Accessibility")
        self._cg.CGEventPost(0, event)
        self._cf.CFRelease(event)

    def key(self, name: str, down: bool) -> None:
        code = self._CODES.get(name.lower())
        if code is None:
            raise ValueError(f"unknown key: {name}")
        flag = self._FLAGS.get(name, 0)
        self._mods = self._mods | flag if down else self._mods & ~flag
        event = self._cg.CGEventCreateKeyboardEvent(None, code, down)
        self._cg.CGEventSetFlags(event, self._mods)
        self._post(event)

    def char(self, ch: str) -> None:
        if key_name(ch) in ("enter", "tab"):
            self.key(key_name(ch), True)
            self.key(key_name(ch), False)
            return
        raw = ch.encode("utf-16-le")
        for down in (True, False):
            event = self._cg.CGEventCreateKeyboardEvent(None, 0, down)
            self._cg.CGEventSetFlags(event, 0)
            self._cg.CGEventKeyboardSetUnicodeString(event, len(raw) // 2, raw)
            self._post(event)

    def position(self) -> tuple[int, int]:
        event = self._cg.CGEventCreate(None)
        at = self._cg.CGEventGetLocation(event)
        self._cf.CFRelease(event)
        return int(at.x), int(at.y)

    def size(self) -> tuple[int, int]:
        main = self._cg.CGMainDisplayID()
        return self._cg.CGDisplayPixelsWide(main), self._cg.CGDisplayPixelsHigh(main)

    def _mouse(self, kind: int, number: int, x: int, y: int, clicks: int = 0) -> None:
        event = self._cg.CGEventCreateMouseEvent(None, kind, self._Point(x, y), number)
        if clicks:
            self._cg.CGEventSetIntegerValueField(event, 1, clicks)     # lets apps see a double click
        self._post(event)

    def move(self, x: int, y: int) -> None:
        if self._held:
            _, _, dragged, number = self._BUTTONS[self._held]
            self._mouse(dragged, number, x, y)
        else:
            self._mouse(5, 0, x, y)

    def button(self, name: str, down: bool) -> None:
        press, release, _, number = self._BUTTONS[name]
        x, y = self.position()
        when, lx, ly, count = self._last_click
        if down:
            again = time.monotonic() - when < 0.4 and abs(x - lx) < 4 and abs(y - ly) < 4
            self._last_click = (time.monotonic(), x, y, count + 1 if again else 1)
        self._mouse(press if down else release, number, x, y, self._last_click[3])
        self._held = name if down else None

    def scroll(self, amount: int, sideways: bool) -> None:
        left = int(amount)
        while left:                             # Quartz ignores large single steps
            step = max(-10, min(10, left))
            self._post(self._cg.CGEventCreateScrollWheelEvent2(
                None, 1, 2 if sideways else 1, 0 if sideways else step, step if sideways else 0, 0))
            left -= step


# ── The functions the rest of the app calls ──────────────────────────────────

_driver = None


def _get():
    global _driver
    if _driver is None:
        try:
            _driver = {"win32": _WindowsDriver, "darwin": _MacDriver}.get(sys.platform, _X11Driver)()
        except InputUnavailable:
            raise
        except Exception as exc:
            raise InputUnavailable(f"mouse and keyboard control is not available: {exc}") from exc
    return _driver


def available() -> bool:
    try:
        _get()
        return True
    except InputUnavailable:
        return False


def _begin():
    d = _get()
    if FAILSAFE:
        (x, y), (w, h) = d.position(), d.size()
        if x in (0, w - 1) and y in (0, h - 1):
            raise FailSafeException("the pointer is in a screen corner, so Hexvert stopped")
    return d


def _end(pause: bool) -> None:
    if pause and PAUSE:
        time.sleep(PAUSE)


def position() -> tuple[int, int]:
    return _get().position()


def size() -> tuple[int, int]:
    return _get().size()


def keyDown(key: str, _pause: bool = True) -> None:
    _begin().key(key_name(key), True)
    _end(_pause)


def keyUp(key: str, _pause: bool = True) -> None:
    _begin().key(key_name(key), False)
    _end(_pause)


def press(keys: Union[str, Iterable[str]], presses: int = 1, interval: float = 0.0,
          _pause: bool = True) -> None:
    names = [keys] if isinstance(keys, str) else list(keys)
    d = _begin()
    for i in range(int(presses)):
        for name in map(key_name, names):
            shifted = len(name) == 1 and (name.isupper() or name in '~!@#$%^&*()_+{}|:"<>?')
            if shifted:
                d.char(name)
            else:
                d.key(name, True)
                d.key(name, False)
        if interval and i + 1 < presses:
            time.sleep(interval)
    _end(_pause)


def hotkey(*keys, interval: float = 0.0, _pause: bool = True) -> None:
    """Hold the keys in order, then let go in reverse. Nothing stays held on an error."""
    if len(keys) == 1 and not isinstance(keys[0], str):
        keys = tuple(keys[0])
    d, held = _begin(), []
    try:
        for name in map(key_name, keys):
            name = name.lower() if len(name) == 1 else name
            d.key(name, True)
            held.append(name)
            if interval:
                time.sleep(interval)
    finally:
        for name in reversed(held):
            d.key(name, False)
    _end(_pause)


def write(message: Union[str, Iterable[str]], interval: float = 0.0, _pause: bool = True) -> None:
    """Type text. A list types its items, each a character or a key name."""
    for item in message:
        d = _begin()
        if len(item) == 1:
            d.char(item)
        else:
            d.key(key_name(item), True)
            d.key(key_name(item), False)
        if interval:
            time.sleep(interval)
    _end(_pause)


typewrite = write


def _glide(d, x: int, y: int, duration: float) -> None:
    if duration > 0.05:
        x0, y0 = d.position()
        steps = max(2, int(duration / 0.015))
        for i in range(1, steps):
            t = i / steps
            d.move(round(x0 + (x - x0) * t), round(y0 + (y - y0) * t))
            time.sleep(duration / steps)
    d.move(int(x), int(y))


def moveTo(x: Optional[int] = None, y: Optional[int] = None, duration: float = 0.0,
           _pause: bool = True) -> None:
    d = _begin()
    cx, cy = d.position()
    _glide(d, cx if x is None else x, cy if y is None else y, duration)
    _end(_pause)


def moveRel(dx: int = 0, dy: int = 0, duration: float = 0.0, _pause: bool = True) -> None:
    d = _begin()
    cx, cy = d.position()
    _glide(d, cx + int(dx), cy + int(dy), duration)
    _end(_pause)


def mouseDown(x: Optional[int] = None, y: Optional[int] = None, button: str = "left",
              _pause: bool = True) -> None:
    if x is not None or y is not None:
        moveTo(x, y, _pause=False)
    _begin().button(button, True)
    _end(_pause)


def mouseUp(x: Optional[int] = None, y: Optional[int] = None, button: str = "left",
            _pause: bool = True) -> None:
    if x is not None or y is not None:
        moveTo(x, y, _pause=False)
    _begin().button(button, False)
    _end(_pause)


def click(x: Optional[int] = None, y: Optional[int] = None, clicks: int = 1, interval: float = 0.0,
          button: str = "left", duration: float = 0.0, _pause: bool = True) -> None:
    if x is not None or y is not None:
        moveTo(x, y, duration, _pause=False)
    d = _begin()
    for i in range(int(clicks)):
        d.button(button, True)
        d.button(button, False)
        if interval and i + 1 < clicks:
            time.sleep(interval)
    _end(_pause)


def doubleClick(x: Optional[int] = None, y: Optional[int] = None, button: str = "left") -> None:
    click(x, y, clicks=2, interval=0.05, button=button)


def rightClick(x: Optional[int] = None, y: Optional[int] = None) -> None:
    click(x, y, button="right")


def dragTo(x: int, y: int, duration: float = 0.3, button: str = "left", _pause: bool = True) -> None:
    d = _begin()
    d.button(button, True)
    try:
        _glide(d, x, y, duration)
    finally:
        d.button(button, False)
    _end(_pause)


def scroll(clicks: int, x: Optional[int] = None, y: Optional[int] = None, _pause: bool = True) -> None:
    """Positive is up. Wheel clicks on Linux and macOS, wheel units (120 a click) on Windows."""
    if x is not None or y is not None:
        moveTo(x, y, _pause=False)
    _begin().scroll(int(clicks), False)
    _end(_pause)


def hscroll(clicks: int, x: Optional[int] = None, y: Optional[int] = None, _pause: bool = True) -> None:
    if x is not None or y is not None:
        moveTo(x, y, _pause=False)
    _begin().scroll(int(clicks), True)
    _end(_pause)


def screenshot(region: Optional[tuple[int, int, int, int]] = None):
    """The main screen, or (left, top, width, height) of it, as a PIL image."""
    import mss
    from PIL import Image
    with mss.mss() as grabber:
        area = grabber.monitors[1]
        if region:
            left, top, width, height = map(int, region)
            area = {"left": left, "top": top, "width": width, "height": height}
        shot = grabber.grab(area)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
