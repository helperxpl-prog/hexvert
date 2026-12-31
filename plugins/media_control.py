"""
plugins/media_control.py — Cross-platform media & audio controller for Hexvert.
"""
from __future__ import annotations

import time

from core.platform import get_platform_adapter
from core.tool_host import worked

PLUGIN = {
    "name": "media_control",
    "description": (
            "What is playing (Spotify, a video in the browser, VLC, ...) and the volume: pause, skip, jump, set the "
            "volume."
        ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "command": {
                "type": "STRING",
                "description": (
            "play, pause, play-pause, next, previous, stop, forward, backward, seek, open, shuffle, loop, status, "
            "metadata, list-players, system-volume, volume-up, volume-down, mute, unmute or player-volume (one program only)"
        ),
            },
            "seconds": {
                "type": "INTEGER",
                "description": "For forward and backward (10 if left out), or the position for seek",
            },
            "value": {
                "type": "STRING",
                "description": (
            "Percent for system-volume and player-volume; on or off for shuffle; none, track or playlist for loop; an "
            "address for open"
        ),
            },
            "player": {
                "type": "STRING",
                "description": "Only if the user names a program",
            },
            "ignore_player": {
                "type": "STRING",
                "description": "A program to leave alone",
            },
            "all_players": {
                "type": "BOOLEAN",
                "description": "True for everything that plays",
            },
        },
        "required": ["command"],
    },
}

BROWSERS = ("zen", "firefox", "brave", "chromium", "chrome", "msedge", "edge", "floorp", "vivaldi")


def _control_focused_browser_tab(adapter, cmd: str, seconds: int, title: str) -> tuple[bool, str]:
    is_youtube = "youtube" in title.lower()
    time.sleep(0.12)

    if cmd in ("pause", "play", "play-pause"):
        key = "k" if is_youtube else "space"
        res = adapter.send_keys(key)
        return res.ok, f"Sent '{cmd}' directly to active tab: '{title}'."
    if cmd == "next":
        res = adapter.send_keys("shift", "n")
        return res.ok, f"Skipped to next video in '{title}'."
    if cmd == "previous":
        res = adapter.send_keys("shift", "p")
        return res.ok, f"Went to previous video in '{title}'."
    if cmd == "forward":
        steps = max(1, round(seconds / 10)) if is_youtube else max(1, round(seconds / 5))
        key = "l" if is_youtube else "right"
        for _ in range(steps):
            adapter.send_keys(key)
            time.sleep(0.05)
        return True, f"Fast-forwarded ~{seconds}s in '{title}'."
    if cmd == "backward":
        steps = max(1, round(seconds / 10)) if is_youtube else max(1, round(seconds / 5))
        key = "j" if is_youtube else "left"
        for _ in range(steps):
            adapter.send_keys(key)
            time.sleep(0.05)
        return True, f"Rewound ~{seconds}s in '{title}'."
    return False, ""


def run(parameters: dict, **kwargs) -> str:
    params = parameters or {}
    cmd = str(params.get("command", "pause")).strip().lower()
    seconds = int(params.get("seconds", 10))
    value = str(params.get("value", "")).strip()
    player = str(params.get("player", "")).strip()
    ignore_player = str(params.get("ignore_player", "")).strip()
    all_players = bool(params.get("all_players", False))

    adapter = get_platform_adapter()

    # 1. System volume controls
    if cmd in ("mute", "unmute", "toggle-mute", "mute-toggle"):
        # "Turn the volume off" twice must not turn it on again
        wanted = "toggle" if "toggle" in cmd else cmd
        state = {"0": "unmute", "off": "unmute", "false": "unmute", "toggle": "toggle"}.get(value.lower(), wanted) if cmd == "mute" else wanted
        return worked(adapter.volume_control(state))
    if cmd == "volume-up":
        return worked(adapter.volume_control("up", value or "5"))
    if cmd == "volume-down":
        return worked(adapter.volume_control("down", value or "5"))
    if cmd == "system-volume":
        if not value:
            return worked(adapter.volume_control("get"))
        return worked(adapter.volume_control("set", value))

    # 2. Active browser tab fast path
    if not all_players and (not player or player.lower() in ("browser", *BROWSERS, "youtube")):
        win = adapter.get_active_window()
        hay = f"{win.title} {win.app_name} {win.class_name}".lower()
        if any(b in hay for b in BROWSERS) or "youtube" in hay:
            if cmd in ("pause", "play", "play-pause", "next", "previous", "forward", "backward"):
                handled, msg = _control_focused_browser_tab(adapter, cmd, seconds, win.title or win.app_name)
                if handled:
                    return msg

    # 3. OS media session adapter
    res = adapter.media_control(
        cmd,
        seconds=seconds,
        value=value,
        player=player,
        ignore_player=ignore_player,
        all_players=all_players,
    )
    return worked(res)
