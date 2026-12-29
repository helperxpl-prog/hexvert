"""Which cameras are listed and which one is opened, with made-up cameras in different orders."""
import ctypes
import os
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

import ui  # noqa: E402
from core import camera_devices as cd  # noqa: E402
from core.camera_manager import STATE_ACTIVE, STATE_ERROR, CameraManager  # noqa: E402

REAL = ("HP TrueVision HD Camera", r"\\?\usb#vid_30c9&pid_0013#6&1#{65e8773d}\global")
USB = ("USB Camera", r"\\?\usb#vid_046d&pid_0825#7&2#{65e8773d}\global")
OBS = ("OBS Virtual Camera", "")


class Computer(unittest.TestCase):
    """A Windows PC whose cameras and settings are made up."""

    def setUp(self):
        self.settings, self.devices, self.opened, self.broken = {}, [], [], set()
        test = self

        class Capture:
            def __init__(self, number, backend):
                test.opened.append((number, backend))
                devices = test.devices if backend == 700 else test.devices[::-1]        # the others count differently
                self.name = devices[number][0] if number < len(devices) else None

            def isOpened(self):
                return self.name is not None and self.name not in test.broken

            def read(self):
                return True, np.full((48, 64, 3), 90, np.uint8)

            def set(self, *_):
                return True

            def release(self):
                pass

        cv2 = mock.Mock(VideoCapture=Capture, CAP_DSHOW=700, CAP_MSMF=1400, CAP_ANY=0)
        for patch in (mock.patch.object(cd.sys, "platform", "win32"),
                      mock.patch.object(cd, "_windows_devices", side_effect=lambda: list(self.devices)),
                      mock.patch("core.camera_manager.validate_cv2", return_value=(True, cv2, "")),
                      mock.patch("memory.config_manager.load_api_keys", side_effect=lambda: dict(self.settings)),
                      mock.patch("memory.config_manager.change_settings", side_effect=self.settings.update),
                      mock.patch.object(cd, "_cache", None)):
            patch.start()
            self.addCleanup(patch.stop)

    def open(self, manager=None):
        manager = manager or CameraManager(platform_name="win32", warmup_timeout=0.2)
        self.addCleanup(manager.shutdown)
        manager.acquire("test")
        _, frame, _ = manager.wait_for_frame(timeout=3, consumer_name="test")
        return manager, None if frame is None else self.devices[manager.get_opened_info()["index"]][0]

    def test_every_camera_is_listed_and_a_real_one_is_used_first(self):
        self.devices = [OBS, REAL, USB]
        self.assertEqual([cd.label(c) for c in cd.list_cameras()], [OBS[0], REAL[0], USB[0]])
        self.assertEqual(self.open()[1], REAL[0])
        self.assertEqual(self.settings, {})                 # nothing is locked by just using it

    def test_an_old_number_does_not_keep_the_virtual_camera(self):
        self.settings["camera_index"] = 1
        self.devices = [REAL, OBS]
        self.assertEqual(self.open()[1], REAL[0])

    def test_the_choice_is_opened_even_when_the_order_changes(self):
        self.devices = [REAL, OBS, USB]
        cd.choose(2)
        self.assertEqual(self.open()[1], USB[0])
        self.devices = [OBS, USB, REAL]
        cd.list_cameras(force_refresh=True)
        self.assertEqual(self.open()[1], USB[0])
        self.assertEqual({backend for _, backend in self.opened}, {700})
        cd.choose(0)                                        # a virtual one can be chosen as well
        self.assertEqual(self.open()[1], OBS[0])

    def test_a_chosen_camera_is_never_swapped_for_another(self):
        self.devices = [REAL, OBS]
        cd.choose(0)
        self.broken = {REAL[0]}
        manager, name = self.open()
        self.assertIsNone(name)
        self.assertEqual(manager.state, STATE_ERROR)
        self.assertIn(REAL[0], manager.last_error)
        self.assertEqual({number for number, _ in self.opened}, {0})
        self.devices = [OBS]
        self.assertEqual(cd.list_cameras(force_refresh=True)[0]["name"], OBS[0])
        manager, name = self.open()
        self.assertIsNone(name)
        self.assertIn("not connected", manager.last_error)
        self.assertEqual(self.settings["camera_name"], REAL[0])
        self.assertEqual(cd.switch_camera(), 0)             # and another one can still be chosen

    def test_changing_the_camera_while_it_runs(self):
        self.devices = [REAL, OBS]
        manager, name = self.open()
        self.assertEqual(name, REAL[0])
        with mock.patch("core.camera_manager.get_camera_manager", return_value=manager):
            self.assertEqual(cd.switch_camera(), 1)
        for _ in range(100):
            if manager.get_opened_info()["index"] == 1 and manager.state == STATE_ACTIVE:
                break
            manager._stop_event.wait(0.02)
        self.assertEqual(manager.get_opened_info()["index"], 1)
        self.assertEqual(manager.get_active_consumers(), {"test"})

    def test_the_settings_list_shows_all_and_keeps_an_unsaved_choice(self):
        _app = QApplication.instance() or QApplication([])
        self.devices = [OBS, REAL]
        page = mock.Mock(spec=["_cam_combo"], _cam_combo=QComboBox())
        page._cam_shown = None
        show = next(c for c in vars(ui).values() if isinstance(c, type) and "_show_cameras" in vars(c))._show_cameras
        show(page, cd.list_cameras())
        combo = page._cam_combo
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], [OBS[0], REAL[0]])
        self.assertEqual(combo.currentText(), REAL[0])
        combo.setCurrentIndex(0)
        show(page, cd.list_cameras())
        self.assertEqual(combo.currentText(), OBS[0])
        cd.choose(1)
        self.devices = [OBS]
        combo.clear()
        show(page, cd.list_cameras(force_refresh=True))
        self.assertIn("not connected", combo.currentText())
        self.assertEqual(combo.count(), 2)

    def test_two_of_the_same_kind_can_be_told_apart(self):
        self.devices = [USB, (USB[0], USB[1] + "2")]
        self.assertEqual([c["name"] for c in cd.list_cameras()], ["USB Camera", "USB Camera (2)"])


class DirectShow(unittest.TestCase):
    """The Windows calls, answered by a small imitation of DirectShow."""

    @unittest.skipUnless(sys.platform == "win32", "needs Windows")
    def test_windows_answers(self):
        self.assertIsInstance(cd._windows_devices(), list)

    @unittest.skipIf(sys.platform == "win32", "the real one is there")
    def test_names_are_read_in_order(self):
        void, long, ulong = ctypes.c_void_p, ctypes.c_long, ctypes.c_ulong
        kept, freed = [], []

        def thing(**methods):
            """An object with a table of functions; `methods` are given as m<number>=(types, function)."""
            table = (void * 12)()
            methods["m2"] = ((), lambda _me: freed.append(1) or 0)
            for key, (types, function) in methods.items():
                call = ctypes.CFUNCTYPE(long, void, *types)(function)
                kept.append(call)
                table[int(key[1:])] = ctypes.cast(call, void).value
            made = (void * 1)(ctypes.addressof(table))
            kept.extend((table, made))
            return ctypes.addressof(made)

        def put(address, value):
            void.from_address(address).value = value

        def bag(name, address):
            def read(_me, what, variant, _log):
                text = {"FriendlyName": name, "DevicePath": address}[what]
                if not text:
                    return -1
                kept.append(ctypes.create_unicode_buffer(text))
                ctypes.c_ushort.from_address(variant).value = 8
                put(variant + 8, ctypes.addressof(kept[-1]))
                return 0
            return thing(m3=((ctypes.c_wchar_p, void, void), read))

        def moniker(device):
            return thing(m9=((void, void, void, void), lambda _me, _a, _b, _id, out: put(out, bag(*device)) or 0))

        waiting = [moniker(d) for d in (OBS, REAL)]
        cameras = thing(m3=((ulong, void, void), lambda _me, _n, out, _got: (put(out, waiting.pop(0)) or 0) if waiting else 1))
        asked = []

        def category(_me, which, out, _flags):
            asked.append(uuid.UUID(bytes_le=ctypes.string_at(which, 16)))
            put(out, cameras)
            return 0

        maker = thing(m3=((void, void, ulong), category))
        ole, oleaut = mock.Mock(), mock.Mock()
        ole.CoInitializeEx.return_value = 0
        ole.CoCreateInstance.side_effect = lambda _c, _o, _x, _i, out: setattr(out._obj, "value", maker) or 0
        with mock.patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True), \
                mock.patch.object(ctypes, "WinDLL", side_effect={"ole32": ole, "oleaut32": oleaut}.get, create=True):
            self.assertEqual(cd._windows_devices(), [OBS, REAL])
        self.assertEqual(str(asked[0]).upper(), "860BB310-5D01-11D0-BD3B-00A0C911CE86")
        self.assertEqual(len(freed), 6)
        ole.CoUninitialize.assert_called_once()


if __name__ == "__main__":
    unittest.main()
