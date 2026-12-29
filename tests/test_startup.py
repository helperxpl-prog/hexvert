"""Starting with the computer and the desktop icon, plus the streamed answers of other providers."""
import plistlib
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import ai_router, user_folders
from core.platform import startup
from core.platform.darwin import DarwinPlatformAdapter
from core.platform.linux import LinuxPlatformAdapter
from core.platform.windows import WindowsPlatformAdapter


class FakeRegistry(types.ModuleType):
    HKEY_CURRENT_USER, REG_SZ = 1, 1

    def __init__(self):
        super().__init__("winreg")
        self.values = {}

    def OpenKey(self, *_):
        return mock.MagicMock()
    CreateKey = OpenKey

    def QueryValueEx(self, _, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], 1

    def SetValueEx(self, _, name, _r, _k, value):
        self.values[name] = value

    def DeleteValue(self, _, name):
        del self.values[name]


class StartupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.script = self.home / "my app's $dir" / "main.py"
        self.script.parent.mkdir()
        self.script.write_text("import sys; print(sys.argv)")
        for patch in (mock.patch.object(Path, "home", return_value=self.home), mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": ""})):
            patch.start()
            self.addCleanup(patch.stop)

    def _login(self, adapter, old: Path, new: Path):
        self.assertFalse(adapter.is_autostart_enabled())
        old.parent.mkdir(parents=True)
        old.write_text("x")
        adapter.replace_old_autostart(self.script)
        self.assertFalse(old.exists())
        self.assertTrue(adapter.is_autostart_enabled() and new.exists())
        written = new.read_bytes()
        self.assertTrue(adapter.set_autostart(False, self.script).ok)
        self.assertTrue(adapter.set_autostart(False, self.script).ok)
        self.assertFalse(adapter.is_autostart_enabled())
        adapter.replace_old_autostart(self.script)
        self.assertFalse(adapter.is_autostart_enabled())
        return written

    def test_linux(self):
        place = self.home / ".config" / "autostart"
        written = self._login(LinuxPlatformAdapter(), place / "bt-7274.desktop", place / "hexvert.desktop").decode()
        self.assertIn("X-GNOME-Autostart-enabled=true", written)
        with mock.patch.object(user_folders, "_linux_setting", return_value=None):
            self.assertTrue(LinuxPlatformAdapter().create_desktop_shortcut(self.script).ok)
        made = (self.home / "Desktop" / "Hexvert.desktop").read_text()
        self.assertIn('main.py"', made)
        self.assertIn("\\$dir", made)

    def test_mac(self):
        place = self.home / "Library" / "LaunchAgents"
        written = self._login(DarwinPlatformAdapter(), place / "com.bt.assistant.plist", place / "com.hexvert.assistant.plist")
        self.assertEqual(plistlib.loads(written)["ProgramArguments"], [sys.executable, str(self.script)])
        icon = Path(__file__).resolve().parent.parent / "config" / "hexvert.png"
        app = startup.mac_app(self.home, self.script, icon)
        about = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        self.assertTrue((app / "Contents" / "Resources" / f"{about['CFBundleIconFile']}.icns").exists())
        if sys.platform != "win32":             # the starter really starts it
            said = subprocess.run([str(app / "Contents" / "MacOS" / "Hexvert"), "hi"], capture_output=True, text=True, check=True).stdout
            self.assertIn("'hi'", said)

    def test_windows(self):
        registry, adapter = FakeRegistry(), WindowsPlatformAdapter()
        registry.values["BT_AI"] = "old"
        with mock.patch.dict(sys.modules, {"winreg": registry}):
            adapter.replace_old_autostart(self.script)
            self.assertEqual(list(registry.values), ["Hexvert_AI"])
            self.assertTrue(registry.values["Hexvert_AI"].endswith(f'"{self.script}"'))
            adapter.set_autostart(False, self.script), adapter.set_autostart(False, self.script)
            self.assertEqual(registry.values, {})
            registry.values["Desktop"] = str(self.home / "OneDrive")
            (self.home / "OneDrive").mkdir()
            with mock.patch.object(sys, "platform", "win32"):
                self.assertEqual(user_folders.folder("desktop"), self.home / "OneDrive")
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as run:
            startup.windows_shortcut(self.home, self.script)
        import base64
        code = base64.b64decode(run.call_args[0][0][-1]).decode("utf-16-le")
        self.assertIn("my app''s $dir", code)


class StreamTests(unittest.TestCase):
    def test_sentences(self):
        split = ai_router.AIRouter()._split_sentences
        self.assertEqual(split("One. Two! Thr"), (["One.", "Two!"], "Thr"))
        self.assertEqual(split("no end"), ([], "no end"))

    def test_deltas_and_arguments(self):
        lines = [b": hello", b"", b'data: {"choices": []}', b"data: {broken", b'data: {"choices": [{"delta": {"content": "a"}}]}', "data: [DONE]",
                 b'data: {"choices": [{"delta": {"content": "late"}}]}']
        self.assertEqual(list(ai_router._stream_deltas(mock.Mock(iter_lines=lambda: lines))), [{"content": "a"}])
        self.assertEqual([ai_router._arguments(text) for text in ('{"a": 1}', "", "[1]", "{")], [{"a": 1}, {}, {}, {}])


class MainTests(unittest.TestCase):
    def test_main_opens_the_window_and_runs_it(self):
        """The window is a stand-in with the real one's methods and arguments."""
        import main
        import ui
        with (mock.patch.object(main, "HexvertUI", mock.create_autospec(ui.HexvertUI)) as window, mock.patch.object(main, "HexvertLive"),
              mock.patch.object(main.asyncio, "run"), mock.patch.object(main.os, "_exit") as leave, mock.patch.object(sys, "argv", ["main.py"]),
              mock.patch.object(main, "ensure_user_config_initialized"), mock.patch.object(main, "_hexvert_clean_exit"),
              mock.patch.object(main.time, "sleep"), mock.patch("core.version.newer_release", return_value=None)):
            main.main()
        window.return_value.run.assert_called_once_with()
        leave.assert_called_once_with(0)


if __name__ == "__main__":
    unittest.main()
