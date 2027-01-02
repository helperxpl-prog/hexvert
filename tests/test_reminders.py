"""Reminders that come once or again and again, as each system keeps them."""
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import reminder as r
from core.tool_host import ToolError

EVERY = {"day": r.Repeat("day"), "week": r.Repeat("week", (0, 3)), "5th": r.Repeat("month", day=5), "30th": r.Repeat("month", day=30),
         "31st": r.Repeat("month", day=31), "year": r.Repeat("year")}
AT = datetime(2027, 1, 31, 8, 0)


class WhenTests(unittest.TestCase):
    def next(self, repeat, now, first=AT):
        return f"{repeat.next(first, now):%Y-%m-%d %H:%M}"

    def test_the_next_time(self):
        now = datetime(2027, 1, 30, 9, 0)           # a Saturday, after eight
        self.assertEqual(self.next(EVERY["day"], now), "2027-01-31 08:00")
        self.assertEqual(self.next(EVERY["day"], datetime(2027, 1, 30, 7, 0)), "2027-01-30 08:00")
        self.assertEqual(self.next(EVERY["week"], now), "2027-02-01 08:00")
        self.assertEqual(self.next(EVERY["5th"], now), "2027-02-05 08:00")
        self.assertEqual(self.next(EVERY["30th"], now), "2027-02-28 08:00")
        self.assertEqual(self.next(EVERY["31st"], datetime(2027, 4, 2)), "2027-04-30 08:00")
        self.assertEqual(self.next(r.Repeat("year"), now, datetime(2024, 2, 29, 8)), "2028-02-29 08:00")

    def test_what_the_user_said(self):
        def read(**given):
            return r._repeating(given, AT)
        self.assertIsNone(read())
        self.assertIsNone(read(repeat="none"))
        self.assertEqual(read(repeat="weekdays").days, (0, 1, 2, 3, 4))
        self.assertEqual(read(repeat="weekly", days=["Thursday", "mon"]), EVERY["week"])
        self.assertEqual(read(repeat="weekly").days, (6,))
        self.assertEqual(read(repeat="monthly").day, 31)
        for bad in ({"repeat": "hourly"}, {"repeat": "weekly", "days": ["someday"]}):
            with self.assertRaises(ToolError):
                read(**bad)


class KeptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.system = Path(tmp.name), []
        for patch in (mock.patch.object(r, "get_reminders_dir", return_value=self.dir), mock.patch.object(r, "_units_dir", return_value=self.dir / "units"),
                      mock.patch.object(r, "_command", lambda args, text="": self.system.append(list(args)) or "")):
            patch.start()
            self.addCleanup(patch.stop)

    def on(self, system):
        patch = mock.patch.object(r.sys, "platform", system)
        patch.start()
        self.addCleanup(patch.stop)

    def test_linux_keeps_them_in_files_that_survive_a_restart(self):
        self.on("linux")
        with mock.patch.object(r.shutil, "which", side_effect=lambda p: f"/usr/bin/{p}"):
            self.assertIn("every day at 08:00", r.reminder({"message": 'Pill "A" $5 10%', "time": "08:00", "repeat": "daily"}))
            r.reminder({"message": "bank", "date": "2099-01-02", "time": "18:30"})
        timers = {t.stem: t.read_text() for t in (self.dir / "units").glob("*.timer")}
        self.assertEqual(len(timers), 2)
        daily = next(t for name, t in timers.items() if "Repeat" in name)
        self.assertIn("OnCalendar=*-*-* 08:00:00\n", daily)
        self.assertIn("Persistent=true", daily)
        self.assertTrue(any("OnCalendar=2099-01-02 18:30:00" in t for t in timers.values()))
        service = next((self.dir / "units").glob("*Repeat*.service")).read_text()
        self.assertIn(r'"Pill \"A\" $$5 10%%"', service)
        self.assertEqual(self.system[1][:4], ["systemctl", "--user", "enable", "--now"])
        self.assertRegex(r.reminder({"action": "list"}), r"every day at 08:00, next on .*bank \(")
        self.assertIn("Pill", r.reminder({"action": "cancel", "message": "pill"}))
        self.assertEqual(len(list((self.dir / "units").iterdir())), 2)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "needs systemd")
    def test_systemd_understands_the_dates(self):
        self.on("linux")
        for name, repeat in {**EVERY, "once": None}.items():
            for when in r._calendar_linux(AT, repeat):
                done = subprocess.run(["systemd-analyze", "calendar", when], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, f"{name}: {done.stderr}")

    def test_mac_dates(self):
        self.assertEqual(r._calendar_mac(AT, EVERY["day"]), {"Hour": 8, "Minute": 0})
        self.assertEqual([d["Weekday"] for d in r._calendar_mac(AT, EVERY["week"])], [1, 4])
        self.assertEqual([d["Day"] for d in r._calendar_mac(AT, EVERY["30th"])][:4], [30, 28, 30, 30])
        self.on("darwin")
        with mock.patch.object(r.Path, "home", return_value=self.dir):
            r.reminder({"message": "a", "time": "08:00", "repeat": "weekly", "days": ["sunday"]})
        made = plistlib.loads(next(self.dir.rglob("*.plist")).read_bytes())
        self.assertEqual(made["StartCalendarInterval"], [{"Weekday": 0, "Hour": 8, "Minute": 0}])
        self.assertNotIn("launchctl remove", made["ProgramArguments"][2])

    def test_a_list_from_an_older_version_still_works(self):
        (self.dir / "reminders.json").write_text('[{"job": "x", "when": "2099-01-01T10:00:00", "text": "old one"}]')
        self.assertIn("old one", r.reminder({"action": "list"}))

    def test_a_repeating_one_stays_on_the_list(self):
        past = datetime.now() - timedelta(days=40)
        r._write([{"job": "x", "when": f"{past:%Y-%m-%dT%H:%M:%S}", "text": "water", "repeat": r.Repeat("day")._asdict()}])
        self.assertLess(datetime.fromisoformat(r._waiting(datetime.now())[0]["when"]), datetime.now() + timedelta(days=1, minutes=1))


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("CI"), "asks the real Task Scheduler, only on the build computer")
class RealWindowsTests(unittest.TestCase):
    def test_the_task_scheduler_takes_every_kind(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r, "get_reminders_dir", return_value=Path(tmp)):
            for name, repeat in {**EVERY, "once": None}.items():
                when = datetime.now() + timedelta(days=3)
                job = f"HexvertTest-{name}"
                self.assertEqual(r._on_windows(when, "test", job, repeat), "", name)
                self.assertEqual(r._take_back(job), "", name)


if __name__ == "__main__":
    unittest.main()
