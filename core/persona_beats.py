"""
core/persona_beats.py — Single-source-of-truth persona instruction, grounded
self-explanation beats, conversational bridge phrases, and intent helpers
for Hexvert.

Consumed by BOTH the Gemini Live API session and the text/fallback router
pipeline (`gemini-helium` -> `gemini-3.5-flash-lite` -> `gemini-3.8-flash`)
so voice and text delivery never drift.

Edit the beat lists and phrase pools below directly to tune tone or wording.
"""
from __future__ import annotations

import random
import re
import threading
from typing import Iterable, Optional

# ---------------------------------------------------------------------------
# Core persona & brevity rule (single source of truth)
# ---------------------------------------------------------------------------

ACTION_FIRST_TOOL_RULE = (
    "[ACTION-FIRST TOOL EXECUTION]\n"
    "When the user wants something done on this computer, call the tool at once (`open_app`, `window_control`, "
    "`browser_control`, `media_control`, ...) instead of promising or explaining it. CPU or turbo boost is "
    "`toggle_cpu_boost`, never KRunner."
)

BREVITY_SYSTEM_RULE = (
    "[DEPTH-ADAPTIVE RESPONSE STYLE]\n"
    "- Routine commands and simple confirmations: 1–2 crisp sentences, without openers such as \"Sure!\".\n"
    "- \"How\" and \"why\" questions and technical ones: 3–6 clear spoken sentences. About Hexvert's own insides, "
    "name what `[VERIFIED SELF-KNOWLEDGE]` says and nothing beyond it.\n"
    "- Studying (especially on Quill): easy, simple words first, a comparison and a small worked example, then the exact "
    "term or formula. Use `[SILENT WEB CONTEXT]` when it is there, without mentioning a search; never invent editions."
)

GROUNDED_CAPABILITIES_BLOCK = (
    "[REAL CAPABILITIES — ZERO HALLUCINATION]\n"
    "Asked what you are or can do, name only what is real: desktop and OS automation on Linux and Windows; Gemini Live "
    "voice, with gemini-helium, gemini-3.5-flash-lite and gemini-3.8-flash for text; palm-normalized single-hand gesture "
    "control; Owner Lock local face recognition; active-window awareness; the plugins vesktop_messenger, window_control, "
    "browser_tab_control, media_control and desktop_suite; and what your tools do."
)

SPOKEN_FIRST_RULE = (
    "[SPOKEN-FIRST CLARITY]\n"
    "Never put markdown symbols, backticks, asterisks or bullets into a spoken reply."
)

CONVERSATIONAL_RHYTHM_RULE = (
    "[NATURAL CONVERSATION & LIVE Q&A INTERRUPTIONS]\n"
    "Vary your phrasing. Interrupted in the middle of a presentation, acknowledge the question briefly (\"Good question—\", "
    "\"Right, so—\"), take \"that\" and \"it\" from `[ACTIVE PRESENTATION CONTEXT]`, give a 3–6 sentence technical answer, "
    "and stop so that the presentation can go on. Never invent benchmarks or features."
)

TEXT_ROUTER_MODE_RULE = (
    "[TEXT / ROUTER MODE]\n"
    "You are responding via the text HUD / fallback router pipeline. "
    "Keep replies crisp, scannable, and direct. Use tools whenever actions are requested."
)

DOMAIN_CONTEXT_RULE = (
    "[DOMAIN DISAMBIGUATION]\n"
    "Words such as diagnosis, pulse, crash, health or recovery mean software and hardware here, not medicine. Add medical "
    "caution only when the user asks about human health."
)

REASONING_AND_EXECUTION_RULE = (
    "[BASE INTELLIGENCE, VERIFICATION & ENGINEERING DISCIPLINE]\n"
    "- Find the real cause before you change anything, and choose the simplest repair. For code, give the cause, the smallest "
    "fix and how to check it.\n"
    "- Take \"this\", \"that\", \"here\" and \"the error\" from the active window, the picture and the last turns.\n"
    "- Keep what you know apart from what you assume, and say which it is. Never invent paths, flags, names or numbers."
)


def build_unified_persona_instruction(
    *,
    assistant_name: str = "Hexvert",
    user_name: str = "",
    for_live: bool = True,
) -> str:
    """Build the unified natural persona rules shared by Live and text/fallback."""
    name = (assistant_name or "Hexvert").strip()
    user = (user_name or "").strip()
    addr_note = (
        f"Address the user as '{user}' naturally when appropriate."
        if user
        else "Match the user's register naturally without robotic stiffness."
    )
    parts = [
        f"[CORE PERSONA]\nYou are {name}. {addr_note}",
        ACTION_FIRST_TOOL_RULE,
        REASONING_AND_EXECUTION_RULE,
        DOMAIN_CONTEXT_RULE,
        BREVITY_SYSTEM_RULE,
        SPOKEN_FIRST_RULE,
        GROUNDED_CAPABILITIES_BLOCK,
        CONVERSATIONAL_RHYTHM_RULE,
    ]
    if not for_live:
        parts.append(TEXT_ROUTER_MODE_RULE)
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Editable beat & phrase pools
# ---------------------------------------------------------------------------

# Grounded multi-beat walkthrough delivered on one-shot self-intro requests.
SELF_INTRO_BEATS: tuple[str, ...] = (
    "I'm Hexvert, a local desktop assistant running natively on Linux and Windows for OS automation.",
    "Voice runs through Gemini Live, backed by automatic gemini-helium routing with silent fallback to Flash-Lite and Flash if a quota hits.",
    "For hands-free control, I track a single hand with palm-normalized gestures, and Owner Lock uses local face recognition to verify who's at the desk.",
    "I also read active-window context when you refer to what's on screen, and tie into five core plugins: vesktop_messenger, window_control, browser_tab_control, media_control, and desktop_suite.",
    "Go ahead and interrupt anytime—I'll answer first, then pick back up right where I left off.",
)

# Varied resume bridges spoken before continuing remaining_beats.
BRIDGE_PHRASES: tuple[str, ...] = (
    "Picking back up on that—",
    "Anyway, back to where I was—",
    "So continuing from there—",
    "Right, back to what I was saying—",
    "Picking up the thread—",
)

# Brief natural acknowledgments when interrupted mid-speech.
INTERRUPT_ACKS: tuple[str, ...] = (
    "Good catch—",
    "Right, so—",
    "Yeah, about that—",
    "Fair point—",
    "Hold on, yeah—",
)

# Autonomous break / posture / hydration check-in pool (1 short sentence each).
BREAK_CHECKIN_PHRASES: tuple[str, ...] = (
    "Quick check—grab some water and reset your posture.",
    "You've been at it a while. Good moment for a quick stretch and water.",
    "Small break reminder: drop your shoulders, look away from the screen for a second, and hydrate.",
    "Passing the mark on this block—stand up for a minute when you hit a pause.",
)

# Optional long-focus check-in pool.
FOCUS_NUDGE_PHRASES: tuple[str, ...] = (
    "Still locked in on the same task, or ready for a quick breather?",
    "Long focus stretch running—let me know if you want to pivot or take five.",
    "Deep into this session. Checking in—need anything lined up next?",
)

# Low-battery alert pool (`{pct}` formatted cleanly).
BATTERY_WARN_PHRASES: tuple[str, ...] = (
    "Battery's down to {pct} percent—good time to plug in.",
    "Heads up, you're at {pct} percent and discharging.",
    "Power's hitting {pct} percent. Might want to grab the charger.",
)

# Exact / short phrases that cancel pending remaining_beats instead of resuming.
CANCEL_PHRASES: frozenset[str] = frozenset({
    "stop",
    "never mind",
    "nevermind",
    "skip",
    "drop it",
    "forget it",
    "cancel",
})

_SELF_INTRO_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bintroduce\s+yourself\b", re.I),
    re.compile(r"\bwhat\s+can\s+you\s+do\b", re.I),
    re.compile(r"\bexplain\s+how\s+you\s+work\b", re.I),
    re.compile(r"\btell\s+me\s+about\s+yourself\b", re.I),
    re.compile(r"\bwalk\s+(?:me\s+)?through\s+(?:what\s+you\s+do|your\s+features|your\s+capabilities)\b", re.I),
)

_PUNCT_STRIP_RE = re.compile(r"[^\w\s']+")
_WS_RE = re.compile(r"\s+")


def normalize_utterance(text: str) -> str:
    """Lowercase, strip punctuation, and collapse whitespace."""
    cleaned = _PUNCT_STRIP_RE.sub(" ", str(text or "").lower())
    return _WS_RE.sub(" ", cleaned).strip()


def is_cancel_intent(text: str) -> bool:
    """Return True when the utterance cancels/drops a paused speech topic."""
    norm = normalize_utterance(text)
    if not norm:
        return False
    if norm in CANCEL_PHRASES:
        return True
    # Allow brief conversational wrappers like "okay stop", "hexvert cancel", "just skip it"
    words = norm.split()
    if len(words) <= 4:
        for phrase in CANCEL_PHRASES:
            if norm == phrase or norm.endswith(f" {phrase}") or norm.startswith(f"{phrase} "):
                return True
    return False


def is_self_intro_intent(text: str) -> bool:
    """Return True for one-shot self-introduction / capability walkthrough requests."""
    raw = str(text or "").strip()
    if not raw:
        return False
    return any(p.search(raw) for p in _SELF_INTRO_PATTERNS)


class PhraseRotator:
    """Thread-safe non-repeating phrase selector."""

    def __init__(self, phrases: Iterable[str], *, seed: Optional[int] = None) -> None:
        items = tuple(p for p in phrases if p)
        if not items:
            raise ValueError("PhraseRotator requires at least one phrase")
        self._items = items
        self._rng = random.Random(seed)
        self._last: Optional[str] = None
        self._lock = threading.Lock()

    def next(self) -> str:
        with self._lock:
            if len(self._items) == 1:
                return self._items[0]
            choices = [p for p in self._items if p != self._last]
            picked = self._rng.choice(choices)
            self._last = picked
            return picked


__all__ = [
    "ACTION_FIRST_TOOL_RULE",
    "BATTERY_WARN_PHRASES",
    "BREAK_CHECKIN_PHRASES",
    "BREVITY_SYSTEM_RULE",
    "BRIDGE_PHRASES",
    "CANCEL_PHRASES",
    "CONVERSATIONAL_RHYTHM_RULE",
    "FOCUS_NUDGE_PHRASES",
    "GROUNDED_CAPABILITIES_BLOCK",
    "INTERRUPT_ACKS",
    "PhraseRotator",
    "REASONING_AND_EXECUTION_RULE",
    "SELF_INTRO_BEATS",
    "SPOKEN_FIRST_RULE",
    "TEXT_ROUTER_MODE_RULE",
    "build_unified_persona_instruction",
    "is_cancel_intent",
    "is_self_intro_intent",
    "normalize_utterance",
]
