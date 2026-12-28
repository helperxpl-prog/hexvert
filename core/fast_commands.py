"""
core/fast_commands.py — Zero-Latency, Zero-Quota Local Shortcut Interceptor.

Handles deterministic commands locally BEFORE calling the LLM:
  - Volume up / down / mute / unmute
  - Brightness up / down
  - Lock screen
  - Media play / pause / next / previous
  - Opening known apps via `core/os_launcher.py`
  - Titan chassis switching (voice or `/titan <id>`)

Every handler fails softly and returns a structured `FastCommandResult`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger("bt7274.fast_commands")


@dataclass(frozen=True)
class FastCommandResult:
    matched: bool
    handled: bool
    kind: str = ""
    reply: str = ""
    payload: str = ""


_KNOWN_APPS: frozenset[str] = frozenset({
    "spotify", "firefox", "chrome", "google chrome", "chromium", "vscode", "vs code",
    "code", "discord", "vesktop", "steam", "terminal", "konsole", "alacritty",
    "kitty", "obsidian", "calculator", "files", "file explorer", "dolphin",
    "explorer", "finder", "notepad", "kate", "settings", "krunner",
})

_OPEN_APP_RE = re.compile(r"^\s*(?:please\s+)?(?:open|launch)\s+(?:the\s+)?([a-z0-9 .\-_+]+?)\s*$", re.I)
_VOL_UP_RE = re.compile(r"^\s*(?:turn\s+)?volume\s+up\s*$|^\s*louder\s*$", re.I)
_VOL_DOWN_RE = re.compile(r"^\s*(?:turn\s+)?volume\s+down\s*$|^\s*quieter\s*$", re.I)
_MUTE_RE = re.compile(r"^\s*(?:mute(?:\s+audio|\s+sound|\s+volume)?)\s*$", re.I)
_UNMUTE_RE = re.compile(r"^\s*(?:unmute(?:\s+audio|\s+sound|\s+volume)?)\s*$", re.I)
_BRIGHT_UP_RE = re.compile(r"^\s*brightness\s+up\s*$|^\s*brighter\s*$", re.I)
_BRIGHT_DOWN_RE = re.compile(r"^\s*brightness\s+down\s*$|^\s*dimmer\s*$", re.I)
_LOCK_RE = re.compile(r"^\s*lock\s+(?:the\s+)?(?:screen|pc|laptop|computer)\s*$", re.I)
_MEDIA_PLAY_PAUSE_RE = re.compile(r"^\s*(?:play|pause|toggle)\s+(?:music|media|song|playback|spotify)\s*$", re.I)
_MEDIA_NEXT_RE = re.compile(r"^\s*(?:next\s+(?:song|track)|skip\s+(?:song|track))\s*$", re.I)
_MEDIA_PREV_RE = re.compile(r"^\s*(?:previous\s+(?:song|track)|last\s+(?:song|track)|prev\s+track)\s*$", re.I)


def match_fast_command(text: str) -> Optional[tuple[str, str]]:
    """Pure matcher returning `(kind, arg)` for deterministic local shortcuts, else None."""
    raw = str(text or "").strip()
    if not raw or len(raw.split()) > 6:
        return None

    # Titan chassis switch check (delegates parser when present)
    try:
        from core.titan_modes import parse_titan_switch
        tid = parse_titan_switch(raw)
        if tid is not None:
            return ("titan_switch", tid)
    except Exception:
        pass

    if _VOL_UP_RE.match(raw):
        return ("volume_up", "")
    if _VOL_DOWN_RE.match(raw):
        return ("volume_down", "")
    if _MUTE_RE.match(raw):
        return ("mute", "")
    if _UNMUTE_RE.match(raw):
        return ("unmute", "")
    if _BRIGHT_UP_RE.match(raw):
        return ("brightness_up", "")
    if _BRIGHT_DOWN_RE.match(raw):
        return ("brightness_down", "")
    if _LOCK_RE.match(raw):
        return ("lock_screen", "")
    if _MEDIA_PLAY_PAUSE_RE.match(raw):
        return ("media_play_pause", "")
    if _MEDIA_NEXT_RE.match(raw):
        return ("media_next", "")
    if _MEDIA_PREV_RE.match(raw):
        return ("media_prev", "")

    m = _OPEN_APP_RE.match(raw)
    if m:
        target = m.group(1).strip().lower()
        if target in _KNOWN_APPS:
            return ("open_app", target)
    return None


def try_execute_fast_command(
    text: str,
    *,
    platform_adapter: object = None,
    media_controller: object = None,
    launcher_fn: Optional[Callable[[str], object]] = None,
    on_titan_switch: Optional[Callable[[str], str]] = None,
) -> FastCommandResult:
    """Execute deterministic local shortcut with zero LLM round-trip."""
    matched = match_fast_command(text)
    if matched is None:
        return FastCommandResult(False, False)

    kind, arg = matched
    log.debug("Fast command matched: kind=%s arg=%r", kind, arg)

    try:
        if kind == "titan_switch":
            if on_titan_switch is not None:
                reply = str(on_titan_switch(arg) or "")
                return FastCommandResult(True, True, kind, reply, arg)
            return FastCommandResult(True, False, kind, "", arg)

        if kind == "open_app":
            if launcher_fn is None:
                from core.os_launcher import launch_application
                launcher_fn = launch_application
            res = launcher_fn(arg)
            ok = bool(getattr(res, "ok", res))
            msg = str(getattr(res, "message", f"Opened {arg}." if ok else f"Could not open {arg}."))
            return FastCommandResult(True, ok, kind, msg, arg)

        if kind in ("media_play_pause", "media_next", "media_prev"):
            mc = media_controller
            if mc is None:
                from core.media_controller import get_media_controller
                mc = get_media_controller()
            if kind == "media_play_pause":
                mc.play_pause()
                return FastCommandResult(True, True, kind, "Toggled playback.")
            if kind == "media_next":
                mc.next_track()
                return FastCommandResult(True, True, kind, "Skipped track.")
            mc.previous_track()
            return FastCommandResult(True, True, kind, "Previous track.")

        adapter = platform_adapter
        if adapter is None:
            from core.platform import get_platform_adapter
            adapter = get_platform_adapter()

        if kind == "volume_up":
            r = adapter.adjust_volume(10)
            return FastCommandResult(True, bool(r.ok), kind, r.message)
        if kind == "volume_down":
            r = adapter.adjust_volume(-10)
            return FastCommandResult(True, bool(r.ok), kind, r.message)
        if kind == "mute":
            r = adapter.set_mute(True)
            return FastCommandResult(True, bool(r.ok), kind, r.message)
        if kind == "unmute":
            r = adapter.set_mute(False)
            return FastCommandResult(True, bool(r.ok), kind, r.message)
        if kind == "brightness_up":
            r = adapter.adjust_brightness(10)
            return FastCommandResult(True, bool(r.ok), kind, r.message)
        if kind == "brightness_down":
            r = adapter.adjust_brightness(-10)
            return FastCommandResult(True, bool(r.ok), kind, r.message)
        if kind == "lock_screen":
            r = adapter.lock_screen()
            return FastCommandResult(True, bool(r.ok), kind, r.message)
    except Exception as exc:
        log.debug("Fast command %s failed softly: %s", kind, exc)
        return FastCommandResult(True, False, kind, f"Could not run {kind.replace('_', ' ')}.")

    return FastCommandResult(False, False)


__all__ = [
    "FastCommandResult",
    "match_fast_command",
    "try_execute_fast_command",
]
