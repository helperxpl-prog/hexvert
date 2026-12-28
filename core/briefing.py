"""
core/briefing.py — Optional Crisp 10-Second Startup / Morning Briefing.

Summarizes: pending/overdue tasks for today, next upcoming reminder,
battery/thermal status, and active Titan chassis. Fires at most once per day
when enabled (zero spam).
"""
from __future__ import annotations

import datetime as _dt
from typing import Optional


def build_startup_briefing(
    *,
    todo_store=None,
    telemetry_snapshot=None,
    titan_chassis=None,
) -> str:
    """Build a concise spoken/display briefing summary."""
    parts: list[str] = []
    if titan_chassis is None:
        try:
            from core.titan_modes import get_titan_manager
            titan_chassis = get_titan_manager().active
        except Exception:
            titan_chassis = None
    if titan_chassis is not None:
        parts.append(f"{titan_chassis.name} loadout online.")

    if todo_store is None:
        try:
            from core.tasks.todo_store import get_todo_store
            todo_store = get_todo_store()
        except Exception:
            todo_store = None
    if todo_store is not None:
        try:
            c = todo_store.counts()
            parts.append(f"{c['today']} task(s) today, {c['overdue']} overdue.")
            upcoming = [t for t in todo_store.list_tasks("active") if t.due_at]
            if upcoming:
                nxt = upcoming[0]
                parts.append(f"Next up: {nxt.title}.")
        except Exception:
            pass

    if telemetry_snapshot is None:
        try:
            from core.telemetry import sample_telemetry
            telemetry_snapshot = sample_telemetry()
        except Exception:
            telemetry_snapshot = None
    if telemetry_snapshot is not None:
        t_bits: list[str] = []
        if telemetry_snapshot.battery_pct is not None:
            t_bits.append(f"battery {int(telemetry_snapshot.battery_pct)}%")
        if telemetry_snapshot.gpu_temp_c is not None:
            t_bits.append(f"GPU {int(telemetry_snapshot.gpu_temp_c)}°C")
        if telemetry_snapshot.cpu_temp_c is not None:
            t_bits.append(f"CPU {int(telemetry_snapshot.cpu_temp_c)}°C")
        if t_bits:
            parts.append("System: " + ", ".join(t_bits) + ".")

    try:
        from core.comms_bridge import get_comms_bridge
        c_line = get_comms_bridge().briefing_line()
        if c_line:
            parts.append(c_line)
    except Exception:
        pass

    try:
        from core.notif_radar import get_notification_radar
        missed = get_notification_radar().missed_items(min_priority="high", limit=5)
        if missed:
            parts.append(f"{len(missed)} urgent missed notification(s).")
    except Exception:
        pass

    return " ".join(parts).strip() or "BT-7274 ready, Pilot."


class DailyBriefingGate:
    """Ensures optional startup briefing runs at most once per calendar day."""

    def __init__(self, *, enabled: bool = False) -> None:
        self.enabled = bool(enabled)
        self._last_date: Optional[_dt.date] = None

    def should_fire_today(self, today: Optional[_dt.date] = None) -> bool:
        if not self.enabled:
            return False
        d = today or _dt.date.today()
        if self._last_date == d:
            return False
        self._last_date = d
        return True


__all__ = ["DailyBriefingGate", "build_startup_briefing"]
