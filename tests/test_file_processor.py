"""Every kind of file, made here, with a stand-in for the language model."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions.file_processor import file_processor
from core.tool_host import ToolError


class FileProcessorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.asked = []
        p = mock.patch("core.gemini.text", side_effect=lambda contents, **_: self.asked.append(contents) or "an answer")
        p.start()
        self.addCleanup(p.stop)

    def do(self, name, action="", **p):
        return file_processor({"file_path": str(self.dir / name), "action": action, **p})

    def test_pictures(self):
        from PIL import Image
        Image.new("RGBA", (100, 50), (255, 0, 0, 0)).save(self.dir / "a.png")
        self.do("a.png", "resize", width=50)
        self.assertEqual(Image.open(self.dir / "a - 50x25.png").size, (50, 25))
        self.do("a.png", "convert", format="jpg")
        self.assertGreater(min(Image.open(self.dir / "a.jpg").getpixel((5, 5))), 250)      # see-through became white
        self.assertIn("smaller", self.do("a.png", "compress"))
        self.assertIn("100 by 50", self.do("a.png", "info"))
        self.assertEqual(self.do("a.png", instruction="what colour?"), "an answer")
        self.assertIn("what colour?", self.asked[0][0])
        for action, p in (("resize", {}), ("convert", {"format": "exe"})):
            with self.assertRaises(ToolError):
                self.do("a.png", action, **p)

    def test_documents(self):
        from docx import Document
        from pptx import Presentation
        document = Document()
        document.add_paragraph("Hello world")
        document.add_table(1, 2).rows[0].cells[1].text = "in a table"
        document.save(str(self.dir / "a.docx"))
        slides = Presentation()
        slides.slides.add_slide(slides.slide_layouts[0]).shapes.title.text = "Big plans"
        slides.save(str(self.dir / "a.pptx"))
        self.assertIn("in a table", self.do("a.docx", "extract_text"))
        self.assertIn("Big plans", self.do("a.pptx", "extract_text"))
        self.assertEqual(self.do("a.docx"), "an answer")
        self.assertIn("Hello world", self.asked[-1][1])
        (self.dir / "a.txt").write_text("one two\n\nthree")
        self.assertIn("3 words", self.do("a.txt", "word_count"))
        self.do("a.txt", "to_word")
        self.assertEqual([p.text for p in Document(str(self.dir / "a - converted.docx")).paragraphs][1:], ["one two", "three"])
        (self.dir / "a.bin").write_bytes(b"\0\1\2")
        (self.dir / "e.txt").write_text("")
        for name in ("a.bin", "e.txt", "none.txt"):
            with self.assertRaises(ToolError):
                self.do(name)

    def test_tables(self):
        (self.dir / "t.csv").write_text("Name;Age;Town\nBo;9;Pune\nAl;10;\nCy;7;Pune\n")
        self.assertIn("3 rows and 3 columns", self.do("t.csv", "info"))
        self.assertIn("Age: 3 numbers from 7 to 10", self.do("t.csv", "stats"))
        self.do("t.csv", "sort", column="age", ascending=False)
        self.assertEqual((self.dir / "t - sorted.csv").read_text().splitlines()[1:], ["Al,10,", "Bo,9,Pune", "Cy,7,Pune"])
        self.assertIn("2 rows", self.do("t.csv", "filter", column="Age", value="8", condition="gt"))
        self.assertIn("2 rows", self.do("t.csv", "filter", column="town", value="pune"))
        self.do("t.csv", "convert", format="excel")
        self.assertIn("Cy", self.do("t - converted.xlsx", "stats"))
        self.do("t.csv", "to_json")
        self.assertIn("valid JSON: a list with 3", self.do("t - converted.json", "validate"))
        self.assertIn("3 rows", self.do("t - converted.json", "to_csv"))
        for p in ({"column": "Height"}, {"column": "Age", "value": "99"}, {"column": "Age", "value": "x", "condition": "lt"}):
            with self.assertRaises(ToolError):
                self.do("t.csv", "filter", **p)

    def test_json_code_and_archives(self):
        (self.dir / "a.json").write_text('{"b": 1}')
        self.do("a.json", "format")
        self.assertIn('\n  "b": 1', (self.dir / "a - formatted.json").read_text())
        (self.dir / "bad.json").write_text("{")
        self.assertIn("not valid", self.do("bad.json", "validate"))
        (self.dir / "a.py").write_text("print(1)")
        self.do("a.py", "fix")
        self.assertEqual((self.dir / "a - fix.py").read_text(), "an answer")
        self.assertEqual((self.dir / "a.py").read_text(), "print(1)")
        with zipfile.ZipFile(self.dir / "z.zip", "w") as z:
            z.write(self.dir / "a.py", "in/a.py")
        shutil.make_archive(str(self.dir / "t"), "gztar", self.dir, "a.py")
        self.assertIn("in/a.py", self.do("z.zip"))
        self.assertIn("a.py", self.do("t.tar.gz", "list"))
        self.do("z.zip", "extract")
        self.do("t.tar.gz", "extract")
        self.assertTrue((self.dir / "z/in/a.py").is_file() and (self.dir / "t/a.py").is_file())
        import gzip
        with gzip.open(self.dir / "log.txt.gz", "wb") as packed:
            packed.write(b"hi")
        self.do("log.txt.gz", "extract")
        self.assertEqual((self.dir / "log.txt").read_text(), "hi")
        (self.dir / "broken.zip").write_text("no zip")
        with self.assertRaises(ToolError):
            self.do("broken.zip", "extract")
        self.assertFalse((self.dir / "broken").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_sound_and_film(self):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=64x48:r=5:d=3", "-f", "lavfi", "-i", "sine=d=3",
                        "-pix_fmt", "yuv420p", str(self.dir / "v.mp4")], check=True)
        self.assertRegex(self.do("v.mp4", "info"), r"0 minutes 3 seconds, 64 by 48 pixels, 5 pictures")
        self.do("v.mp4", "extract_audio")
        self.do("v - sound.mp3", "trim", start="0:01", end="2")
        self.assertIn("0 minutes 1 seconds", self.do("v - sound - cut.mp3", "info"))
        self.assertIn("at 2s.jpg", self.do("v.mp4", "extract_frame", timestamp="00:00:02"))
        self.do("v.mp4", "compress")
        self.do("v.mp4", "convert", format="webm")
        self.assertIn("an answer", self.do("v.mp4", "transcribe"))
        self.assertEqual(self.asked[-1][1].inline_data.mime_type, "audio/mp3")
        with self.assertRaises(ToolError):
            self.do("v.mp4", "trim", start="2", end="1")
        (self.dir / "bad.mp3").write_text("no sound")
        with self.assertRaises(ToolError):
            self.do("bad.mp3", "convert", format="wav")
        self.assertFalse((self.dir / "bad - converted.wav").exists())


if __name__ == "__main__":
    unittest.main()
