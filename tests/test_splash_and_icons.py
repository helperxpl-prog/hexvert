"""Startup animation and logo assets."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(code: str, **env) -> str:
    # A fresh process: the QApplication lifetime is part of what is under test.
    res = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", **env},
    )
    assert res.returncode == 0, res.stderr
    return res.stdout


class SplashTests(unittest.TestCase):
    def test_splash_survives_until_finish(self):
        out = _run(
            "import core.splash as s; s._ANIM_S = 0.1; s._PRELOAD = ('json', 'no_such_module')\n"
            "from PySide6.QtWidgets import QApplication\n"
            "w = s.start_splash()\n"
            "assert w.isVisible() and not QApplication.windowIcon().isNull()\n"
            "w.finish(); assert QApplication.instance() is w.app; print('ok')\n"
        )
        self.assertIn("ok", out)

    def test_splash_can_be_disabled(self):
        out = _run("import core.splash as s; print(s.start_splash())", HEXVERT_NO_SPLASH="1")
        self.assertIn("None", out)


class LogoTests(unittest.TestCase):
    def test_every_platform_icon_opens(self):
        import PIL.Image
        for ext, size in (("png", 512), ("ico", 256), ("icns", 1024)):
            with PIL.Image.open(ROOT / "config" / f"hexvert.{ext}") as img:
                self.assertEqual(max(img.size), size, ext)


if __name__ == "__main__":
    unittest.main()
