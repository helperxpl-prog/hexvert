"""YouTube, with pages written here instead of the real site."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import youtube_video as yt
from core.platform.base import ActionResult, ActiveWindowInfo
from core.tool_host import ToolError

RESULTS = "<script>var ytInitialData = " + json.dumps({"a": [
    {"videoRenderer": {"videoId": "short000000", "title": {"runs": [{"text": "s"}]}, "navigationEndpoint": {"url": "/shorts/short000000"}}},
    {"videoRenderer": {"videoId": "real0000000", "title": {"runs": [{"text": "Real "}, {"text": "Song"}]}}}]}) + ";</script>"
WATCH = "var ytInitialPlayerResponse = " + json.dumps({"videoDetails": {
    "title": "Real Song", "author": "Ann", "viewCount": "12345", "lengthSeconds": "3725"}}) + ';var x; "label":"1,234 likes"'


class YouTubeTests(unittest.TestCase):
    def setUp(self):
        yt._last = ("", 0.0)
        self.desk = mock.Mock()
        self.desk.open_url.return_value = ActionResult(True, "")
        self.desk.get_active_window.return_value = ActiveWindowInfo(title="Terminal")
        self.desk.list_windows.return_value = []
        self.desk.get_clipboard_text.return_value = ""
        for p in (mock.patch.object(yt, "get_platform_adapter", return_value=self.desk),
                  mock.patch.object(yt, "_page", side_effect=lambda path, **q: RESULTS if path == "results" else WATCH)):
            p.start()
            self.addCleanup(p.stop)

    def do(self, action, **p):
        return yt.youtube_video({"action": action, **p})

    def test_play(self):
        self.assertIn("'Real Song' is playing", self.do("play", query="real song"))
        self.desk.open_url.assert_called_once_with("https://www.youtube.com/watch?v=real0000000")
        with mock.patch.object(yt, "_page", side_effect=OSError):
            self.assertIn("No video is playing yet", self.do("play", query="x y"))
        self.desk.open_url.return_value = ActionResult(False, "no browser")
        with self.assertRaises(ToolError):
            self.do("play", url="https://youtu.be/dQw4w9WgXcQ")

    def test_which_video_is_meant(self):
        self.assertEqual(yt._meant({"url": "https://m.youtube.com/watch?a=1&v=dQw4w9WgXcQ&t=3"}), "dQw4w9WgXcQ")
        with self.assertRaisesRegex(ToolError, "Which video"):
            self.do("get_info")
        self.desk.get_clipboard_text.return_value = "https://youtu.be/dQw4w9WgXcQ"
        self.assertEqual(yt._meant({}), "dQw4w9WgXcQ")
        self.desk.list_windows.return_value = [ActiveWindowInfo(title="(3) Real Song - YouTube — Mozilla Firefox")]
        self.assertEqual(yt._meant({}), "real0000000")
        with self.assertRaises(ToolError):
            yt._meant({"url": "https://example.com/watch?v=dQw4w9WgXcQ"})
        self.assertEqual(self.do("get_info", query="x"), "'Real Song' by Ann: 1:02:05 long, 12,345 views, 1,234 likes.")

    def test_summary(self):
        lines = [SimpleNamespace(text="hello"), SimpleNamespace(text="there")]
        choices = [SimpleNamespace(is_generated=g, language_code=c, fetch=lambda g=g: lines if not g else []) for g, c in ((True, "en"), (False, "de"))]
        with mock.patch("youtube_transcript_api.YouTubeTranscriptApi.list", return_value=choices), \
                mock.patch("core.gemini.text", return_value="It greets.") as ask:
            self.assertEqual(self.do("summarize", query="x"), "It greets.")
            self.assertIn("hello there", ask.call_args[0][0])
        with mock.patch("youtube_transcript_api.YouTubeTranscriptApi.list", side_effect=RuntimeError), \
                mock.patch("core.gemini.text", return_value="") as ask, self.assertRaisesRegex(ToolError, "no subtitles"):
            self.do("summarize", query="x")
        self.assertEqual(ask.call_args[0][0][0].file_data.file_uri, "https://www.youtube.com/watch?v=real0000000")


if __name__ == "__main__":
    unittest.main()
