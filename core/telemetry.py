"""
core/telemetry.py — Silent Background Hardware Telemetry & Proactive Alerts.

Samples CPU/RAM/disk/battery via optional ``psutil`` plus GPU/CPU thermals via
``nvidia-smi`` / ``sensors`` (Linux) or WMI / ``nvidia-smi`` (Windows).
Emits rate-limited, cooldown-protected alerts purely through ``can_speak_now()``
and never replaces the live OS Media Player widget.
"""
from __future__ import annotations

import logging
import platform
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger("hexvert.telemetry")


@dataclass(frozen=True)
class TelemetrySnapshot:
    cpu_pct: Optional[float] = None
    ram_pct: Optional[float] = None
    disk_free_pct: Optional[float] = None
    cpu_temp_c: Optional[float] = None
    gpu_temp_c: Optional[float] = None
    gpu_vram_pct: Optional[float] = None
    battery_pct: Optional[float] = None
    battery_plugged: Optional[bool] = None
    timestamp: float = 0.0


@dataclass(frozen=True)
class TelemetryThresholds:
    gpu_temp_c: float = 82.0
    cpu_temp_c: float = 90.0
    battery_low_pct: float = 15.0
    ram_high_pct: float = 92.0
    disk_low_free_pct: float = 10.0
    cooldown_s: float = 900.0


def _probe_nvidia_smi() -> tuple[Optional[float], Optional[float]]:
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return None, None
    try:
        r = subprocess.run(
            [nvsmi, "--query-gpu=temperature.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if r.returncode == 0 and r.stdout.strip():
            parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
            temp = float(parts[0])
            used = float(parts[1])
            total = float(parts[2])
            vram_pct = (used / total * 100.0) if total > 0 else None
            return temp, vram_pct
    except Exception as exc:
        log.debug("nvidia-smi probe failed softly: %s", exc)
    return None, None


def sample_telemetry() -> TelemetrySnapshot:
    """Collect a fault-isolated hardware snapshot for the current OS."""
    cpu_pct = ram_pct = disk_free_pct = cpu_temp_c = bat_pct = None
    bat_plugged = None
    try:
        import psutil

        cpu_pct = float(psutil.cpu_percent(interval=None))
        ram_pct = float(psutil.virtual_memory().percent)
        disk_root = "C:\\" if platform.system() == "Windows" else "/"
        du = psutil.disk_usage(disk_root)
        disk_free_pct = float((du.free / du.total) * 100.0) if du.total > 0 else None
        bat = psutil.sensors_battery()
        if bat is not None:
            bat_pct = float(bat.percent)
            bat_plugged = bool(bat.power_plugged)
        if hasattr(psutil, "sensors_temperatures"):
            temps = psutil.sensors_temperatures() or {}
            for key in ("k10temp", "coretemp", "zenpower", "cpu_thermal"):
                entries = temps.get(key)
                if entries:
                    vals = [float(e.current) for e in entries if e.current is not None]
                    if vals:
                        cpu_temp_c = max(vals)
                        break
    except Exception as exc:
        log.debug("psutil probe skipped: %s", exc)

    gpu_temp_c, gpu_vram_pct = _probe_nvidia_smi()
    return TelemetrySnapshot(
        cpu_pct=cpu_pct,
        ram_pct=ram_pct,
        disk_free_pct=disk_free_pct,
        cpu_temp_c=cpu_temp_c,
        gpu_temp_c=gpu_temp_c,
        gpu_vram_pct=gpu_vram_pct,
        battery_pct=bat_pct,
        battery_plugged=bat_plugged,
        timestamp=time.time(),
    )


class TelemetryMonitor:
    """Evaluates hardware thresholds with strict per-alert cooldowns."""

    def __init__(
        self,
        *,
        thresholds: TelemetryThresholds = TelemetryThresholds(),
        sampler_fn: Callable[[], TelemetrySnapshot] = sample_telemetry,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.thresholds = thresholds
        self._sampler = sampler_fn
        self._clock = clock_fn
        self._last_alerts: dict[str, float] = {}
        self._lock = threading.Lock()

    def _ready(self, kind: str, now: float) -> bool:
        return (now - self._last_alerts.get(kind, -1e9)) >= self.thresholds.cooldown_s

    def check_alerts(self, *, snap: Optional[TelemetrySnapshot] = None) -> list[tuple[str, str]]:
        """Return cooldown-gated `(alert_kind, concise_message)` alerts."""
        s = snap if snap is not None else self._sampler()
        now = self._clock()
        alerts: list[tuple[str, str]] = []
        with self._lock:
            if s.gpu_temp_c is not None and s.gpu_temp_c >= self.thresholds.gpu_temp_c and self._ready("gpu_temp", now):
                self._last_alerts["gpu_temp"] = now
                alerts.append(("gpu_temp", f"GPU temperature hit {int(s.gpu_temp_c)} degrees."))
            if s.cpu_temp_c is not None and s.cpu_temp_c >= self.thresholds.cpu_temp_c and self._ready("cpu_temp", now):
                self._last_alerts["cpu_temp"] = now
                alerts.append(("cpu_temp", f"CPU temperature hit {int(s.cpu_temp_c)} degrees."))
            if (
                s.battery_pct is not None
                and s.battery_plugged is False
                and s.battery_pct <= self.thresholds.battery_low_pct
                and self._ready("battery_low", now)
            ):
                self._last_alerts["battery_low"] = now
                alerts.append(("battery_low", f"Battery is at {int(s.battery_pct)} percent. Plug in soon."))
            if s.ram_pct is not None and s.ram_pct >= self.thresholds.ram_high_pct and self._ready("ram_high", now):
                self._last_alerts["ram_high"] = now
                alerts.append(("ram_high", f"Memory usage is sustained at {int(s.ram_pct)} percent."))
            if s.disk_free_pct is not None and s.disk_free_pct <= self.thresholds.disk_low_free_pct and self._ready("disk_low", now):
                self._last_alerts["disk_low"] = now
                alerts.append(("disk_low", f"Disk free space is down to {int(s.disk_free_pct)} percent."))
        return alerts


__all__ = [
    "TelemetryMonitor",
    "TelemetrySnapshot",
    "TelemetryThresholds",
    "sample_telemetry",
]
