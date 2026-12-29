"""
core/os_launcher.py — Unified Cross-OS Application Launcher for Hexvert.

Dispatches strictly on `platform.system()` so OS-specific binaries never leak
across platforms:
  - Linux (KDE Plasma 6 Wayland, GNOME, XFCE, Hyprland, X11):
      Universal `.desktop` scanner (system, local, Flatpak, Snap) ->
      `gtk-launch` or parsed `Exec=` detached with preserved Wayland/D-Bus env ->
      `shutil.which` binary detached -> explicit `krunner` (`qdbus6`/`qdbus`/CLI)
      and `xdg-open` for URLs/files/folders.
  - Windows (`.exe` / PyInstaller parity):
      Start Menu `.lnk`/`.url` shortcuts + `%LOCALAPPDATA%\\Microsoft\\WindowsApps` ->
      `os.startfile` -> detached `shutil.which` binary -> PowerShell
      `Start-Process` / `shell:AppsFolder` UWP fallback.
  - macOS (`Darwin`):
      `.app` bundle scanner (`/Applications`, `/System/Applications`, `~/Applications`) ->
      `open -a` detached -> `shutil.which` binary detached -> `open` for URLs/files.

All diagnostics log strictly at DEBUG to `hexvert.os_launcher` (zero chat UI spam).
"""
from __future__ import annotations

import logging
import os
import platform
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger("hexvert.os_launcher")

# Cross-OS fuzzy aliases mapped to ordered candidate names (lowercase)
APP_ALIASES: dict[str, tuple[str, ...]] = {
    "vscode": ("code", "visual studio code", "codium", "code-oss"),
    "vs code": ("code", "visual studio code", "codium", "code-oss"),
    "visual studio code": ("code", "visual studio code", "codium"),
    "discord": ("vesktop", "discord", "com.discordapp.discord", "dev.vencord.vesktop"),
    "vesktop": ("vesktop", "dev.vencord.vesktop", "discord"),
    "chrome": ("google-chrome", "google chrome", "chromium", "chromium-browser", "chrome"),
    "google chrome": ("google-chrome", "google chrome", "chromium"),
    "firefox": ("firefox", "org.mozilla.firefox", "firefox-esr"),
    "browser": ("firefox", "google-chrome", "chromium", "brave", "safari"),
    "spotify": ("spotify", "com.spotify.client"),
    "steam": ("steam", "com.valvesoftware.steam"),
    "terminal": ("konsole", "gnome-terminal", "alacritty", "kitty", "wezterm", "xterm", "wt", "windows terminal", "terminal"),
    "konsole": ("konsole", "org.kde.konsole"),
    "files": ("dolphin", "nautilus", "thunar", "nemo", "explorer", "file explorer", "finder"),
    "file manager": ("dolphin", "nautilus", "thunar", "nemo", "explorer", "file explorer", "finder"),
    "file explorer": ("explorer", "dolphin", "nautilus", "finder"),
    "settings": ("systemsettings", "gnome-control-center", "ms-settings:", "system settings"),
    "calculator": ("kcalc", "gnome-calculator", "calc", "calculator"),
    "notepad": ("kate", "gedit", "notepad", "textedit"),
    "obsidian": ("obsidian", "md.obsidian.obsidian"),
}

_DESKTOP_FIELD_CODES_RE = re.compile(r"%[uUfFdDnNickvm]")


@dataclass(frozen=True)
class LaunchOutcome:
    ok: bool
    message: str
    method: str = ""
    target: str = ""
    verified: bool = False
    verify_source: str = ""


def _snapshot_pids() -> set[int]:
    try:
        import psutil
        return {int(p.pid) for p in psutil.process_iter(["pid"])}
    except Exception:
        return set()


def _proc_matches_candidates(candidates: list[str], *, before_pids: Optional[set[int]] = None) -> bool:
    """Return True if a running process (preferring newly spawned ones) matches any candidate."""
    needles = [c.lower().strip() for c in candidates if len(c.strip()) >= 3]
    if not needles:
        return False
    try:
        import psutil
    except Exception:
        return False
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            pid = int(proc.info.get("pid") or 0)
            if pid == os.getpid():
                continue
            if before_pids and pid in before_pids:
                continue
            pname = str(proc.info.get("name") or "").lower()
            cmd_txt = " ".join(str(x) for x in (proc.info.get("cmdline") or [])).lower()
            for n in needles:
                if n in pname or (len(n) >= 4 and n in Path(cmd_txt.split()[0]).name if cmd_txt.split() else False):
                    return True
        except Exception:
            continue
    return False


def _linux_window_matches_candidates(candidates: list[str]) -> bool:
    """Check if a visible window matches any candidate on KDE Plasma Wayland (`kdotool`) or X11 (`wmctrl`)."""
    needles = [c.strip() for c in candidates if len(c.strip()) >= 3]
    if not needles:
        return False
    env = _linux_env()
    kdotool = shutil.which("kdotool")
    if kdotool:
        for n in needles[:4]:
            try:
                cp = subprocess.run(
                    [kdotool, "search", "--name", n],
                    capture_output=True,
                    text=True,
                    timeout=0.8,
                    env=env,
                    check=False,
                )
                if cp.returncode == 0 and (cp.stdout or "").strip():
                    return True
            except Exception:
                continue
    wmctrl = shutil.which("wmctrl")
    if wmctrl:
        try:
            cp = subprocess.run(
                [wmctrl, "-l"],
                capture_output=True,
                text=True,
                timeout=0.8,
                env=env,
                check=False,
            )
            if cp.returncode == 0:
                out_low = (cp.stdout or "").lower()
                if any(n.lower() in out_low for n in needles):
                    return True
        except Exception:
            pass
    return False


def verify_app_opened(
    candidates: list[str],
    *,
    proc: Optional[subprocess.Popen] = None,
    before_pids: Optional[set[int]] = None,
    timeout: float = 1.5,
) -> tuple[bool, str]:
    """
    Verify whether a launched application actually started.

    Returns `(verified, source)` where `source` is one of:
      - `"window"`     : matching visible window detected
      - `"process"`    : matching process detected
      - `"exited"`     : launcher process exited immediately with non-zero code
      - `"unverified"` : launcher did not error, but no window/process appeared within timeout
    """
    deadline = time.monotonic() + max(0.0, float(timeout))
    # First quick check catches immediate failures (e.g. gtk-launch missing desktop id)
    if proc is not None:
        try:
            rc = proc.poll()
            if isinstance(rc, int) and rc != 0:
                return False, "exited"
        except Exception:
            pass

    while True:
        if proc is not None:
            try:
                rc = proc.poll()
                if isinstance(rc, int) and rc != 0:
                    return False, "exited"
            except Exception:
                pass
        if platform.system() == "Linux" and _linux_window_matches_candidates(candidates):
            return True, "window"
        if _proc_matches_candidates(candidates, before_pids=before_pids):
            return True, "process"
        if time.monotonic() >= deadline:
            break
        time.sleep(0.15)
    return False, "unverified"


def _expand_candidates(app_name: str) -> list[str]:
    raw = (app_name or "").strip()
    low = raw.lower()
    seen: set[str] = set()
    out: list[str] = []

    def _add(val: str) -> None:
        v = val.strip().lower()
        if v and v not in seen:
            seen.add(v)
            out.append(v)

    _add(low)
    for key, aliases in APP_ALIASES.items():
        if low == key or key in low:
            for a in aliases:
                _add(a)
    # Compact form (e.g. "visual studio code" -> "visualstudio", "google chrome" -> "googlechrome")
    _add(re.sub(r"\s+", "-", low))
    _add(re.sub(r"\s+", "", low))
    return out


def _is_url(target: str) -> bool:
    t = (target or "").strip().lower()
    return t.startswith(("http://", "https://", "www.", "mailto:", "ms-settings:"))


def _is_path(target: str) -> bool:
    t = (target or "").strip()
    if not t:
        return False
    try:
        return Path(os.path.expanduser(t)).exists()
    except Exception:
        return False


def _linux_env() -> dict[str, str]:
    """Preserve Wayland/X11/D-Bus session environment variables for detached apps."""
    return os.environ.copy()


def _linux_desktop_dirs() -> list[Path]:
    home = Path.home()
    return [
        home / ".local" / "share" / "applications",
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
        home / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/var/lib/snapd/desktop/applications"),
    ]


def _parse_desktop_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {"desktop_id": path.stem}
    in_entry = False
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("[") and s.endswith("]"):
                in_entry = s == "[Desktop Entry]"
                continue
            if not in_entry or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            if k in ("Name", "GenericName", "Exec", "NoDisplay", "Type") and k not in data:
                data[k] = v.strip()
    except Exception:
        return {}
    return data


def _strip_desktop_exec(exec_line: str) -> list[str]:
    cleaned = _DESKTOP_FIELD_CODES_RE.sub("", exec_line or "").strip()
    if not cleaned:
        return []
    try:
        return [tok for tok in shlex.split(cleaned) if tok]
    except Exception:
        return [tok for tok in cleaned.split() if tok]


def _find_linux_desktop_entry(candidates: list[str]) -> Optional[tuple[Path, dict[str, str]]]:
    best: Optional[tuple[int, Path, dict[str, str]]] = None
    for root in _linux_desktop_dirs():
        if not root.is_dir():
            continue
        try:
            files = sorted(root.glob("*.desktop"))
        except Exception:
            continue
        for f in files:
            info = _parse_desktop_file(f)
            if not info or info.get("Type", "Application") != "Application":
                continue
            if info.get("NoDisplay", "").lower() == "true":
                continue
            did = f.stem.lower()
            name = info.get("Name", "").lower()
            gname = info.get("GenericName", "").lower()
            exec_cmd = info.get("Exec", "").lower()
            exec_bin = Path(exec_cmd.split()[0]).name if exec_cmd.split() else ""

            score = 0
            for idx, cand in enumerate(candidates):
                weight = max(1, 20 - idx)
                if did == cand or name == cand or exec_bin == cand:
                    score = max(score, 100 + weight)
                elif cand in did or cand in name or (len(cand) >= 4 and cand in gname):
                    score = max(score, 60 + weight)
                elif len(cand) >= 4 and cand in exec_bin:
                    score = max(score, 40 + weight)
            if score > 0 and (best is None or score > best[0]):
                best = (score, f, info)
    return (best[1], best[2]) if best else None


def open_krunner(query: str = "") -> LaunchOutcome:
    """Explicitly open KDE KRunner (or query it) across Plasma 6 and Plasma 5, verifying exit code."""
    if platform.system() != "Linux":
        return LaunchOutcome(False, "KRunner is only available on Linux KDE Plasma.", method="krunner")
    q = (query or "").strip()
    env = _linux_env()
    for qdbus_name in ("qdbus6", "qdbus"):
        qdbus_bin = shutil.which(qdbus_name)
        if not qdbus_bin:
            continue
        cmd = (
            [qdbus_bin, "org.kde.krunner", "/App", "org.kde.krunner.App.query", q]
            if q
            else [qdbus_bin, "org.kde.krunner", "/App", "org.kde.krunner.App.display"]
        )
        try:
            proc = subprocess.Popen(
                cmd,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            rc = None
            try:
                rc = proc.wait(timeout=2.0)
            except Exception:
                rc = proc.poll()
            if isinstance(rc, int) and rc != 0:
                log.debug("krunner via %s exited with rc=%s", qdbus_name, rc)
                continue
            verified = isinstance(rc, int) and rc == 0
            log.debug("Launched krunner via %s query=%r verified=%s", qdbus_name, q, verified)
            return LaunchOutcome(
                True,
                f"Opened KRunner for '{q}'." if q else "Opened KRunner.",
                method=qdbus_name,
                target=q or "krunner",
                verified=verified,
                verify_source="dbus" if verified else "spawned",
            )
        except Exception as exc:
            log.debug("krunner via %s failed: %s", qdbus_name, exc)

    krunner_bin = shutil.which("krunner")
    if krunner_bin:
        cmd = [krunner_bin, q] if q else [krunner_bin]
        try:
            proc = subprocess.Popen(
                cmd,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            time.sleep(0.15)
            rc = proc.poll()
            if isinstance(rc, int) and rc != 0:
                log.debug("krunner CLI exited with rc=%s", rc)
            else:
                return LaunchOutcome(
                    True,
                    f"Opened KRunner for '{q}'." if q else "Opened KRunner.",
                    method="krunner_cli",
                    target=q or "krunner",
                    verified=_linux_window_matches_candidates(["krunner"]),
                    verify_source="window" if _linux_window_matches_candidates(["krunner"]) else "spawned",
                )
        except Exception as exc:
            log.debug("krunner CLI failed: %s", exc)
    return LaunchOutcome(False, "KRunner is not available or failed to respond.", method="krunner")


def _format_launch_outcome(label: str, method: str, target: str, verified: bool, source: str) -> LaunchOutcome:
    if verified and source == "window":
        msg = f"Opened and verified {label} (window is open)."
    elif verified and source == "process":
        msg = f"Opened {label} (process running)."
    else:
        msg = f"Started {label}, still launching (window not yet detected)."
    return LaunchOutcome(True, msg, method=method, target=target, verified=verified, verify_source=source)


def _launch_linux(app_name: str) -> LaunchOutcome:
    raw = (app_name or "").strip()
    low = raw.lower()
    env = _linux_env()

    if low == "krunner" or low.startswith(("krunner:", "krunner ")):
        q = raw.split(":", 1)[1].strip() if ":" in raw else raw[len("krunner"):].strip()
        return open_krunner(q)

    if _is_url(raw) or _is_path(raw):
        xdg = shutil.which("xdg-open")
        if xdg:
            target = f"https://{raw}" if low.startswith("www.") else os.path.expanduser(raw)
            proc = subprocess.Popen(
                [xdg, target],
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
            try:
                rc = proc.wait(timeout=1.5)
            except Exception:
                rc = proc.poll()
            if isinstance(rc, int) and rc != 0:
                return LaunchOutcome(False, f"Failed to open {raw} (xdg-open exit {rc}).", method="xdg-open", target=target)
            return LaunchOutcome(True, f"Opened {raw}.", method="xdg-open", target=target, verified=(rc == 0), verify_source="xdg-open")

    candidates = _expand_candidates(raw)
    before_pids = _snapshot_pids()

    # 1. Universal .desktop scanner (system, local, Flatpak, Snap)
    found = _find_linux_desktop_entry(candidates)
    if found is not None:
        desk_path, info = found
        desktop_id = desk_path.stem
        label = info.get("Name") or desktop_id
        gtk_launch = shutil.which("gtk-launch")
        if gtk_launch:
            try:
                proc = subprocess.Popen(
                    [gtk_launch, desktop_id],
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                verified, source = verify_app_opened(candidates + [desktop_id.lower()], proc=proc, before_pids=before_pids, timeout=1.4)
                if source != "exited":
                    log.debug("Launched '%s' via gtk-launch %s verified=%s (%s)", raw, desktop_id, verified, source)
                    return _format_launch_outcome(label, "gtk-launch", desktop_id, verified, source)
                log.debug("gtk-launch exited non-zero for %s; falling back to desktop Exec=", desktop_id)
            except Exception as exc:
                log.debug("gtk-launch failed for %s: %s", desktop_id, exc)

        argv = _strip_desktop_exec(info.get("Exec", ""))
        if argv:
            try:
                proc = subprocess.Popen(
                    argv,
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                verified, source = verify_app_opened(candidates + [Path(argv[0]).name.lower()], proc=proc, before_pids=before_pids, timeout=1.5)
                if source != "exited":
                    log.debug("Launched '%s' via .desktop Exec=%r verified=%s (%s)", raw, argv, verified, source)
                    return _format_launch_outcome(label, "desktop_exec", str(desk_path), verified, source)
                log.debug(".desktop Exec exited non-zero for %s", desk_path)
            except Exception as exc:
                log.debug(".desktop Exec failed for %s: %s", desk_path, exc)

    # 2. Direct binary in PATH
    for cand in candidates:
        binary = shutil.which(cand)
        if binary:
            try:
                proc = subprocess.Popen(
                    [binary],
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                verified, source = verify_app_opened(candidates + [Path(binary).name.lower()], proc=proc, before_pids=before_pids, timeout=1.5)
                if source != "exited":
                    log.debug("Launched '%s' via PATH binary %s verified=%s (%s)", raw, binary, verified, source)
                    return _format_launch_outcome(raw, "path_binary", binary, verified, source)
                log.debug("Binary launch exited non-zero for %s", binary)
            except Exception as exc:
                log.debug("Binary launch failed for %s: %s", binary, exc)

    return LaunchOutcome(False, f"Could not find or verify launching '{raw}' on Linux.", method="linux_miss")


def _windows_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    appdata = os.environ.get("APPDATA", "")
    progdata = os.environ.get("ProgramData", r"C:\ProgramData")
    localappdata = os.environ.get("LOCALAPPDATA", "")
    if appdata:
        dirs.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if progdata:
        dirs.append(Path(progdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if localappdata:
        dirs.append(Path(localappdata) / "Microsoft" / "WindowsApps")
    return dirs


def _launch_windows(app_name: str) -> LaunchOutcome:
    raw = (app_name or "").strip()
    low = raw.lower()
    if _is_url(raw) or _is_path(raw):
        target = f"https://{raw}" if low.startswith("www.") else os.path.expanduser(raw)
        try:
            os.startfile(target)  # type: ignore[attr-defined]
            return LaunchOutcome(True, f"Opened {raw}.", method="os.startfile", target=target)
        except Exception as exc:
            log.debug("os.startfile failed for %s: %s", target, exc)

    candidates = _expand_candidates(raw)

    # 1. Start Menu shortcuts (.lnk/.url) & WindowsApps aliases
    best: Optional[tuple[int, Path]] = None
    for root in _windows_search_dirs():
        if not root.is_dir():
            continue
        for ext in ("*.lnk", "*.url", "*.exe"):
            try:
                matches = list(root.rglob(ext)) if ext != "*.exe" else list(root.glob(ext))
            except Exception:
                continue
            for p in matches:
                stem = p.stem.lower()
                for idx, cand in enumerate(candidates):
                    weight = max(1, 20 - idx)
                    score = 0
                    if stem == cand:
                        score = 100 + weight
                    elif cand in stem:
                        score = 60 + weight
                    if score > 0 and (best is None or score > best[0]):
                        best = (score, p)

    if best is not None:
        target_path = str(best[1])
        try:
            os.startfile(target_path)  # type: ignore[attr-defined]
            log.debug("Launched '%s' via os.startfile %s", raw, target_path)
            return LaunchOutcome(True, f"Opened {best[1].stem}.", method="os.startfile", target=target_path)
        except Exception as exc:
            log.debug("Windows shortcut launch failed: %s", exc)

    # 2. Direct binary in PATH
    detached = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    for cand in candidates:
        binary = shutil.which(cand)
        if binary:
            try:
                subprocess.Popen(
                    [binary],
                    creationflags=detached,
                    close_fds=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                log.debug("Launched '%s' via Windows PATH %s", raw, binary)
                return LaunchOutcome(True, f"Opened {raw}.", method="path_binary", target=binary)
            except Exception as exc:
                log.debug("Windows binary launch failed for %s: %s", binary, exc)

    # 3. PowerShell Start-Process / shell:AppsFolder fallback for UWP apps
    pwsh = shutil.which("powershell") or shutil.which("pwsh")
    if pwsh:
        safe = raw.replace("'", "''")
        ps_cmd = (
            f"$app = Get-StartApps | Where-Object {{ $_.Name -like '*{safe}*' }} | Select-Object -First 1; "
            "if ($app) { Start-Process ('shell:AppsFolder\\' + $app.AppID) } else { exit 2 }"
        )
        try:
            r = subprocess.run(
                [pwsh, "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                timeout=6.0,
                check=False,
            )
            if r.returncode == 0:
                log.debug("Launched '%s' via PowerShell shell:AppsFolder", raw)
                return LaunchOutcome(True, f"Opened {raw}.", method="shell:AppsFolder", target=raw)
        except Exception as exc:
            log.debug("Windows UWP fallback failed: %s", exc)

    return LaunchOutcome(False, f"Could not find or launch '{raw}' on Windows.", method="windows_miss")


def _macos_app_dirs() -> list[Path]:
    return [
        Path("/Applications"),
        Path("/System/Applications"),
        Path.home() / "Applications",
    ]


def _launch_macos(app_name: str) -> LaunchOutcome:
    raw = (app_name or "").strip()
    low = raw.lower()
    if _is_url(raw) or _is_path(raw):
        target = f"https://{raw}" if low.startswith("www.") else os.path.expanduser(raw)
        try:
            subprocess.Popen(
                ["open", target],
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return LaunchOutcome(True, f"Opened {raw}.", method="open", target=target)
        except Exception as exc:
            log.debug("macOS open failed for %s: %s", target, exc)

    candidates = _expand_candidates(raw)

    # 1. Scan .app bundles
    best: Optional[tuple[int, Path]] = None
    for root in _macos_app_dirs():
        if not root.is_dir():
            continue
        try:
            bundles = list(root.glob("*.app"))
        except Exception:
            continue
        for p in bundles:
            stem = p.stem.lower()
            for idx, cand in enumerate(candidates):
                weight = max(1, 20 - idx)
                score = 0
                if stem == cand:
                    score = 100 + weight
                elif cand in stem:
                    score = 60 + weight
                if score > 0 and (best is None or score > best[0]):
                    best = (score, p)

    target_app = str(best[1]) if best is not None else raw
    try:
        subprocess.Popen(
            ["open", "-a", target_app],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log.debug("Launched '%s' via open -a %s", raw, target_app)
        return LaunchOutcome(
            True,
            f"Opened {best[1].stem if best else raw}.",
            method="open -a",
            target=target_app,
        )
    except Exception as exc:
        log.debug("macOS open -a failed for %s: %s", target_app, exc)

    # 2. Direct binary in PATH
    for cand in candidates:
        binary = shutil.which(cand)
        if binary:
            try:
                subprocess.Popen(
                    [binary],
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return LaunchOutcome(True, f"Opened {raw}.", method="path_binary", target=binary)
            except Exception as exc:
                log.debug("macOS binary launch failed for %s: %s", binary, exc)

    return LaunchOutcome(False, f"Could not find or launch '{raw}' on macOS.", method="macos_miss")


def launch_application(app_name: str) -> LaunchOutcome:
    """Launch an application natively for the current OS (`Linux`/`Windows`/`Darwin`)."""
    sys_name = platform.system()
    if sys_name == "Linux":
        return _launch_linux(app_name)
    if sys_name == "Windows":
        return _launch_windows(app_name)
    if sys_name == "Darwin":
        return _launch_macos(app_name)
    return LaunchOutcome(False, f"Unsupported OS '{sys_name}' for app launch.", method="unsupported")


__all__ = [
    "APP_ALIASES",
    "LaunchOutcome",
    "launch_application",
    "open_krunner",
    "verify_app_opened",
]
