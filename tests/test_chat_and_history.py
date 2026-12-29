"""tests/test_chat_and_history.py — chat view, saved conversations, themes."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from core.chat_store import ChatStore
from core.chat_view import ChatView, classify, split_code

_app = QApplication.instance() or QApplication([])


class ClassifyTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(classify("You: hi: there"), ("you", "You", "hi: there"))
        self.assertEqual(classify("KILN: burn it"), ("ai", "KILN", "burn it"))
        self.assertEqual(classify("Jarvis: yes", "jarvis"), ("ai", "Jarvis", "yes"))
        self.assertEqual(classify("ERR: tool — broke")[0], "error")
        # "interrupted" contains "err" and used to be shown as an error
        self.assertEqual(classify("SYS: Interrupted — listening...")[0], "note")
        self.assertEqual(classify("no prefix here")[0], "note")

    def test_split_code(self):
        self.assertEqual(split_code("a\n```py\nx = 1\n```\nb"), [(False, "a"), (True, "x = 1"), (False, "b")])
        self.assertEqual(split_code("```\nunfinished"), [(True, "unfinished")])
        self.assertEqual(split_code("plain"), [(False, "plain")])


class ChatViewTests(unittest.TestCase):
    def setUp(self):
        self.v = ChatView()
        self.saved = []
        self.v.message_added.connect(lambda *a: self.saved.append(a))

    def test_stream_is_one_message(self):
        a = self.v.start_stream("Hexvert: ")
        self.v.append_stream_chunk("Hel", a)
        self.v.append_log("SYS: working")
        self.v.append_stream_chunk("lo", a)
        self.v.end_stream(a)
        self.assertEqual(self.saved, [("ai", "Hexvert", "Hello")])
        self.assertIn("Hello", self.v.toPlainText())

    def test_stale_stream_is_ignored(self):
        self.v.start_stream("Hexvert: ", 5)
        self.v.append_stream_chunk("old", 4)
        self.v.append_stream_chunk("new", 5)
        self.v.start_stream("Hexvert: ", 3)
        self.v.end_stream(5)
        self.assertEqual([m[2] for m in self.saved], ["new"])

    def test_empty_stream_leaves_nothing(self):
        self.v.end_stream(self.v.start_stream("Hexvert: "))
        self.assertEqual(self.v.toPlainText(), "")

    def test_clear_and_cap(self):
        from core import chat_view
        for i in range(chat_view.MAX_ITEMS + 20):
            self.v.append_log(f"You: {i}")
        self.assertEqual(len(self.v._items), chat_view.MAX_ITEMS)
        self.v.clear_log()
        self.assertEqual(self.v._items, [])


class ChatStoreTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.s = ChatStore(self.dir / "c.db")
        self.addCleanup(self.s.close)

    def test_save_search_export_delete(self):
        self.s.add("you", "You", "what is 100% of x_y?")
        self.s.add("ai", "ION", "It is all of it.")
        self.s.add("note", "", "never stored")
        first = self.s.session
        self.s.session = "later"
        self.s.add("you", "You", "something else")
        self.assertEqual([x.id for x in self.s.sessions()], ["later", first])
        self.assertEqual([x.id for x in self.s.sessions("100%")], [first])
        self.assertEqual(self.s.sessions("1%0"), [])
        self.assertEqual(self.s.sessions("ALL OF")[0].title, "what is 100% of x_y?")
        text = self.s.export(first, self.dir / "out.md").read_text(encoding="utf-8")
        self.assertIn("**ION**", text)
        self.assertNotIn("something else", text)
        self.s.delete(first)
        self.assertEqual([x.id for x in self.s.sessions()], ["later"])
        self.s.delete_all()
        self.assertEqual(self.s.sessions(), [])


class ThemeTests(unittest.TestCase):
    def test_restyled_widget_keeps_its_new_style_across_themes(self):
        import ui
        start = ui.current_palette()
        self.addCleanup(lambda: ui.apply_ui_accent(start["PRI"]))
        w = QLabel()
        w.setStyleSheet("color: #00e5ff;")

        def theme(c):
            old = ui.current_palette()
            ui.apply_ui_accent(c)
            ui.retheme_all_widgets(old, ui.current_palette())

        theme("#ff4500")
        self.assertIn("#ff4500", w.styleSheet())
        w.setStyleSheet(f"border: 1px solid {ui.C.PRI};")
        theme("#22c55e")
        self.assertEqual(w.styleSheet(), f"border: 1px solid {ui.C.PRI};")
        theme(ui.DEFAULT_UI_COLOR)
        self.assertEqual(w.styleSheet(), "border: 1px solid #00e5ff;")


if __name__ == "__main__":
    unittest.main()
