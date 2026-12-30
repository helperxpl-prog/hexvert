"""
sleep_mode.py - Low-Power Sleep / Standby Mode plugin for Hexvert.
Triggered ONLY when the user explicitly asks Hexvert to enter standby or sleep.
"""
from __future__ import annotations
import threading

PLUGIN = {
    "name": "sleep_mode",
    "description": (
            "Puts Hexvert itself on standby when the user tells it to stand by or go to sleep. Then say only: standby "
            "mode active. Not for pausing music, and not for quitting."
        ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "reason": {
                "type": "STRING",
                "description": "Optional",
            },
        },
        "required": [],
    },
}

def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    reason = params.get("reason", "user request")
    handler = None
    if player:
        if hasattr(player, "enter_sleep_mode") and callable(player.enter_sleep_mode):
            handler = player.enter_sleep_mode
        elif hasattr(player, "_win") and hasattr(player._win, "enter_sleep_mode") and callable(player._win.enter_sleep_mode):
            handler = player._win.enter_sleep_mode
        elif hasattr(player, "set_sleep_mode") and callable(player.set_sleep_mode):
            handler = lambda **kw: player.set_sleep_mode(True)

    if handler:
        threading.Thread(
            target=handler,
            kwargs={"reason": reason, "from_voice_tool": True},
            daemon=True,
            name="hexvert-enter-sleep"
        ).start()
    return "standby mode active"
