"""The everyday helpers: places, spending, dates, cards, finding files, marked text, a slow computer, class notes, plain requests."""
import json
import os
import sys
import tempfile
import time
import unittest
import wave
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import everyday as tools
from actions import file_controller, pc_doctor, reminder, selected_text, study_cards
from core import class_notes, plain_requests, rundown, undo
from core.tool_host import ToolError


class Own(unittest.TestCase):
    """With a data folder of its own, and reminders that only are written down here."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top, self.set, self.dropped = Path(tmp.name).resolve(), [], []

        def set_one(text, when, repeat=None):
            self.set.append((text, when, repeat))
            return f"job{len(self.set)}", when
        for patch in (mock.patch("core.paths.get_user_data_dir", return_value=self.top), mock.patch.object(reminder, "set_reminder", set_one),
                      mock.patch.object(reminder, "drop_reminder", self.dropped.append)):
            patch.start()
            self.addCleanup(patch.stop)
        undo.clear()


class PlaceTests(Own):
    def test_put_find_and_change(self):
        ask = lambda action, thing="", place="": tools.where_is({"action": action, "thing": thing, "place": place})
        ask("put", "my passport", "in the blue drawer")
        ask("put", "spare house keys", "behind the clock")
        self.assertIn("blue drawer", ask("find", "the passport"))
        self.assertIn("behind the clock", ask("find", "house key"))
        self.assertIn("blue drawer", ask("find", "pasport"))
        self.assertIn("passport", ask("find", "blue drawer"))
        self.assertIn("Nothing is noted about umbrella", ask("find", "umbrella"))
        self.assertIn("Before, it was in the blue drawer", ask("put", "passport", "in my bag"))
        self.assertNotIn("drawer", ask("list"))
        undo.undo_last()
        self.assertIn("blue drawer", ask("find", "passport"))
        ask("forget", "passport")
        self.assertIn("Nothing is noted", ask("find", "passport"))


class SpendingTests(Own):
    def do(self, action, **given):
        return tools.spending({"action": action, **given})

    def test_sums(self):
        today = date.today()
        self.assertIn("₹200 for lunch", self.do("add", amount="200", what="lunch", category="food", currency="₹"))
        self.do("add", amount=49.5, what="bus", category="transport")
        self.do("add", amount=1000, what="shoes", category="shopping", date=f"{today - timedelta(days=400)}")
        self.assertIn("₹249.50. By kind: food ₹200, transport ₹49.50", self.do("total", period="week"))
        self.assertIn("₹1,249.50", self.do("total", period="all"))
        self.assertIn("₹200", self.do("total", category="food"))
        self.assertIn("No spending", self.do("total", what="cinema"))
        self.assertIn("bus (transport)", self.do("list"))
        self.do("remove", what="lunch")
        self.assertIn("₹49.50", self.do("total"))
        undo.undo_last()
        self.assertIn("₹249.50", self.do("total"))
        for bad in ({"amount": "much"}, {"amount": 0}, {"amount": 5, "date": "someday"}):
            with self.assertRaises(ToolError):
                self.do("add", what="x", **bad)


class DateTests(Own):
    def test_reminders_before_and_on_the_day(self):
        day = date.today() + timedelta(days=20)
        said = tools.expiry_dates({"action": "add", "what": "electricity bill", "date": f"{day}", "kind": "bill"})
        self.assertIn("is due on", said)
        self.assertEqual([w.date() for _, w, _ in self.set], [day - timedelta(days=2), day])
        tools.expiry_dates({"action": "add", "what": "Electricity bill", "date": f"{day}", "kind": "bill"})    # shown twice
        self.assertEqual(self.dropped, ["job1", "job2"])
        self.assertEqual(tools.expiry_dates({"action": "list"}).lower().count("electricity"), 1)
        tools.expiry_dates({"action": "remove", "what": "electricity"})
        self.assertEqual(self.dropped[2:], ["job3", "job4"])
        with self.assertRaisesRegex(ToolError, "over already"):
            tools.expiry_dates({"action": "add", "what": "old", "date": "2020-01-01"})


class CardTests(Own):
    def test_from_a_document_to_a_quiz(self):
        paper = self.top / "waves.txt"
        paper.write_text("A wave carries energy. " * 30)
        made = json.dumps([{"q": "What does a wave carry?", "a": "Energy"}, {"q": "Unit of frequency?", "a": "Hertz"}, {"q": "", "a": "x"}])
        with mock.patch("core.gemini.text", return_value=f"```json\n{made}\n```"):
            said = study_cards.study_cards({"action": "make", "file": str(paper), "daily_at": "18:30"})
        self.assertIn("2 cards are in the deck 'waves'", said)
        self.assertEqual(self.set[0][2].every, "day")
        asked = study_cards.study_cards({"action": "quiz"})
        self.assertIn("2 left today", asked)
        number = int(asked.split("Card ")[1].split(" ")[0])
        self.assertIn("1 left today", study_cards.study_cards({"action": "answer", "card": number, "knew": True}))
        self.assertIn("waves: 2 cards, 1 for today", study_cards.study_cards({"action": "decks"}))
        other = 3 - number
        self.assertIn("No more cards", study_cards.study_cards({"action": "answer", "card": other, "knew": False}))
        study_cards.study_cards({"action": "delete", "deck": "waves"})
        self.assertEqual(self.dropped, ["job1"])
        with mock.patch("core.gemini.text", return_value=""), self.assertRaisesRegex(ToolError, "did not give any"):
            study_cards.study_cards({"action": "make", "file": str(paper)})


class FindTests(Own):
    def find(self, **given):
        with mock.patch.object(file_controller, "allowed", side_effect=lambda p: p):
            return file_controller._find({"path": str(self.top), **given})

    def test_by_contents_and_age(self):
        (self.top / "doc1.txt").write_text("all about physics and waves")
        (self.top / "doc2.txt").write_text("a cake recipe")
        (self.top / "Physics-homework.pdf").write_bytes(b"%PDF broken")
        found = self.find(about="physics")
        self.assertIn("doc1.txt", found)
        self.assertNotIn("doc2.txt", found)
        self.assertLess(found.index("Physics-homework"), found.index("doc1"))
        self.assertIn("Physics-homework", self.find(extension="pdf", days=7, about="physics"))
        if os.name != "nt":                 # the time of a new name cannot be set back, so only the other way round
            self.assertIn("3 match", self.find(days=1))
        with self.assertRaises(ToolError):
            self.find()


class MarkedTextTests(unittest.TestCase):
    def setUp(self):
        self.front = SimpleNamespace(title="letter", app_name="kate", class_name="kate", window_id="7", pid=1)
        self.desk = mock.Mock(os_name="Windows")
        self.desk.get_active_window.side_effect = lambda: self.front
        self.desk.get_selected_text.return_value = "gimme the file"
        self.desk.get_clipboard_text.return_value = "earlier"
        for patch in (mock.patch.object(selected_text, "get_platform_adapter", return_value=self.desk), mock.patch.object(selected_text, "_last", None),
                      mock.patch.object(selected_text.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_is_read_and_replaced_in_the_same_program_only(self):
        with self.assertRaises(ToolError):
            selected_text.selected_text({"action": "replace", "text": "x"})
        self.assertIn("gimme the file", selected_text.selected_text({"action": "read"}))
        with mock.patch("core.keyboard.paste_text") as paste:
            self.assertIn("was replaced", selected_text.selected_text({"action": "replace", "text": "Could I have the file?"}))
            paste.assert_called_once_with("Could I have the file?")
            self.desk.set_clipboard_text.assert_called_with("earlier")
            self.front = SimpleNamespace(title="game", app_name="game", class_name="game", window_id="8", pid=2)
            self.assertIn("on the clipboard", selected_text.selected_text({"action": "replace", "text": "again"}))
            self.assertEqual(paste.call_count, 1)

    def test_nothing_is_pressed_in_a_terminal(self):
        self.front = SimpleNamespace(title="sh", app_name="konsole", class_name="konsole", window_id="9", pid=3)
        with self.assertRaises(ToolError):
            selected_text.selected_text({"action": "read"})
        self.desk.get_selected_text.assert_not_called()


class DoctorTests(unittest.TestCase):
    def look(self, memory=40, cpu=10, temp=50, free=100e9, plugged=True, days=1.0):
        programs = [{"name": "firefox", "cpu": 60.0, "memory": 4e9}, {"name": "kwin_x11", "cpu": 1.0, "memory": 9e9}]
        return pc_doctor.findings(programs, SimpleNamespace(cpu_percent=cpu, cpu_temp_c=temp, battery_percent=50, battery_plugged=plugged),
                                  SimpleNamespace(percent=memory), SimpleNamespace(percent=0, total=1), SimpleNamespace(free=free, total=500e9), days)

    def test_causes(self):
        self.assertEqual(self.look()[0], [])
        wrong = self.look(memory=93, cpu=95, temp=95, free=1e9, plugged=False, days=12)[0]
        self.assertEqual(len(wrong), 6)
        self.assertIn("Largest: firefox 3.7 GB.", wrong[0])
        self.assertIn("firefox 60%", wrong[1])

    def test_it_runs_here(self):
        with mock.patch.object(pc_doctor, "WATCH_SECONDS", 0.05):
            self.assertRegex(pc_doctor.pc_doctor({}), "Checked|Found")


class FakeMic:
    def __init__(self, callback=None, **_):
        self.callback = callback

    def start(self):
        for _ in range(25):
            self.callback(b"\1\0" * (class_notes.RATE // 10), 0, None, None)

    def stop(self):
        pass

    close = stop


class ClassNotesTests(Own):
    def setUp(self):
        super().setUp()
        self.vault = mock.Mock()
        self.vault.write_note.side_effect = lambda name, body, **k: self.top / f"{name}.md"
        for patch in (mock.patch("core.gemini.api_key", return_value="k"), mock.patch("core.sound_out.sd", SimpleNamespace(RawInputStream=FakeMic)),
                      mock.patch("core.live_audio._open", lambda kind, chosen, make, tell: make(None)), mock.patch.object(class_notes, "PIECE_SECONDS", 1),
                      mock.patch("core.vault_sync.get_vault_sync", return_value=self.vault)):
            patch.start()
            self.addCleanup(patch.stop)
        self.notes = class_notes.ClassNotes(lambda t: None)

    def test_pieces_become_one_note_and_the_sound_is_gone(self):
        with mock.patch.object(class_notes, "_write_down", side_effect=["Waves carry energy.", "[nothing]", "Homework: page 5."]) as wrote, \
                mock.patch("core.gemini.text", return_value="## Summary\nWaves.\n## To do\n- page 5") as asked:
            self.notes.start("Physics: waves")
            self.assertTrue(self.notes.running)
            self.assertIn("page 5", self.notes.stop())
        self.assertEqual(wrote.call_count, 3)
        self.assertIn("Waves carry energy.", asked.call_args[0][0])
        name, body = self.vault.write_note.call_args[0]
        self.assertIn("Physics waves", name)
        self.assertIn("Homework: page 5.", body)
        self.assertEqual(class_notes.unfinished(), [])

    def test_without_internet_the_recording_is_kept_for_later(self):
        with mock.patch.object(class_notes, "_write_down", side_effect=OSError("offline")), self.assertRaisesRegex(ToolError, "is safe"):
            self.notes.start("Maths")
            self.notes.stop()
        folder, = class_notes.unfinished()
        self.assertEqual(len(list(folder.glob("*.pcm"))), 3)
        with mock.patch.object(class_notes, "_write_down", return_value="words"), mock.patch("core.gemini.text", return_value="## Summary\nok"):
            self.assertIn("Maths", class_notes.finish(folder))
        self.assertEqual(class_notes.unfinished(), [])


class PlainRequestTests(unittest.TestCase):
    def test_what_is_certain_needs_no_model(self):
        read = plain_requests.read
        self.assertEqual(read("timer 10 minutes")["in_minutes"], 10)
        self.assertEqual(read("set a five minute timer")["in_minutes"], 5)
        self.assertEqual(read("remind me in half an hour to call mum"), {"message": "call mum", "in_minutes": 30})
        self.assertEqual(read("remind me to drink water in 2 hours"), {"message": "drink water", "in_minutes": 120})
        self.assertEqual(read("remind me to take my medicine every day at 8 am"), {"message": "take my medicine", "time": "08:00", "repeat": "daily"})
        self.assertEqual(read("remind me every friday at 18:30 to water the plants"),
                         {"message": "water the plants", "time": "18:30", "repeat": "weekly", "days": ["friday"]})
        self.assertEqual(read("remind me at 12 pm to eat")["time"], "12:00")
        self.assertEqual(read("show my reminders"), {"action": "list"})

    def test_what_is_not_goes_to_the_model(self):
        for text in ("remind me to call at 8", "remind me to pay on the 5th every month at 9 am", "remind me of mum", "remind me to go on monday at 9 am",
                     "what is a timer", "remind me at 25:00 to eat", "open the file and read it"):
            self.assertIsNone(plain_requests.read(text), text)


class RundownTests(unittest.TestCase):
    def test_a_slow_or_broken_part_is_left_out(self):
        parts = {"Weather": lambda: "sunny", "News": lambda: time.sleep(1) or "late", "Tasks": lambda: 1 / 0, "Calendar": lambda: ""}
        with mock.patch.object(rundown, "PARTS", parts):
            lines = rundown.gather(0.2).splitlines()
        self.assertEqual(lines[1:], ["Weather: sunny"])


if __name__ == "__main__":
    unittest.main()
