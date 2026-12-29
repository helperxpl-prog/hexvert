"""
core/echo.py — Is that the user, or Hexvert's own voice coming back into the microphone?

Loudness cannot tell: a quiet user and a loud echo are the same number. So the
*sound* is compared. Whatever is played is remembered for a moment as a small
spectrum. When the microphone hears something, the played spectrum that fits
best is taken out of it. An echo leaves nearly nothing behind. A person leaves a
lot, because their voice has its strength at other frequencies.

How much an echo leaves behind depends on the room, so it is learned while
Hexvert speaks, and a person has to stand out from that. In a room where the
echo itself leaves a lot, `reliable` is False and nobody should be interrupted.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Optional

import numpy as np

REMEMBERED = 1.5        # seconds; no echo comes back later than that
QUIET = 0.06            # below this level the microphone hears only the room
LISTEN_FIRST = 16       # blocks (about a second) of learning before anyone is judged
TOO_LONG = 28           # "a person" for this many blocks without a stop: more likely the room has changed
STANDS_OUT = 0.15       # a person leaves at least this much, however good the room is
HARD_ROOM = 0.22        # an echo that usually leaves this much cannot be told from a person

_EDGES = np.geomspace(180.0, 7200.0, 11)        # ten bands, narrow below and wide above, like hearing


def spectrum(block, rate: int) -> np.ndarray:
    """Strength in ten bands; the same for the 16 kHz microphone and the 24 kHz speakers."""
    samples = np.asarray(block, dtype=np.float32).ravel()
    if samples.size < 64:
        return np.zeros(len(_EDGES) - 1, dtype=np.float32)
    waves = np.abs(np.fft.rfft((samples - samples.mean()) * np.hanning(samples.size), 2048 if samples.size <= 2048 else None))
    size = 2048 if samples.size <= 2048 else samples.size
    borders = np.clip((_EDGES * size / rate).astype(int), 0, waves.size)
    total = np.concatenate(([0.0], np.cumsum(waves)))
    return (total[borders[1:]] - total[borders[:-1]]).astype(np.float32)


class EchoGuard:
    """`note_output` is called for all that is played, `is_user_speech` for each microphone block meanwhile."""

    def __init__(self) -> None:
        self._played: deque[tuple[float, np.ndarray]] = deque()
        self._loud = False
        self._echo_left: deque[float] = deque(maxlen=60)    # what recent echoes left behind
        self._usual, self._worst = 0.10, 0.13
        self._person = 0                                    # blocks in a row that sounded like a person

    # ── What is known about the room ─────────────────────────────────────────

    @property
    def reliable(self) -> bool:
        return self._usual < HARD_ROOM

    @property
    def threshold(self) -> float:
        return max(STANDS_OUT, self._worst * 1.15)

    @property
    def required_blocks(self) -> int:
        """How many blocks in a row have to agree: a third of a second, or more in a hard room."""
        return 5 if self.reliable else 12

    def _learn(self, left: float) -> None:
        self._person = 0
        self._echo_left.append(left)
        if len(self._echo_left) >= LISTEN_FIRST:
            self._usual, self._worst = (float(q) for q in np.quantile(self._echo_left, (0.35, 0.97)))

    # ── Use ──────────────────────────────────────────────────────────────────

    def note_output(self, pcm, sr: int, level: float, when: Optional[float] = None) -> None:
        now = time.monotonic() if when is None else when
        self._played.append((now, spectrum(pcm, sr)))
        self._loud = level > 0.15
        while self._played and now - self._played[0][0] > REMEMBERED:
            self._played.popleft()

    def playing(self, when: Optional[float] = None) -> bool:
        now = time.monotonic() if when is None else when
        return bool(self._played) and now - self._played[-1][0] < 0.6

    def reset(self) -> None:
        """It is quiet again. What was learned about the room stays."""
        self._played.clear()

    def _left_over(self, heard: np.ndarray, now: float) -> float:
        """The part of `heard`, from 0 to 1, that no recently played sound explains."""
        played = [bands for at, bands in tuple(self._played) if 0 <= now - at <= REMEMBERED and bands.any()]
        if not played:
            return 1.0
        sounds = np.stack(played)
        share = (sounds @ heard) / np.einsum("ij,ij->i", sounds, sounds)
        rest = np.clip(heard - share[:, None] * sounds, 0.0, None).sum(axis=1)
        return float(rest.min() / heard.sum())

    def is_user_speech(self, pcm, sr: int, level: float, when: Optional[float] = None) -> bool:
        if level < QUIET:
            if self._played and self._loud:     # we are loud and nothing comes back: headphones
                self._learn(0.0)
            self._person = 0
            return False
        if not self._played:
            return True
        heard = spectrum(pcm, sr)
        if not heard.any():
            return False
        left = self._left_over(heard, time.monotonic() if when is None else when)
        if len(self._echo_left) < LISTEN_FIRST or left < self.threshold:
            self._learn(left)
            return False
        self._person += 1
        if self._person > TOO_LONG:
            self._echo_left.clear()
            self._person = 0
            return False
        return True
