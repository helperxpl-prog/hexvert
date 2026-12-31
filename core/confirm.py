"""
core/confirm.py — Things that wait for the user to press CONFIRM.

A tool that is about to do something hard to take back calls

    return confirm.request("restart", "Restart the computer", "Unsaved work is lost.", do_it)

The window shows the question, and `do_it` runs only when `resolve(True)` comes
from the button the user pressed. The model has no way to press it: it just gets
told that the question is on screen. Anything that can be undone should not ask
at all; it belongs in core.undo.

A message to someone is the one thing that may also be answered aloud
(`spoken`). The model passes the answer on with `answer`, but its word is not
enough: the user's own words, which the app hears through `hear`, must be a yes.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, NamedTuple, Optional

from core.spoken_answer import yes_or_no
from core.tool_host import ToolError

log = logging.getLogger("hexvert.confirm")

TIMEOUT_SECONDS = 90.0      # an unanswered question stops counting after this


class _Question(NamedTuple):
    key: str
    title: str
    action: Callable[[], str]
    asked_at: float
    detail: str = ""
    refuse: Optional[Callable[[], str]] = None      # what to do after a no
    spoken: bool = False                            # a yes said aloud counts as well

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
_said: list[str] = []           # the user's words since the question was asked aloud
_asked = False                  # it was asked aloud
_next_starts_over = False       # what the user says next is a new answer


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


def current() -> Optional[_Question]:
    """The last question that was not answered, even if it has become too old."""
    with _guard:
        return _question


def withdraw() -> None:
    """Take the question back; neither its yes nor its no is carried out."""
    global _question
    with _guard:
        _question = None
    if _window:
        _tell(_window.hide)


def request(key: str, title: str, detail: str, run: Callable[[], str], *, refuse: Optional[Callable[[], str]] = None,
            spoken: bool = False) -> str:
    """Put the question on screen and return at once with what to tell the model."""
    global _question, _asked
    window = _window
    if window is None:
        raise ToolError(f"'{title}' needs the user's OK in the Hexvert window, which is not open. Nothing was done.")
    question = _Question(key, title, run, time.monotonic(), detail, refuse, spoken)
    with _guard:
        if _question and _question.open:
            raise ToolError(f"Nothing was done: the user still has to answer '{_question.title}' on screen.")
        _question, _asked = question, False
        _said.clear()
    try:
        window.show(title, detail)
    except Exception as exc:
        with _guard:
            _question = None
        raise ToolError(f"The question could not be shown, so nothing was done: {exc}") from exc
    _tell(window.write, f"SYS: Waiting for your OK: {title}")
    return waiting_text(title, detail if spoken else "")


def waiting_text(title: str, message: str = "") -> str:
    """What the assistant is told while a question is open. `message` is one that waits for a spoken yes."""
    if message:
        return (f"[CONFIRMATION_PENDING] The message is typed in the chat but not sent yet. {title}: \"{message[:600]}\"\n"
                "Now ask aloud, in one short sentence with the name and what the message says, whether to send it, and stop there. "
                "When the user has answered, call confirm_message with their answer. Never call it before they have answered.")
    return (f"[CONFIRMATION_PENDING] Not done yet. '{title}' is on screen with a CONFIRM button. "
            "Ask the user, in one short sentence, to press it if they want this.")


def asked_aloud() -> None:
    """The assistant is speaking. If a question is open, what the user says from now on can be its answer."""
    global _asked
    _asked = True


def turn_over() -> None:
    """The assistant has finished speaking."""
    global _next_starts_over
    _next_starts_over = True


def hear(words: str, typed: bool = False) -> None:
    """Words of the user, as they were recognised or typed."""
    global _next_starts_over
    with _guard:
        if _question is None or not (_asked or typed):
            return
        if _next_starts_over or typed:
            _said.clear()
        _next_starts_over = False
        _said.append(words)


def answer(yes: bool) -> str:
    """The assistant passes on what the user said to a spoken question. Gives what to tell them, or ToolError."""
    global _question
    with _guard:
        question = _question
        if question is None:
            raise ToolError("No message is waiting for an answer. It may have been answered in the window already.")
        if not question.spoken:
            raise ToolError(f"'{question.title}' can only be answered with the button in the window.")
        if not question.open:
            raise ToolError("The question was too long ago, so nothing was sent. If the user still wants it, call send_message again.")
        if yes and yes_or_no("".join(_said)) is not True:
            _said.clear()
            return ("[CONFIRMATION_PENDING] Not sent: the app did not hear a clear yes from the user. If they want something "
                    "changed, call send_message again with the new text. Otherwise ask them once more to say yes or no. "
                    "The CONFIRM button in the window works too.")
        _question = None
    window = _window or _Window(_nothing, _nothing, _nothing, _nothing)
    _tell(window.hide)
    try:
        result = question.action() if yes else (question.refuse or (lambda: "Nothing was done."))()
    except Exception as exc:
        _tell(window.write, f"ERR: {question.title} did not work: {exc}")
        raise
    _tell(window.write, f"SYS: {'Confirmed' if yes else 'Cancelled'}: {question.title}. {result}")
    return result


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
        if question.refuse:
            threading.Thread(target=_tell, args=(question.refuse,), name=f"refuse-{question.key}", daemon=True).start()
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
