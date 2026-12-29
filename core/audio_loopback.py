"""
core/audio_loopback.py — Cross-Platform System Audio Loopback Discovery.

Used by `core/session_scribe.py` to locate system audio monitor/loopback devices
for live lecture/meeting recording without breaking packaging or assuming one OS:
  - Linux (PipeWire / PulseAudio): `pactl list short sources` (`*.monitor`)
  - Windows: `sounddevice` WASAPI loopback / Stereo Mix devices
  - macOS: BlackHole / Soundflower / Loopback virtual device hints
Strictly uses `shell=False` and fails softly with an empty list.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger("hexvert.audio_loopback")


@dataclass(frozen=True)
class LoopbackDevice:
    name: str
    backend: str  # "pulseaudio" | "pipewire" | "wasapi" | "coreaudio"
    device_id: str
    is_monitor: bool = True


def _parse_pactl_sources(stdout: str) -> list[LoopbackDevice]:
    devices: list[LoopbackDevice] = []
    for line in (stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        idx, src_name = parts[0].strip(), parts[1].strip()
        if ".monitor" in src_name.lower():
            devices.append(
                LoopbackDevice(
                    name=src_name,
                    backend="pipewire",
                    device_id=idx or src_name,
                    is_monitor=True,
                )
            )
    return devices


def discover_loopback_devices(
    *,
    platform_name: Optional[str] = None,
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
) -> list[LoopbackDevice]:
    plat = platform_name or sys.platform
    run = runner or subprocess.run

    if plat.startswith("linux"):
        try:
            cp = run(
                ["pactl", "list", "short", "sources"],
                shell=False,
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if cp.returncode == 0 and cp.stdout:
                return _parse_pactl_sources(cp.stdout)
        except Exception as exc:
            log.debug("Linux loopback discovery skipped: %s", exc)
        return []

    if plat == "win32":
        try:
            import sounddevice as sd  # type: ignore

            devices: list[LoopbackDevice] = []
            for idx, dev in enumerate(sd.query_devices()):
                nm = str(dev.get("name") or "")
                if dev.get("max_input_channels", 0) > 0 and any(
                    k in nm.lower() for k in ("loopback", "stereo mix", "wasapi", "cable output")
                ):
                    devices.append(
                        LoopbackDevice(name=nm, backend="wasapi", device_id=str(idx), is_monitor=True)
                    )
            return devices
        except Exception as exc:
            log.debug("Windows loopback discovery skipped: %s", exc)
            return []

    if plat == "darwin":
        try:
            import sounddevice as sd  # type: ignore

            devices = []
            for idx, dev in enumerate(sd.query_devices()):
                nm = str(dev.get("name") or "")
                if dev.get("max_input_channels", 0) > 0 and any(
                    k in nm.lower() for k in ("blackhole", "soundflower", "loopback", "aggregate")
                ):
                    devices.append(
                        LoopbackDevice(name=nm, backend="coreaudio", device_id=str(idx), is_monitor=True)
                    )
            return devices
        except Exception as exc:
            log.debug("macOS loopback discovery skipped: %s", exc)
            return []

    return []


__all__ = ["LoopbackDevice", "discover_loopback_devices"]
