"""
core/trigger_engine.py — Event-Triggered Automation & "Teach Mode" Recorder.

Complements time-based `core/scheduler.py` with event -> action rules:
  - Triggers: app_launch, window_title, battery_below, charging_changed,
              focus_start, focus_end, unit_switch, idle_return, device_connected
  - Per-rule cooldowns prevent runaway loops
  - "Teach Mode" records a short sequence of commands into a reusable rule
  - Persists cleanly to JSON (`data/hexvert_triggers.json`)
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

VALID_EVENTS = (
    "app_launch",
    "window_title",
    "battery_below",
    "charging_changed",
    "focus_start",
    "focus_end",
    "unit_switch",
    "idle_return",
    "device_connected",
)


@dataclass
class TriggerRule:
    rule_id: str
    name: str
    event_type: str
    match_value: str  # substring or numeric threshold (e.g., "blender", "25", "kiln")
    actions: list[str]  # ordered commands or tool invocations
    enabled: bool = True
    cooldown_s: float = 30.0
    last_fired_at: float = 0.0
    fire_count: int = 0


def _default_rules_path() -> Path:
    try:
        from core.paths import get_data_dir
        return Path(get_data_dir()) / "hexvert_triggers.json"
    except Exception:
        return Path("data") / "hexvert_triggers.json"


class TriggerEngine:
    """Thread-safe event-triggered rule engine with Teach Mode recording."""

    def __init__(
        self,
        rules_path: Optional[Path] = None,
        *,
        executor: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self._path = Path(rules_path) if rules_path is not None else _default_rules_path()
        self._executor = executor
        self._lock = threading.RLock()
        self._rules: dict[str, TriggerRule] = {}
        self._teaching_name: Optional[str] = None
        self._teaching_event: Optional[tuple[str, str]] = None
        self._teaching_steps: list[str] = []
        self._load()

    def _load(self) -> None:
        if not self._path.is_file():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("rule_id"):
                        r = TriggerRule(**item)
                        self._rules[r.rule_id] = r
        except Exception:
            pass

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps([asdict(r) for r in self._rules.values()], indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def add_rule(
        self,
        name: str,
        event_type: str,
        match_value: str,
        actions: list[str],
        *,
        cooldown_s: float = 30.0,
    ) -> TriggerRule:
        ev = str(event_type or "").strip().lower()
        if ev not in VALID_EVENTS:
            raise ValueError(f"Unsupported event_type: {event_type!r}")
        rule = TriggerRule(
            rule_id=f"trg-{uuid.uuid4().hex[:8]}",
            name=str(name or "Untitled Rule").strip(),
            event_type=ev,
            match_value=str(match_value or "").strip(),
            actions=[str(a).strip() for a in actions if str(a).strip()],
            cooldown_s=max(0.0, float(cooldown_s)),
        )
        with self._lock:
            self._rules[rule.rule_id] = rule
            self._save()
        return rule

    def list_rules(self) -> list[TriggerRule]:
        with self._lock:
            return list(self._rules.values())

    def set_enabled(self, rule_id: str, enabled: bool) -> bool:
        with self._lock:
            r = self._rules.get(rule_id)
            if r is None:
                return False
            r.enabled = bool(enabled)
            self._save()
            return True

    def delete_rule(self, rule_id: str) -> bool:
        with self._lock:
            if rule_id in self._rules:
                del self._rules[rule_id]
                self._save()
                return True
            return False

    # ── Teach Mode (record command sequence -> reusable rule) ──────────────

    def start_teach_mode(self, name: str, event_type: str, match_value: str) -> None:
        ev = str(event_type or "").strip().lower()
        if ev not in VALID_EVENTS:
            raise ValueError(f"Unsupported event_type: {event_type!r}")
        with self._lock:
            self._teaching_name = name.strip() or "Taught Routine"
            self._teaching_event = (ev, str(match_value or "").strip())
            self._teaching_steps = []

    def record_taught_step(self, action_cmd: str) -> bool:
        with self._lock:
            if self._teaching_name is None:
                return False
            cmd = str(action_cmd or "").strip()
            if cmd:
                self._teaching_steps.append(cmd)
            return True

    def finish_teach_mode(self, *, cooldown_s: float = 30.0) -> Optional[TriggerRule]:
        with self._lock:
            if self._teaching_name is None or self._teaching_event is None:
                return None
            name = self._teaching_name
            ev, mv = self._teaching_event
            steps = list(self._teaching_steps)
            self._teaching_name = None
            self._teaching_event = None
            self._teaching_steps = []
        if not steps:
            return None
        return self.add_rule(name, ev, mv, steps, cooldown_s=cooldown_s)

    # ── Event Dispatch ─────────────────────────────────────────────────────

    def emit(
        self,
        event_type: str,
        value: Any = "",
        *,
        now_ts: Optional[float] = None,
        dry_run: bool = False,
    ) -> list[dict[str, Any]]:
        ev = str(event_type or "").strip().lower()
        now = time.monotonic() if now_ts is None else float(now_ts)
        fired: list[dict[str, Any]] = []
        val_str = str(value if value is not None else "").lower()

        with self._lock:
            candidates = [r for r in self._rules.values() if r.enabled and r.event_type == ev]

        for rule in candidates:
            if ev == "battery_below":
                try:
                    if float(value) > float(rule.match_value):
                        continue
                except (TypeError, ValueError):
                    continue
            elif rule.match_value and rule.match_value.lower() not in val_str:
                continue

            if rule.last_fired_at > 0.0 and (now - rule.last_fired_at) < rule.cooldown_s:
                continue

            results: list[str] = []
            if not dry_run:
                with self._lock:
                    rule.last_fired_at = now
                    rule.fire_count += 1
                    self._save()
                if self._executor is not None:
                    for act in rule.actions:
                        try:
                            results.append(str(self._executor(act)))
                        except Exception as exc:
                            results.append(f"error:{exc}")
            fired.append({"rule_id": rule.rule_id, "name": rule.name, "actions": list(rule.actions), "dry_run": dry_run, "results": results})
        return fired


_DEFAULT_TRIGGERS: Optional[TriggerEngine] = None
_TRG_LOCK = threading.Lock()


def get_trigger_engine() -> TriggerEngine:
    global _DEFAULT_TRIGGERS
    with _TRG_LOCK:
        if _DEFAULT_TRIGGERS is None:
            _DEFAULT_TRIGGERS = TriggerEngine()
        return _DEFAULT_TRIGGERS


__all__ = ["TriggerEngine", "TriggerRule", "VALID_EVENTS", "get_trigger_engine"]
