"""
core/everyday.py — Small things worth remembering for a long time.

Where something was put, what was spent, when something runs out, and cards for
learning. The general memory has a size limit and drops old facts, and these
must still be there in a year, so they have a small database of their own.
"""
from __future__ import annotations

import difflib
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator, Optional

from core.tool_host import ToolError

_TABLES = """
CREATE TABLE IF NOT EXISTS things (id INTEGER PRIMARY KEY, thing TEXT NOT NULL, place TEXT NOT NULL, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS spent (id INTEGER PRIMARY KEY, day TEXT NOT NULL, amount REAL NOT NULL, what TEXT NOT NULL, category TEXT NOT NULL, currency TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dates (id INTEGER PRIMARY KEY, what TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, jobs TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cards (id INTEGER PRIMARY KEY, deck TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, box INTEGER NOT NULL DEFAULT 0, due TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decks (deck TEXT PRIMARY KEY, job TEXT NOT NULL DEFAULT '');
"""


def _file() -> Path:
    from core.paths import get_user_data_dir
    return get_user_data_dir() / "data" / "hexvert_everyday.db"


@contextmanager
def opened() -> Iterator[sqlite3.Connection]:
    """Everything in the block is saved, or nothing of it."""
    file = _file()
    file.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(file, timeout=10)
    base.row_factory = sqlite3.Row
    try:
        with base:
            base.executescript(_TABLES)
            yield base
    finally:
        base.close()


_SMALL = set("my the a an our your his her their mine is are was in on at of to for and i it its that this where did put keep kept mera meri mere ka ki ke".split())


def words(text: str) -> set[str]:
    """The words that matter, with "keys" and "key" the same."""
    found = {w for w in re.findall(r"\w+", str(text or "").lower()) if w not in _SMALL}
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found}


def closeness(wanted: str, text: str) -> float:
    """How well a text fits what is looked for, from 0 to 1. A misheard letter does not matter."""
    ask, have = words(wanted), words(text)
    if not ask or not have:
        return 0.0
    hits = sum(1 for w in ask if w in have or difflib.get_close_matches(w, have, 1, 0.8))
    return hits / len(ask)


def best(wanted: str, rows: list, field: str, least: float = 0.5) -> list:
    """The rows that fit best, all of them when several fit equally."""
    scored = [(closeness(wanted, row[field]), row) for row in rows]
    top = max((s for s, _ in scored), default=0.0)
    return [row for s, row in scored if s == top] if top >= least else []


def read_day(text: str, usual: Optional[date] = None) -> date:
    text = str(text or "").strip()
    if not text and usual:
        return usual
    for shape in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, shape).date()
        except ValueError:
            continue
    raise ToolError(f"'{text}' is not a date. Use one like 2027-03-31.")


def said_day(day: str | date) -> str:
    day = date.fromisoformat(day) if isinstance(day, str) else day
    away = (day - date.today()).days
    near = {0: "today", 1: "tomorrow", -1: "yesterday"}
    return near.get(away) or f"{day:%d %B %Y}"


def coming_dates(days: int = 7) -> list[str]:
    """What runs out soon, for the morning."""
    until = f"{date.today() + timedelta(days=days)}"
    with opened() as base:
        rows = base.execute("SELECT what, day FROM dates WHERE day BETWEEN ? AND ? ORDER BY day", (f"{date.today()}", until)).fetchall()
    return [f"{r['what']} ({said_day(r['day'])})" for r in rows]
