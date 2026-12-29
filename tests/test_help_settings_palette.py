"""tests/test_help_settings_palette.py — F1 help, settings search, Ctrl+K."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

from core import settings_index
from core.qol_ui import CommandPaletteDialog

_app = QApplication.instance() or QApplication([])


class SettingsSearchTests(unittest.TestCase):
    def test_everyday_words_find_the_setting(self):
        for words, label in (("webcam", "Camera"), ("api key", "API key"), ("headset", "Microphone and speaker"),
                             ("pomodoro min", "Focus timer length"), ("home assistant", "Smart home")):
            self.assertIn(label, [s.label for s in settings_index.search(words)], words)
        self.assertEqual(settings_index.search("zzz"), [])
        self.assertEqual(settings_index.search("  "), [])

    def test_every_setting_points_at_something_on_its_page(self):
        import ui
        with tempfile.TemporaryDirectory() as folder, mock.patch("memory.config_manager.get_workspace_output_dir", return_value=folder):
            ov = ui.CustomizeOverlay()          # it would make the folder for documents
        self.addCleanup(ov.deleteLater)
        pages = [i for _g, ps in settings_index.GROUPS for _n, i in ps]
        self.assertEqual(sorted(pages), list(range(ov._stack.count())))
        ov._ensure_suite_tab()
        for s in settings_index.SETTINGS:
            page = ov._stack.widget(s.page)
            texts = [w.text().lower() for t in (QLabel, QPushButton, QCheckBox) for w in page.findChildren(t)]
            self.assertTrue(any(s.find.lower() in t for t in texts), s.label)


class PaletteTests(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.p = CommandPaletteDialog(on_execute=self.ran.append)
        self.p._entries = [("Volume up", "volume up"), ("Setting: Camera", len, "webcam"), ("Skill: X", "/x ", "volume")]

    def _labels(self):
        return [self.p._list.item(i).text() for i in range(self.p._list.count())]

    def test_visible_names_come_first_and_text_goes_to_hexvert(self):
        self.p._filter("volume")
        self.assertEqual(self._labels(), ["Volume up", "Skill: X", "Ask Hexvert: volume"])
        self.p._filter("webcam")
        self.p._run_selected()
        self.assertEqual(self.ran, [len])
        self.p._filter("what is entropy")
        self.p._run_selected()
        self.assertEqual(self.ran[-1], "what is entropy")


if __name__ == "__main__":
    unittest.main()
