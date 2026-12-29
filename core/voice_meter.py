"""core/voice_meter.py — How loud a voice is, and showing it at the moment it is heard."""
from __future__ import annotations

import threading
import time
from typing import Optional

import numpy as np

SILENT = 60.0       # loudness (of 32767) that a quiet room has anyway
FULL = 2600.0       # an ordinary speaking voice
STEP = 0.02         # seconds between two values of the timeline


def level(block) -> float:
    """0 for silence to 1 for a clear voice, from 16-bit samples of any shape."""
    samples = np.asarray(block, dtype=np.float32).ravel()
    if not samples.size:
        return 0.0
    loudness = float(np.sqrt(np.mean(np.square(samples))))
    return min(1.0, max(0.0, (loudness - SILENT) / (FULL - SILENT)))


def levels(block, rate: int) -> list[float]:
    """The loudness of every `STEP` of the block."""
    samples = np.asarray(block, dtype=np.float32).ravel()
    size = max(1, int(rate * STEP))
    return [level(samples[at:at + size]) for at in range(0, samples.size, size)]


class Timeline:
    """What the speakers are about to play, so that the eye moves with the sound.

    Sound is handed to the speakers well before it is heard, a fifth of a second
    at a time. The audio thread notes here when each piece will be heard, and the
    drawing thread asks what has been heard since it last looked.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pieces: list[tuple[float, list[float]]] = []
        self._asked = 0.0

    def add(self, starts_at: float, values: list[float]) -> None:
        with self._lock:
            # a new piece replaces whatever was announced for the same time
            self._pieces = [(at, old[:max(0, round((starts_at - at) / STEP))]) for at, old in self._pieces]
            self._pieces = [piece for piece in self._pieces if piece[1]] + [(starts_at, list(values))]

    def clear(self) -> None:
        with self._lock:
            self._pieces.clear()

    def heard(self, now: Optional[float] = None) -> float:
        """The loudest moment since the last call."""
        now = time.time() if now is None else now
        with self._lock:
            since, self._asked = max(self._asked, now - 0.5), now
            loudest = 0.0
            for at, values in self._pieces:
                first, last = int(max(0.0, since - at) / STEP), int((now - at) / STEP)
                if now >= at:
                    loudest = max([loudest, *values[first:last + 1]])
            self._pieces = [(at, values) for at, values in self._pieces if at + len(values) * STEP > now]
            return loudest


class Playback:
    """Works out when a piece of sound that is written now will be heard."""

    def __init__(self, first_sound: float) -> None:
        self._first_sound = first_sound     # from the first write to the first sound
        self._end = 0.0                     # when everything written so far will have been heard

    def next(self, seconds: float, buffer: float, now: Optional[float] = None) -> float:
        """The moment the next `seconds` of sound begin. `buffer` is how much the device can hold."""
        now = time.time() if now is None else now
        if not now <= self._end <= now + buffer + 0.15:     # it ran dry, or our clock and the device's drifted apart
            self._end = now + self._first_sound
        begins = self._end
        self._end += seconds
        return begins

    def stopped(self) -> None:
        """What was written will not be heard; the next piece starts anew."""
        self._end = 0.0
