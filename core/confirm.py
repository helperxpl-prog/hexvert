"""
core/confirm.py — Things that wait for the user's yes.

A tool that is about to do something hard to take back calls

    return confirm.request("restart", "Restart the computer", "Unsaved work is lost.", do_it)

The window shows the question, and `do_it` runs only when `resolve(True)` comes
from the button the user pressed. The model has no way to press it: it just gets
told that the question is on screen. Anything that can be undone should not ask
at all; it belongs in core.undo.

With `spoken`, a yes the user says or types counts as well. The model passes the
answer on, but the app looks at the user's own words before it believes it.

Inside a plan the user has agreed to (`agreed_to`), what was shown in that plan
is not asked again. Anything else is, and the plan waits for the answer.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Callable, Collection, Iterator, NamedTuple, Optional

from core.spoken_answer import yes_or_no
from core.tool_host import ToolError

log = logging.getLogger("hexvert.confirm")

TIMEOUT_SECONDS = 90.0      # an unanswered question stops counting after this
PLAN_SECONDS = 300.0        # a plan takes longer to read
WAIT_FOR_RESULT = 6.0       # after a spoken yes, so that a quick job is answered at once


class _Question(NamedTuple):
    key: str
    title: str
    action: Callable[[], str]
    asked_at: float
    spoken: bool = False                            # a yes said aloud counts as well
    answered: Optional[Callable[[bool], None]] = None

    @property
    def open(self) -> bool:
        return time.monotonic() - self.asked_at <= (PLAN_SECONDS if self.spoken else TIMEOUT_SECONDS)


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
_here = threading.local()       # .agreed: what the plan that runs on this thread may do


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


def waits_for_spoken_yes() -> bool:
    with _guard:
        return bool(_question and _question.open and _question.spoken)


@contextmanager
def agreed_to(keys: Collection[str]) -> Iterator[None]:
    """On this thread, questions of these kinds were answered with the plan."""
    _here.agreed = frozenset(keys)
    try:
        yield
    finally:
        _here.agreed = None


def request(key: str, title: str, detail: str, run: Callable[[], str], *, spoken: bool = False) -> str:
    """Put the question on screen and return at once with what to tell the model."""
    agreed = getattr(_here, "agreed", None)
    if agreed is None:
        _put(_Question(key, title, run, time.monotonic(), spoken), detail)
        return waiting_text(title, detail if spoken else "")
    if key in agreed:
        return str(run() or "Done.")
    # A step of a plan that the plan did not show in full. It waits here, because the next steps build on it.
    answer, yes = threading.Event(), []
    _put(_Question(key, title, lambda: "", time.monotonic(), False, lambda accepted: (yes.append(accepted), answer.set())), detail)
    answer.wait(TIMEOUT_SECONDS)
    if not yes:
        _withdraw(key)
        raise ToolError(f"Nothing was done: nobody answered '{title}'.")
    if not yes[0]:
        raise ToolError(f"Nothing was done: the user said no to '{title}'.")
    return str(run() or "Done.")


def _withdraw(key: str) -> None:
    global _question
    with _guard:
        mine = _question is not None and _question.key == key
        if mine:
            _question = None
    if mine and _window:
        _tell(_window.hide)


def _put(question: _Question, detail: str) -> None:
    global _question, _asked
    window, title = _window, question.title
    if window is None:
        raise ToolError(f"'{title}' needs the user's OK in the Hexvert window, which is not open. Nothing was done.")
    with _guard:
        if _question and _question.open and not (question.spoken and _question.key == question.key):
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


def waiting_text(title: str, plan: str = "") -> str:
    """What the assistant is told while a question is open. `plan` is one that a spoken yes can start."""
    if plan:
        return (f"[CONFIRMATION_PENDING] Not done yet. The plan is on screen. {title}:\n{plan[:1500]}\n"
                "Now say in one or two short sentences what you will do, ask whether to go ahead, and stop there. Do not read the list aloud. "
                "When the user has answered, call answer_plan with their answer. Never call it before they have answered. "
                "If they want it different, such as only some of the files, call the tool again with their change; the new plan takes the place of this one.")
    return (f"[CONFIRMATION_PENDING] Not done yet. '{title}' is on screen with a CONFIRM button. "
            "Ask the user, in one short sentence, to press it if they want this.")


# ── A spoken or typed answer ─────────────────────────────────────────────────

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


def heard_yes() -> bool:
    """A short, clear yes to a plan was said, and nobody has passed it on."""
    with _guard:
        said = "".join(_said)
        return bool(_question and _question.open and _question.spoken and len(said.split()) <= 5 and yes_or_no(said) is True)


def answer(yes: bool) -> str:
    """The assistant passes on what the user said. Gives what to tell them, or ToolError."""
    global _question
    with _guard:
        question = _question
        if question is None:
            raise ToolError("No plan is waiting for an answer. It may have been answered already; its result arrives by itself.")
        if not question.spoken:
            raise ToolError(f"'{question.title}' can only be answered with the button in the window.")
        if not question.open:
            _question = None
        elif yes and yes_or_no("".join(_said)) is not True:
            _said.clear()
            return ("[CONFIRMATION_PENDING] Not begun: the app did not hear a clear yes from the user. Ask them once more to say yes "
                    "or no. The CONFIRM button in the window works too. If they want something changed, call the tool again with the change.")
        else:
            _question = None
    window = _window or _Window(_nothing, _nothing, _nothing, _nothing)
    _tell(window.hide)
    if not question.open:
        raise ToolError("The question was too long ago, so nothing was done. If the user still wants it, make the plan again.")
    if not yes:
        _tell(window.write, f"SYS: Cancelled: {question.title}")
        return "Nothing was done, as the user wished."
    return _begin(question, window, WAIT_FOR_RESULT)


def _begin(question: _Question, window: _Window, wait: float) -> str:
    """Start it on its own thread. A quick one gives its result here; a long one reports later."""
    ended, results, late = threading.Event(), [], threading.Event()
    handing = threading.Lock()

    def work() -> None:
        result, error = _carry_out(question, window)
        with handing:
            results.append((result, error))
            ended.set()
            if not late.is_set():
                return
        _tell(window.finished, question.title, result)

    threading.Thread(target=work, name=f"confirm-{question.key}", daemon=True).start()
    ended.wait(wait)
    with handing:
        if not results:
            late.set()
            return f"The user said yes and it has begun: {question.title}. It is still running. Say so in a few words; the result arrives by itself."
    result, error = results[0]
    if error:
        raise ToolError(result)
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
    elif question.answered:
        _tell(window.write, f"SYS: {'Confirmed' if accepted else 'Cancelled'}: {question.title}")
        question.answered(accepted)
    elif not accepted:
        _tell(window.write, f"SYS: Cancelled: {question.title}")
    else:
        def work() -> None:
            _tell(window.finished, question.title, _carry_out(question, window)[0])
        threading.Thread(target=work, name=f"confirm-{question.key}", daemon=True).start()


def _carry_out(question: _Question, window: _Window) -> tuple[str, bool]:
    """Do it. Gives what came out of it, and whether it failed."""
    try:
        result = str(question.action() or "Done.")
        _tell(window.write, f"SYS: Confirmed: {question.title}. {result}")
        return result, False
    except Exception as exc:
        if not isinstance(exc, ToolError):
            log.exception("Confirmed action failed: %s", question.title)
        _tell(window.write, f"ERR: {question.title} did not work: {exc}")
        return f"Failed: {exc}", True
