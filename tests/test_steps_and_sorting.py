"""Sorting a folder, and jobs of several steps with one yes."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import confirm, organizer, undo
from core.steps import Steps
from core.tool_host import DONE, FAILED, WAITING, Outcome, ToolError, judge


class Here(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        kept = mock.patch("core.paths.get_user_data_dir", return_value=self.top / "data")
        kept.start()
        self.addCleanup(kept.stop)
        undo.clear()
        self.addCleanup(undo.clear)
        self.box = self.top / "Downloads"
        self.box.mkdir()

    def files(self, *names):
        for name in names:
            path = self.box / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"this is {name}")

    def places(self):
        return {p.relative_to(self.box).as_posix() for p in self.box.rglob("*") if p.is_file() or p.is_symlink()}


class SortingTests(Here):
    def test_files_go_where_they_belong(self):
        self.files("Physics_Chapter-3 notes.pdf", "electricity_bill_dec.pdf", "IMG_20261201_101010.jpg", "Screenshot from 2026.png",
                   "setup.exe", "song.mp3", "holiday.zip", "random.xyz", "billion stars.pdf", "TV warranty card.jpg", "logo.png")
        organizer.apply(organizer.plan(self.box))
        self.assertEqual(self.places(), {
            "School/Physics_Chapter-3 notes.pdf", "Bills/electricity_bill_dec.pdf", "Photos/IMG_20261201_101010.jpg",
            "Screenshots/Screenshot from 2026.png", "Installers/setup.exe", "Audio/song.mp3", "Archives/holiday.zip", "Other/random.xyz",
            "Documents/billion stars.pdf", "Warranties/TV warranty card.jpg", "Images/logo.png"})

    def test_a_pdf_without_a_telling_name_is_looked_into(self):
        self.files("scan0001.pdf", "scan0002.pdf")
        with mock.patch.object(organizer, "_first_page", side_effect=lambda f: "Tax Invoice no. 7" if "1" in f.stem else "A poem"):
            made = organizer.plan(self.box)
        self.assertEqual([Path(m["dst"]).parent.name for m in made["moves"]], ["Bills", "Documents"])

    def test_running_downloads_links_and_hidden_files_stay(self):
        self.files("film.mkv", "film.mkv.part", "big.iso.crdownload", ".hidden", "a.txt")
        if os.name != "nt":
            (self.box / "link.txt").symlink_to("a.txt")
        made = organizer.plan(self.box)
        self.assertEqual([Path(m["src"]).name for m in made["moves"]], ["a.txt"])
        self.assertIn("film.mkv (still downloading)", made["preview"])
        organizer.apply(made)
        self.assertLessEqual({"film.mkv", "film.mkv.part", "big.iso.crdownload", ".hidden", "Documents/a.txt"}, self.places())

    def test_a_stuck_file_does_not_stop_the_rest_and_all_can_be_undone(self):
        self.files("a.txt", "b.txt", "c.mp3")
        before, real = self.places(), organizer._move
        def move(source, goal):
            if source.name == "a.txt" and goal.parent != self.box:
                raise PermissionError(13, "in use")
            real(source, goal)
        made = organizer.plan(self.box)
        with mock.patch.object(organizer, "_move", move):
            result = organizer.apply(made)
        self.assertEqual(self.places(), {"a.txt", "Documents/b.txt", "Audio/c.mp3"})
        self.assertIn("Moved 2 of 3", result["summary"])
        self.assertIn("a.txt (open in another program or locked)", result["summary"])
        self.assertIn("2 files are back", undo.undo_last())
        self.assertEqual(self.places(), before)
        self.assertEqual([p.name for p in self.box.iterdir() if p.is_dir()], [])

    def test_nothing_is_overwritten_and_a_folder_is_reused(self):
        self.files("documents/a.txt", "a.txt", "changing.txt")
        made = organizer.plan(self.box)
        (self.box / "changing.txt").write_text("it grew since the plan was made")
        organizer.apply(made)
        self.assertEqual(self.places(), {"documents/a.txt", "documents/a (2).txt", "changing.txt"})

    def test_it_can_be_undone_after_a_crash_in_the_middle(self):
        self.files("a.txt", "b.txt", "c.txt")
        before = self.places()
        real = organizer._move
        def move(source, goal):
            if source.name == "c.txt":
                raise KeyboardInterrupt
            real(source, goal)
        with mock.patch.object(organizer, "_move", move), self.assertRaises(KeyboardInterrupt):
            organizer.apply(organizer.plan(self.box))
        undo.clear()                                # as after a new start
        self.assertIn("2 files are back", undo.undo_last())
        self.assertEqual(self.places(), before)
        self.assertIn("nothing to undo", undo.undo_last())

    def test_the_users_own_way_and_places_that_are_left_alone(self):
        self.files("a.pdf", "b.pdf")
        made = organizer.plan(self.box, operations=[{"src": "a.pdf", "dst": "Physics/"}, {"src": "b.pdf", "dst": "B renamed.pdf"},
                                                    {"src": "gone.pdf", "dst": "x/"}])
        organizer.apply(made)
        self.assertEqual(self.places(), {"Physics/a.pdf", "B renamed.pdf"})
        for place in (Path(self.box.anchor), Path.home()):
            with self.assertRaises(ToolError):
                organizer.plan(place)
        with self.assertRaises(ToolError), mock.patch.object(organizer, "allowed", side_effect=ToolError("outside")):
            organizer.plan(self.box, operations=[{"src": "a.pdf", "dst": "../../elsewhere/a.pdf"}])


    def picked(self, **limits):
        return {Path(m["src"]).name for m in organizer.plan(self.box, **limits)["moves"]}

    def test_only_the_files_that_were_asked_for(self):
        self.files("a.zip", "B.ZIP", "c.rar", "Maths notes.pdf", "invoice 7.pdf", "cat.jpeg", "song.mp3", "zip codes.txt", "new.zip.crdownload")
        zips = {"a.zip", "B.ZIP"}
        for said in (["zip"], "zip files", ".zip", "*.zip", "Zips", ["the zip files"]):
            self.assertEqual(self.picked(only=said), zips, said)
        self.assertEqual(self.picked(only="archives"), zips | {"c.rar"})
        self.assertEqual(self.picked(only="pictures and music"), {"cat.jpeg", "song.mp3"})
        self.assertEqual(self.picked(only=["jpg"]), {"cat.jpeg"})
        self.assertEqual(self.picked(only="school files"), {"Maths notes.pdf"})
        self.assertEqual(self.picked(only="invoice"), {"invoice 7.pdf"})
        self.assertEqual(self.picked(only=["pdf"], without=["invoice"]), {"Maths notes.pdf"})
        self.assertEqual(self.picked(without="zip, pdf"), {"c.rar", "cat.jpeg", "song.mp3", "zip codes.txt"})
        old = time.time() - 40 * 86400
        os.utime(self.box / "a.zip", (old, old))
        self.assertEqual(self.picked(only="zip", days=7), {"B.ZIP"})
        self.assertEqual(self.picked(older=30), {"a.zip"})
        with self.assertRaisesRegex(ToolError, "no file there fits 'dmg'"):
            self.picked(only=["dmg"])
        made = organizer.plan(self.box, only="zip", into="Zips")
        self.assertNotIn("rar", made["preview"])
        organizer.apply(made)
        self.assertLessEqual({"Zips/a.zip", "Zips/B.ZIP", "c.rar", "song.mp3"}, self.places())


class Asked(Here):
    def setUp(self):
        super().setUp()
        self.shown, self.told, self.written = [], [], []
        confirm._question = None
        confirm.bind(show=lambda t, d: self.shown.append((t, d)), hide=lambda: None, log=self.written.append,
                     done=lambda t, r: self.told.append(r))
        self.addCleanup(confirm.bind, None, None)
        self.addCleanup(setattr, confirm, "_question", None)

    def say(self, words):
        confirm.asked_aloud()
        confirm.turn_over()
        confirm.hear(words)

    def until(self, what):
        end = time.monotonic() + 5
        while not what() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(what())


class OneYesTests(Asked):
    def test_a_spoken_yes_sorts_the_folder(self):
        from actions.workspace_tools import handle_organize_files
        self.files("a.txt", "b.mp3")
        self.assertEqual(judge(handle_organize_files({"folder": str(self.box)})).status, WAITING)
        self.assertIn("Documents (1): a.txt", self.shown[0][1])
        self.assertIn("did not hear a clear yes", confirm.answer(True))     # nobody has said anything yet
        self.say("wait, not yet")
        self.assertIn("did not hear", confirm.answer(True))
        self.assertEqual(self.places(), {"a.txt", "b.mp3"})
        self.say("yes go ahead")
        self.assertIn("Moved 2 of 2", confirm.answer(True))
        self.assertEqual(self.places(), {"Documents/a.txt", "Audio/b.mp3"})
        self.assertEqual(self.told, [])                                     # the answer was given already

    def test_a_long_job_reports_later(self):
        go = threading.Event()
        confirm.request("x", "Long", "d", lambda: go.wait(5) and "finished", spoken=True)
        self.say("yes")
        self.assertTrue(confirm.heard_yes())
        with mock.patch.object(confirm, "WAIT_FOR_RESULT", 0.05):
            self.assertIn("still running", confirm.answer(True))
        go.set()
        self.until(lambda: self.told == ["finished"])

    def test_a_yes_said_aloud_does_not_press_other_buttons(self):
        confirm.request("restart", "Restart", "", lambda: self.fail("restarted"))
        self.say("yes")
        self.assertFalse(confirm.heard_yes())
        with self.assertRaises(ToolError):
            confirm.answer(True)


class OnlySomeTests(Asked):
    def test_a_limit_is_never_lost(self):
        from actions.workspace_tools import handle_organize_files as sort
        self.files("a.zip", "b.txt")
        with self.assertRaisesRegex(ToolError, "has no filter"):
            sort({"folder": str(self.box), "filter": "zip"})
        self.assertIn("Sort 2 files", sort({"folder": str(self.box)}))
        confirm.asked_aloud()
        confirm.hear("yes only the zip files")
        self.assertFalse(confirm.heard_yes())
        said = sort({"folder": str(self.box), "only": ["zip"]})         # the new plan takes the place of the first
        self.assertIn("Sort 1 file in Downloads (zip)", said)
        self.assertNotIn("b.txt", said)
        confirm.asked_aloud()
        confirm.hear("yes")
        confirm.answer(True)
        self.assertEqual(self.places(), {"Archives/a.zip", "b.txt"})

    def test_a_yes_with_a_change_is_no_yes(self):
        from core.spoken_answer import yes_or_no
        for said in ("yes only zip files", "no only the zips", "ok but not the photos", "yes except pdfs", "haan sirf zip"):
            self.assertIsNone(yes_or_no(said), said)
        for said in ("yes", "just do it", "yes just go ahead", "haan kar do"):
            self.assertTrue(yes_or_no(said), said)


class StepsTests(Asked):
    def setUp(self):
        super().setUp()
        self.ran, self.fails = [], set()
        self.steps = Steps(self.known, self.run_one, self.written.append)

    def known(self, name, inputs):
        if name == "nothing":
            raise ToolError("there is no tool called nothing")
        return name, inputs

    def run_one(self, name, inputs):
        self.ran.append((name, inputs))
        return Outcome(FAILED, "the disk is full") if name in self.fails else Outcome(DONE, f"{name} gave {len(self.ran)}")

    def plan(self, *tools, **inputs):
        return self.steps.plan({"title": "Trip", "steps": [{"about": f"do {t}", "tool": t, "inputs": json.dumps(inputs)} for t in tools]})

    def test_one_yes_runs_all_of_them_in_order(self):
        self.steps.plan({"title": "Trip", "steps": [{"about": "Look", "tool": "web_search", "inputs": '{"query": "Goa"}'},
                                                    {"about": "Save", "tool": "file_controller", "inputs": '{"content": "Found: {{1}}"}'}]})
        self.assertEqual(self.ran, [])
        self.assertIn("2. Save\n     file controller (content: Found: {{1}})", self.shown[0][1])
        self.say("yes")
        self.assertIn("All 2 steps", confirm.answer(True))
        self.assertEqual(self.ran, [("web_search", {"query": "Goa"}), ("file_controller", {"content": "Found: web_search gave 1"})])
        self.assertEqual(len(self.shown), 1)

    def test_after_a_failed_step_the_next_ones_are_not_begun(self):
        self.fails = {"b"}
        self.plan("a", "b", "c")
        self.say("ok")
        with self.assertRaises(ToolError) as said:
            confirm.answer(True)
        self.assertEqual([name for name, _ in self.ran], ["a", "b"])
        for part in ("1 of 3 steps", "step 2: the disk is full", "1. done: do a", "Not done: 2. do b; 3. do c"):
            self.assertIn(part, str(said.exception))
        self.assertEqual(self.steps.at, "")

    def test_wrong_plans_are_refused_before_the_user_is_asked(self):
        for bad in ([], "x", [{"tool": "nothing", "inputs": "{}"}], [{"tool": "a", "inputs": "{oops"}], [{"tool": "do_steps", "inputs": "{}"}],
                    [{"tool": "a", "inputs": '{"x": "{{1}}"}'}], [{"tool": "a", "inputs": "{}"}] * 30):
            with self.assertRaises(ToolError):
                self.steps.plan({"steps": bad})
        self.assertEqual(self.shown, [])

    def test_it_can_be_stopped(self):
        def run(name, inputs):
            self.ran.append(name)
            self.steps.plan({"action": "stop"})
            return Outcome(DONE, "ok")
        self.steps._run = run
        self.plan("a", "b")
        self.say("yes")
        with self.assertRaisesRegex(ToolError, "the user stopped it"):
            confirm.answer(True)
        self.assertEqual(self.ran, ["a"])

    def test_what_the_plan_showed_is_not_asked_again_but_running_code_is(self):
        did = []
        def run(name, inputs):
            return Outcome(DONE, confirm.request(name, f"Do {name}", "", lambda: did.append(name) or "ok"))
        self.steps._run = run
        self.plan("restart", "code_run", "wifi")
        confirm.resolve(True)
        self.until(lambda: len(self.shown) == 2)
        self.assertEqual((self.shown[1][0], did), ("Do code_run", ["restart"]))
        confirm.resolve(True)
        self.until(lambda: self.told)
        self.assertEqual(did, ["restart", "code_run", "wifi"])

    def test_a_no_in_the_middle_ends_it(self):
        self.steps._run = lambda name, inputs: (_ for _ in ()).throw(AssertionError) if name == "c" else \
            judge_call(lambda: confirm.request(name, "Run code", "", lambda: self.fail("ran")))
        self.plan("code_run", "c")
        confirm.resolve(True)
        self.until(lambda: len(self.shown) == 2)
        confirm.resolve(False)
        self.until(lambda: self.told)
        self.assertIn("the user said no", self.told[0])


def judge_call(call):
    try:
        return judge(call())
    except ToolError as exc:
        return Outcome(FAILED, str(exc))


if __name__ == "__main__":
    unittest.main()
