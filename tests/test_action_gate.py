"""Risky AI tool calls must wait for the user; the model cannot approve them itself."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core.tool_host import ToolError
from core import action_gate, confirm, message_draft
from core.platform.base import ActionResult, ActiveWindowInfo
from core.spoken_answer import yes_or_no
from core.terminal_agent import classify_command


class ReadOnlyClassifierTests(unittest.TestCase):
    def test_commands_that_change_things_are_never_silent(self):
        for cmd in (
            "env rm notes.txt", "env python3 cleanup.py", "env", "python3 -v cleanup.py",
            "node -v x.js", "git branch -D main", "git branch new", "git remote remove origin",
            "git -c core.pager=x log", "git diff --output=f", "git config --unset user.name",
            "sort -o a b", "sort -oa b", "sort --output=a b", "sort -ro a b", "uniq a b",
            "hostname newname", "hostnamectl set-hostname x", "timedatectl set-time 1",
            "ip link set eth0 down", "ip addr flush dev eth0", "ifconfig eth0 down",
            "journalctl --vacuum-size=1M", "journalctl --rotate", "find . -fprintf out x",
            "find . -delete", "sed -n '1w out' in", "rg --pre ./x foo", "ss -K dst 1.2.3.4",
            "systemctl --user stop status", "brew services stop x",
            "cat ~/.config/hexvert/api_keys.json", "cat ~/.ssh/id_ed25519", "cat /proc/self/environ",
            "printenv", "printenv GEMINI_API_KEY",
        ):
            self.assertFalse(classify_command(cmd).readonly_safe, cmd)

    def test_ordinary_diagnostics_still_run(self):
        for cmd in (
            "ls -la", "ps aux | grep python", "systemctl --user status pipewire", "git status",
            "git log --oneline -5", "git branch -a", "git remote -v", "git config --get user.name",
            "journalctl -u foo -n 20", "journalctl --user -xe", "ip addr", "ip addr show", "ip route",
            "hostname", "hostnamectl", "sort a", "sort -r a", "uniq -c", "python3 --version",
            "pacman -Qi bash", "dpkg -L bash", "docker ps -a", "pip list", "find . -name x",
            "printenv PATH", "df -h", "rg foo",
        ):
            self.assertTrue(classify_command(cmd).readonly_safe, cmd)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.shown, self.done, self.ran = [], [], []
        confirm._question = None
        confirm.bind(show=lambda t, d: self.shown.append((t, d)), hide=lambda: None,
                     done=lambda t, r: self.done.append((t, r)))
        self.addCleanup(confirm.bind, None, None)
        self.addCleanup(setattr, confirm, "_question", None)
        for target, value in (("_terminal_focused", False), ("_terminal_waiting", False)):
            p = mock.patch.object(action_gate, target, return_value=value)
            setattr(self, target, p.start())
            self.addCleanup(p.stop)
        self.desk = mock.Mock()
        self.desk.get_active_window.return_value = self.chat = ActiveWindowInfo(title="(2) Telegram")
        self.desk.window_action.side_effect = lambda *a, **k: self.front(self.chat) or ActionResult(True, "")
        for p in (mock.patch.object(message_draft, "get_platform_adapter", return_value=self.desk),
                  mock.patch.object(message_draft.keyboard, "press", side_effect=self.ran.append),
                  mock.patch.object(message_draft.keyboard, "shortcut", side_effect=self.ran.append),
                  mock.patch.object(message_draft.chat_sender, "_is_open", return_value=True), mock.patch.object(message_draft.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def front(self, window):
        self.desk.get_active_window.return_value = window

    def call(self, name, **args):
        return action_gate.check(name, args, lambda: self.ran.append(name) or "sent",
                                 lambda again: self.ran.append("typed again" if again else "typed"))

    def ask(self, text="hi", who="Ana", **args):
        return self.call("send_message", **{"receiver": who, "message_text": text, "platform": "Telegram", **args})

    def say(self, *words, asked=True):
        if asked:
            confirm.asked_aloud()
        for word in words:
            confirm.hear(word)
        confirm.turn_over()

    def refused(self, name, **args):
        with self.assertRaises(ToolError) as caught:
            self.call(name, **args)
        return str(caught.exception)

    def wait_done(self):
        for _ in range(100):
            if self.done:
                return
            time.sleep(0.01)

    def test_a_message_is_typed_at_once_and_the_button_sends_it(self):
        out = self.ask()
        self.assertIn("CONFIRMATION_PENDING", out)
        self.assertEqual(self.shown, [("Send this Telegram message to Ana", "hi")])
        self.assertEqual(self.ran, ["typed"])
        self.front(ActiveWindowInfo(title="Hexvert"))          # the button is there
        confirm.resolve(True)
        self.wait_done()
        self.assertEqual(self.ran, ["typed", "enter"])
        self.assertIn("was sent in Telegram", self.done[0][1])

    def test_a_spoken_yes_sends_it(self):
        self.ask()
        self.say("Yes,", " send it.")
        self.assertIn("was sent", confirm.answer(True))
        self.assertEqual(self.ran, ["typed", "enter"])
        with self.assertRaises(ToolError):                      # once
            confirm.answer(True)

    def test_the_model_cannot_say_yes_for_the_user(self):
        self.ask()
        self.say("yes I am coming", asked=False)                # the end of the request, heard late
        self.assertIn("Not sent", confirm.answer(True))
        for words in ("no", "yes but say six", "what time is it", "should I send it", "yes, wait"):
            self.say(words)
            self.assertIn("Not sent", confirm.answer(True), words)
        self.assertEqual(self.ran, ["typed"])
        self.say("okay")
        self.assertIn("was sent", confirm.answer(True))

    def test_only_messages_can_be_answered_aloud(self):
        confirm.request("restart", "Restart", "", lambda: self.ran.append("restart"))
        self.say("yes")
        with self.assertRaisesRegex(ToolError, "button"):
            confirm.answer(True)
        self.assertEqual(self.ran, [])

    def test_no_takes_the_text_out_again(self):
        self.ask()
        self.assertIn("Nothing was sent", confirm.answer(False))
        self.assertEqual(self.ran, ["typed", "ctrl+a", "backspace"])
        self.assertEqual(confirm.pending_title(), "")

    def test_another_wording_replaces_the_text_and_needs_its_own_yes(self):
        self.ask()
        self.say("yes")
        self.ask("hello")
        self.assertEqual(self.ran, ["typed", "typed again"])
        self.assertIn("Not sent", confirm.answer(True))
        self.ask("hello")                                       # the same once more types nothing
        self.assertEqual(self.ran, ["typed", "typed again"])

    def test_messages_to_two_people_go_one_after_the_other(self):
        self.ask()
        second = self.ask(who="Bob")
        self.assertEqual(second.status, "waiting_for_user")
        self.assertEqual(self.ran, ["typed"])
        self.say("yes")
        confirm.answer(True)
        self.assertIn("Bob", self.ask(who="Bob"))
        self.assertEqual(self.ran, ["typed", "enter", "typed"])

    def test_enter_goes_only_into_the_chat_it_was_typed_in(self):
        self.front(ActiveWindowInfo(title="Terminal"))
        with self.assertRaisesRegex(ToolError, "came in front"):
            self.ask()
        self.assertEqual(self.shown, [])
        self.front(self.chat)
        for window, reason in ((ActiveWindowInfo(title="Terminal"), "brought to the front"),):
            self.ask()
            self.desk.window_action.side_effect = lambda *a, **k: ActionResult(False, "")
            self.front(window)
            self.say("yes")
            with self.assertRaisesRegex(ToolError, reason):
                confirm.answer(True)
        self.front(ActiveWindowInfo(title="@ana - Discord"))
        self.call("vesktop_messenger", recipient="ana", message="hi")
        self.desk.window_action.side_effect = lambda *a, **k: ActionResult(True, "")
        self.front(ActiveWindowInfo(title="#general - Discord"))
        self.say("yes")
        with self.assertRaisesRegex(ToolError, "Another chat"):
            confirm.answer(True)
        self.assertNotIn("enter", self.ran)

    def test_nothing_is_typed_while_a_game_stays_in_front(self):
        from core import whatsapp_comms
        from plugins import _comms_core, vesktop_messenger
        engine = mock.MagicMock()
        window = whatsapp_comms.WhatsAppWindowController()
        self.front(ActiveWindowInfo(title="Sober"))
        with mock.patch.object(_comms_core, "get_engine", return_value=engine), \
                mock.patch.object(window, "focus_whatsapp_window", return_value=(True, "", "")):
            sent, why = window.send_message("Ana", "hi", draft="new")
        self.assertFalse(sent)
        self.assertIn("nothing was typed", why)
        engine.human_type.assert_not_called()
        engine.press_enter.assert_not_called()
        self.desk.window_action.side_effect = lambda *a, **k: ActionResult(True, "")
        with mock.patch.object(vesktop_messenger, "get_platform_adapter", return_value=self.desk), self.assertRaisesRegex(ToolError, "nothing was typed"):
            vesktop_messenger.run({"recipient": "Ana", "message": "hi", "draft": "new"})
        self.desk.type_text.assert_not_called()

    def test_too_late_is_not_sent(self):
        self.ask()
        self.say("yes")
        confirm._question = confirm._question._replace(asked_at=time.monotonic() - 100)
        with self.assertRaisesRegex(ToolError, "too long ago"):
            confirm.answer(True)
        self.ask()                                              # the old text may still be there
        self.assertEqual(self.ran, ["typed", "typed again"])

    def test_yes_and_no_in_several_languages(self):
        for text in ("Yes.", "yeah go ahead", "Sure, send it!", "haan bhej do", "हाँ, भेज दो", "Ja, bitte", "sí, envíalo", "oui", "はい、送って",
                     "네", "да", "OK", "that's right"):
            self.assertIs(yes_or_no(text), True, text)
        for text in ("no", "don't send it", "nahi", "नहीं", "yes but later", "nein", "no, wait", "不要", "Don’t"):
            self.assertIs(yes_or_no(text), False, text)
        for text in ("", "hmm", "Shall I send it to Ana?", "what is the weather"):
            self.assertIsNone(yes_or_no(text), text)

    def test_drafts_and_searches_are_not_asked_about(self):
        self.assertIsNone(self.call("vesktop_messenger", message="hi", auto_send=False))
        self.assertIsNone(self.call("whatsapp_send_message", action="search", contact="Ana", message="x"))
        self.assertIsNone(self.call("web_search", query="x"))

    def test_discord_nicknames_come_from_the_users_own_file(self):
        from plugins import vesktop_messenger as discord
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(discord, "get_user_config_dir", return_value=Path(folder)):
            self.assertEqual(discord._nicknames(), {})
            for text, names in (('{"Sam": "@sam_plays"}', {"sam": "@sam_plays"}), ("[1]", {}), ("{", {})):
                (Path(folder) / "discord_nicknames.json").write_text(text)
                self.assertEqual(discord._nicknames(), names)

    def test_second_request_cannot_replace_the_banner(self):
        self.ask()
        with self.assertRaisesRegex(ToolError, "still has to answer"):
            confirm.request("x", "Other", "", lambda: "no")
        self.assertEqual(len(self.shown), 1)

    def test_model_cannot_click_or_type_while_something_waits(self):
        self.ask()
        self.assertIn("only the user", self.refused("computer_control", action="screen_click", description="CONFIRM"))
        confirm._question = None
        self._terminal_waiting.return_value = True
        self.assertIn("only the user", self.refused("computer_control", action="press", key="enter"))
        self.assertIsNone(self.call("computer_control", action="screenshot"))

    def test_enter_is_refused_only_in_a_terminal(self):
        presses = (("computer_control", dict(action="press")),
                   ("computer_control", dict(action="hotkey", keys="ctrl+enter")),
                   ("computer_control", dict(action="type", text="rm x\n")),
                   ("computer_settings", dict(action="press_key", value="return")),
                   ("type_into_active_app", dict(text="ls", allow_execute=True)))
        for name, args in presses:
            self.assertIsNone(self.call(name, **args), args)
        self._terminal_focused.return_value = True
        for name, args in presses:
            self.assertIn("only the user", self.refused(name, **args), args)
        self.assertIsNone(self.call("computer_control", action="type", text="hello"))

    def test_terminal_tool_cannot_press_enter(self):
        from actions.terminal_agent import terminal_agent
        with mock.patch("actions.terminal_agent.get_terminal_agent") as agent:
            out = terminal_agent({"action": "approve_enter"})
        agent.return_value.approve_enter.assert_not_called()
        self.assertIn("Only the user", out)

    def test_code_waits_for_confirm(self):
        from actions import code_helper, dev_agent
        with mock.patch.object(code_helper, "_run_file") as run, \
                mock.patch.object(dev_agent, "_build") as build:
            self.assertIn("PENDING", code_helper.code_helper({"action": "run", "file_path": __file__}))
            confirm._question = None
            self.assertIn("PENDING", dev_agent.dev_agent({"description": "a game"}))
            run.assert_not_called()
            build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
