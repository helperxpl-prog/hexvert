"""
core/chat_sender.py — Sending a message through a chat program, the way a person would.

Open the program, look up the person, check that the right chat is open, type,
press Enter. The check matters, because nobody is asked before it goes out: nothing
is sent when another window came to the front or when a different chat is open.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from core import keyboard
from core.platform import get_platform_adapter
from core.tool_host import ToolError


@dataclass(frozen=True)
class Chat:
    name: str
    find: str                   # keys that open the search for people
    window: tuple[str, ...]     # words in the title or class of its window
    before: tuple[str, ...] = ()    # keys that bring it to its list of chats
    site: str = ""              # used in the browser when there is no program


CHATS = {
    "whatsapp": Chat("WhatsApp", "ctrl+f", ("whatsapp",), ("esc",), "https://web.whatsapp.com/"),
    "telegram": Chat("Telegram", "ctrl+f", ("telegram",), ("esc", "esc"), "https://web.telegram.org/"),
    "signal": Chat("Signal", "ctrl+f", ("signal",), ("esc",)),
    "discord": Chat("Discord", "ctrl+k", ("discord", "vesktop"), ("esc",), "https://discord.com/channels/@me"),
    "slack": Chat("Slack", "ctrl+k", ("slack",), ("esc",), "https://app.slack.com/client"),
    "teams": Chat("Microsoft Teams", "ctrl+e", ("teams",), ("esc",), "https://teams.microsoft.com/"),
    "element": Chat("Element", "ctrl+k", ("element",), ("esc",), "https://app.element.io/"),
}
_SHORT = {"wa": "whatsapp", "wp": "whatsapp", "wapp": "whatsapp", "tg": "telegram", "ig": "instagram", "insta": "instagram",
          "fb": "messenger", "facebook": "messenger", "facebook messenger": "messenger", "microsoft teams": "teams",
          "vesktop": "discord", "dc": "discord"}
_WINDOWS = {"whatsapp": ("whatsapp", "zapzap", "whatsie"), "discord": ("discord", "vesktop")}
# In the browser: where a new message starts.
SITES = {"instagram": ("Instagram", "https://www.instagram.com/direct/new/"),
         "messenger": ("Messenger", "https://www.messenger.com/new")}


def which(platform: str) -> str:
    words = " ".join(str(platform or "whatsapp").lower().split())
    words = _SHORT.get(words, words)
    return next((key for key in (*CHATS, *SITES) if key in words), words)


def _in_front(words: tuple[str, ...]) -> bool:
    window = get_platform_adapter().get_active_window()
    about = f"{window.title} {window.app_name} {window.class_name}".lower()
    return any(word in about for word in words)


def must_be_in_front(app: str) -> None:
    """For the WhatsApp and Discord tools: ToolError if keys would go into another program now, such as a game."""
    window = get_platform_adapter().get_active_window()
    about = f"{window.title} {window.app_name} {window.class_name}".strip().lower()
    if about and not any(word in about for word in _WINDOWS[app]):
        raise ToolError(f"{app.title()} is not in front, so the message was not sent.")


def _bring_up(chat: Chat) -> None:
    """Put its window in front, starting it if needed. ToolError if it does not come."""
    desk = get_platform_adapter()
    for word in chat.window:
        if desk.window_action("focus", target=word).ok:
            break
    else:
        if not desk.launch_app(chat.name).ok and not (chat.site and desk.open_url(chat.site).ok):
            raise ToolError(f"{chat.name} is not open and could not be started. Nothing was sent.")
    for _ in range(40):
        if _in_front(chat.window):
            time.sleep(0.4)
            return
        time.sleep(0.5)
    raise ToolError(f"The {chat.name} window did not come to the front. Nothing was sent.")


def _is_open(person: str, app: str) -> bool:
    """Look at the screen: is the chat with this person the open one?"""
    from google.genai import types

    from core import gemini
    data, kind = get_platform_adapter().capture_screen("fullscreen")
    answer = gemini.text(
        [types.Part.from_bytes(data=data, mime_type=kind),
         f"In {app} on this screenshot, whose conversation is open (the name at its top), and is its message box visible? "
         f"Answer 'yes' if it is the conversation with {person}, otherwise 'no: ' and the name you see."],
        tier=gemini.FAST, timeout_ms=20_000)
    if not answer:
        raise ToolError("The open chat could not be checked, so nothing was sent. Try again in a minute.")
    if answer.strip().lower().startswith("yes"):
        return True
    raise ToolError(f"The chat with {person} did not open in {app} ({answer.strip()[:80]}). Nothing was sent. "
                    "Ask the user for the name exactly as it is saved there.")


def _click(description: str) -> None:
    from actions.computer_control import computer_control
    computer_control({"action": "screen_click", "description": description})
    time.sleep(0.6)


def _through_program(chat: Chat, person: str) -> None:
    _bring_up(chat)
    for key in chat.before:
        keyboard.press(key)
        time.sleep(0.15)
    keyboard.shortcut(chat.find)
    time.sleep(0.4)
    keyboard.shortcut("ctrl+a")
    keyboard.type_text(person)
    time.sleep(1.2)
    keyboard.press("enter")
    time.sleep(1.0)


def _through_site(name: str, address: str, person: str) -> None:
    if not get_platform_adapter().open_url(address).ok:
        raise ToolError(f"{name} could not be opened in the browser. Nothing was sent.")
    for _ in range(20):
        time.sleep(1)
        if _in_front((name.lower(),)):
            break
    else:
        raise ToolError(f"{name} did not open in the browser; the user may have to sign in. Nothing was sent.")
    time.sleep(1.5)
    _click("the field for the name of the person to write to (search, or 'To:')")
    keyboard.type_text(person)
    time.sleep(2)
    _click(f"the search result for {person}")
    if name == "Instagram":
        _click("the button that opens the chat (Chat or Next)")
    time.sleep(1.5)
    _click("the box for writing a message")


def send(platform: str, person: str, message: str) -> str:
    """Send it, or raise ToolError with the reason."""
    key = which(platform)
    if key in SITES:
        name, address = SITES[key]
        words = (name.lower(),)
        _through_site(name, address, person)
    else:
        chat = CHATS.get(key) or Chat(platform.strip().title(), "ctrl+f", (key,), ("esc",))
        name, words = chat.name, chat.window
        _through_program(chat, person)
    _is_open(person, name)
    if not _in_front(words):
        raise ToolError(f"Another window came in front of {name}. Nothing was sent.")
    keyboard.type_text(" ".join(message.split("\n")) if "\n" in message else message)
    time.sleep(0.2)
    if not _in_front(words):
        raise ToolError(f"Another window came in front of {name} while typing. The message was not sent.")
    keyboard.press("enter")
    return f"The message to {person} was sent in {name}."
