"""
core/voiceprint.py — Lightweight On-Device Speaker Verification (Audio Pilot Lock).

Complements webcam-based `pilot_verifier.py` for dark rooms or across-the-room
voice commands. Zero heavy model downloads: computes a normalized 24-band
spectral log-energy + energy-envelope + zero-crossing fingerprint straight from
16 kHz mono PCM16 audio (pure stdlib + array/math — works everywhere).

Safe by default: when no voiceprint is enrolled yet, returns `UNENROLLED`
with `allowed=True` so first-time users are never locked out.
"""
from __future__ import annotations

import array
import json
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_NUM_BANDS = 24
_DEFAULT_THRESHOLD = 0.84


@dataclass(frozen=True)
class VoiceVerifyResult:
    status: str  # "MATCH" | "REJECT" | "UNENROLLED" | "TOO_SHORT"
    allowed: bool
    similarity: float
    threshold: float


def extract_voiceprint(pcm16_bytes: bytes, sample_rate: int = 16000) -> Optional[list[float]]:
    """Compute a normalized spectral/temporal voice fingerprint from PCM16 mono bytes."""
    if not pcm16_bytes or len(pcm16_bytes) < 3200:  # < 100ms @ 16kHz
        return None
    samples = array.array("h")
    usable = (len(pcm16_bytes) // 2) * 2
    samples.frombytes(pcm16_bytes[:usable])
    if not samples:
        return None
    floats = [s / 32768.0 for s in samples]
    n = len(floats)
    if n < 512:
        return None

    # Split into time windows and compute Goertzel-like band energy across voice freqs
    freqs = [100 + i * 165 for i in range(_NUM_BANDS - 2)]  # ~100 Hz to 3.7 kHz
    band_energies = [0.0] * len(freqs)
    frame_size = 512
    step = min(frame_size, max(256, n // 16))
    frames = 0
    zcr_sum = 0.0
    rms_sum = 0.0

    for start in range(0, n - frame_size + 1, step):
        seg = floats[start : start + frame_size]
        frames += 1
        rms = math.sqrt(sum(x * x for x in seg) / frame_size)
        if rms < 0.005:
            continue
        rms_sum += rms
        zc = sum(1 for i in range(1, frame_size) if (seg[i] >= 0) != (seg[i - 1] >= 0))
        zcr_sum += zc / frame_size
        # Downsample step 2 for speed in pure Python
        sub = seg[::2]
        m = len(sub)
        sr2 = sample_rate / 2.0
        for bi, freq in enumerate(freqs):
            w = 2.0 * math.pi * freq / sr2
            c_re = 0.0
            c_im = 0.0
            for k, val in enumerate(sub):
                ang = w * k
                c_re += val * math.cos(ang)
                c_im -= val * math.sin(ang)
            pwr = (c_re * c_re + c_im * c_im) / (m * m)
            band_energies[bi] += math.log1p(pwr * 5000.0)

    if frames == 0:
        return None
    vec = [e / frames for e in band_energies]
    vec.append((zcr_sum / frames) * 4.0)
    vec.append((rms_sum / frames) * 4.0)
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _default_vp_path() -> Path:
    try:
        from core.paths import get_data_dir
        return Path(get_data_dir()) / "voiceprints.json"
    except Exception:
        return Path("data") / "voiceprints.json"


class VoiceprintVerifier:
    """Thread-safe local speaker enrollment & verification."""

    def __init__(self, store_path: Optional[Path] = None, threshold: float = _DEFAULT_THRESHOLD) -> None:
        self._path = Path(store_path) if store_path is not None else _default_vp_path()
        self.threshold = float(threshold)
        self._lock = threading.RLock()
        self._profiles: dict[str, list[float]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.is_file():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._profiles = {str(k): [float(x) for x in v] for k, v in data.items() if isinstance(v, list)}
        except Exception:
            pass

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._profiles, indent=2), encoding="utf-8")
        except Exception:
            pass

    @property
    def enrolled_users(self) -> list[str]:
        with self._lock:
            return sorted(self._profiles.keys())

    def enroll(self, speaker_id: str, pcm_samples: list[bytes], sample_rate: int = 16000) -> bool:
        vecs = [v for pcm in pcm_samples if (v := extract_voiceprint(pcm, sample_rate)) is not None]
        if not vecs:
            return False
        dim = len(vecs[0])
        avg = [sum(v[i] for v in vecs) / len(vecs) for i in range(dim)]
        norm = math.sqrt(sum(x * x for x in avg)) or 1.0
        centroid = [round(x / norm, 6) for x in avg]
        with self._lock:
            self._profiles[str(speaker_id).strip() or "pilot"] = centroid
            self._save()
        return True

    def clear(self, speaker_id: Optional[str] = None) -> None:
        with self._lock:
            if speaker_id is None:
                self._profiles.clear()
            else:
                self._profiles.pop(str(speaker_id), None)
            self._save()

    def verify(self, pcm16_bytes: bytes, *, speaker_id: str = "pilot", sample_rate: int = 16000) -> VoiceVerifyResult:
        with self._lock:
            target = self._profiles.get(speaker_id)
        if target is None:
            return VoiceVerifyResult(status="UNENROLLED", allowed=True, similarity=0.0, threshold=self.threshold)
        probe = extract_voiceprint(pcm16_bytes, sample_rate)
        if probe is None:
            return VoiceVerifyResult(status="TOO_SHORT", allowed=False, similarity=0.0, threshold=self.threshold)
        sim = cosine_sim(probe, target)
        ok = sim >= self.threshold
        return VoiceVerifyResult(
            status="MATCH" if ok else "REJECT",
            allowed=ok,
            similarity=round(sim, 4),
            threshold=self.threshold,
        )


_DEFAULT_VP: Optional[VoiceprintVerifier] = None
_VP_LOCK = threading.Lock()


def get_voiceprint_verifier() -> VoiceprintVerifier:
    global _DEFAULT_VP
    with _VP_LOCK:
        if _DEFAULT_VP is None:
            _DEFAULT_VP = VoiceprintVerifier()
        return _DEFAULT_VP


__all__ = [
    "VoiceVerifyResult",
    "VoiceprintVerifier",
    "cosine_sim",
    "extract_voiceprint",
    "get_voiceprint_verifier",
]
