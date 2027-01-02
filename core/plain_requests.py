"""
core/plain_requests.py — Timers, reminders and opening programs without any AI.

Only whole sentences that can mean one thing. Everything else gives None and goes to the
model, because half an understood request is worse than a second of waiting.
"""
from __future__ import annotations

import re
from typing import Optional

from core.tool_host import ToolError

_NUMBERS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {
    "a": 1, "an": 1, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90}
_LONG = r"(?P<count>\d+(?:\.\d+)?|half an|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")[ -]?(?P<unit>s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)"
_CLOCK = r"(?P<hour>\d{1,2})(?:[:.](?P<minute>\d{2}))? ?(?P<half>am|pm|a\.m\.?|p\.m\.?)?"
_DAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_OFTEN = rf"(?P<often>every ?day|daily|every weekday|(?:every|on) (?:{_DAYS})s?|tomorrow|today)"

_TIMER = re.compile(rf"(?:set |start )?(?:a )?(?:timer (?:for |of )?{_LONG}|{_LONG.replace('count', 'count2').replace('unit', 'unit2')} timer)", re.I)
_IN = [re.compile(rf"remind me in {_LONG} (?:to |that |about )?(?P<text>.+)", re.I), re.compile(rf"remind me (?:to |that |about )?(?P<text>.+?) in {_LONG}", re.I)]
_AT = [re.compile(rf"remind me (?:{_OFTEN} )?at {_CLOCK} (?:to |that |about )?(?P<text>.+)", re.I),
       re.compile(rf"remind me (?:to |that |about )?(?P<text>.+?)(?: {_OFTEN})? at {_CLOCK}(?: {_OFTEN.replace('often', 'often2')})?", re.I)]
_LIST = re.compile(r"(?:list|show|what are)(?: me)?(?: all)?(?: of)? my (?:reminders|timers|alarms)", re.I)
_OPEN = re.compile(r"(?:open|launch|start) (?:the )?(?P<app>[\w .+-]{2,40})", re.I)


def _minutes(count: str, unit: str) -> float:
    number = 0.5 if count.lower() == "half an" else float(_NUMBERS.get(count.lower(), -1)) if not count[0].isdigit() else float(count)
    return number / 60 if unit.lower().startswith("s") else number * 60 if unit.lower().startswith("h") else number


def _clock(found: dict) -> Optional[str]:
    hour, minute, half = int(found["hour"]), int(found["minute"] or 0), (found["half"] or "").lower()
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.startswith("p") else 0)
    elif found["minute"] is None or hour < 13 and hour != 0 and len(found["hour"]) == 1:
        return None                 # "at 8" can be the morning or the evening
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


def read(text: str) -> Optional[dict]:
    """The inputs for the reminder tool, or None when it is not certain what is meant."""
    if _LIST.fullmatch(text):
        return {"action": "list"}
    found = _TIMER.fullmatch(text)
    if found:
        got = found.groupdict()
        count, unit = got["count"] or got["count2"], got["unit"] or got["unit2"]
        return {"message": f"The {count} {unit} timer is over", "in_minutes": _minutes(count, unit)}
    for pattern in _IN:
        found = pattern.fullmatch(text)
        if found:
            return {"message": found["text"], "in_minutes": _minutes(found["count"], found["unit"])}
    for pattern in _AT:
        found = pattern.fullmatch(text)
        if not found:
            continue
        got, clock = found.groupdict(), _clock(found.groupdict())
        often = (got.get("often") or got.get("often2") or "").lower()
        if clock is None or re.search(rf"\b(?:{_DAYS}|tomorrow|every|daily|month|week|year|and|on the)\b", found["text"], re.I):
            return None
        wish = {"message": found["text"], "time": clock}
        if often in ("every day", "everyday", "daily"):
            wish["repeat"] = "daily"
        elif often == "every weekday":
            wish["repeat"] = "weekdays"
        elif often == "tomorrow":
            from datetime import date, timedelta
            wish["date"] = f"{date.today() + timedelta(days=1)}"
        elif often.startswith("every "):
            wish |= {"repeat": "weekly", "days": [often.removeprefix("every ").rstrip("s")]}
        elif often and often != "today":
            return None             # "on monday" is once, and the model works out the date
        return wish
    return None


def answer(text: str, player=None) -> Optional[str]:
    """Do it and give what to say, or None for the model."""
    wish = read(text)
    if wish is not None:
        from actions.reminder import reminder
        try:
            return reminder(wish, player=player)
        except ToolError as exc:
            return str(exc)
    from memory.config_manager import is_configured
    found = _OPEN.fullmatch(text)
    if found and not is_configured():           # with an AI, that one finds the right program
        from actions.open_app import TOOL
        try:
            return str(TOOL["handler"]({"app_name": found["app"]}, player=player))
        except ToolError as exc:
            return str(exc)
    return None
