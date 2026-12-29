"""The mouse, keyboard and settings tools, without touching the real desktop."""
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import computer_control as cc
from actions import computer_settings as cs
from core import confirm, keyboard, undo
from core.platform.base import ActionResult
from core.tool_host import ToolError


class Desktop:
    """Stands in for the platform adapter and writes down what it was asked."""

    def __init__(self):
        self.log, self.volume, self.brightness, self.ok = [], 40, 60, True

    def _level(self, name, action, value):
        now = getattr(self, name)
        if action == "get":
            return ActionResult(True, "", data=now)
        step = int(value or 0)
        setattr(self, name, {"up": now + step, "down": now - step, "set": step}.get(action, now))
        self.log.append((name, action, value))
        return ActionResult(True, f"{name} {action}")

    def volume_control(self, action, value=""):
        return self._level("volume", action, value)

    def brightness_control(self, action, value=None):
        return self._level("brightness", action, value)

    def window_action(self, action, target=""):
        self.log.append(("window", action, target))
        return ActionResult(self.ok, "window")

    def send_keys(self, *keys):
        self.log.append("+".join(keys))
        return ActionResult(self.ok, "no keyboard")

    def type_text(self, text):
        self.log.append(("type", text))
        return ActionResult(True, "")


class ComputerTools(unittest.TestCase):
    def setUp(self):
        undo.clear()
        self.desk = Desktop()
        for module in (cc, cs, keyboard):
            p = mock.patch.object(module, "get_platform_adapter", return_value=self.desk)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(keyboard.sys, "platform", "linux")
        p.start()
        self.addCleanup(p.stop)

    def set(self, action, value=None):
        return cs.computer_settings({"action": action, "value": value})

    def test_volume_and_brightness_can_be_undone(self):
        self.assertIn("now 30%", self.set("volume_set", "30%"))
        self.assertIn("now 45%", self.set("louder", "15"))
        undo.undo_last()
        self.assertEqual(self.desk.volume, 30)
        undo.undo_last()
        self.assertEqual(self.desk.volume, 40)
        self.set("brightness_down")
        self.assertEqual(self.desk.brightness, 50)
        with self.assertRaises(ToolError):
            self.set("brightness_set")

    def test_words_find_their_action(self):
        for words, action in (("Turn it up please", "volume_up"), ("take a screenshot", "screenshot"), ("fullscreen", "full_screen"),
                              ("reload", "refresh_page"), ("Wi-Fi", "toggle_wifi"), ("pause_video", "play_pause"),
                              ("sleep-display", "sleep_display"), ("zoom in", "zoom_in"), ("scrol_down", "scroll_down")):
            self.assertEqual(cs._which(words), action, words)
        self.assertIsNone(cs._which("bake a cake"))
        self.assertEqual(self.set("volume to 30") and self.desk.volume, 30)

    def test_shortcuts(self):
        self.set("close_tab")
        self.set("undo", "3")
        self.set("zoom_in")
        self.set("minimize")
        self.assertEqual(self.desk.log, ["ctrl+w", "ctrl+z", "ctrl+z", "ctrl+z", "ctrl+=", ("window", "minimize", "")])
        with mock.patch.object(keyboard.sys, "platform", "darwin"):
            self.set("new_tab")
            self.set("close_app")
        self.assertEqual(self.desk.log[-2:], ["command+t", "command+q"])

    def test_a_key_that_did_not_arrive_is_reported(self):
        self.desk.ok = False
        for call in (lambda: self.set("copy"), lambda: self.set("maximize"),
                     lambda: cc.computer_control({"action": "press", "key": "tab"})):
            with self.assertRaises(ToolError):
                call()

    def test_power_and_wifi_only_ask(self):
        shown = []
        confirm.bind(lambda title, detail: shown.append(title), lambda: None)
        self.addCleanup(confirm.bind, None, None)
        with mock.patch.object(cs, "_run") as run, mock.patch.object(cs, "_wifi_is_on", return_value=True):
            for action in ("restart", "shutdown", "toggle_wifi"):
                self.assertIn("PENDING", self.set(action))
                confirm.resolve(False)
            run.assert_not_called()
        self.assertEqual(shown, ["Restart the computer", "Shut the computer down", "Switch Wi-Fi off"])

    def test_keys_text_and_clicks(self):
        do = lambda **p: cc.computer_control(p)
        do(action="hotkey", keys="Ctrl + Shift+N")
        do(action="press", keys="tab", amount=2)
        do(action="press")
        do(action="smart_type", text="hi\nthere")
        self.assertEqual(self.desk.log, ["ctrl+shift+n", "tab", "tab", "enter", "ctrl+a", "delete", ("type", "hi\nthere")])
        mouse = mock.Mock(size=lambda: (2000, 1000))
        with mock.patch.object(cc, "_mouse", return_value=mouse):
            do(action="double_click", x=5, y="6")
            mouse.click.assert_called_with(5, 6, button="left", clicks=2)
            do(action="scroll", direction="down", amount=4)
            mouse.scroll.assert_called_with(-4)
            with self.assertRaises(ToolError):
                do(action="move")
            self.desk.capture_screen = lambda mode: (b"x", "image/png")
            with mock.patch("core.gemini.text", return_value='{"box_2d": [100, 200, 300, 400]}'):
                self.assertIn("600, 200", do(action="screen_click", description="OK button"))
            with mock.patch("core.gemini.text", return_value="null"), self.assertRaisesRegex(ToolError, "not visible"):
                do(action="screen_click", description="unicorn")

    def test_form_text(self):
        made = {kind: cc.computer_control({"action": "random_data", "type": kind}) for kind in ("password", "email", "birthday")}
        self.assertEqual(len(made["password"]), 16)
        self.assertTrue(made["email"].endswith("@example.com"))
        with mock.patch("memory.memory_manager.load_memory", return_value={"identity": {"city": {"value": "Pune"}}}):
            self.assertEqual(cc.computer_control({"action": "user_data", "field": "city"}), "Pune")
            with self.assertRaisesRegex(ToolError, "Ask them"):
                cc.computer_control({"action": "user_data", "field": "email"})

    def test_combinations(self):
        self.assertEqual(keyboard.split("ctrl++"), ["ctrl", "plus"])
        self.assertEqual(keyboard.split("Page Up"), ["pageup"])
        self.assertEqual(keyboard.split("+"), ["plus"])


class LinuxTyping(unittest.TestCase):
    def test_lines_and_other_scripts_are_kept(self):
        from core.platform.linux import LinuxPlatformAdapter
        desk, ran = LinuxPlatformAdapter(), []
        with mock.patch.object(desk, "_ydotool_daemon_alive", return_value=(True, "")), \
                mock.patch.object(desk, "_run", side_effect=lambda cmd, **k: ran.append(cmd) or (True, "")), \
                mock.patch.object(desk, "_paste_once", side_effect=lambda t: ran.append(["paste", t]) or (True, "")):
            desk._type_with_ydotool_command("a = 1\n\tप्र ok")
        self.assertEqual([c[-1] for c in ran], ["a = 1", "28:0", "15:0", "प्र", " ok"])

    @unittest.skipUnless(hasattr(socket, "AF_UNIX") and sys.platform == "linux", "Linux only")
    def test_every_key_is_let_go_at_once_and_the_text_is_exact(self):
        from core.platform import ydotool_keys as yk
        from core.platform.linux import LinuxPlatformAdapter
        desk, back = LinuxPlatformAdapter(), {key: ch for ch, key in yk.CHARACTERS.items()}
        text = "servo wwoo Hello -- Aa!! \\ {ok}\n\tप्र w"
        with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as service, \
                mock.patch.object(yk, "PAUSE_S", 0):
            address = folder + "/s"
            service.bind(address)
            service.settimeout(0.2)
            events, listening = [], True

            def listen():
                while listening:
                    try:
                        kind, code, value = yk._EVENT.unpack(service.recv(64))[2:]
                    except TimeoutError:
                        continue
                    if kind == 1:
                        events.append((code, value))

            listener = threading.Thread(target=listen)
            listener.start()
            try:
                with mock.patch.object(desk, "_ydotool_socket_path", return_value=address), \
                        mock.patch.object(desk, "_ydotool_daemon_alive", return_value=(True, "")), \
                        mock.patch.object(desk, "_paste_once", side_effect=lambda t: events.append(("paste", t)) or (True, "")):
                    self.assertTrue(desk.type_text(text).ok)
                    self.assertTrue(desk.send_keys("ctrl", "v").ok)
            finally:
                time.sleep(0.1)
                listening = False
                listener.join()
        self.assertIn((47, 1), events)
        down, typed = set(), []
        for code, value in (e for e in events if e[0] != "paste"):
            if value:
                down.add(code)
                if code not in (29, yk.SHIFT) and 29 not in down:
                    typed.append(back[code, yk.SHIFT in down])
            else:
                down.discard(code)
        self.assertEqual(down, set())
        self.assertEqual("".join(typed), text.replace("प्र", ""))

    def test_windows_gets_one_character_at_a_time_and_never_the_beginning_twice(self):
        from core.platform import windows
        desk, sent = windows.WindowsPlatformAdapter(), []
        with mock.patch.object(windows.sys, "platform", "win32"), mock.patch.object(windows, "_TYPING_PAUSE_S", 0), \
                mock.patch.object(desk, "_win32_send_inputs", side_effect=sent.append), \
                mock.patch("core.desktop_input.write") as again:
            self.assertTrue(desk.type_text("ww\n").ok)
            self.assertEqual(sent, [[(0, 119, 4), (0, 119, 6)]] * 2 + [[(13, 0, 0), (13, 0, 2)]])
            desk._win32_send_inputs.side_effect = [None, RuntimeError("refused")]
            self.assertFalse(desk.type_text("servo").ok)
            again.assert_not_called()


if __name__ == "__main__":
    unittest.main()
