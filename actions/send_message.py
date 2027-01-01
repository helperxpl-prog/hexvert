"""actions/send_message.py — A text message through WhatsApp, Telegram, Signal and others."""
from __future__ import annotations

import sys

from core import chat_sender
from core.tool_host import ToolError


def send_message(parameters: dict, player=None) -> str:
    person = str(parameters.get("receiver") or "").strip()
    message = str(parameters.get("message_text") or "").strip()
    platform = str(parameters.get("platform") or "WhatsApp").strip()
    if not person or not message:
        raise ToolError("Say who the message is for." if not person else "Say what the message should be.")
    if player:
        player.write_log(f"[message] {platform} to {person}")
    if chat_sender.which(platform) == "whatsapp" and sys.platform.startswith("linux"):
        from core.whatsapp_comms import get_whatsapp_comms
        return get_whatsapp_comms().send_message(person, message)
    return chat_sender.send(platform, person, message)


TOOL = {
    "name": "send_message",
    "description": "Sends a text message to a person or group. When the user asks for one, call it at once, without asking whether to send it. "
                   "Ask first only if it is not clear who it is for or what it should say: it cannot be taken back.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "receiver": {"type": "STRING", "description": "The name as it is saved there; 'You' for the user's own WhatsApp chat"},
            "message_text": {"type": "STRING", "description": "The message, word for word"},
            "platform": {"type": "STRING", "description": "WhatsApp, Discord, Telegram, Signal, Slack, Teams, Instagram, Messenger, ... WhatsApp if the user names none"},
        },
        "required": ["receiver", "message_text"],
    },
    "handler": send_message,
}
