"""Writing, running and repairing programs, with a stand-in for the language model."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import code_helper, dev_agent
from core import confirm, undo, workshop
from core.tool_host import ToolError


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        undo.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.answers = []
        self.asked = []

        def text(request, **_):
            self.asked.append(request)
            return self.answers.pop(0) if self.answers else ""
        for p in (mock.patch("core.gemini.text", side_effect=text),
                  mock.patch("memory.config_manager.get_workspace_output_dir", return_value=self.home),
                  mock.patch.object(dev_agent, "folder", return_value=self.home),
                  mock.patch.object(dev_agent, "_show_in_editor", return_value=False),
                  mock.patch.object(confirm, "request", side_effect=lambda key, title, detail, run: run())):
            p.start()
            self.addCleanup(p.stop)

    def do(self, **p):
        return code_helper.code_helper(p)

    def test_write_edit_and_undo(self):
        self.answers = ["Here you go:\n```python\nprint('hi')\n```\nEnjoy", "print('hello')\n"]
        self.assertIn("Created", self.do(action="write", description="Write a program that says hi"))
        path = self.home / "says_hi.py"
        self.assertEqual(path.read_text(), "print('hi')\n")
        self.do(action="edit", file_path=str(path), description="say hello")
        self.assertEqual(path.read_text(), "print('hello')\n")
        undo.undo_last()
        self.assertEqual(path.read_text(), "print('hi')\n")

    def test_code_from_the_conversation_is_saved_as_it_is(self):
        self.do(action="write", code="x = 1", output_path="a?b")
        self.assertEqual((self.home / "a_b.py").read_text(), "x = 1\n")
        self.assertEqual(self.asked, [])

    def test_a_syntax_error_is_repaired_before_saving_is_reported(self):
        self.answers = ["print('hi'\n", "=== hi.py\nprint('hi')\n"]
        self.assertNotIn("Warning", self.do(action="write", description="hi", output_path="hi.py"))
        self.assertEqual((self.home / "hi.py").read_text(), "print('hi')\n")

    def test_no_answer_is_a_failure(self):
        for p in ({"action": "write", "description": "x"}, {"action": "explain", "code": "x"}, {"action": "edit"}, {"action": "?"},
                  {"action": "run", "file_path": "/nowhere.py"}):
            with self.assertRaises(ToolError):
                self.do(**p)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_success_is_the_exit_code(self):
        good = self.home / "good.py"
        good.write_text("import sys; print('0 errors, nothing failed', sys.argv[1:])")
        self.assertIn("['a b', 'c']", self.do(action="run", file_path=str(good), args="'a b' c"))
        for system, line, words in (("win32", r"'a b' C:\new\x.txt 'd e'", ["a b", r"C:\new\x.txt", "d e"]), ("linux", r"a\ b '#c'", ["a b", "#c"])):
            with mock.patch.object(workshop.sys, "platform", system):
                self.assertEqual(workshop._words(line), words)
        bad = self.home / "bad.py"
        bad.write_text("import sys; sys.exit(3)")
        with self.assertRaisesRegex(ToolError, "error code 3"):
            self.do(action="run", file_path=str(bad))
        slow = self.home / "slow.py"
        slow.write_text("print('up', flush=True)\nimport time; time.sleep(9)")
        result = workshop.run(workshop.command_for(slow), self.home, 1)
        self.assertTrue(result.ok and "still running" in result.note and result.output == "up", result)
        asks = self.home / "asks.py"
        asks.write_text("input('name? ')")
        self.assertIn("keyboard", workshop.run(workshop.command_for(asks), self.home, 5).note)

    def test_build_repairs_until_it_works(self):
        self.answers = ["raise SystemExit('no')\n", "=== p.py\nprint('works')\n"]
        said = self.do(action="build", description="a thing", output_path="p.py")
        self.assertIn("is written and works", said)
        self.assertIn("works", (self.home / "p.py").read_text())
        self.answers = ["1/0\n", "=== q.py\n1/0  # still\n", "=== q.py\n1/0  # again\n"]
        with self.assertRaisesRegex(ToolError, "after 3 tries.*ZeroDivision".replace(".*", r"[\s\S]*")):
            self.do(action="build", description="b", output_path="q.py")

    def test_a_project(self):
        self.answers = ["NAME: Greeter App\nSTART: main.py\n=== lib/words.py\nHELLO = 'hey'\n"
                        "=== main.py\nfrom lib.words import HELO\nprint(HELO)\n", "=== main.py\nfrom lib.words import HELLO\nprint(HELLO)\n"]
        said = dev_agent.dev_agent({"description": "greet"})
        place = self.home / "HexvertProjects" / "Greeter_App"
        self.assertIn("works", said)
        self.assertIn("hey", said)
        self.assertTrue((place / "lib/words.py").is_file())
        self.answers = ["NAME: Greeter App\nSTART: main.py\n=== ../../main.py\nprint(1)\n"]
        dev_agent.dev_agent({"description": "greet"})
        self.assertTrue((self.home / "HexvertProjects" / "Greeter_App_2" / "main.py").is_file())
        with self.assertRaises(ToolError):
            self.answers = ["I cannot do that."]
            dev_agent.dev_agent({"description": "greet"})


if __name__ == "__main__":
    unittest.main()
