"""tests/test_release.py — Version, update notice, hardware check, packaging."""
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import paths, version

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import legal_files  # noqa: E402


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


class LegalFilesTests(unittest.TestCase):
    def _written(self, **values):
        settings = {"edition": "free", "contact": "", "country": "", **values}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(legal_files, "settings", return_value=settings):
            with contextlib.redirect_stdout(io.StringIO()):
                legal_files.write(Path(folder))
            return {f.name: f.read_text(encoding="utf-8") for f in Path(folder).iterdir()}

    def test_a_build_carries_exactly_one_licence(self):
        free = self._written()
        self.assertIn("Commercial use is not permitted", free["LICENSE.txt"])
        self.assertNotIn("Terms of Use", free["LICENSE.txt"])
        paid = self._written(edition="paid", contact="help@example.com", country="Exampleland")
        self.assertIn("The law of Exampleland applies", paid["LICENSE.txt"])
        for name in ("LICENSE.txt", "README.md", "PRIVACY.txt"):
            for wrong in ("NC", "not commercially", "Commercial use is not", "NOT IN FORCE", "{contact}", "{country}"):
                self.assertNotIn(wrong, paid[name], name)
        for files in (free, paid):
            self.assertIn("FatihMakes", files["THIRD_PARTY_NOTICES.txt"])
            self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", files["THIRD_PARTY_NOTICES.txt"])
            self.assertNotIn("{contact}", files["PRIVACY.txt"])

    def test_the_paid_edition_needs_contact_and_country(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(legal_files, "LEGAL", Path(folder)):
            settings = Path(folder, "settings.ini")
            settings.write_text("[legal]\nedition = paid\ncontact = a@example.com\ncountry =\n", encoding="utf-8")
            self.assertRaises(SystemExit, legal_files.settings)
        self.assertIn(legal_files.settings()["edition"], ("free", "paid"))

    def test_every_build_takes_its_licence_from_there(self):
        for name in ("hexvert-linux.spec", "hexvert-macos.spec", "build_windows.py"):
            self.assertIn("legal_files.py", (ROOT / name).read_text(encoding="utf-8"), name)
        self.assertIn("LicenseFile=dist\\Hexvert\\LICENSE.txt", (ROOT / "installer.iss").read_text(encoding="utf-8"))


class PhoneAppTests(unittest.TestCase):
    def test_the_phone_package_cannot_contain_the_project_folder(self):
        spec = (ROOT / "buildozer.spec").read_text(encoding="utf-8")
        self.assertIn("\nsource.dir = build/apk\n", spec)
        self.assertIn("build/apk/main.py", (ROOT / "build_apk.sh").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
