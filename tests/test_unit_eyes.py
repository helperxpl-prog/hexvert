"""tests/test_unit_eyes.py — Every unit's eye draws, in every state and size."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from core.unit_modes import UNIT_ORDER
from core.unit_optics import UnitOpticWidget, paint_unit_optic

_app = QApplication.instance() or QApplication([])


class UnitEyeTests(unittest.TestCase):
    def test_all_states_and_sizes_draw(self):
        im = QImage(300, 300, QImage.Format.Format_ARGB32)
        p = QPainter(im)
        for t in UNIT_ORDER[1:]:            # the first one is drawn by the main window
            for state in ("IDLE", "LISTENING", "THINKING", "SPEAKING", "ALERT", "BACKGROUND_TASK"):
                for r in (10, 140):
                    paint_unit_optic(p, t, 150, 150, r, state=state, eye_open=0.4, speech_amp=0.5,
                                      gaze_x=9, gaze_y=-9, now=3.3, upgrade_tier=3)
        self.assertTrue(p.isActive())
        p.end()

    def test_each_eye_shuts_and_looks_around(self):
        def shot(unit, **how):
            im = QImage(300, 300, QImage.Format.Format_ARGB32)
            im.fill(0)
            p = QPainter(im)
            paint_unit_optic(p, unit, 150, 150, 110, now=3.3, **how)
            p.end()
            return im
        for t in UNIT_ORDER[1:]:
            usual = shot(t)
            self.assertNotEqual(usual, shot(t, eye_open=0.5), t)
            self.assertNotEqual(shot(t, eye_open=0.5), shot(t, eye_open=0.0), t)
            self.assertNotEqual(usual, shot(t, gaze_x=5.0), t)
            self.assertNotEqual(usual, shot(t, speech_amp=0.8), t)

    def test_small_eyes_differ(self):
        shots = []
        for t in UNIT_ORDER:
            w = UnitOpticWidget(t, 60)
            shots.append(w.grab().toImage())
            w.deleteLater()
        for i, a in enumerate(shots):
            for b in shots[i + 1:]:
                self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main()
