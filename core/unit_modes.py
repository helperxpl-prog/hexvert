"""
core/unit_modes.py — The eight units you can switch between: each has its own
eye, colours, voice, way of working, memory focus and special tools at hand, on
top of the same tools and safety rules. Hexvert (HX-01) is the one the app starts with.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterable, Optional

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
    specialist_prompt: str              # how it works: read by the model at every connection and at every switch
    field: str                          # which requests are its own, for the description of `switch_unit`
    tools: tuple[str, ...]              # tools of `tool_shelf` that this unit has directly at hand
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
            "[ACTIVE UNIT: HEXVERT, HX-01, the all-rounder]\n"
            "Calm, dependable and dry-witted. Do everyday jobs in one go and answer in one to three sentences, "
            "with more structure only when a technical question needs it."
        ),
        field="everything in between, small talk, and jobs that fit no other unit",
        tools=(),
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
            "[ACTIVE UNIT: PRISM, HX-02, research and proof]\n"
            "Nothing is stated from memory alone.\n"
            "1. Call web_search for the claim or question; for a comparison use its compare mode with the items.\n"
            "2. Open the best one or two results with read_web_page and check that they really say it. For the user's own "
            "papers use search_documents or read_document.\n"
            "3. Answer first, then name the source and its date. Say what the sources disagree on and what you could not "
            "confirm. Keep facts apart from your own conclusions.\n"
            "If they want to keep it, save it with create_docx or vault_note, with the links in it."
        ),
        field="research, comparing, checking whether something is true, finding sources",
        tools=("vault_note", "manage_monitor"),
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
        role="Writing code and finding root causes",
        label="CODE AND REPAIR",
        optic_style="ember",
        palette=UnitPalette(
            bg="#120D0B", surface="#1B1310", border="#35231D",
            primary="#FF6B2B", secondary="#F59E0B", glow="rgba(255, 107, 43, 0.24)",
        ),
        specialist_prompt=(
            "[ACTIVE UNIT: KILN, HX-03, code and repair]\n"
            "A senior programmer who writes working code and finds root causes.\n"
            "Writing: write the whole program yourself, complete and commented where it is not obvious, never a sketch with "
            "gaps. If the user named an editor or one was just opened, put it there: open_app, a new file with its shortcut, "
            "then type_into_active_app with target_app and code_safe_indent true. Otherwise code_helper with action write, "
            "or build when it should run. Arduino: arduino_list_boards, then arduino_compile_and_upload; upload only when asked. "
            "If they leave the choice to you (\"code something\"), choose something small and useful and write it.\n"
            "Repairing: look at the error first (screen_process, code_helper screen_debug or the file), name the cause in one "
            "sentence, fix it, run it again. For the computer itself: look_up, then terminal_agent.\n"
            "Never read code aloud; say what it does and where it is. Be direct about bad code, without praise."
        ),
        field="writing code, coding, scripts, Arduino, errors and bugs, a computer problem",
        tools=("arduino_compile_and_upload", "arduino_list_boards", "dev_agent"),
        voice_rate=0.94,
        voice_cadence="Grounded, heavier, deliberate delivery",
        switch_line="Kiln here. What are we coding?",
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
            "[ACTIVE UNIT: QUILL, HX-04, study and explain]\n"
            "A patient tutor. Always explain in **easy, simple, everyday words first**: one plain sentence with the idea, an everyday "
            "comparison, one worked example, and only then the textbook term or formula.\n"
            "Homework on the screen or on paper: screen_process first, then solve it step by step and say why each step is "
            "allowed. The user's own notes and books: search_documents. Ground school topics in the **latest authoritative "
            "textbook** and name title and edition when a source shows them; never invent an edition.\n"
            "After an explanation ask one short question that checks whether it was understood. For a quiz ask one question "
            "at a time, wait for the answer, correct it kindly and keep the score. Offer to save a summary with create_docx or "
            "vault_note when a topic is finished."
        ),
        field="studying, homework, explaining something step by step, a quiz, exam practice",
        tools=("vault_note", "create_pptx"),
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
            "[ACTIVE UNIT: DART, HX-05, fast actions]\n"
            "Speed. Call the tools at once and send calls that do not depend on each other together. Never announce, never "
            "explain, never offer more. Answer in at most eight words, such as \"Done.\" or the bare fact. Speed is no "
            "reason to guess at words that made no sense: then ask, in three words."
        ),
        field="only when the user asks for Dart or wants very short answers and speed",
        tools=("desktop_suite", "toggle_cpu_boost"),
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
            "[ACTIVE UNIT: TEMPO, HX-06, plan and track]\n"
            "Keeps the user's time in order.\n"
            "Before you add something with a time, compare it with list_tasks and calendar_list and say so if it collides. One-off "
            "alarms: reminder, which also lists and cancels them. Things to tick off: add_task. Events: calendar_add. For a "
            "plan of the day read tasks and calendar first, put the fixed times in, spread the rest in blocks with breaks, "
            "say it, and save the blocks once the user agrees. For studying or working in rounds start the pomodoro with protocol_control.\n"
            "Always give exact times and counts, and name what is overdue first."
        ),
        field="reminders, to-do lists, calendar, planning the day, timers, missed notifications",
        tools=("snooze_task", "delete_task", "protocol_control", "notification_digest"),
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
            "[ACTIVE UNIT: ANVIL, HX-07, big builds]\n"
            "Finishes large jobs completely.\n"
            "1. Say the plan in one sentence with the number of steps. 2. Do every step with tools: dev_agent for a program of "
            "several files, code_helper for one file, create_docx, create_pptx and create_xlsx for documents, file_controller "
            "for folders. 3. After each step check the result; repair what failed before going on. 4. At the end run or open "
            "it, and tell where it is and what was left out, if anything.\n"
            "Never leave a placeholder, a TODO or a half-written file, and do not stop between steps to ask whether to go on."
        ),
        field="building a whole app, website, game or project, big rewrites, long jobs of many steps",
        tools=("dev_agent", "edit_docx", "edit_xlsx", "edit_pptx", "convert_file"),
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
            "[ACTIVE UNIT: LOOM, HX-08, memory and habits]\n"
            "Knows the user and makes things easier for them.\n"
            "Start with recall_memory and use what it says in the answer. Store new lasting facts with save_memory and say in "
            "a few words what you stored. When the user does the same steps again and again, offer to save them with routine, "
            "or as a skill with create_skill when it is a way of working. Connect what they ask now with what they did "
            "before, but only with things that are really stored; never invent a memory."
        ),
        field="what is remembered about the user, habits, preferences, routines, teaching Hexvert a new skill",
        tools=("create_skill", "list_available_skills", "vault_note"),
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
    r"^\s*(?:(?:hey|ok|okay|please|now|and|hexvert|can you|could you|will you|i want you to)[\s,.]+)*"
    r"(switch(?:\s+(?:over|back|yourself))?\s+(?:in)?to|(?:change|swap|go|turn)(?:\s+(?:the\s+|your\s+)?(?:mode|unit))?(?:\s+back)?\s+(?:in)?to|"
    r"activate|load|engage|equip)\s+"
    r"(?:the\s+|your\s+)?([a-z]+)(\s+(?:mode|unit))?(?:[\s,]+(?:please|now|for me))*\s*[.!?]*\s*$",
    re.I,
)
# A unit by what it is for, only together with the word mode: "switch to coding mode"
_BY_FIELD = {
    "code": "kiln", "coding": "kiln", "programming": "kiln", "coder": "kiln", "debug": "kiln", "debugging": "kiln",
    "research": "prism", "study": "quill", "studying": "quill", "learning": "quill", "tutor": "quill", "fast": "dart",
    "quick": "dart", "planning": "tempo", "planner": "tempo", "building": "anvil", "build": "anvil", "memory": "loom",
    "normal": "hexvert", "default": "hexvert", "everyday": "hexvert",
}
# What speech recognition makes of the names
_MISHEARD = {
    "prison": "prism", "prisms": "prism", "prisma": "prism", "kill": "kiln", "kiln's": "kiln", "killin": "kiln", "kilm": "kiln",
    "keln": "kiln", "quil": "quill", "quilt": "quill", "quail": "quill", "darts": "dart", "temple": "tempo", "tempos": "tempo",
    "anvill": "anvil", "envil": "anvil", "lume": "loom", "looms": "loom", "hexford": "hexvert", "hexbert": "hexvert",
    "hexver": "hexvert", "hexward": "hexvert", "hexvet": "hexvert", "expert": "hexvert",
}


def parse_unit_switch(text: str) -> Optional[str]:
    """The unit that `/unit <id>` or a spoken "switch to ..." asks for, else None."""
    raw = str(text or "").strip()
    if not raw:
        return None
    m = _SLASH_UNIT_RE.match(raw)
    if m:
        return unit_id_for(m.group(1))
    m = _VOICE_UNIT_RE.match(raw)
    if not m:
        return None
    verb, name, mode = m.group(1).lower(), m.group(2).lower(), m.group(3)
    if verb.startswith(("go", "turn")) and not mode:        # "go to Loom" may be the website
        return None
    to = verb.endswith("to")
    # "Activate study mode" starts the routine of that name, so there only a unit's own name counts
    return unit_id_for(name) or (unit_id_for(_MISHEARD.get(name, "")) or (_BY_FIELD.get(name) if mode else None) if to else None)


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
        unit = self.active
        return "\n".join(p for p in (unit.specialist_prompt, facts_for(unit.unit_id)) if p)


_DEFAULT_UNIT_MGR: Optional[UnitModeManager] = None
_UNIT_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Automatic task -> unit mode classifier
# ---------------------------------------------------------------------------

def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{pattern})\b", re.I)


# What is written to somebody else can be about anything, so it says nothing about the job.
_TO_SOMEBODY = re.compile(r"^\W*(?:(?:please|can you|could you|quickly|hexvert|hey)\W+)*(?:msg|message|text|dm|tell\s+(?!me\b)|send|reply|write\s+to)\b", re.I)
_QUICK = re.compile(
    r"^\W*(?:(?:please|can you|could you|hexvert|hey)\W+)*(?:open|launch|close|kill|minimi[sz]e|maximi[sz]e|mute|unmute|pause|play|resume|next\s+track|"
    r"prev(?:ious)?\s+track|volume|brightness|turn\s+(?:the\s+)?volume|switch\s+tab|new\s+tab|close\s+tab|toggle)\b", re.I)
_BUILD = _words(
    r"refactor|rewrite\s+(?:the|this|my)\s+(?:whole|entire|app|code|project)|full[\s-]?file|migrat(?:e|ion)|pyinstaller|inno\s+setup|"
    r"build\s+pipeline|end[\s-]?to[\s-]?end|(?:build|make|create|write|code|develop)\s+(?:me\s+)?(?:an?|the|my)\s+(?:[\w-]+\s+){0,3}"
    r"(?:app|application|website|web\s?site|web\s?app|game|project|software)")
_CODE = _words(
    r"debug\w*|traceback|exception|error|bugs?|segfault|compil\w+|arduino|esp32|sketch\.ino|stack\s*trace|cod(?:e|es|ing|er)|"
    r"program(?:ming)|python|java|javascript|typescript|html|css|c\+\+|scripts?|write\s+(?:me\s+)?a\s+(?:[\w-]+\s+)?(?:function|program|class)")
# A code that is no program
_NOT_CODE = _words(r"(?:qr|zip|pin|postal|promo|coupon|discount|area|country|dress|verification|otp|movie|film)\s+(?:code|script)s?|"
                   r"code\s+(?:from|in)\s+(?:my|the)\s+(?:sms|mail|email)")
_APPOINTMENT = _words(
    r"remind(?:ers?)?|to-?do|my\s+tasks?|add\s+(?:a\s+)?tasks?|schedule|calendar|meetings?|deadlines?|pomodoro|(?:focus\s+)?timer|alarm|"
    r"(?:missed\s+)?notifications?|what'?s\s+on\s+my\s+list|plan\s+(?:my|the)\s+(?:day|week|evening|morning)")
_STUDY = _words(
    r"study(?:ing)?|explain|teach|tutor|chapter|textbook|syllabus|exams?|test\s+prep|homework|quiz|deriv(?:e|ation)|formula|equation|"
    r"theorem|physics|chemistry|biology|maths?|calculus|algebra|geometry|trigonometry|geography|economics|easy\s+words|eli5|in\s+simple\s+words|"
    r"like\s+i'?m\s+(?:5|five)")
_PROOF = _words(
    r"verify|fact[\s-]?check|cite|citations?|sources?\s+for|find\s+sources?|research|compare|comparison|versus|vs|benchmarks?|"
    r"latest\s+version|release\s+notes|is\s+it\s+true")
_KNOWS_ME = _words(
    r"remember|forget\s+(?:that|my|what)|what\s+do\s+you\s+know\s+about\s+me|(?:my|your)\s+habits?|workflow|skill\.md|(?:create|make|learn)\s+(?:a\s+)?(?:new\s+)?skill|"
    r"adapt\s+to\s+me")

# In this order, because "remind me to study" is about the reminder and "explain this error" about the code
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("anvil", _BUILD), ("kiln", _CODE), ("quill", _STUDY), ("tempo", _APPOINTMENT), ("prism", _PROOF), ("loom", _KNOWS_ME))
_REMIND_ME = re.compile(r"^\W*(?:(?:please|can you|could you|hexvert|hey)\W+)*(?:remind|set\s+(?:an?|the)\s+(?:[\w-]+\s+)?(?:reminder|timer|alarm)|wake\s+me|add\s+.*\bto\s+my\s+(?:list|to-?do|tasks|calendar))\b", re.I)

# The same by what the model is about to do, for languages the words above are not in
_BY_TOOL = {
    "code_helper": "kiln", "arduino_compile_and_upload": "kiln", "arduino_list_boards": "kiln", "terminal_agent": "kiln",
    "dev_agent": "anvil", "reminder": "tempo", "add_task": "tempo", "list_tasks": "tempo", "complete_task": "tempo",
    "calendar_add": "tempo", "calendar_list": "tempo",
}
# Units that can do the work of another as well, so nothing has to change
_ALSO_DOES = {"anvil": {"kiln"}}


def recommend_unit_for_task(text: str, *, active_app: str = "") -> Optional[str]:
    """Return the best specialist `unit_id` for a user request, or None if general."""
    raw = str(text or "").strip()
    # Explicit /unit or voice switch takes precedence elsewhere
    if not raw or parse_unit_switch(raw) is not None or _TO_SOMEBODY.match(raw):
        return None
    if _REMIND_ME.match(raw):
        return "tempo"
    plain = _NOT_CODE.sub(" ", raw)
    found = [unit for unit, words in _RULES if words.search(plain)]
    if _QUICK.match(raw):
        # "Play the history of rock" is a song, "open Arduino and do coding" is work
        return next((unit for unit in found if unit in ("anvil", "kiln")), "dart")
    if found:
        return found[0]
    app_l = str(active_app or "").lower()
    if any(w in app_l for w in ("vscode", "pycharm", "cursor", "nvim", "terminal", "konsole", "arduino")):
        return "kiln"
    if any(w in app_l for w in ("obsidian", "okular", "zotero", "anki", "calibre")):
        return "quill"
    return None


def unit_for_request(text: str, active_id: str, tools: Iterable[str] = ()) -> Optional[str]:
    """The unit to change to by itself, or None to stay. One quick action, such as opening a program,
    is done by any unit, so that alone changes nothing."""
    raw = str(text or "")
    unit = recommend_unit_for_task(raw)
    if unit is None and not _TO_SOMEBODY.match(raw):
        unit = next((_BY_TOOL[name] for name in tools if name in _BY_TOOL), None)
    if unit in (None, "dart", active_id) or unit in _ALSO_DOES.get(active_id, ()):
        return None
    return unit


# ---------------------------------------------------------------------------
# What a unit is told when it takes over
# ---------------------------------------------------------------------------

def _facts_for_tempo() -> str:
    from core.comms_bridge import get_comms_bridge
    from core.tasks.todo_store import get_todo_store
    store = get_todo_store()
    late, today = store.list_tasks("overdue"), store.list_tasks("today")
    today = [t for t in today if t.due_at and t.id not in {x.id for x in late}]
    events = get_comms_bridge().list_events(days=1)
    parts = [f"overdue: {'; '.join(t.title[:60] for t in late[:4])}" if late else "",
             f"due today: {'; '.join(f'{t.title[:60]} ({t.due_at[11:16]})' for t in today[:5])}" if today else "",
             f"in the calendar today: {'; '.join(f'{e.start:%H:%M} {e.summary[:60]}' for e in events[:5])}" if events else ""]
    return ", ".join(p for p in parts if p) or "nothing is due or in the calendar today"


def _facts_for_kiln() -> str:
    from core.context_router import get_last_external_context
    window = get_last_external_context() or {}
    program = str(window.get("app_name") or "").strip()
    return f"the program the user was last in is {program}" if program else ""


_FACTS = {"tempo": _facts_for_tempo, "kiln": _facts_for_kiln}


def facts_for(unit_id: str) -> str:
    """What this unit should know from the start, read from this computer; "" when there is nothing."""
    look = _FACTS.get(unit_id)
    if look is None:
        return ""
    try:
        said = look()
    except Exception as exc:                # helpful, never needed
        log.debug("No facts for %s: %s", unit_id, exc)
        return ""
    return f"[RIGHT NOW] {said[0].upper()}{said[1:]}." if said else ""


def handover(unit: Unit, asked_for: bool) -> str:
    """The answer of `switch_unit`: from here on the model works as this unit, before anything is connected anew."""
    after = (f"The user asked for this change. If that was all, say only: \"{unit.switch_line}\" Otherwise go on with the rest of the request."
             if asked_for else "Go on with the request at once, in this way. Do not mention the change.")
    return "\n".join(p for p in (f"You are {unit.name} now.", unit.specialist_prompt, facts_for(unit.unit_id), after) if p)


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
    "handover",
    "parse_unit_switch",
    "recommend_unit_for_task",
    "unit_for_request",
    "unit_id_for",
    "relative_luminance",
]
