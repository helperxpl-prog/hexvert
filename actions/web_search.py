"""
actions/web_search.py — Looking things up on the web.

Gemini with Google Search gives a finished answer but has a small quota of its
own. DuckDuckGo gives plain results without a quota. News asks DuckDuckGo first;
everything else asks Gemini first, and each stands in for the other.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlsplit

from core.tool_host import ToolError

log = logging.getLogger("hexvert.search")

QUOTA_PAUSE = 15 * 60           # seconds without Gemini search after its quota ran out
_gemini_rests_until = 0.0


# ── The two sources ──────────────────────────────────────────────────────────

def _ask_gemini(question: str) -> str:
    global _gemini_rests_until
    if time.monotonic() < _gemini_rests_until:
        return ""
    from core import gemini
    try:
        answer = gemini.call(question, tier=gemini.SEARCH, config={"tools": [{"google_search": {}}]}, timeout_ms=30_000)
    except Exception as exc:
        if "RESOURCE_EXHAUSTED" in str(exc) or "429" in str(exc):
            _gemini_rests_until = time.monotonic() + QUOTA_PAUSE
        log.warning("Gemini search did not answer: %s", exc)
        return ""
    candidates = getattr(answer, "candidates", None) or []
    parts = getattr(getattr(candidates[0], "content", None), "parts", None) if candidates else None
    return "".join(getattr(part, "text", None) or "" for part in parts or []).strip()


def _duckduckgo(kind: str, query: str, count: int) -> list[dict]:
    try:
        from ddgs import DDGS
    except ImportError:
        log.warning("The ddgs package is missing: pip install ddgs")
        return []
    try:
        with DDGS() as engine:
            found = list(getattr(engine, kind)(query, max_results=count))
    except Exception as exc:
        log.warning("DuckDuckGo %s did not answer: %s", kind, exc)
        return []
    return [{"title": r.get("title") or "", "snippet": r.get("body") or "", "url": r.get("url") or r.get("href") or "",
             "source": r.get("source") or ""} for r in found
            if not re.search(r"bing\.com/aclick|duckduckgo\.com/y\.js", str(r.get("href") or r.get("url")))]     # advertisements


def web_results(query: str, count: int = 6) -> list[dict]:
    return _duckduckgo("text", query, count)


# ── Pages ────────────────────────────────────────────────────────────────────

PAGE_BYTES = 3_000_000
PAGE_CHARS = 8_000              # for the model; the free limits count every character
_BROWSER = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36"


class _PageText(HTMLParser):
    """The words of a page, without menus, scripts and styles."""

    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "template", "iframe", "button", "select"}
    BREAK = {"p", "br", "li", "tr", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "dt", "dd"}

    def __init__(self) -> None:
        super().__init__()
        self.pieces: list[str] = []
        self.title = ""
        self._skipping: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs) -> None:
        if tag in self.SKIP:
            self._skipping.append(tag)
        self._in_title = tag == "title"
        if tag in self.BREAK:
            self.pieces.append("\n")
        elif tag in ("td", "th"):
            self.pieces.append(" | ")

    def handle_endtag(self, tag) -> None:
        if tag in self._skipping:               # whatever was left open inside it ends too
            while self._skipping.pop() != tag:
                pass
        self._in_title = False
        if tag in self.BREAK:
            self.pieces.append("\n")

    def handle_data(self, data) -> None:
        if self._in_title and not self.title:
            self.title = " ".join(data.split())
        elif not self._skipping:
            self.pieces.append(data)

    @property
    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.pieces).split("\n"))
        return "\n".join(line for line in lines if len(line) > 2)


def _is_public(url: str) -> bool:
    """Only pages of the internet: an address inside the user's own network is not for the model to read."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        found = socket.getaddrinfo(parts.hostname, None)
    except (OSError, UnicodeError):
        return False
    return bool(found) and all(ipaddress.ip_address(entry[4][0].split("%")[0]).is_global for entry in found)


def page_text(url: str, limit: int = PAGE_CHARS, timeout: float = 10) -> str:
    """Title and text of a web page. ToolError when it cannot be read."""
    import requests
    url = url if "://" in url else f"https://{url}"
    until = time.monotonic() + timeout
    try:
        for _step in range(6):
            if not _is_public(url):
                raise ToolError(f"{url} is not a page on the internet that can be reached.")
            answer = requests.get(url, headers={"User-Agent": _BROWSER, "Accept-Language": "en;q=0.9,*;q=0.5"}, timeout=timeout,
                                  stream=True, allow_redirects=False)
            if not answer.is_redirect:
                break
            url = urljoin(url, answer.headers["Location"])
            answer.close()
        with answer:
            answer.raise_for_status()
            kind = answer.headers.get("Content-Type", "").lower()
            if not re.search(r"html|text/|json|xml", kind):
                raise ToolError(f"That address is a file ({kind or 'unknown'}), not a page.")
            raw = bytearray()
            for piece in answer.iter_content(65_536):
                raw += piece
                if len(raw) > PAGE_BYTES or time.monotonic() > until:
                    break
    except requests.RequestException as exc:
        code = getattr(exc.response, "status_code", None)
        why = f"it answered with {code}" if code else type(exc).__name__
        raise ToolError(f"The page could not be read: {why}. browser_control can open it for the user.") from exc
    charset = re.search(rb"charset=[\"']?([\w-]+)", bytes(raw[:3000])) if "charset" not in kind else None
    encoding = charset[1].decode("ascii") if charset else answer.encoding or "utf-8"
    try:
        text = raw.decode(encoding, "replace")
    except LookupError:
        text = raw.decode("utf-8", "replace")
    if "html" not in kind:
        return text[:limit]
    page = _PageText()
    page.feed(text)
    if len(page.text) < 80:
        raise ToolError("The page shows its text only in a browser. browser_control can open and read it.")
    body = page.text
    return f"{page.title}\n{body[:limit]}" + ("\n[the page goes on]" if len(body) > limit else "")


def _with_pages(results: list[dict], count: int) -> str:
    """The results, and what the first of them say: a list of links alone answers little."""
    def read(result: dict) -> str:
        try:
            return f"From {result['url']}:\n{page_text(result['url'], 2_000, 5)}"
        except ToolError as exc:
            log.info("%s", exc)
            return ""
    with ThreadPoolExecutor(4) as pool:
        pages = [text for text in pool.map(read, results[:count]) if text]
    return "\n\n".join([_as_text(results), *pages]) if results else ""


def read_web_page(parameters: dict, player=None) -> str:
    url = str(parameters.get("url") or "").strip()
    if not url:
        raise ToolError("Say which address to read.")
    if player:
        player.write_log(f"[Page] {url}")
    return page_text(url)


def news_results(query: str, count: int = 8) -> list[dict]:
    return _duckduckgo("news", query, count) or web_results(query, count)


# ── Answers ──────────────────────────────────────────────────────────────────

def _as_text(results: list[dict], snippet: int = 300) -> str:
    blocks = []
    for number, r in enumerate(results, 1):
        source = f" ({r['source']})" if r["source"] else ""
        lines = [f"{number}. {r['title']}{source}", r["snippet"][:snippet], r["url"]]
        blocks.append("\n   ".join(line for line in lines if line))
    return "\n\n".join(blocks)


def _first(*sources: Callable[[], str]) -> str:
    for source in sources:
        text = source()
        if text:
            return text
    return ""


def _within(seconds: float, work: Callable[[], str]) -> str:
    pool = ThreadPoolExecutor(1)
    try:
        return pool.submit(work).result(seconds)
    except TimeoutError:
        log.warning("A search took longer than %.0f s", seconds)
        return ""
    finally:
        pool.shutdown(wait=False)


def _search(query: str) -> str:
    return _first(lambda: _ask_gemini(query), lambda: _with_pages(web_results(query), 2))


def _news(query: str) -> str:
    return _first(lambda: _within(6, lambda: _as_text(news_results(query or "world news today"), 140)),
                  lambda: _within(12, lambda: _ask_gemini(f"The most important news today about {query or 'the world'}, "
                                                          "as a short numbered list with sources.")))


def _research(query: str) -> str:
    return _first(lambda: _ask_gemini(f"Explain {query} thoroughly: background, the key facts, where things stand now, "
                                      "and what people often get wrong. Name your sources."),
                  lambda: _with_pages(web_results(query, 8), 3))


def _price(query: str) -> str:
    return _first(lambda: _ask_gemini(f"What does {query} cost today? Give prices with currency, shop and date."),
                  lambda: _as_text(web_results(f"{query} price buy")))


def _compare(items: list[str], aspect: str) -> str:
    def by_hand() -> str:
        with ThreadPoolExecutor(4) as pool:
            found = list(pool.map(lambda item: web_results(f"{item} {aspect}", 2), items))
        return "\n\n".join(f"{item}:\n{_as_text(results)}" for item, results in zip(items, found) if results)

    return _first(lambda: _ask_gemini(f"Compare {' and '.join(items)} by {aspect}, with concrete facts and numbers."), by_hand)


_MODES = {"search": _search, "news": _news, "research": _research, "price": _price}


def web_search(parameters: dict, player=None) -> str:
    query = str(parameters.get("query") or "").strip()
    items = [str(i) for i in parameters.get("items") or [] if str(i).strip()]
    mode = str(parameters.get("mode") or "search").strip().lower()
    if not query and not items and mode != "news":
        raise ToolError("Say what to search for.")
    if player:
        player.write_log(f"[Search] {query or ', '.join(items)}")
    if items:
        text = _compare(items, str(parameters.get("aspect") or "general quality").strip())
    else:
        text = _MODES.get(mode, _search)(query)
    if not text:
        raise ToolError(f"No results for {query or ', '.join(items)}. The search services may be unreachable; "
                        "try once more with other words.")
    return text


TOOLS = [{
    "name": "web_search",
    "description": "Looks something up on the web and returns the answer. Use it for anything current, and for facts, "
                   "prices and events you are not sure of, instead of guessing.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "query": {"type": "STRING", "description": "What to look for"},
            "mode": {"type": "STRING", "enum": ["search", "news", "research", "price", "compare"],
                     "description": "search by default; research for a thorough answer"},
            "items": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "For compare: the things to compare"},
            "aspect": {"type": "STRING", "description": "For compare: price, specs, reviews, ..."},
        },
        "required": ["query"],
    },
    "handler": web_search,
}, {
    "name": "read_web_page",
    "description": "Reads the text of one web page without opening it on screen, when you know its address: a link from "
                   "web_search or from the user.",
    "parameters": {"type": "OBJECT", "properties": {"url": {"type": "STRING"}}, "required": ["url"]},
    "handler": read_web_page,
}]
