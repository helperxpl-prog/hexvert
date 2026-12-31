"""actions/send_message.py — A text message through WhatsApp, Telegram, Signal and others. It is typed at once and sent after the user's yes."""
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
    draft = str(parameters.get("draft") or "")          # set by the app, never by the model
    if player:
        player.write_log(f"[message] {platform} to {person}")
    if chat_sender.which(platform) == "whatsapp" and sys.platform.startswith("linux"):
        from core.whatsapp_comms import get_whatsapp_comms
        return get_whatsapp_comms().send_message(person, message, draft=draft)
    return chat_sender.send(platform, person, message, draft)


TOOL = {
    "name": "send_message",
    "description": "Writes a text message to a person or group. Call it at once, without asking or announcing anything first: it opens "
                   "the chat and types the text. Then you ask the user aloud, and confirm_message sends it.",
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
