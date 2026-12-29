"""
core/notif_watch.py — Remembers desktop notifications for "what did I miss?".

Off until the user turns it on. Linux only: `busctl` prints the notifications
that apps send to the desktop. They stay in memory, are never written to disk,
and reach the AI only when the user asks what they missed.
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import threading
from typing import Optional

from core.notif_radar import get_notification_radar

log = logging.getLogger("hexvert.notif_watch")

_proc: Optional[subprocess.Popen] = None
_lock = threading.Lock()


def supported() -> bool:
    return sys.platform.startswith("linux") and shutil.which("busctl") is not None


def parse(line: str) -> Optional[tuple[str, str, str, str]]:
    """(app, title, body, priority) from one line of busctl JSON."""
    try:
        msg = json.loads(line)
        if msg.get("type") != "method_call" or msg.get("member") != "Notify":
            return None
        app, _replaces, _icon, title, body, _actions, hints, _timeout = msg["payload"]["data"]
        urgency = (hints.get("urgency") or {}).get("data", 1) if isinstance(hints, dict) else 1
        return str(app), str(title), str(body), {0: "low", 2: "high"}.get(urgency, "normal")
    except Exception:
        return None


def _read(proc: subprocess.Popen) -> None:
    for line in proc.stdout:
        got = parse(line)
        if got and not got[0].lower().startswith("hexvert"):
            get_notification_radar().ingest(got[0], got[1], got[2], priority=got[3])


def set_enabled(on: bool) -> bool:
    """Start or stop listening. Returns whether it is listening now."""
    global _proc
    with _lock:
        if _proc is not None and (not on or _proc.poll() is not None):
            _proc.terminate()
            try:
                _proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                _proc.kill()
            _proc = None
        if on and _proc is None and supported():
            try:
                _proc = subprocess.Popen(
                    ["busctl", "--user", "--json=short", "monitor", "--match",
                     "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True,
                    errors="replace")
            except OSError as exc:
                log.warning("Cannot watch notifications: %s", exc)
                return False
            threading.Thread(target=_read, args=(_proc,), daemon=True, name="hexvert-notifications").start()
        return _proc is not None


def listening() -> bool:
    return _proc is not None and _proc.poll() is None


__all__ = ["listening", "parse", "set_enabled", "supported"]
