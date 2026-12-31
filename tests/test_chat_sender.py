"""Messages: nothing goes out unless the right window and the right chat are open."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions.send_message import send_message
from core import chat_sender, keyboard
from core.platform.base import ActionResult, ActiveWindowInfo
from core.tool_host import ToolError


class ChatSenderTests(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.desk = mock.Mock()
        self.desk.send_keys.side_effect = lambda *k: self.log.append("+".join(k)) or ActionResult(True, "")
        self.desk.type_text.side_effect = lambda t: self.log.append(("type", t)) or ActionResult(True, "")
        self.desk.window_action.return_value = ActionResult(True, "")
        self.desk.capture_screen.return_value = (b"x", "image/png")
        self.desk.get_active_window.return_value = ActiveWindowInfo(title="Telegram")
        for p in (mock.patch.object(chat_sender, "get_platform_adapter", return_value=self.desk),
                  mock.patch.object(keyboard, "get_platform_adapter", return_value=self.desk),
                  mock.patch.object(keyboard.sys, "platform", "linux"), mock.patch.object(chat_sender.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def send(self, answer="yes", **p):
        with mock.patch("core.gemini.text", return_value=answer):
            return send_message({"receiver": "Aman", "message_text": "late", "platform": "tg", **p})

    def test_sends_to_the_open_chat(self):
        self.assertIn("was sent in Telegram", self.send())
        self.assertEqual(self.log, ["esc", "esc", "ctrl+f", "ctrl+a", ("type", "Aman"), "enter", ("type", "late"), "enter"])

    def test_a_draft_stops_before_enter(self):
        self.assertIn("not sent", self.send(draft="again"))
        self.assertEqual(self.log[-4:], ["enter", "ctrl+a", "backspace", ("type", "late")])

    def test_wrong_chat_wrong_window_or_no_answer(self):
        for answer, reason in (("no: Amanda", "Amanda"), ("", "could not be checked")):
            with self.assertRaisesRegex(ToolError, reason):
                self.send(answer)
        self.assertNotIn(("type", "late"), self.log)
        self.log.clear()
        self.desk.get_active_window.return_value = ActiveWindowInfo(title="Terminal")
        with self.assertRaisesRegex(ToolError, "did not come to the front"):
            self.send()
        self.assertEqual(self.log, [])

    def test_missing_program_and_names(self):
        self.desk.window_action.return_value = ActionResult(False, "")
        self.desk.launch_app.return_value = ActionResult(False, "")
        with self.assertRaisesRegex(ToolError, "could not be started"):
            self.send(platform="Signal")
        with self.assertRaises(ToolError):
            self.send(receiver="")
        self.assertEqual([chat_sender.which(p) for p in ("Whatsapp Web", "fb", "Insta", "MS Teams", "Zulip")],
                         ["whatsapp", "messenger", "instagram", "teams", "zulip"])


if __name__ == "__main__":
    unittest.main()
