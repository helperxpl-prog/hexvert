"""
core/action_gate.py — The one checkpoint every AI tool call passes through.

main.py asks `check()` before it runs a tool the model requested:

  - messages to other people are typed into the chat at once, but Enter is pressed only
    after the user has said yes, aloud or with the button; switching WiFi off waits for the button;
  - while a confirmation or a typed terminal command is waiting for the user,
    the model may not move the mouse or press keys, or it could answer for them;
  - the model may not press Enter inside a terminal. `terminal_agent` types
    commands there and leaves Enter to the user.

Tools that run code (code_helper, dev_agent, desktop_control tasks) call
`core.confirm.request` themselves, because only they know what will run.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from core import confirm
from core.message_draft import Draft
from core.tool_host import WAITING, Outcome, ToolError
from core.permissions import RiskLevel, classify_action_risk

# Tools that simulate the user's mouse or keyboard.
_INPUT_TOOLS = {"computer_control", "computer_settings", "type_into_active_app"}

_MESSAGE_TOOLS = {"send_message", "whatsapp_send_message", "vesktop_send_message", "vesktop_messenger"}

# Actions of those tools that cannot answer a prompt or submit a command.
_PASSIVE_ACTIONS = {
    "screenshot", "wait", "copy", "screen_find", "random_data", "user_data",
    "volume_set", "volume_up", "volume_down", "mute", "unmute", "toggle_mute",
    "brightness_up", "brightness_down",
}

_ENTER_KEY = re.compile(r"(?i)(?:^|[\s+,_-])(?:enter|return|\\n|\\r|ctrl\+[mj])(?:$|[\s+,_-])")


def _text(args: dict, *keys: str) -> str:
    return next((str(args[k]).strip() for k in keys if args.get(k)), "")


def _truthy(value) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes")


def _message_request(name: str, args: dict) -> Optional[tuple[str, str]]:
    """(title, detail) when this call would send a message, else None."""
    action = _text(args, "action").lower()
    if name == "send_message":
        app, who, body = _text(args, "platform") or "WhatsApp", _text(args, "receiver"), _text(args, "message_text")
    elif name == "whatsapp_send_message":
        if action in ("open", "launch", "locate", "find", "search"):
            return None
        app, who, body = "WhatsApp", _text(args, "contact"), _text(args, "message")
    elif name == "vesktop_send_message":
        if action == "search":
            return None
        app, who, body = "Discord", _text(args, "target"), _text(args, "message")
    elif name == "vesktop_messenger":
        if "auto_send" in args and not args["auto_send"]:
            return None
        app, who, body = "Discord", _text(args, "recipient"), _text(args, "message")
    else:
        return None
    if not body:
        return None          # the tool itself asks for the missing text
    return f"Send this {app} message to {who or 'the open chat'}", body


def _presses_enter(name: str, args: dict) -> bool:
    if name == "type_into_active_app":
        return _truthy(args.get("allow_execute"))
    if _truthy(args.get("press_enter")):
        return True
    action = _text(args, "action").lower().replace(" ", "_")
    if action in ("enter", "press_enter"):
        return True
    if action == "press" and not args.get("key"):
        return True          # computer_control presses Enter by default
    keys = args.get("keys")
    chord = "+".join(map(str, keys)) if isinstance(keys, (list, tuple)) else str(keys or "")
    if any(_ENTER_KEY.search(str(v)) for v in (chord, args.get("key") or "")):
        return True
    if action == "press_key" and _ENTER_KEY.search(str(args.get("value") or "")):
        return True
    return any("\n" in str(args.get(k) or "") or "\r" in str(args.get(k) or "") for k in ("text", "value"))


def _terminal_focused() -> bool:
    try:
        from core.context_router import is_terminal_window
        from core.platform import get_platform_adapter
        return is_terminal_window(get_platform_adapter().get_active_window())
    except Exception:
        return False


def _terminal_waiting() -> bool:
    try:
        from core.terminal_agent import get_terminal_agent
        return get_terminal_agent().snapshot().phase == "AWAITING ENTER"
    except Exception:
        return False


def _app_of(name: str, args: dict) -> str:
    return {"send_message": _text(args, "platform") or "WhatsApp", "whatsapp_send_message": "WhatsApp"}.get(name, "Discord")


def _type_and_ask(name: str, args: dict, title: str, text: str, draft: Callable[[bool], str]) -> str | Outcome:
    """Type the message, leave Enter alone, and have the user asked aloud."""
    before = confirm.current()
    again = bool(before and before.spoken and before.title == title)      # the box may still hold the last version
    if before and before.open:
        if not before.spoken:
            raise ToolError(f"Nothing was done: the user still has to answer '{before.title}' on screen.")
        if not again:
            return Outcome(WAITING, f"Nothing was typed yet: '{before.title}' still waits for the user's yes or no. Get that answer "
                                    "first, pass it on with confirm_message, and then call this again.")
        if before.detail == text:
            return confirm.waiting_text(title, text)
    if before:
        confirm.withdraw()
    draft(again)
    person = _text(args, "receiver", "contact", "target", "recipient")
    typed = Draft(_app_of(name, args), person, own_tool=name != "send_message")
    return confirm.request(key=name, title=title, detail=text, run=typed.send, refuse=typed.discard, spoken=True)


def check(name: str, args: dict, run: Callable[[], str], draft: Optional[Callable[[bool], str]] = None) -> str | Outcome | None:
    """None when the call may run now, else the text for the model while the user decides.

    Raises ToolError when the call is not allowed at this moment.

    `run` performs the call; it is kept and used only if the user confirms.
    `draft` does everything but send a message; with True it empties the message box first."""
    args = args or {}
    message = _message_request(name, args)
    is_input = (name in _INPUT_TOOLS
                and _text(args, "action").lower() not in _PASSIVE_ACTIONS)

    if is_input or message:
        if is_input and confirm.pending_title():
            raise ToolError("A confirmation is waiting on screen and only the user can answer it. "
                    "Ask them for their answer. Do not use the mouse or keyboard until then.")
        if _terminal_waiting():
            raise ToolError("A typed command is waiting in the terminal and only the user can press Enter. "
                    "Ask them to approve or dismiss it first.")

    if is_input and _presses_enter(name, args) and _terminal_focused():
        raise ToolError("Not done: a terminal is focused, and only the user may press Enter there. "
                "Use terminal_agent to type the command and let them approve it.")

    if message:
        if draft is None:
            raise ToolError("Messages cannot be sent from here. Use send_message.")
        return _type_and_ask(name, args, *message, draft)

    if name == "arduino_compile_and_upload" and _truthy(args.get("upload")):
        return confirm.request(key=name, title=f"Upload to the board on {_text(args, 'port') or 'the serial port'}",
                               detail=_text(args, "code")[:1500], run=run)

    if (name == "desktop_suite" and _text(args, "action").lower() == "wifi"
            and _text(args, "target").lower() not in ("on", "enable", "status")):
        return confirm.request(
            key="wifi", title="Switch WiFi off",
            detail="Hexvert loses its connection and cannot switch it back on by voice.", run=run)

    # A plugin whose name says it is destructive (delete_file, shutdown, …).
    if name not in _MESSAGE_TOOLS and classify_action_risk(name) is RiskLevel.DESTRUCTIVE:
        return confirm.request(key=name, title=f"Allow {name}", detail=str(args)[:600], run=run)
    return None
