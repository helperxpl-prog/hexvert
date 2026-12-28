"""
core/titan_chimes.py — Rich Synthesized Per-Titan Tactical Switch Chimes.

Zero bundled audio assets (pure stdlib `wave`/`struct`/`math` 44.1 kHz PCM16 WAV).
Uses native OS audio playback first so chimes NEVER collide with an active
PortAudio/Gemini Live mic stream:
  - Linux: `pw-play` -> `paplay` -> `aplay` -> `sounddevice` float32 fallback
  - Windows: `winsound.PlaySound` (in-memory) -> `sounddevice`
  - macOS: `afplay` -> `sounddevice`
"""
from __future__ import annotations

import io
import logging
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

log = logging.getLogger("bt7274.titan_chimes")

# (f_start_hz, f_end_hz, duration_ms, harmony_ratio_or_0, sub_hz_or_0, double_pulse)
TITAN_CHIME_SPECS: dict[str, tuple[float, float, int, float, float, bool]] = {
    "vanguard":  (440.0, 660.0, 260, 1.50, 110.0, False),  # warm SRS harmonic lift
    "ion":       (720.0, 1280.0, 210, 2.00, 0.0, False),   # crisp laser focus ping
    "scorch":    (165.0, 82.0, 320, 1.33, 62.0, False),    # deep heavy furnace boom
    "northstar": (587.0, 880.0, 270, 1.50, 0.0, False),    # airy high overwatch chime
    "ronin":     (1240.0, 280.0, 180, 1.25, 0.0, False),   # razor katana phase slice
    "tone":      (640.0, 640.0, 270, 1.50, 0.0, True),     # sonar double-ping lock
    "legion":    (138.0, 74.0, 340, 1.20, 52.0, True),     # heavy armored double thud
    "monarch":   (466.0, 784.0, 290, 1.50, 116.5, True),   # ascending 2-tier upgrade chime
}


def synthesize_titan_chime(
    titan_id: str,
    *,
    sample_rate: int = 44100,
    volume: float = 0.34,
) -> bytes:
    """Synthesize a crisp PCM16 mono tactical chime for `titan_id`."""
    tid = str(titan_id or "vanguard").strip().lower()
    f0, f1, dur_ms, ratio, sub_hz, double_pulse = TITAN_CHIME_SPECS.get(tid, TITAN_CHIME_SPECS["vanguard"])
    n = max(128, int(sample_rate * (dur_ms / 1000.0)))
    vol = max(0.05, min(0.85, float(volume)))
    frames = bytearray()
    p1 = p2 = p3 = 0.0

    for i in range(n):
        t = i / max(1, n - 1)
        attack = min(1.0, t / 0.04)
        decay = math.exp(-3.2 * t)
        if double_pulse:
            pulse = 1.0 if (t < 0.38 or t > 0.50) else 0.14
            tail = 1.0 if t < 0.50 else min(1.0, (t - 0.50) / 0.04)
            env = attack * decay * pulse * tail
        else:
            env = attack * decay
        # Smooth end taper (zero click)
        if t > 0.90:
            env *= max(0.0, (1.0 - t) / 0.10)

        freq = f0 + (f1 - f0) * (t ** 0.85)
        p1 += 2.0 * math.pi * freq / sample_rate
        sig = 0.58 * math.sin(p1)
        if ratio > 0.0:
            p2 += 2.0 * math.pi * (freq * ratio) / sample_rate
            sig += 0.27 * math.sin(p2)
        if sub_hz > 0.0:
            p3 += 2.0 * math.pi * sub_hz / sample_rate
            sig += 0.30 * math.sin(p3)
        # Soft saturation for warmth on laptop speakers
        sample = math.tanh(sig * 1.25)
        val = int(max(-32767, min(32767, sample * env * vol * 32767.0)))
        frames.extend(struct.pack("<h", val))
    return bytes(frames)


def synthesize_titan_chime_wav(
    titan_id: str,
    *,
    sample_rate: int = 44100,
    volume: float = 0.34,
) -> bytes:
    """Return a complete RIFF/WAVE bytes payload for `titan_id`."""
    pcm = synthesize_titan_chime(titan_id, sample_rate=sample_rate, volume=volume)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def _play_wav_sync(wav_bytes: bytes) -> bool:
    if sys.platform == "win32":
        try:
            import winsound
            winsound.PlaySound(wav_bytes, winsound.SND_MEMORY)  # type: ignore[attr-defined]
            return True
        except Exception:
            pass

    if sys.platform.startswith("linux"):
        for binary in ("pw-play", "paplay", "aplay"):
            exe = shutil.which(binary)
            if not exe:
                continue
            tmp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    tf.write(wav_bytes)
                    tmp_path = Path(tf.name)
                cp = subprocess.run(
                    [exe, str(tmp_path)],
                    shell=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3.0,
                    check=False,
                )
                if cp.returncode == 0:
                    return True
            except Exception as exc:
                log.debug("Chime via %s failed: %s", binary, exc)
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except Exception:
                        pass

    if sys.platform == "darwin":
        exe = shutil.which("afplay")
        if exe:
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    tf.write(wav_bytes)
                    tmp_path = Path(tf.name)
                cp = subprocess.run([exe, str(tmp_path)], shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3.0, check=False)
                if cp.returncode == 0:
                    return True
            except Exception:
                pass
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except Exception:
                        pass

    # Final fallback: sounddevice float32
    try:
        import numpy as np
        import sounddevice as sd  # type: ignore

        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        sd.play(arr, samplerate=sr, blocking=True)
        return True
    except Exception as exc:
        log.debug("Titan chime fallback failed: %s", exc)
        return False


def play_titan_chime(
    titan_id: str,
    *,
    volume: float = 0.34,
    sample_rate: int = 44100,
    blocking: bool = False,
) -> bool:
    """Play a distinct tactical Titan switch chime (non-blocking by default)."""
    wav_bytes = synthesize_titan_chime_wav(titan_id, sample_rate=sample_rate, volume=volume)
    if blocking:
        return _play_wav_sync(wav_bytes)
    threading.Thread(target=_play_wav_sync, args=(wav_bytes,), daemon=True, name="bt-titan-chime").start()
    return True


__all__ = [
    "TITAN_CHIME_SPECS",
    "play_titan_chime",
    "synthesize_titan_chime",
    "synthesize_titan_chime_wav",
]
