"""Risky AI tool calls must wait for the user; the model cannot approve them itself."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core.tool_host import ToolError
from core import action_gate, confirm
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
        return action_gate.check(name, args, lambda: self.ran.append(name) or "sent")

    def refused(self, name, **args):
        with self.assertRaises(ToolError) as caught:
            self.call(name, **args)
        return str(caught.exception)

    def wait_done(self):
        for _ in range(100):
            if self.done:
                return
            time.sleep(0.01)

    def test_messages_wait_for_confirm_and_report_back(self):
        out = self.call("send_message", receiver="Ana", message_text="hi", platform="Telegram")
        self.assertIn("CONFIRMATION_PENDING", out)
        self.assertEqual(self.shown, [("Send this Telegram message to Ana", "hi")])
        self.assertEqual(self.ran, [])
        confirm.resolve(True)
        self.wait_done()
        self.assertEqual(self.ran, ["send_message"])
        self.assertEqual(self.done[0][1], "sent")

    def test_cancel_runs_nothing(self):
        self.call("whatsapp_send_message", contact="Ana", message="hi")
        confirm.resolve(False)
        time.sleep(0.03)
        self.assertEqual((self.ran, self.done), ([], []))

    def test_drafts_and_searches_are_not_asked_about(self):
        self.assertIsNone(self.call("vesktop_messenger", message="hi", auto_send=False))
        self.assertIsNone(self.call("whatsapp_send_message", action="search", contact="Ana", message="x"))
        self.assertIsNone(self.call("web_search", query="x"))

    def test_second_request_cannot_replace_the_banner(self):
        self.call("send_message", receiver="Ana", message_text="hi")
        with self.assertRaisesRegex(ToolError, "still has to answer"):
            confirm.request("x", "Other", "", lambda: "no")
        self.assertEqual(len(self.shown), 1)

    def test_model_cannot_click_or_type_while_something_waits(self):
        self.call("send_message", receiver="Ana", message_text="hi")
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
        with mock.patch.object(code_helper, "_run_action") as run, \
                mock.patch.object(dev_agent, "_build_project") as build:
            self.assertIn("PENDING", code_helper.code_helper({"action": "run", "file_path": "/tmp/x.py"}))
            confirm._question = None
            self.assertIn("PENDING", dev_agent.dev_agent({"description": "a game"}))
            run.assert_not_called()
            build.assert_not_called()


class GeneratedDesktopCodeTests(unittest.TestCase):
    def test_file_deletion_is_blocked(self):
        try:
            from actions import desktop
        except KeyError as e:      # pyautogui needs a display on Linux
            self.skipTest(str(e))
        with tempfile.TemporaryDirectory() as tmp:
            victim = Path(tmp) / "keep.txt"
            victim.write_text("x")
            p = repr(str(victim))
            for code in (f"Path({p}).unlink()", f"f = Path({p}).unlink\nf()",
                         f"Path({p}).write_text('')", f"Path({p}).replace('y')",
                         "import os", "().__class__", "Path.home"
                         "().__class__.__mro__", "'{0.__class__}'.format(1)"):
                self.assertIn("did not run", desktop._execute_generated_code(code), code)
            self.assertTrue(victim.exists())
            self.assertEqual(desktop._execute_generated_code("print('a-b'.replace('-', ' '))"), "a b")


if __name__ == "__main__":
    unittest.main()
