"""
core/handbook/ — What Hexvert knows without the internet.

The Markdown files here ship with the app: Hexvert itself, shortcuts, common
computer problems and terminal commands. All of it was written for Hexvert. A
section begins with

    ## Title | words people use for it [windows] [linux] [mac]

where the systems in brackets are left out when it is true everywhere. Files the
user puts into the `handbook` folder of their settings are read as well.
"""
from __future__ import annotations

import logging
import math
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.paths import get_user_config_dir, resource_path

log = logging.getLogger("hexvert.handbook")

HERE = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
_NAMED = {"windows": "windows", "mac": "mac", "macos": "mac", "macbook": "mac", "linux": "linux", "arch": "linux", "ubuntu": "linux",
          "kde": "linux", "gnome": "linux", "fedora": "linux", "debian": "linux", "endeavouros": "linux"}
_EMPTY = set("a an and are as at be but by can do does for from get go has have how i if in into is it its me my of on or so "
             "that the then there this to use user users want was what when where which who why will with you your not no work "
             "works working help please hexvert".split())
_SYSTEM = re.compile(r"\[(windows|linux|mac)\]")
LONGEST = 200_000           # characters read from one of the user's own files


@dataclass(frozen=True)
class Section:
    title: str
    text: str
    title_words: frozenset
    words: frozenset        # of the title and the words beside it
    body: frozenset
    systems: frozenset


def _words(text: str) -> list[str]:
    found = re.findall(r"\w+", text.lower().replace("wi-fi", "wifi"))
    # A plain plural is the same word; nothing cleverer, so that a match can be understood.
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found if w not in _EMPTY]


def parse(text: str) -> list[Section]:
    sections = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        title = _SYSTEM.sub("", head).partition("|")[0].strip()
        if title and body.strip():
            sections.append(Section(title, body.strip(), frozenset(_words(title)), frozenset(_words(_SYSTEM.sub("", head))), frozenset(_words(body)),
                                    frozenset(_SYSTEM.findall(head))))
    return sections


def _settings() -> list[Section]:
    from core.settings_index import GROUPS, SETTINGS
    pages = {index: title for _group, listed in GROUPS for title, index in listed}
    return [Section(f"Setting: {s.label}", f"In Settings (the gear), on the page {pages.get(s.page, '')}: {s.label}.",
                    frozenset(_words(s.label)), frozenset(_words(f"{s.label} {s.words} setting")), frozenset(), frozenset()) for s in SETTINGS]


@lru_cache(maxsize=1)
def _shipped() -> tuple[Section, ...]:
    folder = resource_path("core/handbook")
    found = [s for file in sorted(folder.glob("*.md")) for s in parse(file.read_text(encoding="utf-8"))]
    if not found:
        log.warning("The handbook is missing from %s", folder)
    return (*found, *_settings())


def _own() -> list[Section]:
    found: list[Section] = []
    try:
        for file in sorted(Path(get_user_config_dir(), "handbook").glob("*.md")):
            with file.open(encoding="utf-8", errors="replace") as opened:
                found += parse(opened.read(LONGEST))
    except OSError as exc:
        log.warning("The user's own handbook could not be read: %s", exc)
    return found


def search(question: str, count: int = 3) -> list[Section]:
    """The sections that fit the question, best first; [] when none really does."""
    asked = set(_words(question))
    if not asked:
        return []
    wanted = {_NAMED[w] for w in re.findall(r"\w+", question.lower()) if w in _NAMED} or {HERE}
    sections = [*_own(), *_shipped()]
    often = {w: sum(w in s.words or w in s.body for s in sections) for w in asked}
    worth = {w: math.log(1 + len(sections) / n) for w, n in often.items() if n}
    scored = []
    for s in sections:
        if s.systems and not s.systems & wanted:
            continue
        score = sum(value * (4 if w in s.title_words else 3 if w in s.words else 1 if w in s.body else 0) for w, value in worth.items())
        if any(w in s.words for w in worth):
            # Of two that fit, the one whose title is about nothing else
            scored.append((score * (1 + 0.5 * len(asked & s.title_words) / max(1, len(s.title_words))), s))
    scored.sort(key=lambda pair: -pair[0])
    best = scored[0][0] if scored else 0
    return [s for score, s in scored[:count] if score >= best * 0.5]
