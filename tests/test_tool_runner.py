"""How tool calls are run, repeated and reported to the model."""
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import call_guard, tool_host
from core.call_guard import CallGuard
from core.tool_host import DONE, FAILED, WAITING, Outcome, ToolError, judge, load_actions, load_plugins
from core.tool_runner import OWN_TOOLS, ToolRunner


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules) if m.startswith(("plugins.t_", "actions.t_"))])

    def file(self, name, code):
        (self.dir / name).write_text(textwrap.dedent(code))


class ToolFiles(Folder):
    def test_actions_are_found_run_and_judged(self):
        self.file("t_one.py", '''
            from core.tool_host import ToolError
            def go(parameters, player=None):
                if parameters.get("bad"): raise ToolError("no such thing")
                if parameters.get("crash"): 1 / 0
                return f"went {parameters['where']} {player}"
            TOOL = {"name": "go", "description": "goes", "handler": go,
                    "parameters": {"type": "OBJECT", "properties": {"where": {"type": "STRING"}, "l": {"type": "ARRAY"}}, "required": ["where"]}}
        ''')
        self.file("t_two.py", "TOOLS = [{'name': 'a b', 'description': 'x', 'handler': print}]")
        self.file("t_three.py", "import nothing_like_this")
        self.file("_skip.py", "1 / 0")
        with self.assertLogs("hexvert.tools", "WARNING"):
            tools = load_actions(self.dir)
        self.assertEqual(tools.names(), {"go"})
        self.assertEqual(tools.declarations()[0]["parameters"]["properties"]["l"]["items"], {"type": "STRING"})
        self.assertEqual(tools.run("go", {"where": "home"}, player="P", speak=1), Outcome(DONE, "went home P"))
        self.assertEqual(tools.run("go", {"where": "x", "bad": 1}), Outcome(FAILED, "no such thing"))
        self.assertIn("where", tools.run("go", {}).text)
        with self.assertLogs("hexvert.tools", "ERROR"):
            self.assertIn("ZeroDivisionError", tools.run("go", {"where": "x", "crash": 1}).text)
        self.assertIn("pip install nothing_like_this", next(t["error"] for t in tools.overview() if t["name"] == "t_three"))

    def test_plugins_can_be_switched_off_and_share_a_settings_form(self):
        for n in ("t_p1", "t_p2"):
            self.file(f"{n}.py", f'''
                PLUGIN = {{"name": "{n}", "description": "d", "scheduling": "silent"}}
                PLUGIN_SETTINGS = {{"namespace": "shared", "title": "T", "fields": [{{"key": "k"}}]}}
                def run(parameters, **extra): return sorted(extra)
            ''')
        self.file("t_p3.py", 'PLUGIN = {"name": "open_app", "description": "d"}\ndef run(p): pass')
        self.file("t_p4.py", "import plugins.t_helper")
        said = []
        with mock.patch("memory.config_manager.get_plugin_enabled", lambda n: n != "t_p2"), \
                mock.patch("memory.config_manager.get_plugin_config", return_value={"k": 1}), \
                self.assertLogs("hexvert.tools", "WARNING"):
            tools = load_plugins(self.dir, {"open_app"}, said.append)
        self.assertEqual([d["name"] for d in tools.declarations()], ["t_p1"])
        self.assertFalse(tools.run("t_p2").ok)
        self.assertEqual(tools.scheduling("t_p1"), "SILENT")
        self.assertTrue(tools.run("t_p1").ok)
        with mock.patch("memory.config_manager.get_plugin_config", return_value={"k": 1}):
            self.assertEqual([(f["namespace"], f["values"]) for f in tools.settings_forms()], [("shared", {"k": 1})])
        errors = {t["name"]: t["error"] for t in tools.overview()}
        self.assertIn("built-in tool", errors["open_app"])
        self.assertIn("t_helper.py", errors["t_p4"])
        self.assertIn("2 plugin(s)", said[0])

    def test_the_template_works(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("t_template", ROOT / "plugins/_template.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(tool_host.read_tool(module.PLUGIN, module.run, "x.py", "x").problem, "")
        self.assertIn("Total", module.run({"count": 2}))
        with self.assertRaises(ToolError):
            module.run({"sides": 1})


class Judging(unittest.TestCase):
    def test_plain_answers(self):
        for text in ("Error: disk", "Failed to open", "Could not find it", "Couldn't reach it", "Unknown action 'x'",
                     "Volume action failed: x", "Tool 'x' failed: y", "No such file"):
            self.assertEqual(judge(text).status, FAILED, text)
        for text in ("Opened Firefox.", "", None, "No files matching 'x' found.", "Error log saved to a.txt was opened"[6:],
                     "1. A story about how talks failed again"):
            self.assertEqual(judge(text).status, DONE, text)
        self.assertEqual(judge("[CONFIRMATION_PENDING] x").status, WAITING)


class Guard(unittest.TestCase):
    def setUp(self):
        self.guard = CallGuard()

    def run_call(self, tool, status=DONE, **args):
        held = self.guard.before(tool, args)
        if held is None:
            self.guard.after(tool, args, Outcome(status, "ok"))
        return held

    def test_a_repeated_playlist_opens_once(self):
        self.assertIsNone(self.run_call("youtube_video", action="play_mood_mix", query="lofi"))
        again = self.run_call("youtube_video", action="play_mood_mix", query="lofi")
        self.assertEqual(again.status, DONE)
        self.assertIn("not repeated", again.text)
        self.assertEqual(self.run_call("youtube_video", action="play", query="rock").status, FAILED)
        self.guard.new_request()
        self.assertIsNone(self.run_call("youtube_video", action="play", query="rock"))

    def test_several_different_tabs_are_fine(self):
        for n in range(8):
            self.assertIsNone(self.run_call("browser_control", action="go_to", url=f"https://{n}.com"))
        self.assertEqual(self.run_call("browser_control", action="go_to", url="https://9.com").status, FAILED)

    def test_keys_may_repeat_and_failures_may_be_tried_again(self):
        for _ in range(5):
            self.assertIsNone(self.run_call("computer_control", action="press", key="tab"))
        for _ in range(3):
            self.assertIsNone(self.run_call("open_app", FAILED, app_name="kate"))
        self.assertIn("Stop trying", self.run_call("open_app", app_name="kate").text)


class Runner(unittest.TestCase):
    def setUp(self):
        self.ui = mock.Mock(current_file="/tmp/a.pdf")
        self.runner = ToolRunner(self.ui, speak=print, say_line=print,
                                 actions_dir=ROOT / "actions", plugins_dir=ROOT / "plugins")

    def test_every_declaration_has_a_unique_name_and_a_runner(self):
        names = [d["name"] for d in self.runner.declarations()]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreater(len(names), 55)
        self.assertTrue({t["name"] for t in OWN_TOOLS} <= set(names))
        self.assertEqual([t["name"] for t in self.runner.plugins.overview() if not t["valid"]], [])

    def test_a_search_is_tried_twice_when_the_network_hiccups(self):
        with mock.patch.object(self.runner, "_perform", side_effect=[Outcome(FAILED, "timed out"), Outcome(DONE, "x")]) as p, \
                mock.patch("core.tool_runner.time.sleep"):
            self.assertTrue(self.runner.run("web_search", {"query": "x"}).ok)
            self.assertEqual(p.call_count, 2)

    def test_an_action_is_not_repeated_by_itself(self):
        with mock.patch.object(self.runner, "_perform", return_value=Outcome(FAILED, "timed out")) as p:
            self.assertFalse(self.runner.run("open_app", {"app_name": "x"}).ok)
            self.assertEqual(p.call_count, 1)
        self.assertEqual(self.runner.running, 0)

    def test_a_message_goes_out_at_once_and_once(self):
        hi = {"receiver": "Ana", "message_text": "hi", "platform": "WhatsApp"}
        # Never the real tool here: it would type into the chats of whoever runs the tests.
        with mock.patch.object(self.runner, "_perform", return_value=Outcome(DONE, "sent")) as did, mock.patch.object(call_guard, "REPEAT_SECONDS", 0):
            self.runner.new_request("text Ana hi")
            self.assertEqual(self.runner.run("send_message", hi).status, DONE)
            did.assert_called_once_with("whatsapp_send_message", {"action": "send", "contact": "Ana", "message": "hi"})
            self.assertIn("not sent again", self.runner.run("send_message", hi).text)
            self.assertEqual(did.call_count, 1)
            self.runner.run("send_message", {**hi, "receiver": "Bob"})
            self.runner.new_request("send it to Ana again")
            self.runner.run("send_message", hi)
            self.assertEqual(did.call_count, 3)

    def test_a_message_without_a_name_or_text_asks_for_it(self):
        for missing in ("receiver", "message_text"):
            inputs = {"receiver": "Ana", "message_text": "hi", "platform": "WhatsApp", missing: ""}
            out = self.runner.run("send_message", inputs)
            self.assertEqual(out.status, FAILED)
            self.assertIn(f"needs {missing}", out.text)

    def test_thanks_does_not_close_the_app(self):
        for text, quits in (("thanks, that is all for now", False), ("ok thank you", False), ("shut down hexvert", True),
                            ("goodbye", True), ("thanks, you can close now", True), ("band ho jao", True), ("", True)):
            self.runner.new_request(text)
            self.assertEqual(self.runner.user_wants_to_quit(), quits, text)

    def test_unknown_tool(self):
        self.assertEqual(self.runner.run("nope").status, FAILED)


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for name in ("Desktop", "Downloads", "Documents"):
            (self.home / name).mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")} | {"HOME": tmp.name, "USERPROFILE": tmp.name}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        from actions.file_controller import file_controller
        from core import undo, user_folders
        moved = mock.patch.object(user_folders, "_windows_setting", return_value=None)
        moved.start()
        self.addCleanup(moved.stop)
        undo.clear()
        self.undo = undo.undo_last
        self.do = lambda action, **args: file_controller({"action": action, **args})

    def fails(self, *words, **args):
        with self.assertRaises(ToolError) as caught:
            self.do(**args)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_write_append_read_and_undo(self):
        note = self.home / "Documents/a.txt"
        self.do("create_file", path="documents", name="a.txt", content="one\r\ntwo")
        self.assertEqual(note.read_bytes(), b"one\ntwo")
        self.do("write", path="Documents/a.txt", content="three", append=True)
        self.assertEqual(self.do("read", path="documents/a.txt"), "one\ntwo\nthree")
        self.undo()
        self.assertEqual(note.read_text(), "one\ntwo")
        self.undo()
        self.assertFalse(note.exists())

    def test_move_copy_rename_never_overwrite(self):
        d = self.home / "Downloads"
        (d / "a.txt").write_text("A")
        (d / "b.txt").write_text("B")
        self.fails("already", action="rename", path="downloads/a.txt", new_name="b.txt")
        self.do("copy", path="downloads/a.txt", destination="desktop")
        self.fails("already exists", action="move", path="downloads/a.txt", destination="desktop")
        self.do("move", path="downloads/b.txt", destination="documents/new/c.txt")
        self.assertEqual((self.home / "Documents/new/c.txt").read_text(), "B")
        self.undo()
        self.assertTrue((d / "b.txt").exists())
        self.undo()
        self.assertFalse((self.home / "Desktop/a.txt").exists())

    def test_outside_home_and_main_folders_are_left_alone(self):
        self.fails("outside", action="read", path="/etc/hostname")
        self.fails("outside", action="create_file", path="../../x.txt", content="x")
        self.fails("main folders", action="delete", path="documents")
        self.fails("main folders", action="move", path="desktop", destination="documents/x")
        self.fails("no action", action="explode")

    @unittest.skipUnless(sys.platform.startswith("linux"), "uses the Linux trash")
    def test_delete_goes_to_the_trash_and_back(self):
        f = self.home / "Documents/ö x.txt"
        f.write_text("keep")
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.home / ".local/share")}):
            import importlib
            import send2trash.plat_other as other
            importlib.reload(other)
            with mock.patch("send2trash.send2trash", other.send2trash):
                self.do("delete", path="documents/ö x.txt")
            self.assertFalse(f.exists())
            self.assertIn("is back", self.undo())
        self.assertEqual(f.read_text(), "keep")

    def test_find_largest_and_sorting_the_desktop(self):
        desk = self.home / "Desktop"
        for name, size in (("pic.PNG", 5), ("note.pdf", 50), ("app.desktop", 1), ("odd.xyz", 2)):
            (desk / name).write_bytes(b"x" * size)
        self.assertIn("note.pdf", self.do("find", extension="PDF"))
        self.assertIn("No file", self.do("find", name="nothing"))
        self.assertTrue(self.do("largest", path="desktop").split("\n")[1].endswith("note.pdf"))
        from actions import desktop
        from core import confirm
        shown = []
        confirm._question = None
        confirm.bind(lambda t, d: shown.append(t), lambda: None)
        self.addCleanup(confirm.bind, None, None)
        self.addCleanup(setattr, confirm, "_question", None)
        before = sorted(f.name for f in desk.iterdir())
        self.assertIn("Sort 1 file in Desktop (pdf)", desktop.desktop_control({"action": "organize", "only": ["pdf"]}))
        self.assertEqual(sorted(f.name for f in desk.iterdir()), before)        # nothing moves before the yes
        desktop.desktop_control({"action": "organize"})
        self.assertEqual(shown[-1], "Sort 3 files in Desktop")
        confirm.hear("yes", typed=True)
        confirm.answer(True)
        self.assertEqual(sorted(f.relative_to(desk).as_posix() for f in desk.rglob("*.*")),
                         ["Documents/note.pdf", "Images/pic.PNG", "Other/odd.xyz", "app.desktop"])
        self.undo()
        self.assertEqual(sorted(f.name for f in desk.iterdir()), before)


class Memory(unittest.TestCase):
    def setUp(self):
        from memory import memory_manager as mm
        self.mm = mm
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(mm, "MEMORY_PATH", Path(tmp.name) / "m.json")
        p.start()
        self.addCleanup(p.stop)

    def test_remember_search_forget(self):
        mm = self.mm
        mm.save_memory({})
        mm.remember("sister_name", "Ayse", "relationships")
        mm.update_memory({"identity": {"name": {"value": "Rma"}, "city": "Delhi"}, "notes": {"x": ""}})
        self.assertIn("Ayse", mm.search_memory("sister"))
        self.assertIn("Nothing is stored", mm.search_memory("coffee"))
        self.assertEqual(len(mm.all_entries_for_ui()), 3)
        prompt = mm.format_memory_for_prompt(mm.load_memory())
        self.assertIn("Name: Rma", prompt)
        self.assertIn("sister name: Ayse", prompt)
        self.assertIn("Forgot", mm.forget("city", "identity"))
        self.assertIn("no city", mm.forget("city", "identity"))

    def test_the_prompt_stays_short_but_names_the_rest(self):
        mm = self.mm
        mm.save_memory({"preferences": {f"thing_{n}": {"value": "x" * 60, "updated": f"2026-01-{n+1:02}"} for n in range(28)} | {f"other_{n}": {"value": "y", "updated": "2025-01-01"} for n in range(60)},
                        "relationships": {"old_friend": {"value": "Bo " * 100, "updated": "2020-01-01"}}})
        prompt = mm.format_memory_for_prompt(mm.load_memory())
        self.assertLess(len(prompt), 1700)
        self.assertIn("old friend", prompt)
        self.assertIn("more", prompt)

    def test_a_broken_file_is_kept_and_sessions_are_read_once(self):
        mm = self.mm
        mm.MEMORY_PATH.write_text("{broken")
        with self.assertLogs("hexvert.memory", "ERROR"):
            mm.save_session_summary("Planned a trip", "English")
        self.assertEqual(mm.MEMORY_PATH.with_suffix(".unreadable.json").read_text(), "{broken")
        self.assertEqual(mm.pop_last_session()["summary"], "Planned a trip")
        self.assertIsNone(mm.pop_last_session())

    def test_topics(self):
        from actions import background_monitor as bm
        self.assertIn("Following", bm.add_monitor("Space news"))
        self.assertIn("already", bm.add_monitor("space news"))
        self.assertIn("does not follow", bm.add_monitor("bitcoin price"))
        story = [{"title": "Moon base", "snippet": "s", "source": "BBC", "url": ""}]
        with mock.patch("actions.web_search.news_results", return_value=story):
            self.assertEqual(len(bm.check_all()), 1)
            self.assertEqual(bm.check_all(), [])
        self.assertIn("No longer", bm.remove_monitor("space"))
        self.assertEqual(bm.list_monitors(), [])


class Smaller(unittest.TestCase):
    def test_search_falls_back_and_fails_honestly(self):
        from actions import web_search as ws
        hit = [{"title": "T", "snippet": "S", "url": "U", "source": ""}]
        with mock.patch.object(ws, "_ask_gemini", return_value="") as g, mock.patch.object(ws, "_duckduckgo", return_value=hit) as d:
            for mode in ("search", "research", "price", "news", "compare"):
                out = ws.web_search({"query": "q", "mode": mode, "items": ["a", "b"] if mode == "compare" else []})
                self.assertIn("1. T", out, mode)
            d.return_value = []
            with self.assertRaises(ToolError):
                ws.web_search({"query": "q"})
            g.return_value = "answer"
            self.assertEqual(ws.web_search({"query": "q"}), "answer")

    def test_quota_pauses_gemini_search(self):
        from actions import web_search as ws
        with mock.patch("core.gemini.call", side_effect=RuntimeError("429 RESOURCE_EXHAUSTED")) as call, \
                mock.patch.object(ws, "_gemini_rests_until", 0.0), self.assertLogs("hexvert.search", "WARNING"):
            self.assertEqual(ws._ask_gemini("x"), "")
            self.assertEqual(ws._ask_gemini("x"), "")
            self.assertEqual(call.call_count, 1)

    def test_reminder_commands(self):
        from actions import reminder as r
        with self.assertRaisesRegex(ToolError, "past"):
            r.reminder({"date": "2020-01-01", "time": "10:00", "message": "x"})
        with self.assertRaisesRegex(ToolError, "not a date"):
            r.reminder({"date": "tomorrow", "time": "10:00", "message": "x"})
        import xml.dom.minidom as dom
        from datetime import datetime
        dom.parseString(r._task_xml(datetime(2099, 1, 2), Path("a & b.ps1")).encode("utf-16"))
        for repeat in (r.Repeat("day"), r.Repeat("week", (0, 3)), r.Repeat("month", day=30), r.Repeat("year")):
            dom.parseString(r._task_xml(datetime(2099, 1, 2), Path("a.ps1"), repeat).encode("utf-16"))
        script = r._toast_script("it's <b>")
        dom.parseString(script.split("LoadXml('")[1].split("')\n")[0].replace("''", "'"))

    def test_system_monitor_waits_for_a_lasting_load(self):
        from actions import system_monitor as sm
        stats = SimpleNamespace(cpu_percent=99, ram_percent=10, cpu_temp_c=None, gpu_percent=None)
        with mock.patch.object(sm, "get_platform_adapter", return_value=mock.Mock(get_system_stats=lambda **k: stats)):
            m = sm.SystemMonitor()
            self.assertEqual([bool(m.check()) for _ in range(7)], [False, False, True, False, False, False, False])


if __name__ == "__main__":
    unittest.main()
