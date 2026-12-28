"""
core/search.py — Cited Live Web Search & Markdown Deep-Research Report Helper.

Uses optional ``ddgs`` (or legacy ``duckduckgo_search``) and degrades cleanly
when offline or missing packages. Never crashes startup.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("bt7274.search")


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str


def web_search_cited(query: str, *, max_results: int = 5) -> list[SearchResult]:
    """Run a live web search returning structured snippets + URLs with citations."""
    q = str(query or "").strip()
    if not q:
        return []
    ddgs_cls = None
    try:
        from ddgs import DDGS  # type: ignore
        ddgs_cls = DDGS
    except Exception:
        try:
            from duckduckgo_search import DDGS  # type: ignore
            ddgs_cls = DDGS
        except Exception:
            log.debug("Neither ddgs nor duckduckgo_search is installed — web search offline")
            return []

    results: list[SearchResult] = []
    try:
        with ddgs_cls() as ddgs:
            for item in ddgs.text(q, max_results=max(1, int(max_results))):
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                url = str(item.get("href") or item.get("url") or "").strip()
                snippet = str(item.get("body") or item.get("snippet") or "").strip()
                if title or url:
                    results.append(SearchResult(title=title, url=url, snippet=snippet))
    except Exception as exc:
        log.debug("Web search failed softly: %s", exc)
    return results


def format_cited_results(results: list[SearchResult]) -> str:
    if not results:
        return "No live web results available (offline or search backend unavailable)."
    lines: list[str] = []
    for idx, r in enumerate(results, 1):
        lines.append(f"[{idx}] {r.title} — {r.url}\n    {r.snippet}")
    return "\n".join(lines)


def write_research_report(
    topic: str,
    results: list[SearchResult],
    *,
    output_dir: Optional[Path] = None,
) -> Path:
    """Write a clean cited Markdown research report to disk."""
    if output_dir is None:
        try:
            from core.paths import get_user_data_dir
            output_dir = get_user_data_dir() / "research"
        except Exception:
            output_dir = Path.home() / ".local" / "share" / "bt-7274" / "research"
    output_dir.mkdir(parents=True, exist_ok=True)
    slug = "".join(ch if ch.isalnum() else "_" for ch in topic.lower()).strip("_")[:48] or "research"
    out_path = output_dir / f"{slug}_{int(time.time())}.md"
    lines = [
        f"# Research Report: {topic}",
        "",
        "## Sources & Snippets",
        "",
    ]
    if not results:
        lines.append("_No sources collected (offline or backend unavailable)._")
    else:
        for idx, r in enumerate(results, 1):
            lines.append(f"### [{idx}] {r.title}")
            lines.append(f"- URL: {r.url}")
            lines.append(f"- Summary: {r.snippet}")
            lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


_SILENT_CACHE_LOCK = threading.Lock()
_SILENT_CACHE: dict[str, tuple[float, list[SearchResult]]] = {}
_SILENT_CACHE_TTL_S = 600.0

_SKIP_SEARCH_RE = re.compile(
    r"^\s*(?:hi|hello|hey|yo|ok|okay|thanks|thank\s+you|bye|yes|no|stop|pause|play|"
    r"resume|mute|unmute|volume|open|launch|close|minimize|maximize|switch\s+tab|"
    r"new\s+tab|close\s+tab|toggle|standby|wake\s+up|forget|remember|call\s+me|"
    r"/titan|/loadout|/chassis)\b",
    re.I,
)
_STUDY_TOPIC_RE = re.compile(
    r"\b(?:explain|teach|study|chapter|textbook|book|syllabus|exam|homework|quiz|"
    r"derive|formula|equation|theorem|physics|chemistry|biology|math|calculus|"
    r"algebra|history|geography|economics|computer\s+science|concept|easy\s+words|"
    r"eli5|how\s+does|what\s+is|define)\b",
    re.I,
)
_CURRENT_INFO_RE = re.compile(
    r"\b(?:latest|newest|recent|current|today|news|price|release|version|update|"
    r"edition|who\s+is|who\s+won|when\s+is|when\s+did|best\s+book|compare|vs\.?|versus|"
    r"spec|specs|weather|score|stock|documentation|docs|benchmark)\b",
    re.I,
)


def is_study_or_book_query(query: str, *, titan_id: str = "") -> bool:
    q = str(query or "").strip()
    if not q:
        return False
    if str(titan_id or "").lower() == "northstar":
        return not _SKIP_SEARCH_RE.match(q)
    return bool(_STUDY_TOPIC_RE.search(q))


def should_silent_search(query: str, *, titan_id: str = "") -> tuple[bool, str]:
    """Decide whether a prompt benefits from silent live web context (and build the clean query)."""
    q = str(query or "").strip()
    if len(q) < 8 or _SKIP_SEARCH_RE.match(q):
        return False, ""
    if is_study_or_book_query(q, titan_id=titan_id):
        cleaned = re.sub(r"\b(?:in\s+easy\s+words|in\s+simple\s+words|eli5|like\s+i'?m\s+5|explain|please)\b", "", q, flags=re.I)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ?!.,")
        if cleaned and "textbook" not in cleaned.lower() and "edition" not in cleaned.lower() and "book" not in cleaned.lower():
            return True, f"{cleaned} latest edition textbook"
        return bool(cleaned), cleaned
    if _CURRENT_INFO_RE.search(q) or q.endswith("?"):
        return True, q.rstrip("?!. ")
    return False, ""


def silent_web_context(
    query: str,
    *,
    titan_id: str = "vanguard",
    max_results: int = 4,
    timeout_s: float = 3.2,
    search_fn: Optional[Callable[..., list[SearchResult]]] = None,
) -> str:
    """
    Silently fetch cached live web context (including latest textbook editions for
    Northstar / study queries). Fails softly to '' on timeout, offline, or non-lookup turns.
    Never logs to visible chat UI.
    """
    do_search, search_q = should_silent_search(query, titan_id=titan_id)
    if not do_search or not search_q:
        return ""
    key = search_q.lower()
    now = time.monotonic()
    with _SILENT_CACHE_LOCK:
        cached = _SILENT_CACHE.get(key)
        if cached and (now - cached[0]) < _SILENT_CACHE_TTL_S:
            results = cached[1]
            return _format_silent_block(results, study_mode=is_study_or_book_query(query, titan_id=titan_id))

    fn = search_fn or web_search_cited
    holder: list[list[SearchResult]] = []

    def _worker() -> None:
        try:
            holder.append(fn(search_q, max_results=max_results))
        except Exception:
            holder.append([])

    t = threading.Thread(target=_worker, daemon=True, name="bt-silent-search")
    t.start()
    t.join(timeout=max(0.5, float(timeout_s)))
    results = holder[0] if holder else []
    if results:
        with _SILENT_CACHE_LOCK:
            _SILENT_CACHE[key] = (now, results)
    return _format_silent_block(results, study_mode=is_study_or_book_query(query, titan_id=titan_id))


def _format_silent_block(results: list[SearchResult], *, study_mode: bool = False) -> str:
    if not results:
        return ""
    header = (
        "[SILENT WEB CONTEXT — LATEST BOOKS & SOURCES]\n"
        "Use these facts silently to stay current. If explaining a study topic, prefer "
        "the latest textbook/edition mentioned here and explain in easy, everyday words. "
        "NEVER announce that you searched the web."
        if study_mode
        else "[SILENT WEB CONTEXT]\n"
        "Use these up-to-date facts naturally and directly. NEVER say 'I searched the web' "
        "or 'according to my search results'."
    )
    lines = [header]
    for idx, r in enumerate(results[:4], 1):
        snip = (r.snippet or "")[:200]
        lines.append(f"[{idx}] {r.title} ({r.url}): {snip}")
    return "\n".join(lines)


__all__ = [
    "SearchResult",
    "format_cited_results",
    "is_study_or_book_query",
    "should_silent_search",
    "silent_web_context",
    "web_search_cited",
    "write_research_report",
]
