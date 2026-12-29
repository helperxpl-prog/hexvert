"""
core/hotkey.py — Keys that work while another window is in front.

`GlobalHotkeyManager` reports a press, for showing the window or muting.
`PushToTalk` reports a press and a release, for talking while a key is held.
Not every desktop allows a program to see keys at all times. Each class says
in `scope` whether its keys work everywhere or only in Hexvert's own window.
"""

from __future__ import annotations

import platform
import threading
import time
from typing import Callable

# ── Global HUD Summon Hotkey (default: Alt+Shift+B) ──────────────────────────
# Alt+Shift+B is a quick 3-key chord unbound by default across Windows 10/11,
# Linux DEs (KDE Plasma/KWin/KRunner, GNOME, Hyprland, Xfce), macOS, browsers, and IDEs.
DEFAULT_GLOBAL_HOTKEY = "Alt+Shift+B"
DEFAULT_MUTE_HOTKEY   = "Alt+Shift+M"

_WIN_MODS = {
    "alt": 0x0001,
    "ctrl": 0x0002,
    "control": 0x0002,
    "shift": 0x0004,
    "win": 0x0008,
    "super": 0x0008,
    "meta": 0x0008,
}

_WIN_VKS = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "esc": 0x1B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
    "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
    "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    _WIN_VKS[_c] = ord(_c.upper())


def parse_hotkey_chord(chord_str: str = DEFAULT_GLOBAL_HOTKEY) -> tuple[list[str], str]:
    """Parse a chord like 'Ctrl+Alt+Shift+B' into (modifiers, main_key)."""
    parts = [p.strip().lower() for p in (chord_str or DEFAULT_GLOBAL_HOTKEY).split("+") if p.strip()]
    mods: list[str] = []
    key = "b"
    for p in parts:
        norm = {"control": "ctrl", "super": "meta", "win": "meta", "command": "meta"}.get(p, p)
        if norm in ("alt", "ctrl", "shift", "meta"):
            if norm not in mods:
                mods.append(norm)
        else:
            key = norm
    if not mods:
        mods = ["alt", "shift"]
    return mods, key


def normalize_qt_hotkey(chord_str: str = DEFAULT_GLOBAL_HOTKEY) -> str:
    mods, key = parse_hotkey_chord(chord_str)
    mod_labels = {"alt": "Alt", "ctrl": "Ctrl", "shift": "Shift", "meta": "Meta"}
    key_label = key.upper() if len(key) == 1 or key.startswith("f") else key.title()
    return "+".join([mod_labels[m] for m in mods] + [key_label])


def kwin_shares_keys(mods: list[str]) -> bool:
    """Whether KDE Plasma lets X11 programs hear this chord while a Wayland window
    has focus, which makes an ordinary X11 grab work everywhere. Plasma does so by
    default for anything held with Ctrl, Alt or Meta (System Settings, Legacy X11
    App Support)."""
    import configparser
    import os
    if "kde" not in os.environ.get("XDG_CURRENT_DESKTOP", "").lower() or not {"ctrl", "alt", "meta"} & set(mods):
        return False
    cfg = configparser.RawConfigParser(strict=False, delimiters=("=",))
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    try:
        cfg.read(os.path.join(home, "kwinrc"), encoding="utf-8")
        choice = cfg.get("Xwayland", "XwaylandEavesdrops", fallback="Combinations")
    except (configparser.Error, UnicodeDecodeError):
        choice = "Combinations"
    return choice in ("Combinations", "All")


class GlobalHotkeyManager:
    """
    Cross-platform global hotkey manager to summon/toggle the Hexvert HUD.

    - Windows: native Win32 `RegisterHotKey` message loop on a daemon thread.
    - Linux X11: native `python-xlib` `XGrabKey` on the root window.
    - KDE Plasma on Wayland: the same X11 grab, which Plasma feeds by default.
    - Other Wayland desktops: the desktop's GlobalShortcuts portal (see
      `core/portal_shortcuts.py`). It answers later, through `on_status`; until
      then, or if the user declines, the scope is an honest `'wayland_fallback'`
      and the Qt window shortcut & system tray carry invocation.
    """

    def __init__(self, on_trigger: Callable[[], None], chord: str = DEFAULT_GLOBAL_HOTKEY,
                 hotkey_id: int = 0xB774, name: str = "", description: str = "",
                 on_status: Callable[[str, str], None] | None = None):
        self._on_trigger = on_trigger
        self._chord = normalize_qt_hotkey(chord)
        self._hotkey_id = int(hotkey_id)
        self._name = name               # only named chords go to the portal
        self._description = description or name
        self._on_status = on_status
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._win_tid: int = 0
        self._scope: str = "window"
        self._status_msg: str = "Not started"
        self._last_fire: float = 0.0

    @property
    def chord(self) -> str:
        return self._chord

    @property
    def scope(self) -> str:
        return self._scope

    @property
    def status_message(self) -> str:
        return self._status_msg

    def _fire(self) -> None:
        now = time.monotonic()
        if now - self._last_fire < 0.25:
            return
        self._last_fire = now
        try:
            self._on_trigger()
        except Exception:
            pass

    def start(self) -> tuple[str, str]:
        self.stop()
        self._stop.clear()
        os_name = platform.system()

        if os_name == "Windows":
            ok, msg = self._start_windows()
            self._scope = "global" if ok else "window"
            self._status_msg = msg
            return self._scope, msg

        if os_name == "Linux":
            import os
            is_wayland = (
                os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
                or bool(os.environ.get("WAYLAND_DISPLAY"))
            )
            has_display = bool(os.environ.get("DISPLAY"))
            ok, msg = self._start_x11() if has_display else (False, "")
            shared = ok and is_wayland and kwin_shares_keys(parse_hotkey_chord(self._chord)[0])
            if is_wayland and self._name:
                if shared:
                    self._leave_portal()    # nothing to ask the desktop for
                else:
                    self._start_portal()
            if has_display:
                if ok:
                    if shared:
                        self._scope = "global"
                        self._status_msg = f"{self._chord}: works everywhere on this desktop"
                        return self._scope, self._status_msg
                    if is_wayland:
                        self._scope = "wayland_fallback"
                        self._status_msg = (
                            f"{self._chord}: Wayland restricts global grabs "
                            "(in-app + tray active; XWayland grab best-effort)"
                        )
                    else:
                        self._scope = "global"
                        self._status_msg = f"{self._chord}: Global X11 hotkey active"
                    return self._scope, self._status_msg
                self._scope = "wayland_fallback" if is_wayland else "window"
                self._status_msg = msg
                return self._scope, msg

            self._scope = "wayland_fallback" if is_wayland else "window"
            self._status_msg = (
                f"{self._chord}: Wayland safe fallback (in-app shortcut + system tray active)"
            )
            return self._scope, self._status_msg

        if os_name == "Darwin":
            self._scope = "window"
            self._status_msg = f"{self._chord}: macOS in-app + menu bar shortcut active"
            return self._scope, self._status_msg

        self._scope = "window"
        self._status_msg = f"{self._chord}: In-app shortcut active"
        return self._scope, self._status_msg

    def _start_portal(self) -> None:
        try:
            from core.portal_shortcuts import get_portal
            get_portal().want(self._name, self._description, self._chord,
                              self._fire, self._on_portal_status)
        except Exception:
            pass

    def _leave_portal(self) -> None:
        """Changing the hotkey may move it from the portal to a plain grab."""
        try:
            from core.portal_shortcuts import get_portal
            get_portal().forget(self._name)
        except Exception:
            pass

    def _on_portal_status(self, ok: bool, detail: str) -> None:
        if ok:
            self._scope = "global"
            self._status_msg = f"{detail or self._chord}: works everywhere on this desktop"
        else:
            self._scope = "wayland_fallback"
            self._status_msg = f"{self._chord}: works only inside the app ({detail})"
        if self._on_status:
            self._on_status(self._scope, self._status_msg)

    def stop(self) -> None:
        self._stop.set()
        if platform.system() == "Windows" and self._win_tid:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._win_tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
        t, self._thread = self._thread, None
        if t is not None and t.is_alive() and t != threading.current_thread():
            t.join(timeout=1.2)
        self._win_tid = 0

    def update_chord(self, new_chord: str) -> tuple[str, str]:
        self._chord = normalize_qt_hotkey(new_chord)
        return self.start()

    def _start_windows(self) -> tuple[bool, str]:
        mods, key = parse_hotkey_chord(self._chord)
        mod_mask = 0x4000  # MOD_NOREPEAT
        for m in mods:
            mod_mask |= _WIN_MODS.get(m, 0)
        vk = _WIN_VKS.get(key)
        if vk is None:
            return False, f"Unsupported Windows hotkey key '{key}' (using in-app shortcut)"

        ready_ev = threading.Event()
        status_box: dict = {"ok": False, "msg": ""}

        def _win_loop():
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._win_tid = int(kernel32.GetCurrentThreadId())
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            hotkey_id = self._hotkey_id
            if not user32.RegisterHotKey(None, hotkey_id, mod_mask, vk):
                err = kernel32.GetLastError()
                status_box["ok"] = False
                status_box["msg"] = f"{self._chord} already claimed by another app (err={err}); in-app shortcut active"
                ready_ev.set()
                return

            status_box["ok"] = True
            status_box["msg"] = f"{self._chord}: Global Windows hotkey active"
            ready_ev.set()

            QS_ALLINPUT = 0x04FF
            PM_REMOVE = 0x0001
            try:
                while not self._stop.is_set():
                    user32.MsgWaitForMultipleObjects(0, None, False, 150, QS_ALLINPUT)
                    while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                        if msg.message == 0x0012:  # WM_QUIT
                            self._stop.set()
                            break
                        if msg.message == 0x0312 and msg.wParam == hotkey_id:  # WM_HOTKEY
                            self._fire()
            finally:
                try:
                    user32.UnregisterHotKey(None, hotkey_id)
                except Exception:
                    pass

        self._thread = threading.Thread(target=_win_loop, name="hexvert-global-hotkey-win", daemon=True)
        self._thread.start()
        ready_ev.wait(timeout=1.5)
        return bool(status_box["ok"]), str(status_box["msg"] or "Windows hotkey init timeout")

    def _start_x11(self) -> tuple[bool, str]:
        try:
            from Xlib import X, XK, display as xdisplay, error as xerror  # type: ignore
        except Exception as exc:
            return False, f"python-xlib unavailable ({exc}); using in-app shortcut"

        mods, key = parse_hotkey_chord(self._chord)
        mod_map = {"shift": X.ShiftMask, "ctrl": X.ControlMask, "alt": X.Mod1Mask, "meta": X.Mod4Mask}
        base_mask = 0
        for m in mods:
            base_mask |= mod_map.get(m, 0)

        keysym_name = {
            "space": "space", "enter": "Return", "return": "Return", "tab": "Tab",
            "esc": "Escape", "escape": "Escape",
        }.get(key, key.upper() if key.startswith("f") else key)

        ready_ev = threading.Event()
        status_box: dict = {"ok": False, "msg": ""}

        def _x11_loop():
            dpy = None
            root = None
            keycode = 0
            masks = [base_mask, base_mask | X.LockMask, base_mask | X.Mod2Mask, base_mask | X.LockMask | X.Mod2Mask]
            try:
                dpy = xdisplay.Display()
                root = dpy.screen().root
                keysym = XK.string_to_keysym(keysym_name)
                if not keysym:
                    status_box["ok"] = False
                    status_box["msg"] = f"Unknown X11 keysym '{keysym_name}'"
                    ready_ev.set()
                    return
                keycode = dpy.keysym_to_keycode(keysym)
                if not keycode:
                    status_box["ok"] = False
                    status_box["msg"] = f"No X11 keycode for '{keysym_name}'"
                    ready_ev.set()
                    return

                root.change_attributes(event_mask=X.KeyPressMask)
                grab_err = xerror.CatchError()
                for m in masks:
                    root.grab_key(keycode, m, True, X.GrabModeAsync, X.GrabModeAsync, onerror=grab_err)
                dpy.sync()
                if grab_err.get_error() is not None:
                    status_box["ok"] = False
                    status_box["msg"] = f"{self._chord}: X11 key grab blocked/claimed; using in-app shortcut"
                    ready_ev.set()
                    return
                status_box["ok"] = True
                status_box["msg"] = f"{self._chord}: X11 hotkey registered"
                ready_ev.set()

                import select
                fd = dpy.fileno()
                while not self._stop.is_set():
                    r, _, _ = select.select([fd], [], [], 0.25)
                    if not r:
                        continue
                    while dpy.pending_events():
                        ev = dpy.next_event()
                        if ev.type == X.KeyPress and ev.detail == keycode:
                            self._fire()
            except Exception as exc:
                status_box["ok"] = False
                status_box["msg"] = f"X11 hotkey unavailable ({exc}); using in-app shortcut"
                ready_ev.set()
            finally:
                if dpy is not None and root is not None and keycode:
                    try:
                        for m in masks:
                            root.ungrab_key(keycode, m)
                        dpy.flush()
                        dpy.close()
                    except Exception:
                        pass

        self._thread = threading.Thread(target=_x11_loop, name="hexvert-global-hotkey-x11", daemon=True)
        self._thread.start()
        ready_ev.wait(timeout=1.5)
        return bool(status_box["ok"]), str(status_box["msg"] or "X11 hotkey init timeout")


# ── Holding a key to talk ────────────────────────────────────────────────────

DEFAULT_CHORD = ("ctrl", "space")
_KEYS = {               # name: (Windows key code, name on the screen and for Qt)
    "ctrl": (0x11, "Ctrl"), "shift": (0x10, "Shift"), "alt": (0x12, "Alt"), "space": (0x20, "Space"), "capslock": (0x14, "CapsLock"),
    "insert": (0x2D, "Ins"), "f8": (0x77, "F8"), "f9": (0x78, "F9"), "f10": (0x79, "F10"),
}


def chord_label(chord: tuple[str, ...] = DEFAULT_CHORD) -> str:
    """"Ctrl+Space": for people, and the way Qt writes it too."""
    return "+".join(_KEYS[key][1] if key in _KEYS else key.title() for key in chord)


qt_sequence = chord_label


class PushToTalk:
    """`on_change(True)` when the keys go down, `on_change(False)` when one of them comes up.

    Windows lets any program ask which keys are down, so there it works
    everywhere. On other systems the window passes on what it sees, through
    `set_held`.
    """

    ASK_EVERY = 1 / 30
    ON_PURPOSE = 0.06           # seconds; brushing over the keys is shorter

    def __init__(self, on_change: Callable[[bool], None], chord: tuple[str, ...] = DEFAULT_CHORD) -> None:
        self._on_change = on_change
        self._chord = tuple(chord)
        self._held = False
        self._watching: threading.Event | None = None      # set it to end the watcher that belongs to it

    @property
    def held(self) -> bool:
        return self._held

    @property
    def label(self) -> str:
        return chord_label(self._chord)

    @property
    def scope(self) -> str:
        return "global" if self._watching else "window"

    def start(self) -> str:
        self.stop()
        if platform.system() == "Windows" and all(key in _KEYS for key in self._chord):
            self._watching = threading.Event()
            threading.Thread(target=self._watch, args=(self._watching,), daemon=True, name="hexvert-push-to-talk").start()
        return self.scope

    def stop(self) -> None:
        if self._watching:
            self._watching.set()
            self._watching = None
        self.set_held(False)

    def set_held(self, held: bool) -> None:
        if bool(held) != self._held:
            self._held = bool(held)
            self._on_change(self._held)

    def _all_down(self) -> bool:
        import ctypes
        state = ctypes.windll.user32.GetAsyncKeyState
        return all(state(_KEYS[key][0]) & 0x8000 for key in self._chord)

    def _watch(self, ended: threading.Event) -> None:
        since = None
        while not ended.wait(self.ASK_EVERY):
            now = time.monotonic()
            since = (since or now) if self._all_down() else None
            self.set_held(since is not None and now - since >= self.ON_PURPOSE)
