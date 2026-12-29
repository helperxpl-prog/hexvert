"""
memory/memory_manager.py — What the assistant remembers about its user.

One private JSON file holds it:

    {"preferences": {"coffee": {"value": "black", "updated": "2026-12-29"}}, "sessions": [...]}

The file may grow large, but only a short part goes into every request: who the
user is, the newest facts, and the names of the other facts. The assistant reads
those others with the recall_memory tool.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from datetime import date
from typing import Any, Callable, Iterator, NamedTuple, Optional

from core.paths import get_memory_path, resource_path

log = logging.getLogger("hexvert.memory")

MEMORY_PATH = get_memory_path()
BASE_MEMORY_PATH = resource_path("memory/long_term.base.json")

CATEGORIES = {
    "identity": "About them", "preferences": "What they like", "projects": "What they are working on",
    "relationships": "People around them", "wishes": "Plans and wishes", "notes": "Other notes",
}
LONGEST_VALUE = 380             # characters
FACTS_IN_PROMPT = 900
NAMES_IN_PROMPT = 420
FACTS_PER_CATEGORY = 6
FILE_LIMIT = 200_000            # only a runaway loop gets here
SESSIONS_KEPT = 3

_guard = threading.RLock()
_tell_user: Callable[[str], None] = lambda _text: None


class Fact(NamedTuple):
    category: str
    key: str
    value: str
    updated: str

    @property
    def label(self) -> str:
        return self.key.replace("_", " ").strip()


def set_trim_notifier(fn: Callable[[str], None]) -> None:
    """`fn` hears about it when old facts had to be dropped."""
    global _tell_user
    _tell_user = fn


# ── The file ─────────────────────────────────────────────────────────────────

def _empty_memory() -> dict:
    return {category: {} for category in CATEGORIES}


def _default_base_memory() -> dict:
    """What a new user starts with; ships as memory/long_term.base.json."""
    try:
        return json.loads(BASE_MEMORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_memory()


def load_memory() -> dict:
    with _guard:
        if not MEMORY_PATH.exists():
            save_memory(_default_base_memory())
        try:
            stored = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            if not isinstance(stored, dict):
                raise ValueError("it does not hold a JSON object")
        except (OSError, ValueError) as exc:
            _set_aside(exc)
            stored = {}
        return {**_empty_memory(), **stored}


def _set_aside(why: Exception) -> None:
    """Keep a copy of an unreadable file, because the next save replaces it."""
    log.error("The memory file cannot be read: %s", why)
    try:
        MEMORY_PATH.with_suffix(".unreadable.json").write_bytes(MEMORY_PATH.read_bytes())
    except OSError:
        pass


def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    with _guard:
        text = _fit(memory)
        MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Written beside it first, so a crash cannot leave half a file.
        fresh = MEMORY_PATH.with_suffix(".new")
        fresh.write_text(text, encoding="utf-8")
        if os.name == "posix":
            fresh.chmod(0o600)
        os.replace(fresh, MEMORY_PATH)


def _fit(memory: dict) -> str:
    text = json.dumps(memory, ensure_ascii=False, indent=2)
    if len(text) <= FILE_LIMIT:
        return text
    forgotten = []
    for fact in sorted(_facts(memory), key=lambda f: f.updated):
        del memory[fact.category][fact.key]
        forgotten.append(fact.label)
        text = json.dumps(memory, ensure_ascii=False, indent=2)
        if len(text) <= FILE_LIMIT:
            break
    _tell_user(f"SYS: Memory was full, so the {len(forgotten)} oldest facts were dropped, "
               f"such as {', '.join(forgotten[:3])}.")
    return text


@contextmanager
def changing_memory() -> Iterator[dict]:
    """Read, change and save as one step:  with changing_memory() as memory: ..."""
    with _guard:
        memory = load_memory()
        before = json.dumps(memory, ensure_ascii=False)
        yield memory
        if json.dumps(memory, ensure_ascii=False) != before:
            save_memory(memory)


def _facts(memory: dict) -> list[Fact]:
    found = []
    for category in CATEGORIES:
        entries = memory.get(category)
        for key, entry in (entries.items() if isinstance(entries, dict) else ()):
            value, updated = (entry.get("value"), entry.get("updated")) if isinstance(entry, dict) else (entry, "")
            if value not in (None, "", {}):
                found.append(Fact(category, key, str(value).strip(), str(updated or "")))
    return found


# ── Remembering and forgetting ───────────────────────────────────────────────

def _store(memory: dict, category: str, key: str, value: Any) -> None:
    text = str(value if value is not None else "").strip()
    if not text:
        return
    if len(text) > LONGEST_VALUE:
        text = text[:LONGEST_VALUE].rstrip() + "…"
    shelf = memory.get(category)
    if not isinstance(shelf, dict):
        shelf = memory[category] = {}
    known = shelf.get(key)
    if not (isinstance(known, dict) and known.get("value") == text):
        shelf[key] = {"value": text, "updated": date.today().isoformat()}


def update_memory(changes: dict) -> dict:
    """Add facts given as {category: {key: value}} or {category: {key: {"value": value}}}."""
    with changing_memory() as memory:
        for category, facts in (changes or {}).items():
            for key, given in (facts.items() if isinstance(facts, dict) else ()):
                _store(memory, category, key, given.get("value") if isinstance(given, dict) else given)
    return memory


def remember(key: str, value: str, category: str = "notes") -> str:
    category = category if category in CATEGORIES else "notes"
    update_memory({category: {key: value}})
    return f"Remembered under {category}: {key.replace('_', ' ')} is {value}"


def forget(key: str, category: str = "notes") -> str:
    with changing_memory() as memory:
        gone = (memory.get(category) or {}).pop(key, None)
    return f"Forgot {key.replace('_', ' ')}." if gone is not None else f"There is no {key} under {category}."


# ── Reading ──────────────────────────────────────────────────────────────────

def all_entries_for_ui() -> list[dict]:
    """Every fact, newest first, for the memory panel."""
    return [f._asdict() for f in sorted(_facts(load_memory()), key=lambda f: f.updated, reverse=True)]


def search_memory(query: str = "", limit: int = 8) -> str:
    """The facts that fit `query` best; all of them, newest first, without one."""
    facts = sorted(_facts(load_memory()), key=lambda f: f.updated, reverse=True)
    words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 1]
    if words:
        def fit(f: Fact) -> int:
            name, value = f.label.lower(), f.value.lower()
            return sum(8 * (w == name) + 5 * (w in name) + 3 * (w in value) + (w in f.category) for w in words)
        facts = sorted((f for f in facts if fit(f)), key=fit, reverse=True)
    if not facts:
        return f"Nothing is stored about {query}." if words else "Nothing is stored about the user yet."
    shown = facts[:max(1, limit)]
    left = len(facts) - len(shown)
    return "\n".join(f"{f.label} ({f.category}): {f.value}" for f in shown) + (
        f"\n{left} more facts are stored; ask with a keyword to see them." if left else "")


def format_memory_for_prompt(memory: Optional[dict]) -> str:
    """The part of the memory that goes into every conversation."""
    facts = _facts(memory or {})
    if not facts:
        return ""
    lines = ["[WHAT YOU KNOW ABOUT THE USER: use it when it helps, never list it]"]
    for f in facts:
        if f.category == "identity":
            note = " (so far; always answer in the language of their latest message)" if f.key == "language" else ""
            lines.append(f"{f.label.capitalize()}: {f.value}{note}")

    room = FACTS_IN_PROMPT - sum(map(len, lines[1:]))
    chosen: dict[str, list[str]] = {}
    left_out: dict[str, list[str]] = {}
    for f in sorted((f for f in facts if f.category != "identity"), key=lambda f: f.updated, reverse=True):
        line = f"- {f.label}: {f.value}"
        if len(chosen.get(f.category, ())) < FACTS_PER_CATEGORY and len(line) < room:
            chosen.setdefault(f.category, []).append(line)
            room -= len(line)
        else:
            left_out.setdefault(f.category, []).append(f.label)
    for category, title in CATEGORIES.items():
        if category in chosen:
            lines += [f"{title}:", *chosen[category]]

    names = _taking_turns(list(left_out.values()))
    if names:
        fitting = []
        for name in names:
            if sum(len(n) + 2 for n in fitting) + len(name) > NAMES_IN_PROMPT:
                break
            fitting.append(name)
        more = f" and {len(names) - len(fitting)} more" if len(fitting) < len(names) else ""
        lines.append(f"[ALSO STORED: call recall_memory to read these] {', '.join(fitting)}{more}")
    return "\n".join(lines) + "\n"


def _taking_turns(groups: list[list[str]]) -> list[str]:
    """One from each group at a time, so a long group cannot crowd out a short one."""
    longest = max(map(len, groups), default=0)
    return [group[i] for i in range(longest) for group in groups if i < len(group)]


# ── What the last conversations were about ───────────────────────────────────

def save_session_summary(summary: str, language: str = "") -> None:
    summary = (summary or "").strip()
    if not summary:
        return
    entry = {"date": date.today().isoformat(), "summary": summary[:280]}
    if language:
        entry["language"] = language
    with changing_memory() as memory:
        earlier = memory.get("sessions")
        memory["sessions"] = [*(earlier if isinstance(earlier, list) else []), entry][-SESSIONS_KEPT:]


def pop_last_session() -> Optional[dict]:
    """The newest summary, which is then removed so that it is mentioned only once."""
    if not MEMORY_PATH.exists():
        return None
    with changing_memory() as memory:
        sessions = memory.get("sessions")
        return sessions.pop() if isinstance(sessions, list) and sessions else None
