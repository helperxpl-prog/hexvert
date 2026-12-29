"""How the eye moves: the lids, where it looks, how its rings turn, and how it follows sound. The drawing is elsewhere."""
from __future__ import annotations

import math
import random

THINKING = ("THINKING", "PROCESSING")
CLOSING, OPENING = 0.65, 0.50           # seconds


def _near(value: float, most: float) -> float:
    return max(-most, min(most, value))


class EyeMotion:
    """`advance` once per tick; the drawing reads the numbers in between."""

    def __init__(self) -> None:
        self.open = 1.0                 # 0 is shut
        self.look = (0.0, 0.0)          # where it looks, in pixels from the middle
        self.turn = 0.0                 # angle of the rings, in degrees
        self.phase = 0.0                # seconds the slow movements have run
        self.loudness = 0.0             # smooth, 0 to 1
        self._peak = 0.0                # the loudest that was heard and has not died away yet
        self._lids: tuple[float, bool] | None = None        # (moving since, towards open)
        self._speed = 0.0
        self._aim = 0.0
        self._next_turn = 0.0

    # ── from outside ──
    def hear(self, level: float) -> None:
        """For the sound threads. A short gap between two pieces of sound does not show."""
        self._peak = max(self._peak, min(1.0, max(0.0, float(level))))

    def shut(self, now: float) -> None:
        self._lids = (now, False)

    def wake(self, now: float) -> None:
        self._lids = (now, True)

    @property
    def lids_moving(self) -> bool:
        return self._lids is not None

    def waking_for(self, now: float) -> float | None:
        """Seconds since the lids began to open, or None when they are not opening."""
        return now - self._lids[0] if self._lids and self._lids[1] else None

    # ── one tick ──
    def move_lids(self, now: float) -> None:
        if self._lids is None:
            return
        since, opening = self._lids
        done = min(1.0, max(0.0, (now - since) / (OPENING if opening else CLOSING)))
        gone = (1.0 - math.cos(done * math.pi)) / 2         # slow, fast, slow
        self.open = gone if opening else 1.0 - gone
        if done >= 1.0:
            self._lids = None

    def drift(self) -> None:
        """All that still moves in standby."""
        self.turn = (self.turn + 0.08) % 360.0

    def advance(self, now: float, passed: float, *, pointer: tuple[float, float] | None, speaking: bool, asleep: bool, state: str) -> None:
        """`pointer` is where the mouse is, as a part of the way from the eye to the edge."""
        self._peak *= 0.86
        self.loudness += (self._peak - self.loudness) * 0.45
        self.phase += min(0.10, max(0.0, passed))
        if asleep:
            self.look = (0.0, 0.0)
            self._speed *= 0.85
            return
        self._look_at(now, pointer or (0.0, 0.0), speaking)
        self._turn_rings(now, passed, speaking, state in THINKING)

    def _look_at(self, now: float, pointer: tuple[float, float], speaking: bool) -> None:
        x, y = _near(pointer[0] * 5.0, 5.0), _near(pointer[1] * 4.0, 4.0)
        if speaking or self.loudness > 0.04:            # its own voice makes it tremble
            x += math.sin(now * 38.0) * self.loudness * 1.6
            y += math.cos(now * 32.0) * self.loudness * 1.3
        self.look = (self.look[0] + (x - self.look[0]) * 0.20, self.look[1] + (y - self.look[1]) * 0.20)

    def _turn_rings(self, now: float, passed: float, speaking: bool, thinking: bool) -> None:
        """Like a lens that searches its focus: a jump to a new angle, a little too far, then rest."""
        if now >= self._next_turn:
            if speaking or self.loudness > 0.05:
                pause, jumps = (0.6, 1.8), (-60, -45, -30, 30, 45, 60)
            elif thinking:
                pause, jumps = (0.5, 1.2), (-90, -45, 45, 90)
            else:
                pause, jumps = (3.5, 6.5), (-45, -30, 0, 30, 45)
            self._next_turn = now + random.uniform(*pause)
            self._aim = (self._aim + random.choice(jumps)) % 360.0
        away = (self._aim - self.turn + 180.0) % 360.0 - 180.0          # the short way round
        self._speed = (self._speed + away * (38.0 if speaking or thinking else 24.0) * passed) * 0.70 ** (passed * 60.0)
        self.turn = (self.turn + self._speed * passed) % 360.0
        if speaking or self.loudness > 0.04:
            self.turn += random.uniform(-0.6, 0.6) * self.loudness
