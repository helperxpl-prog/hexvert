"""Risky AI tool calls must wait for the user; the model cannot approve them itself."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core.tool_host import ToolError
from core import action_gate, chat_sender, confirm
from core.platform.base import ActionResult, ActiveWindowInfo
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

    def call(self, name, **args):
        return action_gate.check(name, args, lambda: self.ran.append(name) or "done")

    def ask(self, title="Restart"):
        return confirm.request("restart", title, "", lambda: self.ran.append("restart") or "ok")

    def refused(self, name, **args):
        with self.assertRaises(ToolError) as caught:
            self.call(name, **args)
        return str(caught.exception)

    def wait_done(self):
        for _ in range(100):
            if self.done:
                return
            time.sleep(0.01)

    def test_the_button_runs_it_and_only_once(self):
        self.assertIn("CONFIRMATION_PENDING", self.ask())
        self.assertEqual((self.shown, self.ran), ([("Restart", "")], []))
        confirm.resolve(True)
        self.wait_done()
        confirm.resolve(True)
        self.assertEqual((self.ran, self.done), (["restart"], [("Restart", "ok")]))

    def test_too_late_or_cancelled_is_not_done(self):
        self.ask()
        confirm._question = confirm._question._replace(asked_at=time.monotonic() - 100)
        confirm.resolve(True)
        self.ask()
        confirm.resolve(False)
        time.sleep(0.05)
        self.assertEqual(self.ran, [])

    def test_messages_go_out_without_a_question(self):
        for name, args in (("send_message", dict(receiver="Ana", message_text="hi")), ("whatsapp_send_message", dict(contact="Ana", message="hi")),
                           ("vesktop_send_message", dict(target="Ana", message="hi")), ("vesktop_messenger", dict(recipient="Ana", message="hi"))):
            self.assertIsNone(self.call(name, **args), name)
            self._terminal_waiting.return_value = True          # Enter could approve the command there
            self.assertIn("only the user", self.refused(name, **args))
            self._terminal_waiting.return_value = False
            with self.assertRaisesRegex(ToolError, "cannot be sent from here"):     # nor as a step of a desktop job
                action_gate.check(name, args, lambda: "", messages=False)
        self.assertEqual(self.shown, [])
        self.assertIsNotNone(self.call("desktop_suite", action="wifi", target="off"))       # this still asks

    def test_nothing_is_sent_while_a_game_is_in_front(self):
        from core import whatsapp_comms
        from plugins import _comms_core, vesktop_messenger, vesktop_reader
        desk, engine = mock.Mock(), mock.MagicMock()
        desk.window_action.return_value = desk.send_keys.return_value = desk.type_text.return_value = ActionResult(True, "")
        window = whatsapp_comms.WhatsAppWindowController()
        ways = (("whatsapp", lambda: whatsapp_comms._said(window.send_message("Ana", "hi"))), ("whatsapp", lambda: whatsapp_comms._said(window.reply_to_active("hi"))),
                ("discord", lambda: vesktop_reader.run({"target": "Ana", "message": "hi"})), ("discord", lambda: vesktop_messenger.run({"recipient": "Ana", "message": "hi"})))
        with mock.patch.object(_comms_core, "get_engine", return_value=engine), mock.patch.object(vesktop_reader, "get_engine", return_value=engine), \
                mock.patch.object(window, "focus_whatsapp_window", return_value=(True, "", "")), mock.patch.object(vesktop_messenger.time, "sleep"), \
                mock.patch.object(chat_sender, "get_platform_adapter", return_value=desk), mock.patch.object(vesktop_messenger, "get_platform_adapter", return_value=desk):
            for app, send in ways:
                for typed in (False, True):         # the game is there from the start, or comes up while the text is typed
                    engine.reset_mock(), desk.type_text.reset_mock(), desk.send_keys.reset_mock()
                    desk.get_active_window.side_effect = lambda: ActiveWindowInfo(title=app if typed and "hi" not in words() else "Sober")
                    words = lambda: [c.args[0] for c in (*engine.human_type.call_args_list, *desk.type_text.call_args_list)]
                    with self.assertRaisesRegex(ToolError, "not in front"):
                        send()
                    self.assertEqual("hi" in words(), typed)
                    opened = engine.press_enter.call_count + desk.send_keys.call_args_list.count(mock.call("enter"))
                    self.assertLessEqual(opened, int(typed))        # at most the one that opens the chat
                desk.get_active_window.side_effect = lambda: ActiveWindowInfo(title=app)
                engine.reset_mock(), desk.send_keys.reset_mock()
                send()
                self.assertTrue(engine.press_enter.called or mock.call("enter") in desk.send_keys.call_args_list)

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
