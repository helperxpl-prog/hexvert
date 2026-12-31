"""
plugins/vesktop_messenger.py — Cross-platform Discord/Vesktop messenger plugin.
"""
from __future__ import annotations

import json
import time

from core.message_draft import must_be_in_front
from core.paths import get_user_config_dir
from core.platform import get_platform_adapter
from core.tool_host import ToolError, worked

PLUGIN = {
    "name": "vesktop_messenger",
    "description": (
        "Focuses or launches Discord/Vesktop across Linux and Windows, navigates to a friend's "
        "DM or channel via Quick Switcher (or types into the active chat), and sends or drafts a message."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "recipient": {
                "type": "STRING",
                "description": (
                    "Friend's username, display name, or channel name (e.g., '@user' or '#general'). "
                    "Leave empty or set to 'current' if the chat is already open."
                ),
            },
            "message": {
                "type": "STRING",
                "description": "The exact message text to type into Discord/Vesktop.",
            },
            "auto_send": {
                "type": "BOOLEAN",
                "description": "True to press Enter and send immediately; False to leave staged.",
            },
        },
        "required": ["message"],
    },
}


def _nicknames() -> dict[str, str]:
    """The user's own short names for friends, from discord_nicknames.json in the settings folder: {"sam": "@sam_plays"}."""
    try:
        names = json.loads((get_user_config_dir() / "discord_nicknames.json").read_text(encoding="utf-8"))
        return {str(short).strip().lower(): str(name).strip() for short, name in names.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def _ensure_discord_focused(adapter) -> tuple[bool, str]:
    res = adapter.window_action("focus", target="discord")
    if res.ok:
        return True, res.message
    launch_res = adapter.launch_app("discord")
    if not launch_res.ok:
        return False, launch_res.message
    for _ in range(16):
        time.sleep(0.5)
        f_res = adapter.window_action("focus", target="discord")
        if f_res.ok:
            return True, f_res.message
    return False, "Launched Discord/Vesktop, but window did not appear in time."


def run(parameters: dict, **kwargs) -> str:
    params = parameters or {}
    raw_recipient = str(params.get("recipient", "")).strip()
    message = str(params.get("message", "")).strip()
    draft = str(params.get("draft") or "")          # typed but not sent; set by the app
    auto_send = bool(params.get("auto_send", True)) and not draft

    if not message:
        raise ToolError("No message content provided.")

    adapter = get_platform_adapter()
    try:
        ok, info = _ensure_discord_focused(adapter)
        if not ok:
            raise ToolError(info)
        time.sleep(0.15)
        must_be_in_front("discord")

        worked(adapter.send_keys("escape"))
        time.sleep(0.12)

        use_quick_switcher = raw_recipient and raw_recipient.lower() not in ("current", "here", "this", "active")
        if use_quick_switcher:
            target = _nicknames().get(raw_recipient.lower()) or raw_recipient
            if not target.startswith(("@", "#", "!")):
                target = f"@{target}"
            worked(adapter.send_keys("ctrl", "k"))
            time.sleep(0.25)
            worked(adapter.send_keys("ctrl", "a"))
            worked(adapter.send_keys("backspace"))
            time.sleep(0.08)
            worked(adapter.type_text(target))
            time.sleep(0.30)
            worked(adapter.send_keys("enter"))
            time.sleep(0.35)

        must_be_in_front("discord")
        if draft == "again":
            worked(adapter.send_keys("ctrl", "a"))
            worked(adapter.send_keys("backspace"))
        worked(adapter.type_text(message))
        if auto_send:
            time.sleep(0.10)
            worked(adapter.send_keys("enter"))
            return f"Sent to {raw_recipient or 'active chat'} on Discord/Vesktop."
        return f"Staged message for {raw_recipient or 'active chat'} in Discord/Vesktop."
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"Discord/Vesktop comms error: {exc}") from exc
