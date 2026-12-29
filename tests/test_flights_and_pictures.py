"""Flights (dates, page, failures) and the camera picture, without a network or a camera."""
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import flight_finder as ff
from actions import screen_processor as sp
from core.tool_host import ToolError

TODAY = date(2026, 12, 29)      # a Tuesday
FOUND = json.dumps([{"airline": "A", "departure": "08:00", "arrival": "10:00", "duration": "2 h", "stops": 0, "price": "₹9,500"},
                    {"airline": "B", "departure": "09:00", "arrival": "13:00", "duration": "4 h", "stops": 1, "price": "₹4,200"}])


class FlightTests(unittest.TestCase):
    def test_days_in_words(self):
        for words, day in (("tomorrow", (2026, 12, 30)), ("next friday", (2027, 1, 1)), ("tuesday", (2027, 1, 5)), ("5 March", (2027, 3, 5)),
                           ("March 5th, 2028", (2028, 3, 5)), ("in 2 weeks", (2027, 1, 12)), ("31/12/2026", (2026, 12, 31)),
                           ("29 february", (2028, 2, 29)), ("2027-02-01", (2027, 2, 1))):
            self.assertEqual(ff.when(words, TODAY), date(*day), words)
        with mock.patch("core.gemini.text", return_value="2027-10-29"):
            self.assertEqual(ff.when("diwali", TODAY), date(2027, 10, 29))
        with mock.patch("core.gemini.text", return_value=""), self.assertRaises(ToolError):
            ff.when("diwali", TODAY)

    def test_flights(self):
        ask = {"origin": "Delhi", "destination": "Goa", "date": "tomorrow", "cabin": "business", "passengers": 2}
        desk = mock.Mock()
        with mock.patch("actions.browser_control.steer", return_value=("Nonstop\n", "https://g/search")) as page, \
                mock.patch.object(ff, "get_platform_adapter", return_value=desk), \
                mock.patch("actions.web_search.web_search", return_value="results"), \
                mock.patch("core.gemini.text", return_value=f"```json\n{FOUND}\n```") as model:
            self.assertIn("The cheapest is B at 09:00 for ₹4,200", ff.flight_finder(ask))
            self.assertIn("business", page.call_args[0][0])
            desk.open_url.assert_not_called()
            model.return_value = ""
            with self.assertRaisesRegex(ToolError, "language model"):
                ff.flight_finder(ask)
            for trouble in (("Oops", "https://g/search"), ToolError("no browser"), RuntimeError("timeout")):
                page.side_effect = [trouble]
                said = ff.flight_finder(ask)
                self.assertIn("no exact times", said)
                self.assertIn("results", said)
            self.assertEqual(desk.open_url.call_count, 3)
        for wrong in ({"date": ""}, {"date": "2020-01-01"}, {"return_date": "2020-01-01"}):
            with self.assertRaises(ToolError):
                ff.flight_finder({**ask, **wrong})


class CameraPictureTests(unittest.TestCase):
    def test_picture_is_small_and_the_camera_is_given_back(self):
        cameras = mock.Mock()
        cameras.wait_for_frame.return_value = (1, np.zeros((1080, 1920, 3), np.uint8), 0)
        with mock.patch("core.camera_manager.get_camera_manager", return_value=cameras), mock.patch.object(sp, "_camera_number", return_value=0):
            data, kind = sp.camera_picture()
            import cv2
            self.assertEqual(cv2.imdecode(np.frombuffer(data, np.uint8), 1).shape, (720, 1280, 3))
            cameras.wait_for_frame.return_value = (0, None, 0)
            cameras.get_state.return_value = ("error", "Camera is in use")
            with self.assertRaisesRegex(RuntimeError, "in use"):
                sp.camera_picture()
        self.assertEqual(cameras.release.call_count, 2)


if __name__ == "__main__":
    unittest.main()
