"""Playing a finished sound: interface sounds, chimes and the offline voices.

PortAudio crashes the whole program when two threads open or close something at the same moment, and
`sounddevice.play` lets that happen. So everything in Hexvert that opens or closes a sound device holds `DOOR`
while it does. Playing itself needs no lock: sounds may overlap.
"""
from __future__ import annotations

import io
import threading
import wave
from typing import Any

import numpy as np

try:
    import sounddevice as sd
except (ImportError, OSError):          # OSError: the package is there, PortAudio is not
    sd = None

DOOR = threading.RLock()


def play(samples: Any, rate: int, device: int | None = None, stopped: threading.Event | None = None) -> None:
    """Returns when the sound was heard, or soon after `stopped` is set. Raises when it cannot be played."""
    if sd is None:
        raise OSError("PortAudio is not installed")
    samples = np.ascontiguousarray(samples, dtype=np.float32)
    samples = samples.reshape(len(samples), -1)
    with DOOR:
        stream = sd.OutputStream(samplerate=rate, channels=samples.shape[1], dtype="float32", device=device)
    try:
        stream.start()
        step = max(1, int(rate * 0.1))
        for start in range(0, len(samples), step):
            if stopped is not None and stopped.is_set():
                stream.abort()
                return
            stream.write(samples[start:start + step])
        stream.stop()                   # waits until the last sample is out
    finally:
        with DOOR:
            stream.close()


def play_wav(data: bytes) -> None:
    with wave.open(io.BytesIO(data), "rb") as file:
        rate, samples = file.getframerate(), np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)
    play(samples / np.float32(32768), rate)
