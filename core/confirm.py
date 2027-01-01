"""
core/confirm.py — Things that wait for the user to press CONFIRM.

A tool that is about to do something hard to take back calls

    return confirm.request("restart", "Restart the computer", "Unsaved work is lost.", do_it)

The window shows the question, and `do_it` runs only when `resolve(True)` comes
from the button the user pressed. The model has no way to press it: it just gets
told that the question is on screen. Anything that can be undone should not ask
at all; it belongs in core.undo.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, NamedTuple, Optional

from core.tool_host import ToolError

log = logging.getLogger("hexvert.confirm")

TIMEOUT_SECONDS = 90.0      # an unanswered question stops counting after this


class _Question(NamedTuple):
    key: str
    title: str
    action: Callable[[], str]
    asked_at: float

    @property
    def open(self) -> bool:
        return time.monotonic() - self.asked_at <= TIMEOUT_SECONDS


class _Window(NamedTuple):
    show: Callable[[str, str], None]
    hide: Callable[[], None]
    write: Callable[[str], None]
    finished: Callable[[str, str], None]


_guard = threading.Lock()
_question: Optional[_Question] = None
_window: Optional[_Window] = None


def _nothing(*_args) -> None:
    pass


def _tell(call: Callable, *args) -> None:
    try:
        call(*args)
    except Exception:
        log.exception("The window did not take a confirmation update")


def bind(show, hide, log=None, done=None) -> None:
    """Connect the window. `done` hears (title, result) once a confirmed action ended."""
    global _window
    _window = _Window(show, hide or _nothing, log or _nothing, done or _nothing) if show else None


def pending_title() -> str:
    """What the user is being asked right now, or ''."""
    with _guard:
        return _question.title if _question and _question.open else ""


def request(key: str, title: str, detail: str, run: Callable[[], str]) -> str:
    """Put the question on screen and return at once with what to tell the model."""
    global _question
    window = _window
    if window is None:
        raise ToolError(f"'{title}' needs the user's OK in the Hexvert window, which is not open. Nothing was done.")
    question = _Question(key, title, run, time.monotonic())
    with _guard:
        if _question and _question.open:
            raise ToolError(f"Nothing was done: the user still has to answer '{_question.title}' on screen.")
        _question = question
    try:
        window.show(title, detail)
    except Exception as exc:
        with _guard:
            _question = None
        raise ToolError(f"The question could not be shown, so nothing was done: {exc}") from exc
    _tell(window.write, f"SYS: Waiting for your OK: {title}")
    return waiting_text(title)


def waiting_text(title: str) -> str:
    """What the assistant is told while a question is open."""
    return (f"[CONFIRMATION_PENDING] Not done yet. '{title}' is on screen with a CONFIRM button. "
            "Ask the user, in one short sentence, to press it if they want this.")


def resolve(accepted: bool) -> None:
    """The user pressed CONFIRM or CANCEL. The action runs on its own thread."""
    global _question
    with _guard:
        question, _question = _question, None
    window = _window or _Window(_nothing, _nothing, _nothing, _nothing)
    _tell(window.hide)
    if question is None:
        return
    if not question.open:
        _tell(window.write, f"SYS: That question was too old, so nothing was done: {question.title}")
    elif not accepted:
        _tell(window.write, f"SYS: Cancelled: {question.title}")
    else:
        threading.Thread(target=_carry_out, args=(question, window), name=f"confirm-{question.key}", daemon=True).start()


def _carry_out(question: _Question, window: _Window) -> None:
    try:
        result = str(question.action() or "Done.")
        _tell(window.write, f"SYS: Confirmed: {question.title}. {result}")
    except Exception as exc:
        log.exception("Confirmed action failed: %s", question.title)
        result = f"Failed: {exc}"
        _tell(window.write, f"ERR: {question.title} did not work: {exc}")
    _tell(window.finished, question.title, result)
