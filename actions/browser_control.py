"""
actions/browser_control.py — Opening web pages, and working inside them.

Opening a page or a search uses the user's own browser, with their accounts and
extensions, just as if they had clicked a link. Reading, clicking and filling in
needs a browser that can be steered from outside; that one runs next to the
user's own, with a profile kept by Hexvert, so sign-ins made in it last.
"""
from __future__ import annotations

import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from concurrent.futures import Future
from concurrent.futures import TimeoutError as TookTooLong
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional
from urllib.parse import quote_plus, urlsplit

from core.platform import get_platform_adapter
from core.tool_host import ToolError
from core.user_folders import allowed, find_path, folder

log = logging.getLogger("hexvert.browser")

PATIENCE = 60                   # seconds for one step in a page
CLICK_MS = 5_000


# ── The browsers ─────────────────────────────────────────────────────────────

class _Browser(NamedTuple):
    programs: str               # names on Linux
    mac_app: str
    exe: str                    # name on Windows
    kind: str = ""              # playwright engine that can steer it; "" if none can
    channel: str = ""           # playwright's own name for an installed copy


BROWSERS = {
    "chrome": _Browser("google-chrome-stable google-chrome", "Google Chrome", "chrome.exe", "chromium", "chrome"),
    "edge": _Browser("microsoft-edge-stable microsoft-edge", "Microsoft Edge", "msedge.exe", "chromium", "msedge"),
    "chromium": _Browser("chromium chromium-browser", "Chromium", "chromium.exe", "chromium"),
    "brave": _Browser("brave brave-browser brave-browser-stable", "Brave Browser", "brave.exe", "chromium"),
    "vivaldi": _Browser("vivaldi vivaldi-stable", "Vivaldi", "vivaldi.exe", "chromium"),
    "opera": _Browser("opera opera-stable", "Opera", "opera.exe", "chromium"),
    "operagx": _Browser("opera-gx", "Opera GX", "opera.exe", "chromium"),
    # A normal Firefox or Safari does not let another program work in its pages.
    "firefox": _Browser("firefox firefox-esr", "Firefox", "firefox.exe"),
    "zen": _Browser("zen-browser zen", "Zen", "zen.exe"),
    "librewolf": _Browser("librewolf", "LibreWolf", "librewolf.exe"),
    "safari": _Browser("", "Safari", ""),
}
_SEARCH = {"google": "https://www.google.com/search?q=", "bing": "https://www.bing.com/search?q=",
           "duckduckgo": "https://duckduckgo.com/?q=", "yandex": "https://yandex.com/search/?text="}


def _known(name: str) -> str:
    """'Google Chrome' -> 'chrome'; '' stays ''."""
    plain = re.sub(r"google|microsoft|mozilla|browser|\bms\b|[\s_-]", "", str(name or "").lower())
    if plain and plain not in BROWSERS:
        raise ToolError(f"There is no browser called {name} here. Known: {', '.join(BROWSERS)}.")
    return plain


def _program(name: str) -> Optional[str]:
    """The file that starts this browser, or None if it is not installed."""
    browser = BROWSERS[name]
    if sys.platform == "darwin":
        app = next((base / f"{browser.mac_app}.app" for base in (Path("/Applications"), Path.home() / "Applications")
                    if (base / f"{browser.mac_app}.app").is_dir()), None)
        return str(app / "Contents/MacOS" / browser.mac_app) if app else None
    if sys.platform != "win32":
        return next(filter(None, map(shutil.which, browser.programs.split())), None)
    if not browser.exe:
        return None
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(hive, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{browser.exe}").strip('"')
        except OSError:
            continue
        if Path(path).is_file():
            return path
    place = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / browser.mac_app / browser.exe
    return str(place) if place.is_file() else None


def _address(text: str) -> str:
    """'youtube' and 'youtube.com' both become https://youtube.com..."""
    text = str(text or "").strip()
    if not text:
        raise ToolError("Say which page to open.")
    if " " in text and "://" not in text:
        return _SEARCH["google"] + quote_plus(text)
    if re.match(r"localhost\b|127\.0\.0\.1\b", text):
        return "http://" + text
    if "://" not in text and not text.startswith("about:"):
        host, slash, rest = text.partition("/")
        text = f"https://{host if '.' in host or ':' in host else host + '.com'}{slash}{rest}"
    if urlsplit(text).scheme not in ("http", "https", "about"):
        raise ToolError("Only web pages can be opened here; use file_controller or open_in_default_app for files.")
    return text


def _open_for_user(url: str, name: str) -> str:
    """Open the page the normal way. Without a url the browser shows its own start page."""
    if name:
        program = _program(name)
        if not program and not (sys.platform == "darwin" and name == "safari"):
            raise ToolError(f"{BROWSERS[name].mac_app} is not installed. Leave the browser out to use the user's own.")
        command = (["open", "-a", BROWSERS[name].mac_app] if sys.platform == "darwin" else [program]) + ([url] if url else [])
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return f"Opened {url or 'a window'} in {BROWSERS[name].mac_app}."
    result = get_platform_adapter().open_url(url or "about:blank")
    if not result.ok:
        raise ToolError(result.message)
    return f"Opened {url or 'a window'} in the user's browser."


# ── The steered browser ──────────────────────────────────────────────────────

def _profile(name: str) -> Path:
    """Sign-ins made before the app was renamed are still used."""
    old, new = Path.home() / ".bt_profiles", Path.home() / ".hexvert_profiles"
    path = (old if old.is_dir() and not new.exists() else new) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _steerable() -> list[str]:
    return [name for name, browser in BROWSERS.items() if browser.kind and _program(name)]


class _Steered:
    """Playwright objects belong to one thread, so all steps run on this one, in turn."""

    def __init__(self) -> None:
        self._steps: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._playwright = None
        self._windows: dict[str, Any] = {}
        self._pages: dict[str, Any] = {}
        self.current = ""

    def do(self, step: Callable[[], Any]) -> Any:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="browser", daemon=True)
                self._thread.start()
        answer: Future = Future()
        self._steps.put((step, answer))
        try:
            return answer.result(PATIENCE)
        except TookTooLong:
            raise ToolError(f"The page did not react within {PATIENCE} seconds.") from None

    def _work(self) -> None:
        while True:
            step, answer = self._steps.get()
            if not answer.set_running_or_notify_cancel():
                continue
            try:
                answer.set_result(step())
            except BaseException as exc:
                answer.set_exception(exc)

    # Everything below runs on the browser thread.

    def names(self) -> list[str]:
        return list(self._windows)

    def page(self, name: str = "") -> Any:
        name = name or self.current or self._pick()
        window = self._windows.get(name)
        if window is None:
            window = self._windows[name] = self._launch(name)
            window.on("close", lambda *_: self._forget(name))
        self.current = name
        page = self._pages.get(name)
        if page is None or page.is_closed():
            page = window.pages[-1] if window.pages else window.new_page()
        self._pages[name] = page
        return page

    def show(self, name: str, page: Any) -> None:
        self._pages[name] = page

    def _pick(self) -> str:
        names = _steerable()
        return names[0] if names else "chromium"

    def _forget(self, name: str) -> None:
        self._windows.pop(name, None)
        self._pages.pop(name, None)
        if self.current == name:
            self.current = ""

    def _launch(self, name: str) -> Any:
        browser = BROWSERS[name]
        if not browser.kind:
            raise ToolError(f"{browser.mac_app} does not let other programs work inside its pages. For the page the user "
                            "has open, look with screen_process, click with computer_control screen_click, and switch tabs "
                            "with browser_tab_control.")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ToolError("Working inside pages needs the playwright package, which is missing.") from exc
        if self._playwright is None:
            self._playwright = sync_playwright().start()
        options: dict[str, Any] = {"headless": bool(os.environ.get("HEXVERT_HIDDEN_BROWSER")), "no_viewport": True,
                                   "timeout": 25_000, "args": ["--start-maximized", "--no-first-run"]}
        program = _program(name)
        if program:
            options["executable_path"] = program
        elif browser.channel:
            options["channel"] = browser.channel
        try:
            return getattr(self._playwright, browser.kind).launch_persistent_context(str(_profile(name)), **options)
        except Exception as exc:
            log.warning("%s did not start: %s", name, exc)
            if "Executable doesn't exist" in str(exc) or "is not found" in str(exc):
                raise ToolError("Working inside pages needs Chrome, Edge, Brave, Vivaldi, Opera or Chromium, and none is "
                                "installed. Opening pages still works; for the user's own page use screen_process and "
                                "computer_control.") from exc
            raise ToolError(f"{browser.mac_app} could not be started: {str(exc).splitlines()[0][:200]}") from exc

    def close(self, names: list[str]) -> None:
        for name in names:
            window = self._windows.get(name)
            self._forget(name)
            if window is not None:
                window.close()
        if not self._windows and self._playwright is not None:
            self._playwright.stop()
            self._playwright = None


_steered = _Steered()
_last_opened = ""               # page the user got from us, taken over by the first step inside a page


# ── Steps inside a page ──────────────────────────────────────────────────────

def _brief(exc: Exception) -> str:
    return str(exc).strip().split("\n", 1)[0][:200]


def _go(page: Any, url: str) -> str:
    from playwright.sync_api import Error
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    except Error as exc:
        if page.url in ("", "about:blank") or "net::" in str(exc):
            raise ToolError(f"{url} did not open: {_brief(exc)}") from exc
    return f"The page {page.title() or page.url} is open at {page.url}."


def _ways_to(page: Any, words: str, for_typing: bool) -> list[Any]:
    """Where `words` could be on the page, best guess first."""
    exact = re.compile(rf"^\s*{re.escape(words)}\s*$", re.I)
    if for_typing:
        ways = [page.get_by_label(words), page.get_by_placeholder(words), page.get_by_role("textbox", name=words),
                page.get_by_role("searchbox", name=words), page.get_by_role("combobox", name=words)]
        return ways + ([page.get_by_role("searchbox"), page.locator("input[type=search], input[name=q], textarea[name=q]")]
                       if "search" in words.lower() else [])
    roles = ("button", "link", "tab", "menuitem", "checkbox", "radio", "option", "textbox")
    return ([page.get_by_role(role, name=exact) for role in roles] + [page.get_by_role(role, name=words) for role in roles]
            + [page.get_by_text(exact), page.get_by_label(words), page.get_by_text(words), page.get_by_title(words),
               page.get_by_alt_text(words), page.get_by_placeholder(words)])


def _spot(page: Any, p: dict, for_typing: bool) -> Any:
    """The element meant by selector, description or text; ToolError if it is not there."""
    if p.get("selector"):
        return page.locator(str(p["selector"])).first
    words = str(p.get("description") or ("" if for_typing else p.get("text")) or "").strip()
    if not words:
        if for_typing:
            return page.locator(":focus")
        raise ToolError("Say what to click, by the words on it.")
    for _ in range(4):
        for way in _ways_to(page, words, for_typing):
            for n in range(min(way.count(), 5)):
                if way.nth(n).is_visible():
                    return way.nth(n)
        page.wait_for_timeout(500)      # it may still be loading
    raise ToolError(f"There is no '{words}' on this page. Use get_text to see what is there.")


def _click(page: Any, p: dict) -> str:
    before = page.url
    _spot(page, p, False).click(timeout=CLICK_MS)
    page.wait_for_timeout(300)
    moved = f" The page is now {page.url}." if page.url != before else ""
    return f"Clicked '{p.get('description') or p.get('text') or p.get('selector')}'.{moved}"


def _fill(spot: Any, text: str, keep: bool) -> None:
    if keep:
        spot.press_sequentially(text, delay=15, timeout=30_000)
    else:
        spot.fill(text, timeout=CLICK_MS)


def _type(page: Any, p: dict) -> str:
    keep = str(p.get("clear_first", True)).lower() in ("false", "0", "no")
    _fill(_spot(page, p, True), str(p.get("text") or ""), keep)
    return "Typed it. Press Enter with action press if it should be sent."


def _form(page: Any, p: dict) -> str:
    fields = p.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise ToolError("Give the fields as names with their values.")
    missing = []
    for name, value in fields.items():
        css = bool(re.match(r"[#.\[]|\w+\[", name))
        try:
            _fill(_spot(page, {"selector": name} if css else {"description": name}, True), str(value), False)
        except Exception as exc:
            missing.append(f"{name} ({_brief(exc)})")
    done = len(fields) - len(missing)
    if missing:
        raise ToolError(f"Filled in {done} of {len(fields)} fields. Not done: {'; '.join(missing)}")
    return f"Filled in all {done} fields. Nothing was sent yet."


def _scroll(page: Any, p: dict) -> str:
    distance = abs(int(p.get("amount") or 500))
    down = str(p.get("direction") or "down").lower() != "up"
    page.mouse.wheel(0, distance if down else -distance)
    return f"Scrolled {'down' if down else 'up'}."


def _press(page: Any, p: dict) -> str:
    special = {"esc": "Escape", "ctrl": "Control", "return": "Enter", "del": "Delete", "pageup": "PageUp",
               "pagedown": "PageDown", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft", "right": "ArrowRight"}
    keys = [k.strip() for k in str(p.get("key") or "Enter").split("+")]
    key = "+".join(special.get(k.lower(), k if len(k) == 1 else k[0].upper() + k[1:]) for k in keys)
    page.keyboard.press(key)
    return f"Pressed {key}."


def _text(page: Any, _p: dict) -> str:
    text = re.sub(r"\n\s*\n+", "\n", page.inner_text("body", timeout=10_000)).strip()
    more = "\n[The page goes on; scroll or look for something specific.]" if len(text) > 5000 else ""
    return f"{page.title()} ({page.url}):\n{text[:5000]}{more}" if text else f"{page.url} shows no text yet."


def _picture(page: Any, p: dict) -> str:
    path = allowed(find_path(p["path"])) if p.get("path") else folder("desktop") / "Web page.png"
    path = path if path.suffix.lower() in (".png", ".jpg", ".jpeg") else path.with_name(path.name + ".png")
    page.screenshot(path=str(path))
    return f"A picture of the page is saved as {path}."


def _back(page: Any, _p: dict) -> str:
    return f"Went back to {page.url}." if page.go_back(timeout=10_000) else "There is no earlier page."


def _forward(page: Any, _p: dict) -> str:
    return f"Went forward to {page.url}." if page.go_forward(timeout=10_000) else "There is no later page."


def _reload(page: Any, _p: dict) -> str:
    page.reload(timeout=20_000)
    return f"Reloaded {page.url}."


def _close_tab(page: Any, _p: dict) -> str:
    page.close()
    return "Closed the tab."


_IN_PAGE: dict[str, Callable[[Any, dict], str]] = {
    "click": _click, "type": _type, "fill_form": _form, "get_text": _text, "scroll": _scroll, "press": _press,
    "back": _back, "forward": _forward, "reload": _reload, "close_tab": _close_tab, "screenshot": _picture,
    "get_url": lambda page, _p: f"{page.title()} is at {page.url}.",
}
_ALSO = {"smart_click": "click", "smart_type": "type", "open": "go_to", "navigate": "go_to", "close_browser": "close"}


def _step(action: str, p: dict, name: str) -> str:
    global _last_opened
    from playwright.sync_api import Error
    page = _steered.page(name)
    if page.url == "about:blank" and _last_opened:
        _go(page, _last_opened)
    _last_opened = ""
    try:
        return _IN_PAGE[action](page, p)
    except Error as exc:
        raise ToolError(f"The page did not let {action} happen: {_brief(exc)}") from exc


def page_text(url: str, wait_for: str = "", seconds: float = 15) -> str:
    """Open `url` in the steered browser and return its text, once `wait_for` (a pattern) shows up."""
    def step() -> str:
        page = _steered.page()
        _go(page, url)
        text = ""
        for _ in range(int(seconds * 2)):
            text = page.inner_text("body")
            if not wait_for or re.search(wait_for, text):
                break
            page.wait_for_timeout(500)
        return text
    return _steered.do(step)


# ── The tool ─────────────────────────────────────────────────────────────────

def _open(action: str, p: dict, name: str) -> str:
    global _last_opened
    if action == "search":
        words = str(p.get("query") or p.get("text") or "").strip()
        if not words:
            raise ToolError("Say what to search for.")
        url = _SEARCH.get(str(p.get("engine") or "google").lower(), _SEARCH["google"]) + quote_plus(words)
    else:
        url = _address(p["url"]) if p.get("url") or action == "go_to" else ""
    running = _steered.names()
    if (name in running) if name else running:
        def step() -> str:
            page = _steered.page(name)
            if action == "new_tab":
                page = page.context.new_page()
                _steered.show(_steered.current, page)
            return _go(page, url) if url else "Opened a new tab."
        return _steered.do(step)
    said = _open_for_user(url, name)
    _last_opened = url
    return said


def browser_control(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "go_to").strip().lower().replace(" ", "_")
    action = _ALSO.get(action, action)
    name = _known(parameters.get("browser") or "")
    if player:
        player.write_log(f"[browser] {action.replace('_', ' ')} {parameters.get('url') or parameters.get('query') or ''}".rstrip()[:70])
    if action in ("go_to", "search", "new_tab"):
        return _open(action, parameters, name)
    if action in _IN_PAGE:
        return _steered.do(lambda: _step(action, parameters, name))
    if action == "switch":
        if not name:
            raise ToolError("Say which browser to switch to.")
        _steered.do(lambda: _steered.page(name))
        return f"Now working in {BROWSERS[name].mac_app}."
    if action == "list_browsers":
        return f"Working in: {', '.join(_steered.names()) or 'none yet'}. Installed: {', '.join(n for n in BROWSERS if _program(n))}."
    if action in ("close", "close_all"):
        names = _steered.names() if action == "close_all" else [name or _steered.current]
        names = [n for n in names if n in _steered.names()]
        if not names:
            raise ToolError("Hexvert has no browser window of its own open. To close the user's, use window_control.")
        _steered.do(lambda: _steered.close(names))
        return f"Closed {', '.join(names)}."
    raise ToolError(f"There is no action '{action}'. Choose one of: go_to, search, new_tab, {', '.join(_IN_PAGE)}, "
                    "switch, list_browsers, close, close_all.")


TOOL = {
    "name": "browser_control",
    "description": "Opens web pages and searches in the user's browser, and works inside pages: read, click, type, fill in "
                   "forms. Call it once for each page. For programs use open_app. For tabs already open in the user's "
                   "window use browser_tab_control.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["go_to", "search", "new_tab", *_IN_PAGE, "switch", "list_browsers", "close",
                                                  "close_all"]},
            "url": {"type": "STRING", "description": "For go_to and new_tab"},
            "query": {"type": "STRING", "description": "For search"},
            "engine": {"type": "STRING", "enum": list(_SEARCH)},
            "browser": {"type": "STRING", "description": "Only if the user names one, such as firefox or chrome"},
            "description": {"type": "STRING", "description": "The words on the button, link or field to use"},
            "text": {"type": "STRING", "description": "What to type"},
            "fields": {"type": "OBJECT", "description": "For fill_form: field names with their values"},
            "key": {"type": "STRING", "description": "For press, such as Enter"},
            "direction": {"type": "STRING", "enum": ["down", "up"]},
            "amount": {"type": "INTEGER", "description": "Pixels to scroll"},
            "selector": {"type": "STRING", "description": "A CSS selector, if you know it"},
            "clear_first": {"type": "BOOLEAN", "description": "For type: false adds to what is there"},
            "path": {"type": "STRING", "description": "For screenshot"},
        },
        "required": ["action"],
    },
    "handler": browser_control,
}
