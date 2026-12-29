"""actions/system_monitor.py — How busy and how hot the computer is, and a warning when it is too much."""
from __future__ import annotations

import time
from typing import NamedTuple, Optional

from core.platform import get_platform_adapter

QUIET_SECONDS = 300             # between two warnings about the same thing


class _Limit(NamedTuple):
    reading: str                # field of the system stats
    limit: float
    in_a_row: int               # a short peak is normal for the processor
    warning: str


_LIMITS = {
    "cpu": _Limit("cpu_percent", 90.0, 3, "The processor has been at {:.0f}% for a while; closing a heavy program would help."),
    "ram": _Limit("ram_percent", 90.0, 1, "The memory is {:.0f}% full; closing something would help."),
    "temp": _Limit("cpu_temp_c", 85.0, 1, "The processor is at {:.0f}°C, which is too hot; less load or better cooling would help."),
    "gpu": _Limit("gpu_percent", 95.0, 1, "The graphics card is at {:.0f}%."),
}
DEFAULT_THRESHOLDS = {name: l.limit for name, l in _LIMITS.items()}


def get_system_status() -> dict:
    return get_platform_adapter().get_system_stats(include_processes=False).to_dict()


class SystemMonitor:
    """Call check() now and then. It returns an alert for the assistant, or None."""

    def __init__(self, thresholds: Optional[dict] = None) -> None:
        self.thresholds = DEFAULT_THRESHOLDS | (thresholds or {})
        self._above = dict.fromkeys(_LIMITS, 0)
        self._quiet_until = dict.fromkeys(_LIMITS, 0.0)

    def check(self) -> Optional[str]:
        try:
            stats = get_platform_adapter().get_system_stats(include_processes=False)
        except Exception:
            return None
        now, warnings = time.monotonic(), []
        for name, rule in _LIMITS.items():
            value = getattr(stats, rule.reading, None)
            if value is None or value < self.thresholds[name]:
                self._above[name] = 0
                continue
            self._above[name] += 1
            if self._above[name] >= rule.in_a_row and now >= self._quiet_until[name]:
                warnings.append(rule.warning.format(value))
                self._quiet_until[name], self._above[name] = now + QUIET_SECONDS, 0
        if not warnings:
            return None
        return "[SYSTEM_ALERT] " + " ".join(warnings) + " Tell the user briefly, in their language."
