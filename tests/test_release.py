"""tests/test_release.py — Version, update notice, hardware check, packaging."""
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from core import paths, version

ROOT = Path(__file__).resolve().parents[1]


class VersionTests(unittest.TestCase):
    def test_every_package_has_the_same_version(self):
        for name, pattern in (
            ("installer.iss", r'MyAppVersion "([\d.]+)"'),
            ("buildozer.spec", r"(?m)^version = ([\d.]+)"),
            ("packaging/arch/PKGBUILD", r"(?m)^pkgver=([\d.]+)"),
            ("hexvert-macos.spec", r'CFBundleShortVersionString": "([\d.]+)"'),
        ):
            found = re.search(pattern, (ROOT / name).read_text(encoding="utf-8"))
            self.assertEqual(found.group(1), version.__version__, name)

    def _ask(self, tag, page=version.REPO_URL + "/releases/tag/x"):
        body = json.dumps({"tag_name": tag, "html_url": page}).encode()
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(body)):
            return version.newer_release()

    def test_only_a_newer_release_is_news(self):
        self.assertIsNone(self._ask("V1.0"))
        self.assertIsNone(self._ask(version.__version__))
        self.assertIsNone(self._ask("nightly"))
        self.assertEqual(self._ask("v99.2")[0], "99.2.0")
        self.assertIsNone(self._ask("v99.2", "https://example.com/app.exe"))

    def test_no_connection_is_silent(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertIsNone(version.newer_release())


class HardwareCheckTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux", "Linux only")
    def test_it_reports_what_is_there(self):
        status = paths.check_optional_integrations()
        for key in ("ydotool", "playerctl", "xdotool", "webcam", "microphone"):
            self.assertIsInstance(status[key], bool)


class PhoneAppTests(unittest.TestCase):
    def test_the_phone_package_cannot_contain_the_project_folder(self):
        spec = (ROOT / "buildozer.spec").read_text(encoding="utf-8")
        self.assertIn("\nsource.dir = build/apk\n", spec)
        self.assertIn("build/apk/main.py", (ROOT / "build_apk.sh").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
