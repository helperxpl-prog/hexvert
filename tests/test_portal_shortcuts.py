"""tests/test_portal_shortcuts.py — Wayland global hotkeys through the desktop portal."""
import threading
import time
import unittest
from unittest import mock

from core import portal_shortcuts as ps


def _roundtrip(sig, value):
    buf = bytearray()
    for part, v in zip(ps._split(sig), value):
        ps._write(buf, part, v)
    r = ps._Reader(bytes(buf), True)
    return tuple(r.read(p) for p in ps._split(sig))


class WireFormatTests(unittest.TestCase):
    def test_split_handles_nested_types(self):
        self.assertEqual(ps._split("oa(sa{sv})sa{sv}"), ["o", "a(sa{sv})", "s", "a{sv}"])

    def test_portal_argument_round_trip(self):
        got = _roundtrip("oa(sa{sv})sa{sv}", (
            "/a/b", [("one", {"description": ("s", "Show ✓")}), ("two", {})], "",
            {"n": ("u", 7), "flag": ("b", True), "t": ("t", 2 ** 40)}))
        self.assertEqual(got, ("/a/b", [("one", {"description": "Show ✓"}), ("two", {})], "",
                               {"n": 7, "flag": True, "t": 2 ** 40}))

    def test_trigger_spelling(self):
        self.assertEqual(ps.portal_trigger("Alt+Shift+B"), "ALT+SHIFT+b")
        self.assertEqual(ps.portal_trigger("Ctrl+Meta+F5"), "CTRL+LOGO+F5")


class _FakeBus:
    """Plays the desktop: answers the two requests, then presses the chord."""
    answer = 0
    made = 0

    def __init__(self):
        type(self).made += 1
        self.pending, self.closed = [], threading.Event()
        self.pressed = False

    def close(self):
        self.closed.set()

    def call(self, dest, path, iface, member, sig="", args=(), timeout=10.0):
        if member not in ("CreateSession", "BindShortcuts"):
            return ()
        if member == "CreateSession":
            code, res = 0, {"session_handle": "/session/1"}
        else:
            self.sid = args[1][0][0]
            code, res = self.answer, {"shortcuts": [(self.sid, {"trigger_description": "Alt+Shift+B"})]}
        # the answer may be on the wire before the method reply is
        self.pending.append(ps._Message(4, {1: "/req", 2: ps._REQUEST, 3: "Response"}, (code, res)))
        return ("/req",)

    def receive(self, timeout):
        if not self.pressed:
            self.pressed = True
            return ps._Message(4, {1: ps._PORTAL_PATH, 2: ps._IFACE, 3: "Activated"},
                               ("/session/1", self.sid, 1, {}))
        self.closed.wait(5)
        raise ps.PortalError("closed")


class PortalFlowTests(unittest.TestCase):
    def setUp(self):
        _FakeBus.answer, _FakeBus.made = 0, 0
        self.saved = {"ids": ""}
        for p in (mock.patch.object(ps, "_Bus", _FakeBus),
                  mock.patch.object(ps.PortalShortcuts, "SETTLE_S", 0.02),
                  mock.patch.object(ps.PortalShortcuts, "supported", staticmethod(lambda: True)),
                  mock.patch.object(ps.PortalShortcuts, "_declined",
                                    staticmethod(lambda: self.saved["ids"])),
                  mock.patch.object(ps.PortalShortcuts, "_save_declined",
                                    staticmethod(lambda ids: self.saved.update(ids=ids)))):
            p.start()
            self.addCleanup(p.stop)
        self.portal = ps.PortalShortcuts()
        self.addCleanup(self.portal.close)
        self.fired, self.told = threading.Event(), threading.Event()
        self.status = []

    def _want(self, chord="Alt+Shift+B"):
        self.told.clear()
        self.portal.want("summon", "Show Hexvert", chord, self.fired.set,
                         lambda ok, d: (self.status.append((ok, d)), self.told.set()))

    def test_nothing_is_asked_before_allow(self):
        self._want()
        time.sleep(0.1)
        self.assertEqual(_FakeBus.made, 0)

    def test_bind_and_press(self):
        self._want()
        self.portal.allow()
        self.assertTrue(self.fired.wait(3))
        self.assertEqual(self.status, [(True, "Alt+Shift+B")])
        self.assertEqual(_FakeBus.made, 1)

    def test_declined_is_remembered_until_the_chord_changes(self):
        _FakeBus.answer = 1
        self._want()
        self.portal.allow()
        self.assertTrue(self.told.wait(3))
        self.assertFalse(self.status[-1][0])
        self._want()
        self.assertTrue(self.told.wait(3))
        self.assertEqual(_FakeBus.made, 1)
        _FakeBus.answer = 0
        self._want("Ctrl+Alt+J")
        self.assertTrue(self.told.wait(3))
        self.assertTrue(self.status[-1][0])


class PlasmaKeysTest(unittest.TestCase):
    """On Plasma a plain X11 grab already works everywhere, so nothing is asked."""

    def _hotkey(self, kwinrc="", desktop="KDE"):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from core import hotkey
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "kwinrc").write_text(kwinrc)
            env = {"XDG_CURRENT_DESKTOP": desktop, "XDG_CONFIG_HOME": tmp, "WAYLAND_DISPLAY": "w", "DISPLAY": ":0"}
            mgr = hotkey.GlobalHotkeyManager(lambda: None, "Alt+Shift+B", name="summon")
            with mock.patch.dict("os.environ", env), mock.patch("platform.system", return_value="Linux"), \
                    mock.patch.object(mgr, "_start_x11", return_value=(True, "")), \
                    mock.patch.object(mgr, "_leave_portal"), mock.patch.object(mgr, "_start_portal") as ask:
                scope, text = mgr.start()
            return scope, text, ask.called

    def test_default_plasma_is_global_without_a_question(self):
        scope, text, asked = self._hotkey("[Xwayland]\nScale=1\n")
        self.assertEqual((scope, asked), ("global", False))
        self.assertIn("works everywhere", text)

    def test_other_setups_still_use_the_portal(self):
        for args in (("[Xwayland]\nXwaylandEavesdrops=None\n",), ("", "GNOME")):
            scope, _text, asked = self._hotkey(*args)
            self.assertEqual((scope, asked), ("wayland_fallback", True))


if __name__ == "__main__":
    unittest.main()
