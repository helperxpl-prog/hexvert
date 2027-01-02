"""
core/steps.py — A job of several steps: one plan, one yes, every step checked.

The model names the steps with the tool and the inputs of each. They are checked
before the user is asked, and the user sees what will really be called. After the
yes the app itself runs them in order, so a connection that breaks in between or
a model that loses its thread cannot leave the job half done. If a step fails, it is
tried again when that is safe; if it still fails, the steps after it are not begun,
because they may count on it.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Callable, NamedTuple, Optional

from core import confirm, tool_shelf
from core.tool_host import FAILED, Outcome, ToolError

log = logging.getLogger("hexvert.steps")

MOST = 25
# These need the conversation itself, or would plan inside a plan.
NOT_IN_A_PLAN = {"do_steps", "answer_plan", "switch_unit", "shutdown_app", "screen_process", "undo"}
# Questions the plan has answered, because the user saw there what will happen.
AGREED = {"organize_files", "restart", "shutdown", "shutdown_after_download", "wifi"}
_EARLIER = re.compile(r"\{\{\s*(?:step\s*)?(\d+)\s*\}\}", re.I)


class Step(NamedTuple):
    about: str
    tool: str
    inputs: dict


def _short(value: Any) -> str:
    text = " ".join((value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)).split())
    return text if len(text) <= 90 else text[:87] + "..."


def shown(step: Step) -> str:
    """One step as the user sees it: in words, and what will really be called."""
    inputs = ", ".join(f"{name}: {_short(value)}" for name, value in step.inputs.items() if value not in (None, "", []))
    return f"{step.about}\n     {step.tool.replace('_', ' ')}" + (f" ({inputs})" if inputs else "")


def _filled(value: Any, results: list[str]) -> Any:
    """"{{2}}" becomes what step 2 gave."""
    if isinstance(value, str):
        return _EARLIER.sub(lambda m: results[int(m[1]) - 1], value)
    if isinstance(value, list):
        return [_filled(v, results) for v in value]
    if isinstance(value, dict):
        return {k: _filled(v, results) for k, v in value.items()}
    return value


class Steps:
    """`known` gives the real name and inputs of a call, or raises ToolError when they are wrong."""

    def __init__(self, known: Callable[[str, dict], tuple[str, dict]], run: Callable[[str, dict], Outcome], write: Callable[[str], None]) -> None:
        self._known, self._run, self._write = known, run, write
        self._busy = threading.Lock()
        self._stop = threading.Event()
        self.at = ""                        # "step 2 of 5: make the folder", while it runs

    def _read(self, given: Any) -> list[Step]:
        if not isinstance(given, list) or not given:
            raise ToolError("Nothing was done: steps must be a list of {about, tool, inputs}.")
        if len(given) > MOST:
            raise ToolError(f"Nothing was done: {len(given)} steps are too many, {MOST} is the most. Many files at once are one organize_files step.")
        steps, wrong = [], []
        for number, one in enumerate(given, 1):
            try:
                if not isinstance(one, dict):
                    raise ToolError("it must be an object with about, tool and inputs")
                try:
                    name, inputs = tool_shelf.unpack({"name": one.get("tool"), "inputs": one.get("inputs")})
                except ValueError as exc:
                    raise ToolError(f"its inputs are not a JSON object ({exc})") from exc
                name, inputs = self._known(name, inputs)
                if name in NOT_IN_A_PLAN:
                    raise ToolError(f"{name} cannot be a step; call it by itself")
                late = [n for n in _EARLIER.findall(json.dumps(inputs, default=str)) if not 0 < int(n) < number]
                if late:
                    raise ToolError(f"{{{{{late[0]}}}}} must be the number of an earlier step")
                steps.append(Step(" ".join(str(one.get("about") or name.replace("_", " ")).split())[:160], name, inputs))
            except ToolError as exc:
                wrong.append(f"step {number}: {exc}")
        if wrong:
            raise ToolError("Nothing was done. Put this right and call do_steps again: " + "; ".join(wrong))
        return steps

    def plan(self, args: dict) -> str:
        """Check the steps and put them in front of the user."""
        action = str(args.get("action") or "start").strip().lower()
        if action == "stop":
            return self.stop()
        if action == "status":
            return f"Running: {self.at}." if self.at else "No plan is running."
        if self.at:
            raise ToolError(f"Another plan is still running ({self.at}). Wait for its result, or stop it first.")
        steps = self._read(args.get("steps"))
        title = " ".join(str(args.get("title") or "Do this").split())[:80]
        detail = "\n".join(f"{n}. {shown(step)}" for n, step in enumerate(steps, 1))
        return confirm.request("do_steps", f"{title} ({len(steps)} steps)", detail, lambda: self._carry_out(title, steps), spoken=True)

    def stop(self) -> str:
        if not self.at:
            return "No plan is running."
        self._stop.set()
        return f"It stops after this: {self.at}. What is done stays done."

    def _carry_out(self, title: str, steps: list[Step]) -> str:
        if not self._busy.acquire(blocking=False):
            raise ToolError("Another plan is still running.")
        results: list[str] = []
        why = ""
        self._stop.clear()
        try:
            with confirm.agreed_to(AGREED):
                for number, step in enumerate(steps, 1):
                    if self._stop.is_set():
                        why = "the user stopped it"
                        break
                    self.at = f"step {number} of {len(steps)}, {step.about}"
                    self._write(f"SYS: {title}: {self.at}")
                    outcome = self._run(step.tool, _filled(step.inputs, results))
                    if outcome.status == FAILED:
                        why = outcome.text
                        break
                    results.append(outcome.text)
        finally:
            self.at = ""
            self._busy.release()
        done = len(results)
        log.info("Plan ended: %d of %d steps", done, len(steps))
        report = "\n".join(f"{n}. done: {step.about}. {result[:300]}" for n, (step, result) in enumerate(zip(steps, results), 1))
        if not why:
            return f"All {done} steps of '{title}' are done.\n{report}"
        open_steps = "; ".join(f"{n}. {step.about}" for n, step in enumerate(steps[done:], done + 1))
        raise ToolError(f"{done} of {len(steps)} steps of '{title}' are done. It ended at step {done + 1}: {why}\n{report}\nNot done: {open_steps}")
