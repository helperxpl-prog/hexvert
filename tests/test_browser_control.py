"""Opening pages, and working inside one, with a small site of our own."""
import functools
import http.server
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import browser_control as bc
from core.tool_host import ToolError

PAGE = """<title>Shop</title><h1>Small shop</h1><label>Name <input id=n></label><input placeholder="Email address">
<div style="display:none">Order now</div>
<button onclick="o.textContent='Thank you '+n.value">Order now</button> <a href="two.html">Second page</a><p id=o></p>"""


class Opening(unittest.TestCase):
    def setUp(self):
        bc._last_opened = ""

    def test_addresses(self):
        for said, url in (("youtube", "https://youtube.com"), ("bbc.co.uk/news?a=1", "https://bbc.co.uk/news?a=1"),
                          ("localhost:3000/x", "http://localhost:3000/x"), ("http://a.b", "http://a.b"),
                          ("how to cook rice", "https://www.google.com/search?q=how+to+cook+rice")):
            self.assertEqual(bc._address(said), url)
        for bad in ("", "file:///etc/passwd", "javascript://x"):
            with self.assertRaises(ToolError):
                bc._address(bad)

    def test_pages_open_in_the_users_browser(self):
        desk = mock.Mock()
        with mock.patch.object(bc, "get_platform_adapter", return_value=desk), mock.patch.object(bc.subprocess, "Popen") as run, \
                mock.patch.object(bc, "_program", side_effect=lambda n: "/bin/ff" if n == "firefox" else None):
            bc.browser_control({"action": "search", "query": "c++ & rust", "engine": "bing"})
            desk.open_url.assert_called_with("https://www.bing.com/search?q=c%2B%2B+%26+rust")
            if sys.platform.startswith("linux"):
                bc.browser_control({"action": "go_to", "url": "gmail.com", "browser": "Mozilla Firefox"})
                self.assertEqual(run.call_args[0][0], ["/bin/ff", "https://gmail.com"])
            for browser in ("Microsoft Edge", "Netscape"):
                with self.assertRaises(ToolError):
                    bc.browser_control({"action": "go_to", "url": "gmail.com", "browser": browser})
            desk.open_url.return_value.ok = False
            with self.assertRaises(ToolError):
                bc.browser_control({"action": "go_to", "url": "gmail.com"})


@unittest.skipUnless(bc._steerable(), "needs a browser of the Chromium family")
class InsideAPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        Path(cls.home.name, "site.html").write_text(PAGE)
        Path(cls.home.name, "two.html").write_text("<title>Two</title>Page two")

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_):
                pass

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=cls.home.name))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.patches = [mock.patch.dict(os.environ, HEXVERT_HIDDEN_BROWSER="1"),
                       mock.patch.object(bc, "_profile", lambda name: Path(cls.home.name, "profile"))]
        for p in cls.patches:
            p.start()
        bc._last_opened = cls.url + "site.html"

    @classmethod
    def tearDownClass(cls):
        bc._steered.do(lambda: bc._steered.close(bc._steered.names()))
        for p in cls.patches:
            p.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.home.cleanup()

    def test_a_visit(self):
        do = lambda **p: bc.browser_control(p)
        self.assertIn("Small shop", do(action="get_text"))       # takes over the page opened before
        do(action="type", description="name", text="Rma")
        do(action="click", description="order now")              # not the hidden one
        self.assertIn("Thank you Rma", do(action="get_text"))
        with self.assertRaisesRegex(ToolError, "Filled in 2 of 3.*town"):
            do(action="fill_form", fields={"Name": "A", "Email": "b@c.d", "town": "x"})
        self.assertIn("two.html", do(action="click", description="Second page"))
        self.assertIn("site.html", do(action="back"))
        self.assertIn("Two", do(action="new_tab", url=self.url + "two.html"))
        do(action="close_tab")
        self.assertIn("site.html", do(action="get_url"))
        with self.assertRaisesRegex(ToolError, "no 'Unicorn'"):
            do(action="click", description="Unicorn")
        self.assertIn("Page two", bc.steer(self.url + "two.html", lambda page: page.inner_text("body")))


if __name__ == "__main__":
    unittest.main()
