"""actions/computer_settings.py — Volume, brightness, shortcuts, windows and power."""
from __future__ import annotations

import difflib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, NamedTuple, Optional, Union

from core import confirm, keyboard
from core.platform import get_platform_adapter
from core.tool_host import ToolError
from core.undo import push_undo

LINUX, WINDOWS, MAC = sys.platform.startswith("linux"), sys.platform == "win32", sys.platform == "darwin"


def _run(*command: str) -> str:
    """Run a system command and return its output, or say why it failed."""
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=12, **hidden)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolError(f"{command[0]} did not work: {exc}") from exc
    if done.returncode:
        raise ToolError(f"{command[0]} did not work: {(done.stderr or done.stdout).strip()[:200] or done.returncode}")
    return done.stdout.strip()


def _start(*candidates: tuple[str, ...]) -> str:
    """Start the first program of the list that is installed."""
    for command in candidates:
        if shutil.which(command[0]):
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return Path(command[0]).name
    raise ToolError(f"None of these programs is installed: {', '.join(c[0] for c in candidates)}.")


def _checked(result) -> str:
    if not result.ok:
        raise ToolError(result.message)
    return result.message


# ── Volume and brightness, which can be undone ───────────────────────────────

def _level(control: Callable) -> Optional[int]:
    try:
        reading = control("get")
        return int(reading.data) if reading.ok and reading.data is not None else None
    except Exception:
        return None


def _volume(action: str, amount: str = "") -> str:
    control = get_platform_adapter().volume_control
    before = _level(control)
    message = _checked(control(action, amount))
    if action in ("mute", "unmute", "toggle"):
        push_undo("sound on or off", lambda: _checked(control("toggle")))
        return message
    if before is not None:
        push_undo(f"volume, which was {before}%", lambda: _checked(control("set", str(before))))
    now = _level(control)
    return message if now is None else f"The volume is now {now}%."


def _brightness(action: str, amount: int) -> str:
    control = get_platform_adapter().brightness_control
    before = _level(control)
    message = _checked(control(action, amount))
    if before is not None:
        push_undo(f"brightness, which was {before}%", lambda: _checked(control("set", before)))
    now = _level(control)
    return message if now is None else f"The brightness is now {now}%."


def _percent(value: Optional[str], default: int) -> int:
    number = re.search(r"-?\d+", str(value or ""))
    return max(0, min(100, int(number[0]))) if number else default


def _need_percent(value: Optional[str]) -> int:
    if not re.search(r"\d", str(value or "")):
        raise ToolError("Say how many percent, from 0 to 100.")
    return _percent(value, 0)


# ── Things each system does in its own way ───────────────────────────────────

def _dark_mode(_value=None) -> str:
    if MAC:
        flip = 'tell application "System Events" to tell appearance preferences to set dark mode to not dark mode'
        _run("osascript", "-e", flip)
        push_undo("light or dark mode", lambda: _run("osascript", "-e", flip) or "The old theme is back.")
    elif WINDOWS:
        import winreg
        place = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"

        def light(value: Optional[int] = None) -> int:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, place, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
                if value is not None:
                    for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                        winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
                return winreg.QueryValueEx(key, "AppsUseLightTheme")[0]

        before = light()
        light(0 if before else 1)
        push_undo("light or dark mode", lambda: "The old theme is back." if light(before) == before else "It did not change.")
    elif shutil.which("plasma-apply-colorscheme") and shutil.which("kreadconfig6"):
        before = _run("kreadconfig6", "--file", "kdeglobals", "--group", "General", "--key", "ColorScheme") or "BreezeLight"
        _run("plasma-apply-colorscheme", "BreezeLight" if "dark" in before.lower() else "BreezeDark")
        push_undo("light or dark mode", lambda: _run("plasma-apply-colorscheme", before) and "The old theme is back.")
    else:
        setting = ("org.gnome.desktop.interface", "color-scheme")
        before = _run("gsettings", "get", *setting).strip("'")
        _run("gsettings", "set", *setting, "default" if "dark" in before else "prefer-dark")
        push_undo("light or dark mode", lambda: _run("gsettings", "set", *setting, before) or "The old theme is back.")
    return "Switched between light and dark mode."


def _wifi_is_on() -> bool:
    if LINUX:
        return _run("nmcli", "radio", "wifi") == "enabled"
    if MAC:
        ports = _run("networksetup", "-listallhardwareports")
        device = re.search(r"(?:Wi-Fi|AirPort)\nDevice: (\S+)", ports)
        return _run("networksetup", "-getairportpower", device[1] if device else "en0").endswith("On")
    return _run("powershell", "-NoProfile", "-Command",
                "(Get-NetAdapter -Physical | Where-Object PhysicalMediaType -like '*802.11*').Status") == "Up"


def _screen_off(_value=None) -> str:
    if MAC:
        _run("pmset", "displaysleepnow")
    elif WINDOWS:
        import ctypes
        # WM_SYSCOMMAND, SC_MONITORPOWER, 2 = off; posted, so a hung window cannot block it.
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
    elif shutil.which("kscreen-doctor"):
        _run("kscreen-doctor", "--dpms", "off")
    else:
        _run("xset", "dpms", "force", "off")
    return "The screen is off."


def _power(what: str) -> Callable[[], str]:
    def go() -> str:
        if MAC:
            _run("osascript", "-e", f'tell application "System Events" to {"restart" if what == "restart" else "shut down"}')
        elif WINDOWS:
            _run("shutdown", "/r" if what == "restart" else "/s", "/t", "10")
        else:
            _run("systemctl", "reboot" if what == "restart" else "poweroff")
        return "The computer is on its way down."
    return go


def _ask_wifi(_value=None) -> str:
    on = _wifi_is_on()
    detail = "Hexvert loses its connection and cannot switch it back on by voice." if on else ""
    return confirm.request("wifi", f"Switch Wi-Fi {'off' if on else 'on'}", detail,
                           lambda: _checked(get_platform_adapter().wifi_toggle(not on)))


def _screenshot(_value=None) -> str:
    if WINDOWS:
        keyboard.press("win+shift+s")
        return "The Windows snipping tool is open; the user picks the area."
    from actions.computer_control import save_screenshot
    return save_screenshot()


def _task_manager(_value=None) -> str:
    if WINDOWS:
        keyboard.press("ctrl+shift+esc")
        return "The Task Manager is open."
    if MAC:
        return "Opened " + _start(("open", "-a", "Activity Monitor"))
    return "Opened " + _start(("plasma-systemmonitor",), ("ksysguard",), ("gnome-system-monitor",), ("xfce4-taskmanager",),
                              ("missioncenter",))


def _settings(_value=None) -> str:
    if WINDOWS:
        import os
        os.startfile("ms-settings:")
        return "The Windows settings are open."
    if MAC:
        return "Opened " + _start(("open", "-b", "com.apple.systempreferences"))
    return "Opened " + _start(("systemsettings",), ("gnome-control-center",), ("xfce4-settings-manager",), ("cinnamon-settings",))


def _files(_value=None) -> str:
    result = get_platform_adapter().open_file_default(Path.home())
    _checked(result)
    return "The home folder is open."


def _switch_camera(_value=None) -> str:
    from core.camera_devices import get_camera_name, switch_camera
    return f"The camera is now {get_camera_name(switch_camera())}."


def _type(value) -> str:
    keyboard.type_text(str(value or ""))
    return f"Typed {len(str(value))} characters into the program in front."


def _press(value) -> str:
    keyboard.press(str(value or ""))
    return f"Pressed {value}."


def _scroll(down: bool) -> Callable[[Optional[str]], str]:
    def go(value: Optional[str] = None) -> str:
        from core import desktop_input
        # Older callers give a distance such as 500; one wheel step is about 100 of that.
        amount = abs(int(float(value or 5)))
        steps = max(1, min(50, amount // 100 if amount > 50 else amount))
        desktop_input.scroll(-steps if down else steps)
        return f"Scrolled {'down' if down else 'up'}."
    return go


def _window(action: str) -> Callable:
    return lambda _value=None: _checked(get_platform_adapter().window_action(action))


# ── The list of actions ──────────────────────────────────────────────────────

class _Keys(NamedTuple):
    combo: str
    said: str


_ACTIONS: dict[str, Union[_Keys, Callable]] = {
    "volume_up": lambda v=None: _volume("up", str(_percent(v, 10))),
    "volume_down": lambda v=None: _volume("down", str(_percent(v, 10))),
    "volume_set": lambda v=None: _volume("set", str(_need_percent(v))),
    "mute": lambda v=None: _volume("mute"),
    "unmute": lambda v=None: _volume("unmute"),
    "toggle_mute": lambda v=None: _volume("toggle"),
    "brightness_up": lambda v=None: _brightness("up", _percent(v, 10)),
    "brightness_down": lambda v=None: _brightness("down", _percent(v, 10)),
    "brightness_set": lambda v=None: _brightness("set", _need_percent(v)),
    "sleep_display": _screen_off,
    "dark_mode": _dark_mode,
    "lock_screen": lambda v=None: _checked(get_platform_adapter().lock_screen()),
    "toggle_wifi": _ask_wifi,
    "restart": lambda v=None: confirm.request("restart", "Restart the computer", "Unsaved work is lost.", _power("restart")),
    "shutdown": lambda v=None: confirm.request("shutdown", "Shut the computer down", "Unsaved work is lost.", _power("shutdown")),
    "screenshot": _screenshot,
    "task_manager": _task_manager,
    "open_settings": _settings,
    "file_explorer": _files,
    "switch_camera": _switch_camera,
    "minimize": _window("minimize"),
    "maximize": _window("maximize"),
    "snap_left": _window("snap_left"),
    "snap_right": _window("snap_right"),
    "show_desktop": _window("show_desktop"),
    "switch_window": _window("alt_tab"),
    "close_app": _Keys("alt+f4", "Closed the program in front"),
    "close_window": _window("close"),
    "full_screen": _Keys("f11", "Switched full screen"),
    "play_pause": _Keys("space", "Pressed play or pause"),
    "new_tab": _Keys("ctrl+t", "Opened a new tab"),
    "close_tab": _Keys("ctrl+w", "Closed the tab"),
    "next_tab": _Keys("ctrl+tab", "Went to the next tab"),
    "prev_tab": _Keys("ctrl+shift+tab", "Went to the previous tab"),
    "refresh_page": _Keys("f5", "Reloaded the page"),
    "go_back": _Keys("alt+left", "Went back"),
    "go_forward": _Keys("alt+right", "Went forward"),
    "focus_search": _Keys("ctrl+l", "Selected the address bar"),
    "find_on_page": _Keys("ctrl+f", "Opened the search box"),
    "zoom_in": _Keys("ctrl+=", "Zoomed in"),
    "zoom_out": _Keys("ctrl+-", "Zoomed out"),
    "zoom_reset": _Keys("ctrl+0", "Reset the zoom"),
    "scroll_up": _scroll(False),
    "scroll_down": _scroll(True),
    "scroll_top": _Keys("ctrl+home", "Went to the top"),
    "scroll_bottom": _Keys("ctrl+end", "Went to the end"),
    "page_up": _Keys("pageup", "Went one page up"),
    "page_down": _Keys("pagedown", "Went one page down"),
    "copy": _Keys("ctrl+c", "Copied the selection"),
    "cut": _Keys("ctrl+x", "Cut the selection"),
    "paste": _Keys("ctrl+v", "Pasted the clipboard"),
    "undo": _Keys("ctrl+z", "Pressed undo in the program in front"),
    "redo": _Keys("ctrl+y", "Pressed redo in the program in front"),
    "select_all": _Keys("ctrl+a", "Selected everything"),
    "save": _Keys("ctrl+s", "Pressed save"),
    "enter": _Keys("enter", "Pressed Enter"),
    "escape": _Keys("esc", "Pressed Escape"),
    "press_key": _press,
    "type_text": _type,
}
if WINDOWS:
    _ACTIONS["open_run"] = _Keys("win+r", "Opened the Run box")

# Other words for the same thing, as people say them or as older calls used them.
_SAME = {
    "volume_up": "louder|raise volume|increase volume|turn it up", "volume_down": "quieter|lower volume|decrease volume|turn it down",
    "volume_set": "set volume|volume", "mute": "silence|sound off", "brightness_up": "brighter|increase brightness|raise brightness",
    "brightness_down": "dim|dimmer|decrease brightness|lower brightness", "brightness_set": "set brightness|brightness",
    "sleep_display": "screen off|display off|turn off the screen", "dark_mode": "light mode|night mode|toggle theme",
    "lock_screen": "lock|lock computer|lock the pc", "toggle_wifi": "wifi|wi fi", "restart": "reboot|restart the pc",
    "shutdown": "power off|turn off the computer|shut down", "screenshot": "take a screenshot|capture screen|snip",
    "task_manager": "processes|system monitor", "open_settings": "settings|system settings", "file_explorer": "file manager|explorer",
    "switch_camera": "change camera|next camera|toggle camera", "full_screen": "fullscreen", "play_pause": "pause video|pause",
    "refresh_page": "reload|refresh|reload n|refresh n|reload page n", "show_desktop": "go to desktop|minimize everything",
    "close_window": "close this", "press_key": "press|key|hotkey", "type_text": "type|write|write on screen", "new_tab": "open new tab",
}
_OTHER_WORDS = {word.replace(" ", "_"): action for action, words in _SAME.items() for word in words.split("|")}


def _which(words: str) -> Optional[str]:
    """The action meant by a name or a few words, or None."""
    name = re.sub(r"[\W_]+", "_", words.lower()).strip("_")
    if name in _ACTIONS or name in _OTHER_WORDS:
        return _OTHER_WORDS.get(name, name)
    inside = [w for w in {**dict.fromkeys(_ACTIONS), **_OTHER_WORDS} if f"_{w}_" in f"_{name}_"]
    if inside:
        best = max(inside, key=len)
        return _OTHER_WORDS.get(best, best)
    near = difflib.get_close_matches(name, _ACTIONS, 1, 0.8)
    return near[0] if near else None


def computer_settings(parameters: dict, player=None) -> str:
    words = str(parameters.get("action") or parameters.get("description") or "").strip()
    action = _which(words)
    if action is None:
        raise ToolError(f"There is no action '{words}'. Choose one of: {', '.join(_ACTIONS)}.")
    value = next((parameters[k] for k in ("value", "text", "key") if parameters.get(k) not in (None, "")), None)
    if value is None and action.endswith("_set"):
        value = parameters.get("description") or words
    if player:
        player.write_log(f"[Settings] {action.replace('_', ' ')}")
    do = _ACTIONS[action]
    if isinstance(do, _Keys):
        times = int(value) if str(value or "").isdigit() and action not in ("enter", "escape") else 1
        keyboard.shortcut(do.combo, times)
        return f"{do.said}{f' {times} times' if times > 1 else ''}."
    said = do(value)
    if action == "type_text" and str(parameters.get("press_enter")).lower() in ("true", "1", "yes"):
        keyboard.press("enter")
    return said


TOOL = {
    "name": "computer_settings",
    "description": "One quick thing on the computer: volume, brightness, dark mode, the window or browser tab in front, "
                   "common shortcuts, screenshot, lock, Wi-Fi, restart, shutdown.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_ACTIONS)},
            "value": {"type": "STRING", "description": "Percent for volume and brightness, the text for type_text, the key "
                                                       "for press_key, how often for tabs, undo, back and similar"},
        },
        "required": ["action"],
    },
    "handler": computer_settings,
}
