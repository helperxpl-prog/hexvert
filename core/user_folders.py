"""core/user_folders.py — Where the user's own folders are, and which paths the assistant may touch."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from core.tool_host import ToolError

# Our word -> (name in user-dirs.dirs on Linux, usual folder name)
_KNOWN = {
    "desktop": ("DESKTOP", "Desktop"), "downloads": ("DOWNLOAD", "Downloads"),
    "documents": ("DOCUMENTS", "Documents"), "pictures": ("PICTURES", "Pictures"),
    "music": ("MUSIC", "Music"), "videos": ("VIDEOS", "Videos"),
}
_ALSO = {"download": "downloads", "document": "documents", "picture": "pictures", "photos": "pictures",
         "video": "videos", "movies": "videos", "my documents": "documents", "my computer": "home"}


def _linux_setting(name: str) -> Path | None:
    key = f"XDG_{name}_DIR"
    if os.environ.get(key):
        return Path(os.environ[key])
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
    try:
        found = re.search(rf'^{key}="(.+)"', config.read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    return Path(found[1].replace("$HOME", str(Path.home()))) if found else None


# The names Windows gives them in its registry. OneDrive likes to move these folders.
_WINDOWS = {"desktop": "Desktop", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "documents": "Personal", "pictures": "My Pictures",
            "music": "My Music", "videos": "My Video"}


def _windows_setting(word: str) -> Path | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            place = str(winreg.QueryValueEx(key, _WINDOWS[word])[0])
    except OSError:
        return None
    return Path(os.path.expandvars(re.sub("%USERPROFILE%", lambda _: str(Path.home()), place, flags=re.I)))


def folder(word: str) -> Path:
    """The folder for one of our words: desktop, downloads, documents, pictures, music, videos, home."""
    if word == "home":
        return Path.home()
    setting, usual = _KNOWN[word]
    chosen = _windows_setting(word) if sys.platform == "win32" else _linux_setting(setting) if sys.platform.startswith("linux") else None
    return chosen if chosen and chosen.is_dir() else Path.home() / usual


def own_folders() -> set[Path]:
    """The folders that must never be deleted or moved as a whole."""
    return {folder(word).resolve() for word in (*_KNOWN, "home")}


def find_path(text: str, name: str = "") -> Path:
    """Turn 'downloads/a.pdf', '~/x' or 'Desktop' into a real path, plus `name` if given."""
    text = str(text or "").strip().strip("\"'")
    first, _, rest = text.replace("\\", "/").partition("/")
    word = first.strip().lower()
    word = _ALSO.get(word, word)
    if word in _KNOWN or word == "home":
        path = folder(word) / rest.strip("/")
    else:
        path = Path(text).expanduser()
        if not path.is_absolute():
            path = Path.home() / path
    return path / str(name).strip() if str(name or "").strip() else path


def allowed(path: Path) -> Path:
    """`path` if it lies in the user's home folder, or in their Desktop, Documents and so on, which may be on another drive."""
    real = path.resolve()
    if not any(own in (real, *real.parents) for own in own_folders() if own != Path(own.anchor)):
        raise ToolError(f"{path} is outside the user's home folder, so Hexvert leaves it alone.")
    return path


def readable_size(size: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"
