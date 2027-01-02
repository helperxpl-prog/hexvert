"""
core/undo — Taking back what Hexvert changed.

Here: short-lived steps ("put the file back", "volume back to 40"), each a
function that is only good while the app runs. `core.undo.ledger` keeps copies
of files on disk, for changes that should be reversible later as well.
"""
from __future__ import annotations

from collections import deque
from typing import Callable

from core.undo.ledger import (
    DEFAULT_MAX_BYTES, DEFAULT_MAX_ENTRIES, UndoEntry, UndoLedger, UndoResult, UndoSummary, get_default_ledger,
)

MAX_DEPTH = 10
_steps: deque[tuple[str, Callable[[], object]]] = deque(maxlen=MAX_DEPTH)      # append and pop are safe between threads


def push_undo(label: str, undo_fn: Callable[[], object]) -> None:
    """`label` says what was done; calling `undo_fn` takes it back and may return a sentence about it."""
    _steps.append((label[:120], undo_fn))


def can_undo() -> bool:
    return bool(_steps)


def peek() -> str:
    return _steps[-1][0] if _steps else ""


def history() -> list[str]:
    return [label for label, _ in reversed(_steps)]


def clear() -> None:
    _steps.clear()


def undo_last() -> str:
    try:
        label, take_back = _steps.pop()
    except IndexError:
        from core import organizer
        sorting = organizer.unfinished_undo()           # a whole folder is worth more than a volume, so it is kept on disk
        if sorting:
            return f"Undone: the sorting of {sorting['folder']} on {sorting['when'][:10]}. {organizer.put_back(sorting)}"
        return "There is nothing to undo. Only my own changes can be undone, such as moved files and changed settings."
    try:
        more = take_back()
    except Exception as exc:                    # the step comes from anywhere in the app
        return f"Could not undo '{label}': {exc}"
    return f"Undone: {label}." + (f" {more}" if isinstance(more, str) and more else "")


__all__ = ["DEFAULT_MAX_BYTES", "DEFAULT_MAX_ENTRIES", "MAX_DEPTH", "UndoEntry", "UndoLedger", "UndoResult", "UndoSummary",
           "can_undo", "clear", "get_default_ledger", "history", "peek", "push_undo", "undo_last"]
