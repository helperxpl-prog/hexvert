"""The settings file: odd values, a broken file, keys and groups."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory import config_manager as cm


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.secrets = Path(tmp.name), {}
        clean = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        for p in (mock.patch.object(cm, "CONFIG_DIR", self.dir), mock.patch.object(cm, "CONFIG_FILE", self.dir / "s.json"),
                  mock.patch.object(cm, "get_secret", lambda n: self.secrets.get(n, "")),
                  mock.patch.object(cm, "set_secret", self.secrets.__setitem__), mock.patch.dict(os.environ, clean, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def put(self, **values):
        cm.CONFIG_FILE.write_text(json.dumps(values))

    def test_defaults_and_round_trips(self):
        self.assertEqual((cm.get_voice(), cm.get_tts_engine(), cm.get_assistant_name(), cm.get_camera_index()), ("Charon", "gemini_live", "Hexvert", 0))
        self.assertTrue(cm.get_sound_cues_enabled() and cm.get_brief_enabled() and cm.get_proactive_audio_enabled())
        self.assertFalse(cm.get_wake_word_enabled() or cm.get_barge_in_enabled() or cm.is_configured())
        cm.save_voice("Puck"), cm.save_wake_word_enabled(True), cm.save_input_device(" Mic "), cm.save_voice_output_enabled(1)
        self.assertEqual((cm.get_voice(), cm.get_wake_word_enabled(), cm.get_input_device(), cm.get_voice_output_enabled()), ("Puck", True, "Mic", True))
        cm.save_voice("Nobody")
        self.assertEqual(cm.get_voice(), "Charon")

    def test_values_that_make_no_sense(self):
        self.put(camera_index="x", voice_name=5, wake_word_enabled="false", protocol_mode="?", protocol_config=[], plugins_enabled=3,
                 terminal_config={"char_delay_min_ms": 90, "char_delay_max_ms": 1, "max_retries": None, "countdown_seconds": 99},
                 turn_tuning={"silence_ms": 9e9})
        self.assertEqual((cm.get_camera_index(), cm.get_voice(), cm.get_wake_word_enabled(), cm.get_protocol_mode()), (0, "Charon", False, 1))
        t = cm.get_terminal_config()
        self.assertEqual((t["char_delay_max_ms"], t["max_retries"], t["countdown_seconds"]), (90, 3, 10.0))
        self.assertEqual(cm.get_turn_tuning()["silence_ms"], 3000)
        self.assertTrue(cm.get_plugin_enabled("a"))
        self.assertEqual(cm.get_protocol_config()["pomodoro_work_min"], 25)

    def test_a_broken_file_is_kept(self):
        cm.CONFIG_FILE.write_text('{"voice_name": "Kore",')
        cm.save_voice("Puck")
        self.assertEqual(cm.get_voice(), "Puck")
        self.assertIn("Kore", (self.dir / "s.unreadable.json").read_text())

    def test_keys_never_reach_the_file(self):
        self.put(gemini_api_key="old-key", other=1)
        self.assertEqual(cm.get_gemini_key(), "old-key")
        self.assertEqual(self.secrets["gemini_api_key"], "old-key")
        self.assertNotIn("old-key", cm.CONFIG_FILE.read_text())
        cm.save_api_keys(' "new-\nkey" ')
        cm.save_ai_config("groq", api_key="gsk")
        self.assertEqual((self.secrets["gemini_api_key"], self.secrets["groq_api_key"]), ("new-key", "gsk"))
        self.assertNotIn("gsk", cm.CONFIG_FILE.read_text())
        self.assertEqual(cm.load_api_keys()["other"], 1)
        cm.save_ai_config("groq")
        self.assertEqual(cm.get_ai_config()["api_key"], "gsk")
        if os.name == "posix":
            self.assertEqual(cm.CONFIG_FILE.stat().st_mode & 0o777, 0o600)

    def test_providers(self):
        self.put(ai_provider="gemini", ai_model="gemini-2.5-flash")
        self.assertEqual(cm.get_ai_config()["model"], cm.DEFAULT_GEMINI_MODEL)
        self.assertEqual(cm.load_api_keys()["ai_model"], cm.DEFAULT_GEMINI_MODEL)
        self.put(llm_provider="ollama", llm_model="mistral")
        self.assertEqual({k: cm.get_ai_config()[k] for k in ("provider", "model", "live_voice_enabled")},
                         {"provider": "ollama", "model": "mistral", "live_voice_enabled": False})
        cm.save_ai_config("openai_compatible", base_url="http://localhost:9/v1/")
        self.assertTrue(cm.is_configured())
        self.assertEqual(cm.get_ai_config()["base_url"], "http://localhost:9/v1")
        cm.save_ai_config("groq")
        self.assertFalse(cm.is_configured())

    def test_groups_change_only_what_is_given(self):
        cm.save_plugin_config("a", {"x": 1}), cm.save_plugin_config("a", {"y": 2}), cm.save_plugin_config("b", {"z": 3})
        self.assertEqual((cm.get_plugin_config("a"), cm.get_plugin_config("b")), ({"x": 1, "y": 2}, {"z": 3}))
        cm.save_plugin_enabled("a", False)
        self.assertEqual((cm.get_plugin_enabled("a"), cm.get_plugin_enabled("b")), (False, True))
        cm.save_protocol_config({"pomodoro_work_min": 50})
        cm.save_protocol_config({"protocol2_apps": ["code", " "]})
        self.assertEqual((cm.get_protocol_config()["pomodoro_work_min"], cm.get_protocol_config()["protocol2_apps"]), (50, ["code"]))


if __name__ == "__main__":
    unittest.main()
