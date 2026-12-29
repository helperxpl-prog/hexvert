import unittest
from unittest import mock

from core import desktop_input as d


class FakeDriver:
    def __init__(self):
        self.did, self.at = [], (50, 50)

    def position(self): return self.at
    def size(self): return 1000, 800
    def move(self, x, y): self.at = (x, y); self.did.append(("move", x, y))
    def key(self, name, down): self.did.append(("down" if down else "up", name))
    def char(self, ch): self.did.append(("char", ch))
    def button(self, name, down): self.did.append(("press" if down else "release", name))
    def scroll(self, amount, sideways): self.did.append(("scroll", amount, sideways))


class DesktopInputTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDriver()
        for p in (mock.patch.object(d, "_driver", self.fake), mock.patch.object(d, "PAUSE", 0),
                  mock.patch.object(d, "FAILSAFE", True)):
            p.start()
            self.addCleanup(p.stop)

    def test_hotkey_releases_in_reverse(self):
        d.hotkey("Ctrl", "Shift", "S")
        self.assertEqual(self.fake.did, [("down", "ctrl"), ("down", "shift"), ("down", "s"),
                                         ("up", "s"), ("up", "shift"), ("up", "ctrl")])

    def test_hotkey_lets_go_when_a_key_is_unknown(self):
        real = self.fake.key
        def key(name, down):
            if name == "nosuchkey":
                raise ValueError(name)
            real(name, down)
        self.fake.key = key
        with self.assertRaises(ValueError):
            d.hotkey("ctrl", "nosuchkey")
        self.assertEqual(self.fake.did, [("down", "ctrl"), ("up", "ctrl")])

    def test_corner_stops_everything(self):
        self.fake.at = (0, 0)
        for call in (lambda: d.press("a"), lambda: d.click(), lambda: d.write("hi"), lambda: d.scroll(1)):
            with self.assertRaises(d.FailSafeException):
                call()
        self.assertEqual(self.fake.did, [])

    def test_click_moves_then_clicks(self):
        d.click(10, 20, clicks=2, button="right")
        self.assertEqual(self.fake.did, [("move", 10, 20)] + [("press", "right"), ("release", "right")] * 2)

    def test_write_types_characters_and_named_keys(self):
        d.write("aé")
        d.write(["enter", "b"])
        self.assertEqual(self.fake.did, [("char", "a"), ("char", "é"), ("down", "enter"), ("up", "enter"),
                                         ("char", "b")])

    def test_drag_lets_go(self):
        d.dragTo(80, 90, duration=0)
        self.assertEqual(self.fake.did, [("press", "left"), ("move", 80, 90), ("release", "left")])


if __name__ == "__main__":
    unittest.main()
