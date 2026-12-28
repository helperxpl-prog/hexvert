"""
core/titan_chimes.py — Synthesized Per-Titan Tactical Switch Chimes.

Zero bundled audio assets (pure stdlib `math`/`struct` PCM16 synthesis + optional
`sounddevice` non-blocking playback). Each Titan class has a distinct subtle
120–180 ms cue so switching loadouts feels tangible without being noisy.
"""
from __future__ import annotations

import array
import logging
import math
import threading
from typing import Optional

log = logging.getLogger("bt7274.titan_chimes")

# (f_start_hz, f_end_hz, duration_ms, second_tone_hz_or_0)
TITAN_CHIME_SPECS: dict[str, tuple[float, float, int, float]] = {
    "vanguard":  (440.0, 660.0, 140, 880.0),   # classic warm SRS harmonic lift
    "ion":       (780.0, 1180.0, 120, 0.0),    # crisp laser focus ping
    "scorch":    (155.0, 92.0, 175, 220.0),    # deep heavy furnace thrum
    "northstar": (520.0, 780.0, 150, 1040.0),  # airy high-overwatch chime
    "ronin":     (960.0, 320.0, 110, 0.0),     # razor blade phase slice
    "tone":      (620.0, 620.0, 130, 930.0),   # sonar double-ping lock
    "legion":    (130.0, 88.0, 185, 195.0),    # heavy armored lock thud
    "monarch":   (480.0, 720.0, 155, 960.0),   # ascending 2-tier upgrade chime
}


def synthesize_titan_chime(
    titan_id: str,
    *,
    sample_rate: int = 24000,
    volume: float = 0.14,
) -> bytes:
    """Synthesize a crisp PCM16 mono tactical chime for `titan_id`."""
    tid = str(titan_id or "vanguard").strip().lower()
    f0, f1, dur_ms, f2 = TITAN_CHIME_SPECS.get(tid, TITAN_CHIME_SPECS["vanguard"])
    n = max(64, int(sample_rate * (dur_ms / 1000.0)))
    vol = max(0.01, min(0.5, float(volume)))
    out = array.array("h")
    phase1 = 0.0
    phase2 = 0.0
    for i in range(n):
        t = i / max(1, n - 1)
        # Smooth attack / exponential release envelope (zero click)
        env = min(1.0, t / 0.08) * math.exp(-3.4 * t)
        freq = f0 + (f1 - f0) * t
        phase1 += 2.0 * math.pi * freq / sample_rate
        sample = math.sin(phase1)
        if f2 > 0.0:
            phase2 += 2.0 * math.pi * f2 / sample_rate
            sample = 0.68 * sample + 0.32 * math.sin(phase2)
        val = int(max(-32767, min(32767, sample * env * vol * 32767.0)))
        out.append(val)
    return out.tobytes()


def play_titan_chime(
    titan_id: str,
    *,
    volume: float = 0.14,
    sample_rate: int = 24000,
    blocking: bool = False,
) -> bool:
    """Play a subtle Titan switch chime asynchronously (fail-soft when audio/headless)."""
    pcm = synthesize_titan_chime(titan_id, sample_rate=sample_rate, volume=volume)

    def _play() -> None:
        try:
            import numpy as np
            import sounddevice as sd  # type: ignore

            arr = np.frombuffer(pcm, dtype=np.int16)
            sd.play(arr, samplerate=sample_rate, blocking=True)
        except Exception as exc:
            log.debug("Titan chime skipped (%s): %s", titan_id, exc)

    if blocking:
        _play()
        return True
    threading.Thread(target=_play, daemon=True, name="bt-titan-chime").start()
    return True


__all__ = ["TITAN_CHIME_SPECS", "play_titan_chime", "synthesize_titan_chime"]
