"""The desktop and the games tool, with a home folder of our own and no real system commands."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import desktop, file_controller, game_updater as games
from core import confirm, undo, user_folders
from core.tool_host import ToolError


class HomeCase(unittest.TestCase):
    def setUp(self):
        undo.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.asked = []
        for p in (mock.patch("core.paths.get_user_data_dir", return_value=self.home / "data"),
                  mock.patch.object(Path, "home", return_value=self.home), mock.patch.object(user_folders, "_windows_setting", return_value=None),
                  mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_CURRENT_DESKTOP": "KDE"}),
                  mock.patch.object(confirm, "request", side_effect=lambda key, title, detail, run, **_: self.asked.append(detail) or run())):
            p.start()
            self.addCleanup(p.stop)
        self.desk = self.home / "Desktop"
        self.desk.mkdir()


class DesktopTests(HomeCase):
    def do(self, **p):
        return desktop.desktop_control(p)

    def test_sorting_and_archive_can_be_undone(self):
        for name in ("a.pdf", "b.png", "app.desktop"):
            (self.desk / name).write_text("x")
        self.do(action="organize")
        self.assertTrue((self.desk / "Documents/a.pdf").exists() or list(self.desk.glob("*/a.pdf")))
        undo.undo_last()
        self.assertTrue((self.desk / "a.pdf").exists())
        self.do(action="clean")
        self.assertEqual(len(list(self.desk.glob("Desktop Archive */*"))), 2)
        self.assertTrue((self.desk / "app.desktop").exists())
        self.assertIn("app.desktop", self.do(action="list"))
        self.assertIn("1 files", self.do(action="stats"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux commands")
    def test_wallpaper(self):
        picture = self.home / "Pictures" / "my cat.png"
        picture.parent.mkdir()
        picture.write_bytes(b"x")
        with mock.patch.object(desktop.shutil, "which", return_value="/bin/x"), mock.patch.object(desktop, "_system") as system:
            self.do(action="wallpaper", path="pictures/my cat.png")
            system.assert_called_with("plasma-apply-wallpaperimage", str(picture.resolve()))
            for bad in ({"path": "pictures/none.png"}, {"path": "Desktop"}, {}):
                with self.assertRaises(ToolError):
                    self.do(action="wallpaper", **bad)
            page = mock.MagicMock()
            page.__enter__.return_value = page
            page.headers.get_content_type.return_value = "text/html"
            page.read.return_value = b"pic"
            with mock.patch.object(desktop.urllib.request, "urlopen", return_value=page):
                with self.assertRaisesRegex(ToolError, "not to a picture"):
                    self.do(action="wallpaper_url", url="https://x.y/z")
                page.headers.get_content_type.return_value = "image/jpeg"
                self.do(action="wallpaper_url", url="https://x.y/blue%20sky.jpg?a=1")
            self.assertEqual((self.home / "Pictures/blue sky.jpg").read_bytes(), b"pic")

    def test_a_job_is_shown_first_and_uses_the_normal_tools(self):
        plan = [{"tool": "file_controller", "args": {"action": "create_folder", "path": "desktop/Trips"}},
                {"tool": "file_controller", "args": {"action": "write", "path": "desktop/Trips/list.txt", "content": "socks"}}]
        with mock.patch("core.gemini.text", return_value=f"```json\n{json.dumps(plan)}\n```"):
            self.do(action="task", task="make a trips folder with a list")
        self.assertIn("1. create folder", self.asked[0])
        self.assertEqual((self.desk / "Trips/list.txt").read_text().strip(), "socks")
        for bad in ([], [{"tool": "terminal", "args": {}}], [{"tool": "computer_settings", "args": {"action": "shutdown"}}],
                    [{"tool": "file_controller", "args": {"action": "delete", "path": "desktop"}}]):
            with mock.patch("core.gemini.text", return_value=json.dumps(bad)), self.assertRaises(ToolError):
                self.do(action="task", task="x")
        self.assertEqual(len(self.asked), 1)


class GameTests(HomeCase):
    def setUp(self):
        super().setUp()
        self.apps = self.home / ("Library/Application Support/Steam" if sys.platform == "darwin" else ".local/share/Steam") / "steamapps"
        self.apps.mkdir(parents=True)
        self.told = []
        for p in (mock.patch.object(games, "_tell_steam", side_effect=self.told.append),
                  mock.patch.object(games, "_steam_folder", return_value=self.apps.parent),
                  mock.patch.object(games, "_open_epic", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.game(730, "Counter-Strike 2", 4)
        self.game(1, "Proton 9.0", 4)

    def game(self, number, name, flags, done=0, total=0):
        (self.apps / f"appmanifest_{number}.acf").write_text(
            f'"AppState"\n{{\n"appid" "{number}"\n"name" "{name}"\n"StateFlags" "{flags}"\n"BytesToDownload" "{total}"\n"BytesDownloaded" "{done}"\n}}')

    def do(self, **p):
        return games.game_updater(p)

    def test_list_progress_and_update(self):
        self.assertEqual(self.do(action="list"), "Steam: Counter-Strike 2.")
        self.assertIn("Nothing is downloading", self.do(action="download_status"))
        self.game(570, "Dota 2", 6)
        self.game(440, "Team Fortress 2", 1026, 25, 100)
        self.assertIn("25%", self.do(action="download_status"))
        self.assertIn("update Dota 2.", self.do(action="update"))
        self.assertEqual(self.told, ["steam://update/570", "steam://open/downloads"])
        self.assertIn("up to date", self.do(action="update", game_name="csgo"))

    def test_install_finds_the_right_game(self):
        store = mock.MagicMock()
        store.__enter__.return_value.read.return_value = json.dumps({"items": [
            {"type": "app", "id": 9, "name": "Valheim Soundtrack"}, {"type": "app", "id": 892970, "name": "Valheim"}]}).encode()
        with mock.patch.object(games.urllib.request, "urlopen", return_value=store):
            self.assertIn("install window for Valheim.", self.do(action="install", game_name="valheim"))
            self.assertEqual(self.told, ["steam://install/892970"])
            with self.assertRaisesRegex(ToolError, "The store has"):
                self.do(action="install", game_name="Minesweeper Deluxe")
        self.assertIn("installed already", self.do(action="install", game_name="Counter Strike 2"))
        with self.assertRaises(ToolError):
            self.do(action="install")

    def test_shutdown_waits_for_the_download(self):
        steps = iter([4, 1026, 1026, 516, 4, 4, 4])
        with mock.patch.object(games.time, "sleep", side_effect=lambda _s: self.game(730, "Counter-Strike 2", next(steps))), \
                mock.patch.object(games, "_power_off") as off:
            games._shut_down_after(self.apps.parent, print)
            off.assert_called_once()
        self.assertEqual(list(steps), [])

    @unittest.skipUnless(sys.platform.startswith("linux"), "systemd")
    def test_daily_time(self):
        with mock.patch.object(games, "_run", return_value=(True, "0 3 * * * python game_updater.py\n5 5 * * * backup")) as run:
            self.assertIn("04:05", self.do(action="schedule", hour=4, minute=5))
            self.assertIn("04:05", self.do(action="schedule_status"))
            self.assertIn(mock.call("crontab", "-", text="5 5 * * * backup\n"), run.call_args_list)
            self.assertIn("off", self.do(action="cancel_schedule"))
        self.assertIn("No daily", self.do(action="schedule_status"))
        with self.assertRaises(ToolError):
            self.do(action="schedule", hour=25)


if __name__ == "__main__":
    unittest.main()
