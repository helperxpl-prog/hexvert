"""What the model is offered, how its calls are put right, and what Hexvert knows by itself."""
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from actions import reminder, web_search
from core import confirm, handbook, live_link, tool_shelf
from core.intent_router import MODE_DOCS, tools_for_request
from core.tool_host import DONE, FAILED, WAITING, Outcome, ToolError
from core.tool_inputs import fit
from core.tool_runner import ToolRunner


def runner():
    return ToolRunner(mock.Mock(current_file=""), speak=print, say_line=print, actions_dir=ROOT / "actions", plugins_dir=ROOT / "plugins")


class ShelfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner = runner()
        cls.all = cls.runner.declarations()
        cls.short = tool_shelf.compact(cls.all)

    def test_nothing_gets_lost_and_the_list_is_much_shorter(self):
        special = self.short[-1]
        self.assertEqual(special["name"], tool_shelf.NAME)
        direct = {d["name"] for d in self.short[:-1]}
        self.assertEqual(direct | set(special["parameters"]["properties"]["name"]["enum"]), {d["name"] for d in self.all})
        self.assertLess(len(self.short), 42)
        self.assertLess(len(json.dumps(self.short)), 0.75 * len(json.dumps(self.all)))

    def test_every_line_names_a_real_tool_and_the_inputs_it_needs(self):
        real = {d["name"]: d["parameters"] for d in self.all}
        for name, line in tool_shelf.SHELF.items():
            self.assertIn(name, real)
            for needed in real[name].get("required") or []:
                self.assertIn(needed, line, name)

    def test_a_special_call_is_run_like_any_other(self):
        with mock.patch.object(self.runner, "_perform", return_value=Outcome(DONE, "x")) as did:
            self.runner.run("special_tool", {"name": "weather_report", "inputs": '{"city": "Pune"}'})
            did.assert_called_with("weather_report", {"city": "Pune"})
            self.runner.run("special_tool", {"name": "weather_report", "city": "Goa"})
            did.assert_called_with("weather_report", {"city": "Goa"})
            self.runner.run("special_tool", {"name": "special_tool", "inputs": '{"name": "weather_report", "inputs": "{\\"city\\": \\"Leh\\"}"}'})
            did.assert_called_with("weather_report", {"city": "Leh"})
            self.assertEqual(self.runner.run("special_tool", {"name": "weather_report", "inputs": "{oops"}).status, FAILED)
            self.assertEqual(did.call_count, 3)
        self.assertEqual(self.runner.running, 0)

    def test_the_shelf_is_no_way_around_the_confirmation(self):
        confirm.bind(lambda *a: None, lambda: None)
        self.addCleanup(confirm.bind, None, None)
        for name, inputs in (("vesktop_send_message", {"target": "Sam", "message": "hi"}), ("desktop_suite", {"action": "WiFi", "target": "off"}),
                             ("whatsapp_send_message", {"contact": "Sam", "message": "hi"})):
            with mock.patch.object(self.runner, "_perform", return_value=Outcome(DONE, "typed")) as did, \
                    mock.patch("core.action_gate.Draft") as typed:
                typed.return_value.discard.return_value = ""
                self.assertEqual(self.runner.run("special_tool", {"name": name, "inputs": json.dumps(inputs)}).status, WAITING, name)
                for call in did.call_args_list:                 # typed at most, never sent
                    self.assertEqual(call.args[1]["draft"], "new", name)
                typed.return_value.send.assert_not_called()
            confirm.resolve(False)

    def test_a_message_goes_to_the_plugin_of_its_app(self):
        def goes(platform):
            return self.runner._unwrap("send_message", {"receiver": "Sam", "message_text": "hi", "platform": platform})
        self.assertEqual(goes("WhatsApp"), ("whatsapp_send_message", {"action": "send", "contact": "Sam", "message": "hi"}))
        self.assertEqual(goes("discord")[0], "vesktop_messenger")
        self.assertEqual(goes("Telegram")[0], "send_message")
        with mock.patch.object(self.runner.plugins, "_is_enabled", return_value=False):
            self.assertEqual(goes("WhatsApp")[0], "send_message")

    def test_an_unknown_name_gets_a_hint(self):
        self.assertIn("window_control", self.runner.run("windows_control", {}).text)

    def test_typed_requests(self):
        cloud = {d["name"] for d in tools_for_request(self.all, MODE_DOCS, "gemini")}
        self.assertTrue({"create_pptx", "media_control", "special_tool"} <= cloud)
        local = {d["name"] for d in tools_for_request(self.all, MODE_DOCS, "ollama")}
        self.assertNotIn("media_control", local)
        self.assertIn("file_controller", {d["name"] for d in tools_for_request(self.all, "GENERAL", "groq")})


class InputTests(unittest.TestCase):
    SPEC = {"properties": {"app_name": {"type": "STRING"}, "action": {"type": "STRING", "enum": ["volume_up", "mute"]},
                           "count": {"type": "INTEGER"}, "save": {"type": "BOOLEAN"}, "rows": {"type": "ARRAY", "items": {"type": "OBJECT"}}},
            "required": ["app_name"]}

    def test_what_is_clear_is_put_right(self):
        self.assertEqual(fit(self.SPEC, {"name": "Kate", "action": "Volume Up", "count": "30%", "save": "yes", "rows": '[{"a": 1}]'}),
                         {"app_name": "Kate", "action": "volume_up", "count": 30, "save": True, "rows": [{"a": 1}]})
        self.assertEqual(fit(self.SPEC, {"appName": "Kate", "rows": {"a": 1}, "count": 2.0}), {"app_name": "Kate", "rows": [{"a": 1}], "count": 2})

    def test_what_is_not_clear_is_left_alone(self):
        for given in ({"app_name": "x", "action": "louder", "count": "many", "save": "perhaps", "rows": ["[broken"], "extra": 1},
                      {"one": 1, "two": 2}, {"app_name": None, "count": None}):
            self.assertEqual(fit(self.SPEC, given), given)
        self.assertEqual(fit({}, {"a": "1"}), {"a": "1"})


class HandbookTests(unittest.TestCase):
    def test_it_finds_the_right_page(self):
        for question, title in (("wifi connected but no internet", "No internet although Wi-Fi is connected"), ("excel sum shortcut", "Excel and tables"),
                                ("headset won't pair", "Bluetooth does not connect"), ("no sound", "No sound"), ("error 429 quota", "Gemini key and free limits"),
                                ("how do I flush dns on windows", "Reset the network on Windows"), ("undo last commit", "Git problems"),
                                ("mute in zoom", "Video calls"), ("my computer is slow", "Slow computer")):
            self.assertEqual(handbook.search(question)[0].title, title, question)
        self.assertEqual(handbook.search("capital of France"), [])
        self.assertEqual(handbook.search(""), [])

    def test_other_systems_only_when_they_are_named(self):
        with mock.patch.object(handbook, "HERE", "linux"):
            self.assertNotIn("Reset the network on Windows", [s.title for s in handbook.search("reset network dns", 9)])
            self.assertIn("Reset the network on Windows", [s.title for s in handbook.search("reset network dns windows", 9)])

    def test_the_users_own_pages_count_too(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(handbook, "get_user_config_dir", return_value=tmp):
            folder = Path(tmp, "handbook")
            folder.mkdir()
            (folder / "my.md").write_text("## Office printer | xylo\nIt is on floor 3.\n", encoding="utf-8")
            self.assertEqual(handbook.search("xylo printer")[0].text, "It is on floor 3.")

    def test_it_ships_with_every_build(self):
        for file in ("hexvert-linux.spec", "hexvert-macos.spec", "build_windows.py"):
            self.assertIn("handbook", (ROOT / file).read_text(encoding="utf-8"), file)


class ReminderTimeTests(unittest.TestCase):
    NOW = datetime(2026, 12, 30, 14, 0)

    def when(self, **given):
        return f"{reminder._when(given, self.NOW):%d %H:%M}"

    def test_times(self):
        self.assertEqual(self.when(in_minutes="20"), "30 14:20")
        self.assertEqual(self.when(time="18:30"), "30 18:30")
        self.assertEqual(self.when(time="08:00"), "31 08:00")
        self.assertEqual(self.when(time="08:00", date="2026-12-30"), "30 08:00")     # in the past, and refused later on
        for bad in ({}, {"in_minutes": "soon"}, {"time": "late"}):
            with self.assertRaises(ToolError):
                self.when(**bad)


class PageTests(unittest.TestCase):
    def test_only_the_words_are_read(self):
        page = web_search._PageText()
        page.feed("<title>T</title><nav>menu</nav><script>x()</script><p>First <b>line</b></p><svg><g></svg><table><tr><td>a1</td><td>b2</td></table>")
        self.assertEqual((page.title, page.text), ("T", "First line\n| a1 | b2"))

    def test_the_users_own_network_is_not_read(self):
        for url in ("http://127.0.0.1/", "http://192.168.1.1/", "http://[::1]/", "file:///etc/passwd", "http://localhost:8123"):
            with self.assertRaises(ToolError), mock.patch("requests.get") as get:
                web_search.page_text(url)
            get.assert_not_called()

    def test_nor_through_a_redirect(self):
        answer = mock.Mock(is_redirect=True, headers={"Location": "http://127.0.0.1/secret"})
        with mock.patch("requests.get", return_value=answer) as get, mock.patch.object(web_search, "_is_public", side_effect=[True, False]), \
                self.assertRaises(ToolError):
            web_search.page_text("https://example.com")
        self.assertEqual(get.call_count, 1)


class ModelTests(unittest.TestCase):
    def test_another_model_takes_over_and_the_first_comes_back(self):
        choice = live_link.ModelChoice()
        with mock.patch("core.live_link.time.monotonic") as clock:
            clock.return_value = 1000.0
            first, wait = choice.pick()
            self.assertEqual((first, wait), (live_link.MODELS[0], 0.0))
            self.assertEqual(choice.blame("1011 None. You exceeded your current quota, please check your plan"), "limit")
            self.assertGreater(choice.pick(stay=True)[1], 0)
            self.assertEqual(choice.pick(), (live_link.MODELS[1], 0.0))
            for _ in live_link.MODELS[1:]:
                choice.blame("429 RESOURCE_EXHAUSTED")
                choice.pick()
            self.assertGreater(choice.pick()[1], 0)
            clock.return_value = 1100.0
            self.assertEqual(choice.pick(), (live_link.MODELS[0], 0.0))
        self.assertEqual(choice.blame("1011 internal error"), "")
        self.assertEqual(choice.blame("1008 models/x is not found for API version v1beta"), "missing")

    def test_what_each_generation_is_asked(self):
        from google.genai import types
        tools = [{"name": "a", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}},
                 {"name": "b", "description": "d", "parameters": {"type": "OBJECT", "properties": {}}, "behavior": "NON_BLOCKING"}]

        def asked(model, thinking):
            with mock.patch("memory.config_manager.get_thinking_enabled", return_value=thinking):
                config = live_link.build_config(types, instructions="i", tools=tools, voice="Charon", handle=None, extras=live_link.Extras(), model=model)
            behaviors = [f.behavior and f.behavior.value for f in config.tools[0].function_declarations]
            return behaviors, config.thinking_config
        self.assertEqual(asked("models/gemini-4-live", False), (["BLOCKING", "NON_BLOCKING"], None))
        self.assertEqual(asked("models/gemini-4-live", True), (["BLOCKING", "NON_BLOCKING"], None))
        with mock.patch("memory.config_manager.get_thinking_enabled", return_value=True):
            self.assertIn("3.1", live_link.ModelChoice().pick()[0])
        self.assertEqual(asked("models/gemini-3.1-flash-live-preview", True)[1].thinking_budget, -1)


if __name__ == "__main__":
    unittest.main()
