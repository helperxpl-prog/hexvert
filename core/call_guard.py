"""
core/call_guard.py — Notices when the model asks for the same thing twice.

The voice model sometimes repeats a call it already made. For things that open
or send something, the repeat gets the first answer back instead of a second
tab. A call that failed may be tried again, and keys, scrolling and volume may
be repeated on purpose.
"""
from __future__ import annotations

import json
import threading
import time
from collections import Counter
from typing import Optional

from core.action_gate import sends_message
from core.tool_host import DONE, FAILED, PENDING, WAITING, Outcome

REPEAT_SECONDS = 6.0
TRIES = 3                       # of one failing call in one request
SAME_CALLS = 12                 # of any identical call in one request
TABS = 8                        # opened in one request

_OPENS_TAB = {
    "youtube_video": {"", "play", "play_mood_mix", "mood_mix", "playlist"},
    "browser_tab_control": {"new_tab", "navigate"},
    "browser_control": {"go_to", "open", "new_tab", "navigate", "search"},
}
_PLAYS = {"youtube_video"}      # one at a time, or two would talk over each other
_ONCE = {"open_app", "reminder", "add_task", "calendar_add", "send_message", "whatsapp_send_message",
         "vesktop_send_message", "vesktop_messenger", "weather_report", "flight_finder", "dev_agent", "code_helper",
         "terminal_agent", "class_notes", "create_docx", "create_pptx", "create_xlsx"}


def _name_of(tool: str, args: dict) -> str:
    return f"{tool} {json.dumps(args, sort_keys=True, ensure_ascii=False, default=str).lower()}"


def _opens_tab(tool: str, args: dict) -> bool:
    return str(args.get("action") or "").strip().lower() in _OPENS_TAB.get(tool, ())


class CallGuard:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._done: dict[str, tuple[float, Outcome]] = {}
        self.new_request()

    def new_request(self) -> None:
        """The user said something new, so the counting starts again."""
        with self._lock:
            self._calls: Counter[str] = Counter()
            self._failures: Counter[str] = Counter()
            self._tabs = 0
            self._playing = ""
            self._sent: set[str] = set()

    def before(self, tool: str, args: dict) -> Optional[Outcome]:
        """None if the call may run, else the answer to give instead."""
        call, opens = _name_of(tool, args), _opens_tab(tool, args)
        with self._lock:
            now = time.monotonic()
            self._done = {k: v for k, v in self._done.items() if now - v[0] < REPEAT_SECONDS}
            if call in self._done:
                earlier = self._done[call][1]
                return Outcome(earlier.status, f"This was already done a moment ago and was not repeated. {earlier.text}")
            if call in self._sent:              # nobody is asked first, so twice would really arrive twice
                return Outcome(DONE, "This message was already sent for this request and was not sent again.")
            if self._failures[call] >= TRIES:
                return Outcome(FAILED, f"This failed {TRIES} times in a row. Stop trying it and tell the user what went wrong.")
            if self._calls[call] >= SAME_CALLS:
                return Outcome(FAILED, f"The same call ran {SAME_CALLS} times for this request. Stop and tell the user where things stand.")
            if opens and tool in _PLAYS and self._playing:
                return Outcome(FAILED, f"Not opened: something is already playing for this request ({self._playing}).")
            if opens and self._tabs >= TABS:
                return Outcome(FAILED, f"Not opened: {TABS} tabs were already opened for this request.")
            self._calls[call] += 1
        return None

    def after(self, tool: str, args: dict, outcome: Outcome) -> None:
        call, opens = _name_of(tool, args), _opens_tab(tool, args)
        with self._lock:
            if outcome.status == FAILED:
                self._failures[call] += 1
                return
            self._failures.pop(call, None)
            if outcome.status == DONE and sends_message(tool, args):
                self._sent.add(call)
            if tool == "reminder" and args.get("action") in ("cancel", "list"):
                # A cancelled one may be set again, and a list is out of date after every change
                self._done = {k: v for k, v in self._done.items() if not k.startswith("reminder ")}
                return
            if outcome.status == WAITING and PENDING not in outcome.text:
                return                  # nothing was begun, so the next try has to be a real one
            if opens:
                self._tabs += 1
                if tool in _PLAYS:
                    self._playing = str(args.get("query") or "a video")
            if opens or tool in _ONCE or outcome.status == WAITING:
                self._done[call] = (time.monotonic(), Outcome(outcome.status or DONE, outcome.text))
