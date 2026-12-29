"""
core/platform/startup.py — Hexvert's icon on the desktop, and starting with the computer.

Every system wants the same three facts about the app written down in its own way.
"""
from __future__ import annotations

import base64
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Optional

MAC_ID = "com.hexvert.assistant"
WINDOWS_NAME = "Hexvert_AI"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command(script: Path) -> list[str]:
    """What starts the app: the built program, or Python with main.py."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    windowless = Path(sys.executable).with_name("pythonw.exe")      # no console window behind the app
    return [str(windowless if sys.platform == "win32" and windowless.is_file() else sys.executable), str(script)]


def _folder(script: Path) -> Path:
    return Path(command(script)[-1]).parent


# ── Linux ────────────────────────────────────────────────────────────────────

def _entry_word(word: str) -> str:
    """One word of an Exec line, quoted by the rules for .desktop files."""
    for sign in '\\"`$':
        word = word.replace(sign, "\\" + sign)
    return '"' + word.replace("%", "%%") + '"'


def linux_entry(script: Path, name: str = "Hexvert", icon: Optional[Path] = None, **more: str) -> str:
    fields = {"Type": "Application", "Name": name, "GenericName": "Voice assistant", "Exec": " ".join(map(_entry_word, command(script))),
              "Path": str(_folder(script)), "Terminal": "false", "Categories": "Utility;", "StartupWMClass": "hexvert", **more}
    if icon and icon.is_file():
        fields["Icon"] = str(icon)
    return "\n".join(["[Desktop Entry]", *(f"{key}={value}" for key, value in fields.items()), ""])


def linux_login_file(name: str = "hexvert") -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / f"{name}.desktop"


# ── macOS ────────────────────────────────────────────────────────────────────

def mac_login_file(label: str = MAC_ID) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"


def mac_login_entry(script: Path) -> bytes:
    return plistlib.dumps({"Label": MAC_ID, "ProgramArguments": command(script), "WorkingDirectory": str(_folder(script)), "RunAtLoad": True})


def mac_app(place: Path, script: Path, icon: Optional[Path] = None) -> Path:
    """A small .app that starts Hexvert, because the Finder shows only apps with their own icon."""
    import shlex
    app = place / "Hexvert.app"
    program = app / "Contents" / "MacOS" / "Hexvert"
    about = {"CFBundleName": "Hexvert", "CFBundleIdentifier": MAC_ID, "CFBundlePackageType": "APPL", "CFBundleVersion": "1.0",
             "CFBundleExecutable": program.name}
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text(f'#!/bin/sh\ncd {shlex.quote(str(_folder(script)))} && exec {shlex.join(command(script))} "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    if icon and icon.is_file():
        try:
            from PIL import Image
            picture = app / "Contents" / "Resources" / "Hexvert.icns"
            picture.parent.mkdir(exist_ok=True)
            Image.open(icon).save(picture)
            about["CFBundleIconFile"] = picture.stem
        except (ImportError, OSError, ValueError):
            pass                                # it then has the plain icon
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(about))
    return app


# ── Windows ──────────────────────────────────────────────────────────────────

def windows_shortcut(place: Path, script: Path, icon: Optional[Path] = None) -> Path:
    """Windows has no simple format for shortcuts; its own scripting object writes them."""
    program, *rest = command(script)
    link = place / "Hexvert.lnk"

    def quoted(value: object) -> str:
        return "'" + str(value).replace("'", "''") + "'"
    fields = {"TargetPath": program, "Arguments": subprocess.list2cmdline(rest), "WorkingDirectory": _folder(script),
              "Description": "Hexvert voice assistant", "IconLocation": icon if icon and icon.is_file() else f"{program},0"}
    lines = ["$ErrorActionPreference = 'Stop'", f"$link = (New-Object -ComObject WScript.Shell).CreateShortcut({quoted(link)})",
             *(f"$link.{key} = {quoted(value)}" for key, value in fields.items()), "$link.Save()"]
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                           base64.b64encode("\n".join(lines).encode("utf-16-le")).decode()],
                          capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise OSError(done.stderr.strip()[-200:] or "PowerShell could not write the shortcut")
    return link


def windows_login(name: str = WINDOWS_NAME) -> Optional[str]:
    """The command Windows runs at login under this name, or None."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def set_windows_login(line: Optional[str], name: str = WINDOWS_NAME) -> None:
    """Write the command, or with None take it away."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
        if line is not None:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, line)
        elif windows_login(name) is not None:
            winreg.DeleteValue(key, name)
