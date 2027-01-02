"""actions/desktop.py — The desktop itself: wallpaper, the files lying on it, and small jobs made of several steps."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from actions.file_controller import file_controller
from core import confirm
from core.tool_host import ToolError
from core.user_folders import find_path, folder, own_folders, readable_size

PICTURES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
LARGEST = 40 * 1024 * 1024
MOST_STEPS = 12


def _system(*command: str) -> str:
    """Run a system command and return what it printed. ToolError if it failed."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ToolError(f"{command[0]} did not work: {exc}") from exc
    if done.returncode:
        raise ToolError(f"{command[0]} did not work: {(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout.strip()


def _linux_desktop() -> str:
    name = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    return next((kind for kind, words in {"kde": ("kde", "plasma"), "gnome": ("gnome", "unity", "budgie", "pantheon"),
                                          "cinnamon": ("cinnamon",), "mate": ("mate",), "xfce": ("xfce",)}.items()
                 if any(word in name for word in words)), "")


# ── Wallpaper ────────────────────────────────────────────────────────────────

_GSETTINGS = {"gnome": ("org.gnome.desktop.background", ("picture-uri", "picture-uri-dark")),
              "cinnamon": ("org.cinnamon.desktop.background", ("picture-uri",)),
              "mate": ("org.mate.background", ("picture-filename",))}


def _wallpaper_on_linux(path: Path) -> None:
    kind = _linux_desktop()
    if kind == "kde" and shutil.which("plasma-apply-wallpaperimage"):
        _system("plasma-apply-wallpaperimage", str(path))
    elif kind in _GSETTINGS:
        schema, keys = _GSETTINGS[kind]
        for key in keys:
            _system("gsettings", "set", schema, key, str(path) if kind == "mate" else path.as_uri())
    elif kind == "xfce":
        shown = [p for p in _system("xfconf-query", "-c", "xfce4-desktop", "-l").splitlines() if p.endswith("last-image")]
        if not shown:
            raise ToolError("XFCE has no wallpaper setting to change yet. Choose a wallpaper once by hand.")
        for setting in shown:
            _system("xfconf-query", "-c", "xfce4-desktop", "-p", setting, "-s", str(path))
    elif shutil.which("swww"):
        _system("swww", "img", str(path))
    elif shutil.which("feh"):
        _system("feh", "--bg-fill", str(path))
    else:
        raise ToolError("This desktop has no wallpaper command that Hexvert knows. Installing feh or swww would add one.")


def _set_wallpaper(path: Path) -> None:
    if sys.platform == "win32":
        import ctypes
        if path.suffix.lower() == ".webp":                   # Windows takes no webp here
            from PIL import Image
            from core.paths import get_data_dir
            converted = get_data_dir() / "wallpaper.jpg"
            Image.open(path).convert("RGB").save(converted, quality=95)
            path = converted
        SET, SAVE_AND_TELL = 0x0014, 0x0001 | 0x0002
        if not ctypes.windll.user32.SystemParametersInfoW(SET, 0, str(path), SAVE_AND_TELL):
            raise ToolError("Windows did not accept the picture.")
    elif sys.platform == "darwin":
        _system("osascript", "-e", "on run argv", "-e", 'tell application "System Events" to set picture of every desktop to '
                "(item 1 of argv)", "-e", "end run", str(path))
    else:
        _wallpaper_on_linux(path)


def _wallpaper(p: dict) -> str:
    given = str(p.get("path") or "").strip()
    if not given:
        raise ToolError("Give the picture to use, by path or, with wallpaper_url, by address.")
    path = find_path(given).resolve()
    if not path.is_file():
        raise ToolError(f"There is no picture {path}. Look for it with file_controller find.")
    if path.suffix.lower() not in PICTURES:
        raise ToolError(f"A {path.suffix or 'plain'} file cannot be a wallpaper. Use jpg, png, bmp or webp.")
    _set_wallpaper(path)
    return f"{path.name} is the wallpaper now."


def _wallpaper_from_web(p: dict) -> str:
    """The picture is kept in Pictures: the desktop reads it again at every start."""
    url = str(p.get("url") or "").strip()
    if urlsplit(url).scheme not in ("http", "https"):
        raise ToolError("Give the full address of the picture, starting with https://.")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as answer:
            kind, data = answer.headers.get_content_type(), answer.read(LARGEST + 1)
    except (OSError, ValueError) as exc:
        raise ToolError(f"The picture could not be downloaded: {exc}") from exc
    suffix = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/bmp": ".bmp"}.get(kind)
    if not suffix:
        raise ToolError(f"That address leads to {kind}, not to a picture. Use the address of the picture itself.")
    if len(data) > LARGEST:
        raise ToolError("That picture is larger than 40 MB.")
    name = re.sub(r"[^\w -]+", "_", unquote(Path(urlsplit(url).path).stem))[:60] or "Wallpaper"
    place = folder("pictures")
    place.mkdir(parents=True, exist_ok=True)
    path = place / f"{name}{suffix}"
    if path.exists() and path.read_bytes() != data:
        path = place / f"{name} {abs(hash(url)) % 10000}{suffix}"
    path.write_bytes(data)
    _set_wallpaper(path)
    return f"{path.name} is the wallpaper now. It is kept in {place}."


def _current_wallpaper(_p: dict) -> str:
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as key:
            shown = winreg.QueryValueEx(key, "Wallpaper")[0]
    elif sys.platform == "darwin":
        shown = _system("osascript", "-e", 'tell application "System Events" to get POSIX path of (picture of desktop 1 as alias)')
    elif _linux_desktop() in _GSETTINGS:
        schema, keys = _GSETTINGS[_linux_desktop()]
        shown = _system("gsettings", "get", schema, keys[0]).strip("'")
    elif _linux_desktop() == "kde":
        settings = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "plasma-org.kde.plasma.desktop-appletsrc"
        found = re.findall(r"^Image=(.+)$", settings.read_text(encoding="utf-8"), re.M) if settings.is_file() else []
        shown = found[-1] if found else ""
    else:
        raise ToolError("This desktop does not say which wallpaper it shows.")
    return f"The wallpaper is {unquote(shown.removeprefix('file://'))}." if shown else "No picture is set as the wallpaper."


# ── The files on it ──────────────────────────────────────────────────────────

def _things() -> tuple[Path, list[Path]]:
    desk = folder("desktop")
    if not desk.is_dir():
        raise ToolError(f"There is no desktop folder at {desk}.")
    return desk, sorted((i for i in desk.iterdir() if not i.name.startswith(".")), key=lambda i: (i.is_file(), i.name.lower()))


def _list(_p: dict) -> str:
    desk, things = _things()
    lines = [f"{i.name} ({readable_size(i.stat().st_size)})" if i.is_file() else f"{i.name} (folder)" for i in things if i.exists()]
    return f"On the desktop ({desk}):\n" + "\n".join(lines) if lines else "The desktop is empty."


def _stats(_p: dict) -> str:
    desk, things = _things()
    files = [i for i in things if i.is_file()]
    return (f"The desktop ({desk}) has {len(files)} files, together {readable_size(sum(f.stat().st_size for f in files))}, "
            f"and {len(things) - len(files)} folders.")


# ── A job of several steps ───────────────────────────────────────────────────

def _use(name: str, args: dict) -> str:
    """One step, with the same tool and the same limits as if the assistant had called it."""
    from actions.computer_control import computer_control
    from actions.computer_settings import computer_settings
    from core import action_gate
    tools = {"file_controller": file_controller, "computer_control": computer_control, "computer_settings": computer_settings,
             "wallpaper": _wallpaper}
    waiting = action_gate.check(name, args, lambda: "", messages=False)
    if waiting:
        raise ToolError(waiting)
    return tools[name](args)


_FILE_ACTIONS = "list, create_file, create_folder, delete (to the trash), move, copy, rename, write, find"
_NOT_IN_A_JOB = {("computer_settings", a) for a in ("restart", "shutdown", "toggle_wifi", "sleep", "lock_screen")}


def _plan(task: str) -> list[dict]:
    from core import gemini
    answer = gemini.text(
        f"Split this job on the user's {sys.platform} computer into at most {MOST_STEPS} steps: {task}\n\n"
        f"The desktop folder is {folder('desktop')}. On it are: {', '.join(i.name for i in _things()[1][:80]) or 'nothing'}\n\n"
        f"Steps can use:\nfile_controller: action ({_FILE_ACTIONS}), path, name, destination, new_name, content\n"
        "computer_control: action (press, hotkey, type, click, scroll, screen_click, wait), key, keys, text, x, y, description, seconds\n"
        "computer_settings: action (volume_set, brightness_set, dark_mode, show_desktop, minimize...), value\n"
        "wallpaper: path\n\n"
        'Answer with a JSON list such as [{"tool": "file_controller", "args": {"action": "create_folder", "path": "desktop/Trips"}}]. '
        "Answer [] if these tools cannot do it.", tier=gemini.SMART, timeout_ms=40_000)
    if not answer:
        raise ToolError("The language model gave no answer; its limit may be used up for a minute. Nothing was done.")
    found = re.search(r"\[.*\]", answer, re.S)
    try:
        steps = json.loads(found[0]) if found else []
    except ValueError:
        steps = []
    fits = [s for s in steps if isinstance(s, dict) and isinstance(s.get("args"), dict)
            and s.get("tool") in ("file_controller", "computer_control", "computer_settings", "wallpaper")
            and (s["tool"], s["args"].get("action")) not in _NOT_IN_A_JOB]
    if not fits or len(fits) != len(steps) or len(fits) > MOST_STEPS:
        raise ToolError("This cannot be done as one job on the desktop. Use the single tools for it, one step at a time.")
    return fits


def _in_words(step: dict) -> str:
    args = dict(step["args"])
    action = str(args.pop("action", step["tool"])).replace("_", " ")
    return f"{action}: " + ", ".join(f"{key} {value}" for key, value in args.items()) if args else action


def _carry_out(steps: list[dict]) -> str:
    said = []
    for n, step in enumerate(steps, 1):
        try:
            said.append(_use(step["tool"], step["args"]))
        except ToolError as exc:
            raise ToolError(f"Step {n} of {len(steps)} ({_in_words(step)}) did not work: {exc} "
                            f"{f'Done before that: ' + ' '.join(said) if said else 'Nothing was changed.'}") from exc
    return " ".join(said)


def _job(p: dict) -> str:
    task = str(p.get("task") or p.get("description") or "").strip()
    if not task:
        raise ToolError("Say what should be done on the desktop.")
    steps = _plan(task)
    for step in steps:                                          # a whole user folder is never part of a job
        if step["args"].get("action") in ("delete", "move", "rename") and find_path(
                step["args"].get("path") or "", step["args"].get("name") or "").resolve() in own_folders():
            raise ToolError("That would move or delete one of the user's own folders, so nothing was done.")
    detail = "\n".join(f"{n}. {_in_words(step)}" for n, step in enumerate(steps, 1))
    return confirm.request("desktop_task", f"Do this: {task[:80]}", detail, lambda: _carry_out(steps))


def _sort(p: dict) -> str:
    """The same plan, the same one yes and the same limits as for any other folder."""
    from actions.workspace_tools import handle_organize_files
    return handle_organize_files({**{k: v for k, v in p.items() if k not in ("action", "path", "url", "task")}, "folder": "desktop"})


_DO = {
    "wallpaper": _wallpaper, "wallpaper_url": _wallpaper_from_web, "current_wallpaper": _current_wallpaper,
    "organize": _sort, "clean": lambda p: _sort({**p, "into": f"Desktop Archive {datetime.now():%Y-%m-%d}"}), "list": _list, "stats": _stats,
    "task": _job,
}


def desktop_control(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "task").strip().lower().replace(" ", "_")
    if action not in _DO:
        raise ToolError(f"desktop_control has no action '{action}'. It can {', '.join(_DO)}.")
    if player:
        player.write_log(f"[desktop] {action.replace('_', ' ')}")
    try:
        return _DO[action](parameters)
    except OSError as exc:
        raise ToolError(f"That did not work: {exc}") from exc


TOOL = {
    "name": "desktop_control",
    "description": "The desktop: change the wallpaper, sort its files into folders (organize), put them all into one archive "
                   "folder (clean), list them, or do a small job of several steps on it (task). To look for a file, use file_controller.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_DO)},
            "path": {"type": "STRING", "description": "Picture for wallpaper"},
            "url": {"type": "STRING", "description": "Address of the picture for wallpaper_url"},
            "mode": {"type": "STRING", "enum": ["smart", "by_type", "by_date"], "description": "For organize"},
            "only": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "For organize and clean: only these files, such as zip, images or invoice"},
            "except": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "For organize and clean: all but these"},
            "task": {"type": "STRING", "description": "For task: what to do, in plain words"},
        },
        "required": ["action"],
    },
    "handler": desktop_control,
}
