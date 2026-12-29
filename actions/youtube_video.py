"""actions/youtube_video.py — YouTube: play something, find a mix for the mood, and say what a video is about."""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Iterator, Optional

from core import gemini
from core.platform import get_platform_adapter
from core.tool_host import ToolError
from core.user_folders import folder

log = logging.getLogger("hexvert.youtube")

_ONLY_VIDEOS = "EgIQAQ=="       # YouTube's own code for the filter "Type: Video"
_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/(?:shorts|embed|live|v)/)([\w-]{11})(?![\w-])")
_last: tuple[str, float] = ("", 0.0)


# ── Reading YouTube pages ────────────────────────────────────────────────────

def _page(path: str, **query: str) -> str:
    address = f"https://www.youtube.com/{path}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(address, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9", "Cookie": "SOCS=CAI"})     # without it Europe gets a consent page
    with urllib.request.urlopen(request, timeout=12) as answer:
        return answer.read().decode("utf-8", "replace")


def _data(page: str, name: str) -> dict:
    """The JSON that a YouTube page is built from."""
    start = page.find(f"{name} = {{")
    if start < 0:
        return {}
    try:
        return json.JSONDecoder().raw_decode(page, start + len(name) + 3)[0]
    except ValueError:
        return {}


def _all(node: Any, key: str) -> Iterator[Any]:
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key:
                yield value
            yield from _all(value, key)
    elif isinstance(node, list):
        for value in node:
            yield from _all(value, key)


def find_video(words: str) -> Optional[tuple[str, str]]:
    """(id, title) of the first real video for these words. Shorts and advertisements are left out."""
    try:
        results = _data(_page("results", search_query=words, sp=_ONLY_VIDEOS), "ytInitialData")
    except (OSError, ValueError) as exc:
        log.info("YouTube search failed: %s", exc)
        return None
    for video in _all(results, "videoRenderer"):
        link = json.dumps(video.get("navigationEndpoint", {}))
        if video.get("videoId") and "/shorts/" not in link:
            return video["videoId"], "".join(run.get("text", "") for run in video.get("title", {}).get("runs", []))
    return None


# ── Playing ──────────────────────────────────────────────────────────────────

def _show(url: str) -> bool:
    """Open it. False if the same page was opened a moment ago, so that nothing plays twice."""
    global _last
    if _last[0] == url and time.monotonic() - _last[1] < 6:
        return False
    result = get_platform_adapter().open_url(url)
    if not result.ok:
        raise ToolError(f"The browser could not be opened: {result.message}")
    _last = (url, time.monotonic())
    return True


def play_mood_mix(parameters: dict, player=None, speak=None) -> str:
    from core.mood_detector import detect_mood
    from core.user_mixes import get_best_youtube_mix
    words = " ".join(str(parameters.get(key) or "").strip() for key in ("mood", "query")).strip()
    mood = detect_mood(text=words)
    if player:
        player.write_log(f"[mood] {mood.display_name}, {mood.confidence:.0%} sure: {mood.reason}")
    url, title, own = get_best_youtube_mix(mood_key=mood.mood_key, query=str(parameters.get("query") or "").strip() or words)
    if not _show(url):
        return f"'{title}' is open already."
    return f"{mood.spoken_announcement} Playing {'the user’s own mix' if own else 'the mix'} '{title}'."


def _play(p: dict, player=None, speak=None) -> str:
    url, words = str(p.get("url") or "").strip(), str(p.get("query") or "").strip()
    if url:
        _video_id(url)
        return "The video is playing." if _show(url) else "The video is open already."
    low = words.lower()
    if not low or re.search(r"\b(mix|mixes|playlist|mood|vibe)\b", low) or low in ("music", "some music", "something"):
        return play_mood_mix(p, player, speak)
    found = find_video(words)
    if found:
        return f"'{found[1]}' is playing." if _show(f"https://www.youtube.com/watch?v={found[0]}") else "That video is open already."
    _show("https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": words, "sp": _ONLY_VIDEOS}))
    return f"The search results for '{words}' are open. No video is playing yet; the user can choose one."


# ── About a video ────────────────────────────────────────────────────────────

def _video_id(url: str) -> str:
    found = _ID.search(url) if re.search(r"\b(youtube\.com|youtu\.be)/", url) else None
    if not found:
        raise ToolError(f"'{url}' is not the address of a YouTube video.")
    return found[1]


def _meant(p: dict) -> str:
    """The video the user means: by address, by words, the one in their browser, or the address they copied."""
    if str(p.get("url") or "").strip():
        return _video_id(str(p["url"]))
    words = str(p.get("query") or "").strip()
    desk = get_platform_adapter()
    if not words:
        for window in [desk.get_active_window(), *desk.list_windows()]:
            title = re.match(r"(?:\(\d+\) )?(.+?) - YouTube\b", window.title or "")
            if title:
                words = title[1]
                break
    if words:
        found = find_video(words)
        if found:
            return found[0]
        raise ToolError(f"No video was found for '{words}'.")
    copied = _ID.search(desk.get_clipboard_text() or "")
    if copied:
        return copied[1]
    raise ToolError("Which video? Ask the user for its name, or to open it or copy its address.")


def _details(video: str) -> dict:
    try:
        page = _page("watch", v=video)
    except OSError as exc:
        raise ToolError(f"YouTube cannot be reached: {exc}") from exc
    about = _data(page, "ytInitialPlayerResponse").get("videoDetails") or {}
    if not about.get("title"):
        raise ToolError("YouTube gives no details for this video. It may be private or removed.")
    likes = re.search(r'"accessibilityText":"[^"]*?([\d,.]+[KM]?) other people', page) or re.search(r'"label":"([\d,]+) likes"', page)
    return {**about, "likes": likes[1] if likes else ""}


def _info(p: dict, player=None, speak=None) -> str:
    about = _details(_meant(p))
    seconds = int(about.get("lengthSeconds") or 0)
    hours, rest = divmod(seconds, 3600)
    length = f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"
    likes = f", {about['likes']} likes" if about["likes"] else ""
    return f"'{about['title']}' by {about.get('author')}: {length} long, {int(about.get('viewCount') or 0):,} views{likes}."


def _spoken_words(video: str) -> str:
    """Its subtitles, those written by people first. '' if there are none."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        choices = list(YouTubeTranscriptApi().list(video))
        choices.sort(key=lambda t: (t.is_generated, not t.language_code.startswith("en")))
        return " ".join(line.text for line in choices[0].fetch()) if choices else ""
    except Exception as exc:
        log.info("No subtitles for %s: %s", video, type(exc).__name__)
        return ""


def _summarize(p: dict, player=None, speak=None) -> str:
    video = _meant(p)
    url, title = f"https://www.youtube.com/watch?v={video}", _details(video)["title"]
    if player:
        player.write_log(f"[youtube] Reading '{title}'")
    task = (f"Summarize the YouTube video '{title}': first one sentence on what it is about, then its three to five main points. "
            "Write in the language of the video, in plain sentences without Markdown.")
    words = _spoken_words(video)
    if words:
        answer = gemini.text(f"{task}\n\nWhat is said in it:\n{words[:150_000]}", tier=gemini.SMART, timeout_ms=60_000)
    else:                                       # no subtitles: Gemini can watch a public video itself
        from google.genai import types
        answer = gemini.text([types.Part(file_data=types.FileData(file_uri=url)), task], tier=gemini.SMART, timeout_ms=120_000)
    if not answer:
        raise ToolError(f"'{title}' could not be summarized. " + (
            "The language model gave no answer; try again in a minute." if words else "It has no subtitles to read."))
    if str(p.get("save")).lower() not in ("true", "1", "yes"):
        return answer
    from actions.file_controller import save_text
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip(". ")[:60] or video
    path = folder("desktop") / f"{name} - summary.txt"
    said = save_text(path, f"{title}\n{url}\n{datetime.now():%d %B %Y}\n\n{answer}\n")
    get_platform_adapter().open_file_default(path)
    return f"{answer}\n{said}"


def _trending(p: dict, player=None, speak=None) -> str:
    """YouTube closed its own page for this in 2025, so the web is asked."""
    from actions.web_search import web_search
    where = str(p.get("region") or "").strip()
    return web_search({"query": f"most popular YouTube videos right now{f' in {where}' if where else ''}, {datetime.now():%B %Y}"})


_DO = {"play": _play, "play_mood_mix": play_mood_mix, "summarize": _summarize, "get_info": _info, "trending": _trending}
_ALSO = {"mood_mix": "play_mood_mix", "playlist": "play_mood_mix", "mix": "play_mood_mix", "search": "play"}


def youtube_video(parameters: dict, player=None, speak=None) -> str:
    action = str(parameters.get("action") or "play").strip().lower().replace(" ", "_")
    action = _ALSO.get(action, action)
    if action not in _DO:
        raise ToolError(f"youtube_video has no action '{action}'. It can {', '.join(_DO)}.")
    if player:
        player.write_log(f"[youtube] {action.replace('_', ' ')} {parameters.get('query') or ''}".rstrip()[:80])
    return _DO[action](parameters, player, speak)


TOOL = {
    "name": "youtube_video",
    "description": "YouTube: play a video or song (play), play a mix that fits the user's mood or a kind of music (play_mood_mix), "
                   "summarize a video, details about one (get_info), or what is popular (trending). To pause or skip use media_control.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_DO)},
            "query": {"type": "STRING", "description": "What to look for. For summarize and get_info leave it out for the video that is open"},
            "url": {"type": "STRING", "description": "Address of the video, if the user gave it"},
            "mood": {"type": "STRING", "description": "Only if the user says how they feel"},
            "save": {"type": "BOOLEAN", "description": "For summarize: also save it on the desktop"},
            "region": {"type": "STRING", "description": "Country, for trending"},
        },
        "required": ["action"],
    },
    "handler": youtube_video,
}
