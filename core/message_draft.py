"""
core/message_draft.py — A message that is typed into its chat and waits for the user's yes.

The tools type it and stop before Enter. `Draft` remembers which window it is
in. After the yes it looks whether that window is still in front, brings it back
if not, and only then presses Enter. After a no it empties the message box.
"""
from __future__ import annotations

import re
import time

from core import chat_sender, keyboard
from core.platform import get_platform_adapter
from core.tool_host import ToolError

_WINDOWS = {"whatsapp": ("whatsapp", "zapzap", "whatsie"), "discord": ("discord", "vesktop")}
_COUNT = re.compile(r"\(\d+\+?\)|[•●*]")         # unread messages, shown in the title


class Draft:
    """Made right after the text was typed. ToolError if it cannot have gone into the chat."""

    def __init__(self, app: str, person: str, own_tool: bool = False) -> None:
        self.key = chat_sender.which(app)
        chat = chat_sender.CHATS.get(self.key)
        self.name = chat.name if chat else chat_sender.SITES[self.key][0] if self.key in chat_sender.SITES else app.strip().title()
        self.words = _WINDOWS.get(self.key) or (chat.window if chat else (self.key,))
        self.person = person
        # The WhatsApp and Discord tools never look at the screen, and neither does this for them.
        self.may_look = not own_tool and self.key not in _WINDOWS and bool(person)
        about, title = self._front()
        if about and not self._ours(about):
            raise ToolError(f"Another window came in front of {self.name} while typing. The message was not sent.")
        self.title = title

    @staticmethod
    def _front() -> tuple[str, str]:
        """(everything known about the window in front, its title without counters); empty where the system does not tell."""
        window = get_platform_adapter().get_active_window()
        return (f"{window.title} {window.app_name} {window.class_name}".strip().lower(),
                " ".join(_COUNT.sub(" ", window.title or "").split()))

    def _ours(self, about: str) -> bool:
        return any(word in about for word in self.words)

    def _same_chat(self, title: str) -> bool:
        return self.key == "whatsapp" or title == self.title        # WhatsApp's title never names the chat

    def _return_to_it(self) -> None:
        """The chat is in front afterwards, or ToolError."""
        about, title = self._front()
        if about and self._ours(about) and self._same_chat(title):
            return
        if self.key == "whatsapp":
            from core.whatsapp_comms import get_whatsapp_comms
            found = get_whatsapp_comms().window.focus_whatsapp_window()[0]
        else:
            found = any(get_platform_adapter().window_action("focus", target=word).ok for word in self.words)
        time.sleep(0.3)
        about, title = self._front()
        if not found or (about and not self._ours(about)):
            raise ToolError(f"{self.name} could not be brought to the front again. The message was not sent; it is still in its box.")
        if self.may_look:
            chat_sender._is_open(self.person, self.name)
        elif about and not self._same_chat(title):
            raise ToolError(f"Another chat is open in {self.name} now. The message was not sent.")

    def send(self) -> str:
        self._return_to_it()
        keyboard.press("enter")
        return f"The message to {self.person or 'the open chat'} was sent in {self.name}."

    def discard(self) -> str:
        try:
            self._return_to_it()
            empty_box()
        except ToolError:
            return f"Nothing was sent. The text may still be in the message box of {self.name}."
        return "Nothing was sent, and the text was taken out of the message box again."


def must_be_in_front(app: str) -> None:
    """ToolError if keys would go into another program now, such as a game that did not give up the front."""
    window = get_platform_adapter().get_active_window()
    about = f"{window.title} {window.app_name} {window.class_name}".strip().lower()
    if about and not any(word in about for word in _WINDOWS[app]):
        raise ToolError(f"{app.title()} did not come to the front, so nothing was typed or sent.")


def empty_box() -> None:
    """Take out what is in the message box that has the cursor."""
    keyboard.shortcut("ctrl+a")
    keyboard.press("backspace")
    time.sleep(0.1)
