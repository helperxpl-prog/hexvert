"""
actions/web_search.py — Looking things up on the web.

Gemini with Google Search gives a finished answer but has a small quota of its
own. DuckDuckGo gives plain results without a quota. News asks DuckDuckGo first;
everything else asks Gemini first, and each stands in for the other.
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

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
    return _first(lambda: _ask_gemini(query), lambda: _as_text(web_results(query)))


def _news(query: str) -> str:
    return _first(lambda: _within(6, lambda: _as_text(news_results(query or "world news today"), 140)),
                  lambda: _within(12, lambda: _ask_gemini(f"The most important news today about {query or 'the world'}, "
                                                          "as a short numbered list with sources.")))


def _research(query: str) -> str:
    return _first(lambda: _ask_gemini(f"Explain {query} thoroughly: background, the key facts, where things stand now, "
                                      "and what people often get wrong. Name your sources."),
                  lambda: _as_text(web_results(query, 10)))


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


TOOL = {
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
}
