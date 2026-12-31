"""
vesktop_reader.py - Vesktop (Discord) Send-Only & Reply plugin for Hexvert.

Strictly Send & Reply only: reading chats is disabled for privacy and operational security.
Voice Chat (VC) audio piping is omitted per user directive.

Flow: focus window -> [Ctrl+K Quick Switcher -> type target -> Enter] -> type message -> Enter.
If no `target` is given, the message is sent directly into whichever chat is currently open.
"""
from __future__ import annotations

import logging

from plugins._comms_core import AbortedError, CommsError, CommsEngine, get_engine
from core.message_draft import must_be_in_front
from core.tool_host import ToolError

log = logging.getLogger("hexvert.vesktop")

PLUGIN = {
    "name": "vesktop_send_message",
    "description": (
        "Send a Discord message through the Vesktop app, optionally to a specific "
        "channel or user chosen via the Quick Switcher, or reply to the currently active chat. "
        "Strictly send and reply only: reading chats is disabled for user privacy."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "target": {
                "type": "STRING",
                "description": (
                    "Channel or user to open first (Quick Switcher search text). "
                    "Leave empty to send directly to the currently open chat."
                ),
            },
            "message": {
                "type": "STRING",
                "description": "The message text to send.",
            },
            "action": {
                "type": "STRING",
                "description": (
                    "'send' (default) sends the message. 'search' only opens the Quick "
                    "Switcher and types the target name, without selecting or sending."
                ),
            },
        },
        "required": [],
    },
    "behavior": "NON_BLOCKING",
}

WINDOW_CLASSES = ("vesktop",)
WINDOW_NAMES = ("Vesktop", "Discord")

SEARCH_SHORTCUT = "ctrl+k"
RESET_WITH_ESC = True

FOCUS_SETTLE = 0.5
AFTER_SWITCHER_OPEN = (0.55, 0.85)
SWITCHER_RESULT_WAIT = (1.4, 2.0)
AFTER_SWITCH = (0.8, 1.1)

_SEND_ACTIONS = {"send", "message", "msg", "text", "dm", "reply", "respond"}
_SEARCH_ACTIONS = {"search", "find", "lookup"}
_READ_ACTIONS = {"read", "fetch", "check", "get"}


def _send(engine: CommsEngine, target: str, message: str,
          shortcut: str, search_only: bool = False, draft: str = "") -> None:
    with engine.session():
        engine.focus_window(WINDOW_NAMES, WINDOW_CLASSES, settle=FOCUS_SETTLE)
        must_be_in_front("discord")
        engine.pause(0.15, 0.30)

        if target:
            if RESET_WITH_ESC:
                engine.press_keys("esc")
                engine.pause(0.20, 0.35)
            engine.press_keys(shortcut)                # Quick Switcher
            engine.pause(*AFTER_SWITCHER_OPEN)
            engine.clear_field()
            engine.pause(0.10, 0.20)
            engine.human_type(target, pace=1.2)
            if search_only:
                return                                 # leave the switcher open on screen
            engine.pause(*SWITCHER_RESULT_WAIT)
            engine.press_enter()
            engine.pause(*AFTER_SWITCH)

        if draft == "again":
            engine.clear_field()
        engine.human_type(message)
        if draft:
            return                                     # typed; Enter waits for the user's yes
        engine.pause(0.25, 0.55)
        engine.press_enter()


def execute(action="send", target="", message="", **kwargs) -> str:
    """Core logic. Always returns a status string; never raises."""
    action = (action or "send").strip().lower()

    if action in _READ_ACTIONS:
        return "Discord chat reading is disabled for your privacy. I am authorized only to send messages or reply."

    search_only = action in _SEARCH_ACTIONS
    if not search_only and action not in _SEND_ACTIONS:
        raise ToolError(f"Vesktop plugin is send-only; unsupported action '{action}'.")

    target = " ".join(
        str(target or kwargs.get("channel") or kwargs.get("user")
            or kwargs.get("contact") or kwargs.get("to") or "").split()
    )
    message = str(message or kwargs.get("text") or kwargs.get("body") or "").strip()
    shortcut = str(kwargs.get("search_shortcut") or SEARCH_SHORTCUT)
    draft = str(kwargs.get("draft") or "")

    if search_only and not target:
        raise ToolError("Vesktop: no target specified to search for.")
    if not search_only and not message:
        raise ToolError("Vesktop: no message specified to send.")

    try:
        _send(get_engine(), target, message, shortcut, search_only, draft)
        if search_only:
            return f"Typed '{target}' into the Vesktop Quick Switcher."
        where = target if target else "the currently open chat"
        return f"The message to {where} is typed, not sent." if draft else f"Message dispatched to {where} on Vesktop."
    except AbortedError:
        raise ToolError("Sending on Vesktop was stopped.")
    except CommsError as exc:
        log.error("Vesktop send failed: %s", exc)
        raise ToolError(f"Vesktop send failed: {exc}") from exc
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - plugin boundary, must not crash assistant
        log.exception("Unexpected Vesktop plugin error")
        raise ToolError(f"Vesktop plugin error: {exc}") from exc


def run(parameters, player=None, session_memory=None) -> str:
    """Entrypoint called by core/tool_host.py."""
    params = {str(k): v for k, v in (parameters or {}).items()}
    return execute(**params)
