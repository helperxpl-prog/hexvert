"""The first start: a copied key is taken over and checked, and a wrong one is told before Hexvert starts."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication

import ui

KEY = "AIza" + "x" * 35


class FirstStartTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.copied, self.checks, self.done = "", [], []
        for patch in (mock.patch.object(ui.SetupOverlay, "_start_scan"), mock.patch("memory.config_manager.get_provider_api_key", return_value=""),
                      mock.patch.object(ui.QDesktopServices, "openUrl"),
                      mock.patch.object(ui.QApplication, "clipboard", lambda: SimpleNamespace(text=lambda: self.copied))):
            patch.start()
            self.addCleanup(patch.stop)
        self.box = ui.SetupOverlay()
        self.addCleanup(self.box.deleteLater)
        self.box._key_input.clear()
        self.box._run_test_connection = self.check
        self.box.done.connect(self.done.append)

    def check(self):
        self.box._testing = self.box._key_input.text()
        self.checks.append(self.box._testing)

    def finish(self, ok):
        self.box._on_test_finished(SimpleNamespace(ok=ok, provider="gemini", message="", diagnostic="not accepted", models=[]))

    def test_only_a_key_is_taken_and_only_after_the_key_page(self):
        self.copied = KEY
        self.box.take_copied_key()
        self.assertEqual(self.box._key_input.text(), "")
        self.box._open_key_page()
        self.copied = "my private password"
        self.box.take_copied_key()
        self.assertEqual(self.box._key_input.text(), "")
        self.copied = f" {KEY}\n"
        self.box.take_copied_key()
        self.assertEqual((self.box._key_input.text(), self.checks), (KEY, [KEY]))

    def test_start_checks_the_key_first(self):
        self.box._key_input.setText(KEY)
        self.box._submit()
        self.assertEqual((self.checks, self.done), ([KEY], []))
        self.finish(True)
        self.assertEqual(self.done[0]["api_key"], KEY)

    def test_a_wrong_key_is_told_and_a_second_press_goes_on(self):
        self.box._key_input.setText(KEY)
        self.box._submit()
        self.finish(False)
        self.assertEqual(self.done, [])
        self.assertIn("go on anyway", self.box._diag_lbl.text())
        self.box._submit()
        self.assertEqual(len(self.done), 1)

    def test_a_try_is_sent_as_if_it_was_typed(self):
        box, got = ui.FirstTries(), []
        box.chosen.connect(got.append)
        box._take(box.TRIES[1])
        self.assertEqual(got, [box.TRIES[1]])
        from core import plain_requests
        self.assertEqual(plain_requests.read(box.TRIES[1])["in_minutes"], 10)


if __name__ == "__main__":
    unittest.main()
