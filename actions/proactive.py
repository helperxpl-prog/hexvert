"""actions/proactive.py — When the assistant may start a conversation itself, and what about."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Optional, Sequence

_IDEAS = (
    "something they are working on or want to reach: ask how it is going, or give one useful tip",
    "the time of day and how they are doing, such as taking a break",
    "one interesting or useful thing that fits what you know about them",
)


def _part_of_day(hour: int) -> str:
    return "night" if hour < 6 or hour >= 23 else "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"


class ProactiveEngine:
    """Speaks up only after a long silence, and then not again for a while."""

    def __init__(self, min_silence_secs: int = 900, check_cooldown: int = 1200) -> None:
        self.min_silence_secs = min_silence_secs
        self.check_cooldown = check_cooldown
        self._times = 0
        self._not_before = 0.0

    def should_trigger(self, last_user_speech: float) -> bool:
        now = time.monotonic()
        return now >= self._not_before and now - last_user_speech >= self.min_silence_secs

    def mark_triggered(self) -> None:
        self._times += 1
        self._not_before = time.monotonic() + self.check_cooldown

    def build_prompt(self, memory: dict, monitors: Optional[Sequence[str]] = None,
                     recent_turns: Optional[Sequence[str]] = None) -> str:
        from memory.memory_manager import format_memory_for_prompt
        now = datetime.now()
        parts = [
            "[PROACTIVE_CHECK] The user has been quiet for a while and did not write this. You may start a short chat.",
            f"It is {now:%A %d %B, %H:%M}, {_part_of_day(now.hour)}.",
            format_memory_for_prompt(memory) or "Nothing is known about the user yet.",
        ]
        if monitors:
            parts.append(f"Topics they follow: {', '.join(monitors[:4])}.")
        if recent_turns:
            parts.append("The end of your last talk:\n" + "\n".join(recent_turns[-6:]))
        parts.append(
            f"This time, think of {_IDEAS[self._times % len(_IDEAS)]}. Say one or two warm, natural sentences in the "
            "language they speak with you. Do not use a tool and do not mention this note. "
            "If nothing worth saying comes to mind, say nothing.")
        return "\n\n".join(parts)
