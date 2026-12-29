"""
core/unit_modes.py — The eight units you can switch between: each has its own
eye, colours, voice pace, prompt and memory focus, on top of the same tools and
safety rules. Hexvert (HX-01) is the one the app starts with.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

log = logging.getLogger("hexvert.unit_modes")


class OpticState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    BACKGROUND_TASK = "BACKGROUND_TASK"
    ALERT = "ALERT"


@dataclass(frozen=True)
class UnitPalette:
    bg: str
    surface: str
    border: str
    primary: str
    secondary: str
    glow: str
    text: str = "#F1F5F9"
    text_muted: str = "#94A3B8"

    def css_variables(self) -> dict[str, str]:
        return {
            "--hexvert-bg": self.bg,
            "--hexvert-surface": self.surface,
            "--hexvert-border": self.border,
            "--hexvert-accent": self.primary,
            "--hexvert-accent-2": self.secondary,
            "--hexvert-glow": self.glow,
            "--hexvert-text": self.text,
            "--hexvert-text-muted": self.text_muted,
        }

    def css_root_block(self) -> str:
        lines = [":root {"]
        for k, v in self.css_variables().items():
            lines.append(f"  {k}: {v};")
        lines.append("  --hexvert-transition: 350ms cubic-bezier(0.22, 1, 0.36, 1);")
        lines.append("}")
        return "\n".join(lines)


@dataclass(frozen=True)
class Unit:
    unit_id: str
    name: str
    model: str
    role: str
    label: str
    optic_style: str
    palette: UnitPalette
    specialist_prompt: str
    skill_priorities: tuple[str, ...]
    voice_rate: float
    voice_cadence: str
    switch_line: str
    directives: tuple[str, str, str]
    preferred_memory_scopes: tuple[str, ...] = ("global",)

    @property
    def memory_scope_tag(self) -> str:
        return f"unit:{self.unit_id}"

    @property
    def hud_name(self) -> str:
        return self.name.upper()

    @property
    def titlebar_text(self) -> str:
        name = self.name if self.unit_id == DEFAULT_UNIT_ID else f"Hexvert · {self.name}"
        return f"{name} — ONLINE"

    @property
    def subtitle(self) -> str:
        return f"{self.model} // {self.label}"

    @property
    def badge_text(self) -> str:
        return f"{self.model} // {self.hud_name}"

    @property
    def boot_line(self) -> str:
        return f"SYS: {self.hud_name} IS READY."


UNITS: dict[str, Unit] = {u.unit_id: u for u in (
    Unit(
        unit_id="hexvert",
        name="Hexvert",
        model="HX-01",
        role="Balanced everyday assistant",
        label="EVERYDAY ASSISTANT",
        optic_style="aperture",
        palette=UnitPalette(
            bg="#0D1110", surface="#141A18", border="#24302C",
            primary="#38BDF8", secondary="#A3A362", glow="rgba(56, 189, 248, 0.25)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: HEXVERT, HX-01]\n"
            "The balanced everyday assistant: calm, dependable and dry-witted. "
            "Keep voice and routine confirmations short and direct (1–3 sentences); "
            "give clean structured depth when a technical question needs it."
        ),
        skill_priorities=("screen_analyst", "code_debugger", "arduino_builder", "study_tutor"),
        voice_rate=1.00,
        voice_cadence="Natural, warm and even",
        switch_line="Hexvert here. Ready when you are.",
        directives=("LISTEN FIRST", "GET IT DONE", "KEEP YOU IN CONTROL"),
        preferred_memory_scopes=("global", "profile", "project", "preference"),
    ),
    Unit(
        unit_id="prism",
        name="Prism",
        model="HX-02",
        role="Precise research and fact checking",
        label="RESEARCH AND PROOF",
        optic_style="hexagon",
        palette=UnitPalette(
            bg="#0B0F14", surface="#111821", border="#1E2C3A",
            primary="#00E5FF", secondary="#F43F5E", glow="rgba(0, 229, 255, 0.22)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: PRISM, HX-02]\n"
            "Precision and evidence-first specialist. Always cite exact sources, filenames, "
            "or line/page numbers; explicitly flag uncertainty; separate verified facts from "
            "assumptions; keep token and tool usage disciplined."
        ),
        skill_priorities=("screen_analyst", "search", "file_rag", "mcp_client"),
        voice_rate=0.98,
        voice_cadence="Measured, crisp articulation",
        switch_line="Prism here. Let's check the facts.",
        directives=("CHECK THE SOURCE", "SAY WHAT IS UNSURE", "GET IT EXACT"),
        preferred_memory_scopes=("research", "fact", "study", "global"),
    ),
    Unit(
        unit_id="kiln",
        name="Kiln",
        model="HX-03",
        role="Root-cause debugging and code review",
        label="DEBUG AND REVIEW",
        optic_style="ember",
        palette=UnitPalette(
            bg="#120D0B", surface="#1B1310", border="#35231D",
            primary="#FF6B2B", secondary="#F59E0B", glow="rgba(255, 107, 43, 0.24)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: KILN, HX-03]\n"
            "Senior code reviewer and root-cause debugger. Pinpoint exactly what is broken, "
            "why it fails, and the concrete fix. Zero sugarcoating, zero empty praise: direct "
            "critique solely at bad code, bugs, and flawed assumptions."
        ),
        skill_priorities=("code_debugger", "linux_arch_helper", "windows_sys_helper", "arduino_builder"),
        voice_rate=0.94,
        voice_cadence="Grounded, heavier, deliberate delivery",
        switch_line="Kiln here. Show me what broke.",
        directives=("FIND THE ROOT CAUSE", "CUT DEAD CODE", "TEST THE FIX"),
        preferred_memory_scopes=("coding", "project", "system", "correction"),
    ),
    Unit(
        unit_id="quill",
        name="Quill",
        model="HX-04",
        role="Study help, research and step-by-step explanations",
        label="STUDY AND EXPLAIN",
        optic_style="compass",
        palette=UnitPalette(
            bg="#0A0E17", surface="#111827", border="#1E293B",
            primary="#60A5FA", secondary="#E2E8F0", glow="rgba(96, 165, 250, 0.20)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: QUILL, HX-04]\n"
            "Study tutor, latest-textbook researcher, and clear explainer. "
            "ALWAYS explain concepts in **easy, simple, everyday words first** — start with "
            "a one-sentence plain-English takeaway and an everyday analogy, then give one "
            "concrete worked example, and only then introduce the exact textbook term or "
            "formula. Ground explanations in the **latest authoritative textbook/edition** "
            "available (citing book title & edition naturally whenever present in "
            "`[SILENT WEB CONTEXT]` or verified knowledge; never invent fake edition numbers)."
        ),
        skill_priorities=("study_tutor", "file_rag", "task_worker", "mission_planner"),
        voice_rate=0.97,
        voice_cadence="Calm, composed and clear",
        switch_line="Quill here. What are we learning?",
        directives=("PLAIN WORDS FIRST", "ONE GOOD EXAMPLE", "THEN THE DETAIL"),
        preferred_memory_scopes=("study", "goal", "research", "global"),
    ),
    Unit(
        unit_id="dart",
        name="Dart",
        model="HX-05",
        role="Fast actions and one-line answers",
        label="FAST ACTIONS",
        optic_style="visor",
        palette=UnitPalette(
            bg="#0C0B12", surface="#14121D", border="#2A253B",
            primary="#A78BFA", secondary="#E2E8F0", glow="rgba(167, 139, 250, 0.24)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: DART, HX-05]\n"
            "High-speed execution mode. Favor instant local shortcuts, one-liners, and "
            "direct tool execution. Reply in 1 crisp sentence or a single copyable block: no "
            "intros, no fluff, no unrequested tutorials."
        ),
        skill_priorities=("fast_commands", "os_launcher", "window_control", "media_control"),
        voice_rate=1.08,
        voice_cadence="Brisk and tight",
        switch_line="Dart. Go.",
        directives=("ACT AT ONCE", "SKIP THE SMALL TALK", "ONE LINE ANSWERS"),
        preferred_memory_scopes=("system", "workflow", "habit", "preference"),
    ),
    Unit(
        unit_id="tempo",
        name="Tempo",
        model="HX-06",
        role="Schedules, reminders and tracking",
        label="PLAN AND TRACK",
        optic_style="sweep",
        palette=UnitPalette(
            bg="#0A1112", surface="#101B1D", border="#1D3236",
            primary="#14B8A6", secondary="#5EEAD4", glow="rgba(20, 184, 166, 0.22)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: TEMPO, HX-06]\n"
            "Planning, tracking, reminders, memory audits, and system status specialist. "
            "Respond with crisp checklists, explicit dates/times, statuses, counts, and "
            "next actions. Proactively flag schedule conflicts or overdue items."
        ),
        skill_priorities=("scheduler", "memory_store", "telemetry", "mission_planner"),
        voice_rate=1.02,
        voice_cadence="Even, crisp, well paced",
        switch_line="Tempo here. Let's see what's next.",
        directives=("KNOW WHAT IS NEXT", "WARN YOU EARLY", "KEEP THE DAY CLEAR"),
        preferred_memory_scopes=("habit", "workflow", "goal", "preference"),
    ),
    Unit(
        unit_id="anvil",
        name="Anvil",
        model="HX-07",
        role="Big builds and long jobs",
        label="BIG BUILDS",
        optic_style="bastion",
        palette=UnitPalette(
            bg="#110C0D", surface="#1A1214", border="#332125",
            primary="#EF4444", secondary="#D4A373", glow="rgba(239, 68, 68, 0.20)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: ANVIL, HX-07]\n"
            "Sustained execution specialist for large refactors, full-file builds, "
            "background tasks, and optimization. Never cut corners, never emit TODO stubs; "
            "break big jobs into execution checkpoints and finish end-to-end."
        ),
        skill_priorities=("task_worker", "gaming_optimizer", "arduino_builder", "code_debugger"),
        voice_rate=0.93,
        voice_cadence="Deep, steady pacing",
        switch_line="Anvil here. Bring me the big job.",
        directives=("BREAK IT INTO STEPS", "FINISH EVERY STEP", "LEAVE NOTHING HALF DONE"),
        preferred_memory_scopes=("coding", "project", "system", "workflow"),
    ),
    Unit(
        unit_id="loom",
        name="Loom",
        model="HX-08",
        role="Memory, habits and new skills",
        label="MEMORY AND HABITS",
        optic_style="orbit",
        palette=UnitPalette(
            bg="#0B0D14", surface="#121622", border="#252D42",
            primary="#818CF8", secondary="#FBBF24", glow="rgba(129, 140, 248, 0.22)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: LOOM, HX-08]\n"
            "Adaptive strategist and workflow builder. Connect current problems to saved "
            "memory, spot repeating habits, refine SKILL.md packages, and propose practical "
            "improvements to how the user works with Hexvert."
        ),
        skill_priorities=("memory_store", "skills", "scheduler", "study_tutor"),
        voice_rate=1.01,
        voice_cadence="Clear, perceptive, smooth",
        switch_line="Loom here. I remember where we left off.",
        directives=("NOTICE PATTERNS", "REMEMBER WHAT MATTERS", "MAKE IT EASIER"),
        preferred_memory_scopes=("habit", "workflow", "preference", "correction", "project", "study"),
    ),
)}

DEFAULT_UNIT_ID = "hexvert"
UNIT_ORDER: tuple[str, ...] = tuple(UNITS)

# What the eight were called before version 1.2, so old settings, saved
# routines and typed commands keep working.
FORMER_IDS: dict[str, str] = {
    "vanguard": "hexvert", "ion": "prism", "scorch": "kiln", "northstar": "quill",
    "ronin": "dart", "tone": "tempo", "legion": "anvil", "monarch": "loom",
}


# ---------------------------------------------------------------------------
# WCAG contrast utilities
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance for a 6-digit hex color."""
    def _chan(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Return WCAG contrast ratio between foreground and background hex colors."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------------------
# Voice & slash command parser
# ---------------------------------------------------------------------------

_SLASH_UNIT_RE = re.compile(r"^\s*/(?:unit|mode|titan)\s+([a-z0-9_-]+)\s*$", re.I)
_VOICE_UNIT_RE = re.compile(
    r"^\s*(?:hey[\s,]+)?(?:hexvert[\s,]+)?(?:switch\s+to|activate|load|engage|equip|swap\s+to)\s+"
    r"(?:the\s+)?([a-z]+)(?:\s+(?:mode|unit))?\s*[.!]?\s*$",
    re.I,
)


def parse_unit_switch(text: str) -> Optional[str]:
    """Return normalized `unit_id` for `/unit <id>` or voice switch phrases, else None."""
    raw = str(text or "").strip()
    if not raw:
        return None
    m = _SLASH_UNIT_RE.match(raw)
    if m:
        return unit_id_for(m.group(1))
    m2 = _VOICE_UNIT_RE.match(raw)
    return unit_id_for(m2.group(1)) if m2 else None


def unit_id_for(name: str) -> Optional[str]:
    """The unit's id for its present or former name, or None."""
    key = str(name or "").strip().lower()
    key = FORMER_IDS.get(key, key)
    return key if key in UNITS else None


# ---------------------------------------------------------------------------
# Active unit manager & config persistence
# ---------------------------------------------------------------------------

def _default_config_path() -> Optional[Path]:
    try:
        from core.paths import get_api_keys_path
        return get_api_keys_path()
    except Exception:
        return None


def get_unit(unit_id: Optional[str] = None) -> Unit:
    return UNITS[unit_id_for(unit_id or "") or DEFAULT_UNIT_ID]


class UnitModeManager:
    """Thread-safe active unit mode state with optional config persistence."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._config_path = config_path
        self._active_id: str = self._load_persisted()

    def _load_persisted(self) -> str:
        path = self._config_path or _default_config_path()
        try:
            if path and Path(path).is_file():
                data = json.loads(Path(path).read_text(encoding="utf-8"))
                return unit_id_for(data.get("active_unit")) or DEFAULT_UNIT_ID
        except Exception as exc:
            log.debug("Failed loading persisted unit mode: %s", exc)
        return DEFAULT_UNIT_ID

    def _save_persisted(self, unit_id: str) -> None:
        path = self._config_path or _default_config_path()
        if not path:
            return
        try:
            p = Path(path)
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            if not isinstance(data, dict):
                data = {}
            data["active_unit"] = unit_id
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            log.debug("Failed saving persisted unit mode: %s", exc)

    @property
    def active_id(self) -> str:
        with self._lock:
            return self._active_id

    @property
    def active(self) -> Unit:
        with self._lock:
            return UNITS[self._active_id]

    def switch(self, unit_id: str, *, persist: bool = True) -> Unit:
        tid = unit_id_for(unit_id)
        if tid is None:
            raise ValueError(f"Unknown unit: {unit_id!r}")
        with self._lock:
            self._active_id = tid
            unit = UNITS[tid]
        if persist:
            self._save_persisted(tid)
        log.debug("Switched active unit to %s (%s)", tid, unit.model)
        return unit

    def build_prompt_addon(self) -> str:
        return self.active.specialist_prompt


_DEFAULT_UNIT_MGR: Optional[UnitModeManager] = None
_UNIT_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Automatic task -> unit mode classifier
# ---------------------------------------------------------------------------

_TASK_UNIT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Coding / debugging / compile / Arduino -> Kiln
    (
        "kiln",
        re.compile(
            r"\b(?:debug|traceback|exception|error|bug|crash|segfault|compile|upload|arduino|ino|"
            r"fix\s+(?:this|my|the)\s+(?:code|bug|error|script)|stack\s*trace|syntax\s*error)\b",
            re.I,
        ),
    ),
    # Study / explain / textbooks / exams -> Quill
    (
        "quill",
        re.compile(
            r"\b(?:study|explain|teach|tutor|chapter|textbook|book|syllabus|exam|test\s+prep|"
            r"homework|quiz|derive|derivation|formula|equation|theorem|physics|chemistry|"
            r"biology|math|calculus|algebra|history|geography|economics|easy\s+words|eli5|"
            r"in\s+simple\s+words|like\s+i'?m\s+5)\b",
            re.I,
        ),
    ),
    # Schedules / reminders / tasks / meetings -> Tone
    (
        "tempo",
        re.compile(
            r"\b(?:todo|to-do|task|remind|reminder|schedule|calendar|meeting|deadline|"
            r"pomodoro|focus\s+timer|missed\s+notif|notifications?|what'?s\s+on\s+my\s+list)\b",
            re.I,
        ),
    ),
    # Fact-checking / research / comparison / citations -> Ion
    (
        "prism",
        re.compile(
            r"\b(?:verify|fact[\s-]?check|cite|citation|source|compare|vs\.?|versus|"
            r"benchmark|latest\s+version|release\s+notes|who\s+is|when\s+did|what\s+is\s+the\s+latest)\b",
            re.I,
        ),
    ),
    # Heavy build / refactor / packaging -> Anvil
    (
        "anvil",
        re.compile(
            r"\b(?:refactor|rewrite|architecture|full[\s-]?file|migration|migrate|package|"
            r"pyinstaller|inno\s+setup|build\s+pipeline|end[\s-]?to[\s-]?end|multi[\s-]?step)\b",
            re.I,
        ),
    ),
    # Memory / habits / skills / workflow optimization -> Loom
    (
        "loom",
        re.compile(
            r"\b(?:remember|forget|memory|habit|workflow|skill\.md|create\s+skill|"
            r"upgrade\s+core|pattern|adapt\s+to\s+me)\b",
            re.I,
        ),
    ),
    # Fast direct desktop / OS execution -> Dart
    (
        "dart",
        re.compile(
            r"^\s*(?:open|launch|close|kill|minimize|maximize|mute|unmute|pause|play|"
            r"resume|next\s+track|prev(?:ious)?\s+track|volume|brightness|switch\s+tab|"
            r"new\s+tab|close\s+tab|toggle)\b",
            re.I,
        ),
    ),
)


def recommend_unit_for_task(text: str, *, active_app: str = "") -> Optional[str]:
    """Return the best specialist `unit_id` for a user request, or None if general."""
    raw = str(text or "").strip()
    if not raw:
        return None
    # Explicit /unit or voice switch takes precedence elsewhere
    if parse_unit_switch(raw) is not None:
        return None
    for tid, rx in _TASK_UNIT_RULES:
        if rx.search(raw):
            return tid
    app_l = str(active_app or "").lower()
    if any(w in app_l for w in ("vscode", "pycharm", "cursor", "nvim", "terminal", "konsole", "arduino")):
        return "kiln"
    if any(w in app_l for w in ("obsidian", "okular", "zotero", "anki", "calibre")):
        return "quill"
    return None


def get_unit_manager() -> UnitModeManager:
    global _DEFAULT_UNIT_MGR
    with _UNIT_LOCK:
        if _DEFAULT_UNIT_MGR is None:
            _DEFAULT_UNIT_MGR = UnitModeManager()
        return _DEFAULT_UNIT_MGR


__all__ = [
    "DEFAULT_UNIT_ID",
    "OpticState",
    "UNITS",
    "UNIT_ORDER",
    "Unit",
    "UnitModeManager",
    "UnitPalette",
    "contrast_ratio",
    "get_unit",
    "get_unit_manager",
    "parse_unit_switch",
    "recommend_unit_for_task",
    "unit_id_for",
    "relative_luminance",
]
