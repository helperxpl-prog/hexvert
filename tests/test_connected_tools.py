"""tests/test_connected_tools.py — To-do, calendar, documents, smart home, routines."""
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import action_gate, confirm, notif_watch, routines
from core.comms_bridge import CommsBridge
from core.file_rag import LocalFileRAG
from core.habitat_iot import HabitatIoTBridge
from core.tasks.todo_store import TodoStore, parse_due
from core.tools.router import build_default_router
from core.tools.schemas import AI_TOOLS, TOOL_SCHEMAS, validate_tool_args

NOW = datetime(2026, 12, 29, 16, 0)      # a Tuesday


class DueTimeTests(unittest.TestCase):
    def test_times_as_people_write_them(self):
        for text, want in (
            ("18:30", "2026-12-29T18:30:00"), ("9am", "2026-12-30T09:00:00"), ("tomorrow", "2026-12-30T09:00:00"),
            ("tomorrow 7pm", "2026-12-30T19:00:00"), ("fri 7:15 pm", "2027-01-01T19:15:00"),
            ("tuesday 9am", "2027-01-05T09:00:00"), ("in 20 min", "2026-12-29T16:20:00"),
            ("2 hours", "2026-12-29T18:00:00"), ("12am", "2026-12-30T00:00:00"),
            ("2026-12-31T08:00", "2026-12-31T08:00:00"), ("2026-12-31", "2026-12-31T09:00:00"),
        ):
            self.assertEqual(parse_due(text, now=NOW), want, text)
        self.assertIsNone(parse_due("", now=NOW))
        for bad in ("soon", "25:00", "13pm", "monkey 9am", "9:75"):
            with self.assertRaises(ValueError, msg=bad):
                parse_due(bad, now=NOW)

    def test_times_with_a_zone_become_local(self):
        got = datetime.fromisoformat(parse_due("2026-12-31T08:00:00Z", now=NOW))
        self.assertIsNone(got.tzinfo)


class ToolTests(unittest.TestCase):
    def test_every_offered_tool_has_a_schema_and_a_handler(self):
        have = build_default_router().registered_tools()
        for name in AI_TOOLS:
            self.assertIn(name, TOOL_SCHEMAS)
            self.assertIn(name, have)

    def test_the_app_offers_them_to_the_ai(self):
        from core.tool_runner import ToolRunner
        root = Path(__file__).resolve().parent.parent
        runner = ToolRunner(mock.Mock(), speak=print, say_line=print,
                            actions_dir=root / "actions", plugins_dir=root / "plugins")
        self.assertLessEqual(set(AI_TOOLS), {d["name"] for d in runner.declarations()})

    def test_numbers_from_the_model_are_accepted(self):
        ok, args, err = validate_tool_args("snooze_task", {"task_id_or_title": 3, "minutes": 10.0})
        self.assertTrue(ok, err)
        self.assertEqual(args, {"task_id_or_title": "3", "minutes": 10})

    def test_deleted_task_can_be_undone(self):
        from core import undo
        with tempfile.TemporaryDirectory() as td:
            store = TodoStore(Path(td) / "t.db")
            with mock.patch("core.tasks.todo_store.get_todo_store", return_value=store):
                store.add_task("Buy milk", due_at="2030-01-01T10:00", priority="high")
                r = build_default_router().dispatch("delete_task", {"task_id_or_title": "milk"})
                self.assertTrue(r.ok)
                self.assertEqual(store.list_tasks(), [])
                undo.undo_last()
                back = store.list_tasks()[0]
                self.assertEqual((back.title, back.due_at, back.priority), ("Buy milk", "2030-01-01T10:00:00", "high"))

    def test_a_due_task_reminds_once(self):
        said = []
        with tempfile.TemporaryDirectory() as td:
            store = TodoStore(Path(td) / "t.db", on_remind_fn=lambda t: said.append(t.title))
            store.add_task("Stretch", due_at="2020-01-01T10:00")
            store.poll_reminders()
            store.poll_reminders()
        self.assertEqual(said, ["Stretch"])

    def test_calendar_text_cannot_break_the_file(self):
        with tempfile.TemporaryDirectory() as td:
            cb = CommsBridge(Path(td) / "c.ics")
            cb.add_local_event("Gym\r\nEND:VEVENT", NOW, location="a\nb")
            self.assertEqual([e.summary for e in cb.load_events()], ["Gym END:VEVENT"])

    def test_uploading_to_a_board_waits_for_the_user(self):
        ran = []
        with mock.patch.object(confirm, "request", side_effect=lambda **kw: "waiting"):
            out = action_gate.check("arduino_compile_and_upload", {"upload": True, "port": "/dev/x", "code": "c"},
                                    lambda: ran.append(1))
        self.assertEqual((out, ran), ("waiting", []))
        self.assertIsNone(action_gate.check("arduino_compile_and_upload", {"code": "c"}, lambda: ""))


class DocumentTests(unittest.TestCase):
    def test_finds_text_skips_private_files_and_forgets_deleted_ones(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / ".hidden-parent" / "docs"
            root.mkdir(parents=True)
            (root / "physics.md").write_text("Entropy never decreases in a closed system.")
            (root / "cooking.md").write_text("Boil the pasta for nine minutes.")
            (root / "api_keys.json").write_text('{"entropy": "SECRET-VALUE"}')
            rag = LocalFileRAG(Path(td) / "r.db")
            self.assertEqual(rag.index_folder(root)["indexed"], 2)
            self.assertEqual(rag.index_folder(root)["skipped_unchanged"], 2)
            hits = rag.search_local_docs("where do I mention entropy")
            self.assertEqual(hits[0].filename, "physics.md")
            self.assertNotIn("SECRET-VALUE", " ".join(h.snippet for h in hits))
            (root / "physics.md").unlink()
            rag.index_folder(root)
            self.assertNotIn("physics.md", [h.filename for h in rag.search_local_docs("entropy")])


class SmartHomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls = calls = []
        states = [("light.lamp_7", "Desk Lamp"), ("switch.fan_2", "Bedroom Fan"), ("lock.front", "Front Door"),
                  ("light.hall_a", "Hall Left"), ("light.hall_b", "Hall Right")]

        class H(BaseHTTPRequestHandler):
            def _send(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._send([{"entity_id": e, "attributes": {"friendly_name": n}} for e, n in states])

            def do_POST(self):
                calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self._send([])

            def log_message(self, *a):
                pass

        cls.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.hub = HabitatIoTBridge(base_url=f"http://127.0.0.1:{cls.srv.server_port}", token="t")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_names_find_the_real_device(self):
        self.calls.clear()
        self.assertTrue(self.hub.run_text_command("dim desk lamp to 30%").ok)
        self.assertTrue(self.hub.run_text_command("turn off the bedroom fan").ok)
        self.assertEqual(self.calls, [
            ("/api/services/light/turn_on", {"entity_id": "light.lamp_7", "brightness_pct": 30}),
            ("/api/services/switch/turn_off", {"entity_id": "switch.fan_2"})])

    def test_unknown_unclear_and_locks_are_refused(self):
        self.calls.clear()
        self.assertIn("No device", self.hub.run_text_command("turn on toaster").message)
        self.assertIn("Several", self.hub.run_text_command("turn on hall").message)
        self.assertFalse(self.hub.run_text_command("turn off front door").ok)
        self.assertFalse(self.hub.run_text_command("turn off lock.front").ok)
        self.assertEqual(self.calls, [])

    def test_not_set_up_says_so(self):
        r = HabitatIoTBridge(base_url="", token="").run_text_command("turn on lamp")
        self.assertFalse(r.ok)
        self.assertIn("not set up", r.message)


class NotificationTests(unittest.TestCase):
    def test_reads_busctl_lines(self):
        line = json.dumps({"type": "method_call", "member": "Notify", "payload": {"data": [
            "Mail", 0, "", "Hi", "Body", [], {"urgency": {"type": "y", "data": 2}}, 5000]}})
        self.assertEqual(notif_watch.parse(line), ("Mail", "Hi", "Body", "high"))
        self.assertIsNone(notif_watch.parse("garbage"))


class RoutineTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        p = mock.patch.object(routines, "_path", return_value=Path(td.name) / "routines.json")
        p.start()
        self.addCleanup(p.stop)

    def test_starters_save_rename_delete(self):
        self.assertIn("Study mode", routines.load())
        routines.save("Movie night", ["volume 40%", "SILENCE on", ""])
        self.assertEqual(routines.load()["Movie night"], ["volume 40", "silence on"])
        routines.save("Film", ["volume 10"], replaces="Movie night")
        self.assertNotIn("Movie night", routines.load())
        self.assertTrue(routines.delete("film"))
        for name in list(routines.load()):
            routines.delete(name)
        self.assertEqual(routines.load(), {})       # the starters do not come back

    def test_only_harmless_steps_are_allowed(self):
        for bad in ("run rm -rf ~", "open /bin/sh", "open --help", "open a; b", "web file:///etc/passwd",
                    "web javascript:alert(1)", "volume 900", "timer 0", "unit bob", "say", "send hi"):
            with self.assertRaises(ValueError, msg=bad):
                routines.check_step(bad)
        self.assertEqual(routines.check_step("web example.com/a"), ("web", "https://example.com/a"))

    def test_phrases(self):
        self.assertEqual(routines.match_phrase("Start study mode!"), "Study mode")
        self.assertEqual(routines.match_phrase("study mode"), "Study mode")
        self.assertIsNone(routines.match_phrase("what is study mode"))
        self.assertIsNone(routines.match_phrase(""))

    def test_run_carries_on_after_a_failure(self):
        routines.save("Mix", ["volume 20", "silence on", "timer 5", "say Hello"])
        adapter, pm, said = mock.Mock(), mock.Mock(), []
        adapter.volume_control.return_value = mock.Mock(ok=False, message="no mixer")
        adapter.set_dnd.return_value = mock.Mock(ok=True, message="Quiet")
        with mock.patch("core.platform.get_platform_adapter", return_value=adapter), \
                mock.patch("core.protocols.get_protocol_manager", return_value=pm):
            out = routines.run("mix", say=said.append)
        self.assertIn("Quiet", out)
        self.assertIn("Did not work: no mixer", out)
        pm.start_pomodoro.assert_called_once_with(minutes=5)
        self.assertEqual(said, ["Hello"])

    def test_the_settings_page(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from core.routines_ui import RoutinesPage
        ran = []
        page = RoutinesPage(input_style="", on_run=ran.append)
        page._pick.setCurrentIndex(page._pick.count() - 1)
        page._name.setText("Late")
        page._steps.setPlainText("volume 10\nfly away")
        page._do_run()
        self.assertEqual(ran, [])
        self.assertIn("not a step", page._note.text())
        page._steps.setPlainText("volume 10")
        page._do_run()
        self.assertEqual(ran, ["Late"])
        page._do_delete()
        self.assertIn("Late", routines.load())
        page._do_delete()
        self.assertNotIn("Late", routines.load())
        page.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
