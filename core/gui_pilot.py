"""
core/gui_pilot.py — Closed-Loop Visual Computer Use Engine .

Implements an explicit Observe -> Plan -> Safety Gate -> Act -> Verify loop:
  - Observes desktop frame + active-window accessibility snapshot
  - Evaluates every proposed step against Kill Switch & max-step budget
  - Supports `dry_run=True` preview mode (zero real mouse/keyboard actions)
  - Verifies post-action visual change using a lightweight frame digest so
    Hexvert knows whether a click/keypress actually changed the screen
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.kill_switch import KillSwitch, get_kill_switch

log = logging.getLogger("hexvert.gui_pilot")


@dataclass(frozen=True)
class PilotAction:
    kind: str  # "click" | "type" | "hotkey" | "scroll" | "wait" | "done"
    x: int = 0
    y: int = 0
    text: str = ""
    keys: tuple[str, ...] = ()
    dy: int = 0
    reason: str = ""
    destructive: bool = False


@dataclass
class PilotStepRecord:
    step_index: int
    action: PilotAction
    executed: bool
    screen_changed: bool
    note: str = ""


@dataclass
class PilotRunReport:
    goal: str
    ok: bool
    completed: bool
    aborted_reason: str = ""
    dry_run: bool = False
    steps: list[PilotStepRecord] = field(default_factory=list)


def frame_digest(frame_bytes: Optional[bytes]) -> str:
    """Fast content hash for post-action visual verification."""
    if not frame_bytes:
        return ""
    # Sample evenly so huge frames stay instantaneous
    step = max(1, len(frame_bytes) // 4096)
    return hashlib.blake2b(frame_bytes[::step], digest_size=12).hexdigest()


class GuiPilot:
    """Safety-bounded closed-loop GUI agent (Observe -> Plan -> Act -> Verify)."""

    def __init__(
        self,
        *,
        observer: Optional[Callable[[], tuple[Optional[bytes], str]]] = None,
        actor: Optional[Callable[[PilotAction], tuple[bool, str]]] = None,
        kill_switch: Optional[KillSwitch] = None,
        max_steps: int = 8,
    ) -> None:
        self._observer = observer or self._default_observer
        self._actor = actor or self._default_actor
        self._kill = kill_switch or get_kill_switch()
        self.max_steps = max(1, min(20, int(max_steps)))

    def _default_observer(self) -> tuple[Optional[bytes], str]:
        try:
            from core.screen_context import capture_visual_context_bytes, get_accessibility_snapshot
            picture = capture_visual_context_bytes()
            img = picture[0] if picture else None
            a11y = get_accessibility_snapshot()
            return img, str(a11y or "")
        except Exception:
            return None, ""

    def _default_actor(self, action: PilotAction) -> tuple[bool, str]:
        try:
            if action.kind == "type" and action.text:
                from core.live_typer import LiveTyper
                res = LiveTyper(kill_switch=self._kill).type_text(action.text)
                return bool(res.ok), "typed" if res.ok else (res.reason or "type_failed")
            if action.kind == "done":
                return True, "done"
            return False, f"no_backend_for:{action.kind}"
        except Exception as exc:
            return False, f"{type(exc).__name__}:{exc}"

    def run_plan(
        self,
        goal: str,
        planner: Callable[[str, Optional[bytes], str, list[PilotStepRecord]], Optional[PilotAction]],
        *,
        dry_run: bool = True,
        allow_destructive: bool = False,
    ) -> PilotRunReport:
        steps: list[PilotStepRecord] = []
        for idx in range(self.max_steps):
            if self._kill.is_triggered():
                return PilotRunReport(goal=goal, ok=False, completed=False, aborted_reason="kill_switch", dry_run=dry_run, steps=steps)

            before_img, a11y = self._observer()
            before_hash = frame_digest(before_img)

            action = planner(goal, before_img, a11y, steps)
            if action is None:
                return PilotRunReport(goal=goal, ok=True, completed=False, aborted_reason="planner_stopped", dry_run=dry_run, steps=steps)
            if action.kind == "done":
                steps.append(PilotStepRecord(idx, action, executed=False, screen_changed=False, note="goal_complete"))
                return PilotRunReport(goal=goal, ok=True, completed=True, dry_run=dry_run, steps=steps)
            if action.destructive and not allow_destructive:
                steps.append(PilotStepRecord(idx, action, executed=False, screen_changed=False, note="blocked_destructive"))
                return PilotRunReport(goal=goal, ok=False, completed=False, aborted_reason="confirmation_required", dry_run=dry_run, steps=steps)

            if dry_run:
                steps.append(PilotStepRecord(idx, action, executed=False, screen_changed=False, note=f"dry_run:{action.kind}"))
                continue

            if self._kill.is_triggered():
                return PilotRunReport(goal=goal, ok=False, completed=False, aborted_reason="kill_switch", dry_run=dry_run, steps=steps)

            ok_act, note = self._actor(action)
            after_img, _ = self._observer()
            changed = bool(before_hash and frame_digest(after_img) and frame_digest(after_img) != before_hash)
            steps.append(PilotStepRecord(idx, action, executed=ok_act, screen_changed=changed, note=note))
            if not ok_act:
                return PilotRunReport(goal=goal, ok=False, completed=False, aborted_reason=note or "action_failed", dry_run=dry_run, steps=steps)

        return PilotRunReport(goal=goal, ok=True, completed=False, aborted_reason="max_steps_reached", dry_run=dry_run, steps=steps)


__all__ = ["GuiPilot", "PilotAction", "PilotRunReport", "PilotStepRecord", "frame_digest"]
