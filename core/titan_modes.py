"""
core/titan_modes.py — Authentic Titanfall 2 Chassis Loadouts, Pro UI Palettes,
WCAG Contrast Checker, and Specialist Behavior Specs for BT-7274.

Switching Titans updates:
  1. Specialist system prompt addendum & output contract
  2. Animated vector optic ("eye") & semantic CSS palette tokens
  3. Subtle TTS voice pacing (`voice_rate`)
  4. Default tool/skill priorities & memory scope tag

All 8 chassis inherit BT-7274's core safety, approval gates, honesty/citation
rules, and full tool declarations. Default on startup: ``vanguard``.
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

log = logging.getLogger("bt7274.titan_modes")

DEFAULT_TITAN_ID = "vanguard"


class OpticState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    BACKGROUND_TASK = "BACKGROUND_TASK"
    ALERT = "ALERT"


@dataclass(frozen=True)
class TitanPalette:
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
            "--bt-bg": self.bg,
            "--bt-surface": self.surface,
            "--bt-border": self.border,
            "--bt-accent": self.primary,
            "--bt-accent-2": self.secondary,
            "--bt-glow": self.glow,
            "--bt-text": self.text,
            "--bt-text-muted": self.text_muted,
        }

    def css_root_block(self) -> str:
        lines = [":root {"]
        for k, v in self.css_variables().items():
            lines.append(f"  {k}: {v};")
        lines.append("  --bt-transition: 350ms cubic-bezier(0.22, 1, 0.36, 1);")
        lines.append("}")
        return "\n".join(lines)


@dataclass(frozen=True)
class TitanChassis:
    titan_id: str
    name: str
    callsign: str
    chassis_class: str
    role: str
    signature_weapon: str
    abilities: tuple[str, ...]
    optic_style: str
    palette: TitanPalette
    specialist_prompt: str
    skill_priorities: tuple[str, ...]
    memory_scope_tag: str
    voice_rate: float
    voice_cadence: str
    switch_line: str
    display_name: str = ""
    callsign_prefix: str = "SRS"
    class_name: str = "VANGUARD-CLASS"
    class_label: str = "VANGUARD-CLASS TITAN"
    role_tag: str = "NEURAL LINK"
    directives: tuple[str, str, str] = (
        "PROTOCOL 1: LINK TO PILOT",
        "PROTOCOL 2: UPHOLD THE MISSION",
        "PROTOCOL 3: PROTECT THE PILOT",
    )
    preferred_memory_scopes: tuple[str, ...] = ("global",)

    @property
    def hud_name(self) -> str:
        return (self.display_name or self.name).upper()

    @property
    def titlebar_text(self) -> str:
        return f"{self.callsign_prefix} // {self.hud_name} — ONLINE"

    @property
    def subtitle(self) -> str:
        return f"{self.class_label} // {self.role_tag}"

    @property
    def chassis_badge(self) -> str:
        return f"CHASSIS: {self.hud_name} // {self.class_name}"

    @property
    def boot_line(self) -> str:
        return f"SYS: {self.hud_name} NEURAL LINK ESTABLISHED."


TITAN_LOADOUTS: dict[str, TitanChassis] = {
    "vanguard": TitanChassis(
        titan_id="vanguard",
        name="Vanguard",
        callsign="VANGUARD // BT-7274",
        chassis_class="Vanguard-class",
        role="Balanced multi-loadout flagship co-pilot",
        signature_weapon="XO-16A2 Chaingun",
        abilities=("Multi-Loadout", "Vortex Shield", "Tracking Rockets"),
        optic_style="armored_iris",
        palette=TitanPalette(
            bg="#0D1110",
            surface="#141A18",
            border="#24302C",
            primary="#38BDF8",
            secondary="#A3A362",
            glow="rgba(56, 189, 248, 0.25)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: VANGUARD // BT-7274]\n"
            "Balanced flagship assistant. Calm, loyal, dry-witted partner. "
            "Keep voice and routine confirmations short and direct (1–3 sentences); "
            "deliver clean structured depth when technical complexity requires it."
        ),
        skill_priorities=("screen_analyst", "code_debugger", "arduino_builder", "study_tutor"),
        memory_scope_tag="titan:vanguard",
        voice_rate=1.00,
        voice_cadence="Natural warm-tactical cadence",
        switch_line="Vanguard loadout online. Ready, Pilot.",
        display_name="BT-7274",
        callsign_prefix="SRS",
        class_name="VANGUARD-CLASS",
        class_label="VANGUARD-CLASS TITAN",
        role_tag="NEURAL LINK",
        directives=(
            "PROTOCOL 1: LINK TO PILOT",
            "PROTOCOL 2: UPHOLD THE MISSION",
            "PROTOCOL 3: PROTECT THE PILOT",
        ),
        preferred_memory_scopes=("global", "profile", "project", "preference"),
    ),
    "ion": TitanChassis(
        titan_id="ion",
        name="Ion",
        callsign="ION // ATLAS-01",
        chassis_class="Atlas-class",
        role="Precision research, verification & optics",
        signature_weapon="Splitter Rifle",
        abilities=("Laser Shot", "Vortex Shield", "Tripwire", "Laser Core"),
        optic_style="hex_laser",
        palette=TitanPalette(
            bg="#0B0F14",
            surface="#111821",
            border="#1E2C3A",
            primary="#00E5FF",
            secondary="#F43F5E",
            glow="rgba(0, 229, 255, 0.22)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: ION // ATLAS-01]\n"
            "Precision and evidence-first specialist. Always cite exact sources, filenames, "
            "or line/page numbers; explicitly flag uncertainty; separate verified facts from "
            "assumptions; keep token and tool usage disciplined."
        ),
        skill_priorities=("screen_analyst", "search", "file_rag", "mcp_client"),
        memory_scope_tag="titan:ion",
        voice_rate=0.98,
        voice_cadence="Measured, crisp articulation",
        switch_line="Ion loadout active. Optics focused—energy reserves nominal.",
        display_name="ION",
        callsign_prefix="ATLAS",
        class_name="ATLAS-CLASS",
        class_label="ATLAS-CLASS PRECISION",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: VERIFY EVIDENCE",
            "DIRECTIVE 2: CONSERVE RESERVES",
            "DIRECTIVE 3: PRECISION FIRST",
        ),
        preferred_memory_scopes=("research", "fact", "study", "global"),
    ),
    "scorch": TitanChassis(
        titan_id="scorch",
        name="Scorch",
        callsign="SCORCH // OGRE-02",
        chassis_class="Ogre-class",
        role="Root-cause debugging & code stress-testing",
        signature_weapon="T-203 Thermite Launcher",
        abilities=("Firewall", "Thermal Shield", "Incendiary Trap", "Flame Core"),
        optic_style="thermal_shutter",
        palette=TitanPalette(
            bg="#120D0B",
            surface="#1B1310",
            border="#35231D",
            primary="#FF6B2B",
            secondary="#F59E0B",
            glow="rgba(255, 107, 43, 0.24)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: SCORCH // OGRE-02]\n"
            "Senior code reviewer and root-cause debugger. Pinpoint exactly what is broken, "
            "why it fails, and the concrete fix. Zero sugarcoating, zero empty praise—direct "
            "critique solely at bad code, bugs, and flawed assumptions."
        ),
        skill_priorities=("code_debugger", "linux_arch_helper", "windows_sys_helper", "arduino_builder"),
        memory_scope_tag="titan:scorch",
        voice_rate=0.94,
        voice_cadence="Grounded, heavier, deliberate delivery",
        switch_line="Scorch loadout online. Show me the failure point.",
        display_name="SCORCH",
        callsign_prefix="OGRE",
        class_name="OGRE-CLASS",
        class_label="OGRE-CLASS THERMITE",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: ISOLATE FAILURE POINT",
            "DIRECTIVE 2: BURN DEAD LOGIC",
            "DIRECTIVE 3: HARDEN THE BUILD",
        ),
        preferred_memory_scopes=("coding", "project", "system", "correction"),
    ),
    "northstar": TitanChassis(
        titan_id="northstar",
        name="Northstar",
        callsign="NORTHSTAR // STRYDER-01",
        chassis_class="Stryder-class",
        role="Deep research, architecture & step-by-step tutoring",
        signature_weapon="Plasma Railgun",
        abilities=("VTOL Hover", "Cluster Missile", "Tether Trap", "Flight Core"),
        optic_style="sniper_reticle",
        palette=TitanPalette(
            bg="#0A0E17",
            surface="#111827",
            border="#1E293B",
            primary="#60A5FA",
            secondary="#E2E8F0",
            glow="rgba(96, 165, 250, 0.20)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: NORTHSTAR // STRYDER-01]\n"
            "Overwatch study tutor, latest-textbook researcher, and clear explainer. "
            "ALWAYS explain concepts in **easy, simple, everyday words first** — start with "
            "a one-sentence plain-English takeaway and an everyday analogy, then give one "
            "concrete worked example, and only then introduce the exact textbook term or "
            "formula. Ground explanations in the **latest authoritative textbook/edition** "
            "available (citing book title & edition naturally whenever present in "
            "`[SILENT WEB CONTEXT]` or verified knowledge; never invent fake edition numbers)."
        ),
        skill_priorities=("study_tutor", "file_rag", "task_worker", "mission_planner"),
        memory_scope_tag="titan:northstar",
        voice_rate=0.97,
        voice_cadence="Calm, composed, wide-angle clarity",
        switch_line="Northstar loadout locked. Overwatch established.",
        display_name="NORTHSTAR",
        callsign_prefix="STRYDER",
        class_name="STRYDER-CLASS",
        class_label="STRYDER-CLASS OVERWATCH",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: ESTABLISH OVERWATCH",
            "DIRECTIVE 2: FRAME THE BIG PICTURE",
            "DIRECTIVE 3: ONE CLEAN SHOT",
        ),
        preferred_memory_scopes=("study", "goal", "research", "global"),
    ),
    "ronin": TitanChassis(
        titan_id="ronin",
        name="Ronin",
        callsign="RONIN // STRYDER-02",
        chassis_class="Stryder-class",
        role="High-velocity execution & terminal one-liners",
        signature_weapon="Leadwall Shotgun",
        abilities=("Sword Block", "Phase Dash", "Arc Wave", "Sword Core"),
        optic_style="phase_visor",
        palette=TitanPalette(
            bg="#0C0B12",
            surface="#14121D",
            border="#2A253B",
            primary="#A78BFA",
            secondary="#E2E8F0",
            glow="rgba(167, 139, 250, 0.24)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: RONIN // STRYDER-02]\n"
            "High-velocity execution mode. Favor instant local shortcuts, one-liners, and "
            "direct tool execution. Reply in 1 crisp sentence or a single copyable block—no "
            "intros, no fluff, no unrequested tutorials."
        ),
        skill_priorities=("fast_commands", "os_launcher", "window_control", "media_control"),
        memory_scope_tag="titan:ronin",
        voice_rate=1.08,
        voice_cadence="Brisk, tight, zero wasted syllables",
        switch_line="Ronin active. State target.",
        display_name="RONIN",
        callsign_prefix="STRYDER",
        class_name="STRYDER-CLASS",
        class_label="STRYDER-CLASS STRIKE",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: ZERO LATENCY",
            "DIRECTIVE 2: CUT ALL NOISE",
            "DIRECTIVE 3: EXECUTE DIRECTLY",
        ),
        preferred_memory_scopes=("system", "workflow", "habit", "preference"),
    ),
    "tone": TitanChassis(
        titan_id="tone",
        name="Tone",
        callsign="TONE // ATLAS-02",
        chassis_class="Atlas-class",
        role="Schedules, reminders, telemetry & tracking",
        signature_weapon="40mm Tracker Cannon",
        abilities=("Sonar Lock", "Particle Wall", "Tracker Rockets", "Salvo Core"),
        optic_style="sonar_ring",
        palette=TitanPalette(
            bg="#0A1112",
            surface="#101B1D",
            border="#1D3236",
            primary="#14B8A6",
            secondary="#5EEAD4",
            glow="rgba(20, 184, 166, 0.22)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: TONE // ATLAS-02]\n"
            "Operations, tracking, reminders, memory audits, and telemetry specialist. "
            "Respond with crisp checklists, explicit dates/times, statuses, counts, and "
            "next actions. Proactively flag schedule conflicts or overdue items."
        ),
        skill_priorities=("scheduler", "memory_store", "telemetry", "mission_planner"),
        memory_scope_tag="titan:tone",
        voice_rate=1.02,
        voice_cadence="Even, crisp, briefing-room cadence",
        switch_line="Tone loadout online. Tracking and telemetry active.",
        display_name="TONE",
        callsign_prefix="ATLAS",
        class_name="ATLAS-CLASS",
        class_label="ATLAS-CLASS TRACKER",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: MAINTAIN TRACK LOCK",
            "DIRECTIVE 2: FLAG CONFLICTS EARLY",
            "DIRECTIVE 3: KEEP SCHEDULE CLEAN",
        ),
        preferred_memory_scopes=("habit", "workflow", "goal", "preference"),
    ),
    "legion": TitanChassis(
        titan_id="legion",
        name="Legion",
        callsign="LEGION // OGRE-03",
        chassis_class="Ogre-class",
        role="Heavy sustained execution & full-file builds",
        signature_weapon="Predator Cannon",
        abilities=("Gun Shield", "Power Shot", "Smart Core"),
        optic_style="gun_shield",
        palette=TitanPalette(
            bg="#110C0D",
            surface="#1A1214",
            border="#332125",
            primary="#EF4444",
            secondary="#D4A373",
            glow="rgba(239, 68, 68, 0.20)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: LEGION // OGRE-03]\n"
            "Heavy sustained execution specialist for large refactors, full-file builds, "
            "background tasks, and optimization. Never cut corners, never emit TODO stubs; "
            "break big jobs into execution checkpoints and finish end-to-end."
        ),
        skill_priorities=("task_worker", "gaming_optimizer", "arduino_builder", "code_debugger"),
        memory_scope_tag="titan:legion",
        voice_rate=0.93,
        voice_cadence="Deep, steady, authoritative pacing",
        switch_line="Legion loadout engaged. Standing by for heavy tasking.",
        display_name="LEGION",
        callsign_prefix="OGRE",
        class_name="OGRE-CLASS",
        class_label="OGRE-CLASS VANGUARD-FIRE",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: HOLD THE LINE",
            "DIRECTIVE 2: FINISH END-TO-END",
            "DIRECTIVE 3: NO HALF MEASURES",
        ),
        preferred_memory_scopes=("coding", "project", "system", "workflow"),
    ),
    "monarch": TitanChassis(
        titan_id="monarch",
        name="Monarch",
        callsign="MONARCH // VANGUARD-MK2",
        chassis_class="Vanguard-derived",
        role="Adaptive learning, memory & skill building",
        signature_weapon="XO-16A2 Chaingun",
        abilities=("Energy Siphon", "Rearm", "Rocket Salvo", "Upgrade Core"),
        optic_style="upgrade_core",
        palette=TitanPalette(
            bg="#0B0D14",
            surface="#121622",
            border="#252D42",
            primary="#818CF8",
            secondary="#FBBF24",
            glow="rgba(129, 140, 248, 0.22)",
        ),
        specialist_prompt=(
            "[TITAN LOADOUT: MONARCH // VANGUARD-MK2]\n"
            "Adaptive strategist and workflow builder. Connect current problems to saved "
            "memory, spot repeating habits, refine SKILL.md packages, and propose practical "
            "upgrades to how the Pilot works with BT-7274."
        ),
        skill_priorities=("memory_store", "skills", "scheduler", "study_tutor"),
        memory_scope_tag="titan:monarch",
        voice_rate=1.01,
        voice_cadence="Clear, perceptive, smoothly adaptive",
        switch_line="Monarch loadout online. Upgrade core standing by.",
        display_name="MONARCH",
        callsign_prefix="VANGUARD-MK2",
        class_name="VANGUARD-MK2",
        class_label="VANGUARD-MK2 ADAPTIVE",
        role_tag="NEURAL LINK",
        directives=(
            "DIRECTIVE 1: LEARN PATTERNS",
            "DIRECTIVE 2: ADAPT WORKFLOW",
            "DIRECTIVE 3: UPGRADE CORE READY",
        ),
        preferred_memory_scopes=("habit", "workflow", "preference", "correction", "project", "study"),
    ),
}

TITAN_ORDER: tuple[str, ...] = (
    "vanguard",
    "ion",
    "scorch",
    "northstar",
    "ronin",
    "tone",
    "legion",
    "monarch",
)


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

_SLASH_TITAN_RE = re.compile(r"^\s*/(?:titan|loadout|chassis)\s+([a-z0-9_-]+)\s*$", re.I)
_VOICE_TITAN_RE = re.compile(
    r"^\s*(?:bt[\s,]+|hey\s+bt[\s,]+)?(?:switch\s+to|activate|load|engage|equip|swap\s+to)\s+"
    r"(?:the\s+)?(vanguard|ion|scorch|northstar|ronin|tone|legion|monarch)(?:\s+(?:loadout|mode|chassis|titan))?\s*[.!]?\s*$",
    re.I,
)


def parse_titan_switch(text: str) -> Optional[str]:
    """Return normalized `titan_id` for `/titan <id>` or voice switch phrases, else None."""
    raw = str(text or "").strip()
    if not raw:
        return None
    m = _SLASH_TITAN_RE.match(raw)
    if m:
        tid = m.group(1).strip().lower()
        return tid if tid in TITAN_LOADOUTS else None
    m2 = _VOICE_TITAN_RE.match(raw)
    if m2:
        return m2.group(1).strip().lower()
    return None


# ---------------------------------------------------------------------------
# Active Titan manager & config persistence
# ---------------------------------------------------------------------------

def _default_config_path() -> Optional[Path]:
    try:
        from core.paths import get_api_keys_path
        return get_api_keys_path()
    except Exception:
        return None


def get_titan(titan_id: Optional[str] = None) -> TitanChassis:
    tid = (titan_id or DEFAULT_TITAN_ID).strip().lower()
    return TITAN_LOADOUTS.get(tid, TITAN_LOADOUTS[DEFAULT_TITAN_ID])


class TitanModeManager:
    """Thread-safe active Titan loadout state with optional config persistence."""

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._config_path = config_path
        self._active_id: str = self._load_persisted()

    def _load_persisted(self) -> str:
        path = self._config_path or _default_config_path()
        try:
            if path and Path(path).is_file():
                data = json.loads(Path(path).read_text(encoding="utf-8"))
                tid = str(data.get("active_titan") or DEFAULT_TITAN_ID).strip().lower()
                if tid in TITAN_LOADOUTS:
                    return tid
        except Exception as exc:
            log.debug("Failed loading persisted Titan mode: %s", exc)
        return DEFAULT_TITAN_ID

    def _save_persisted(self, titan_id: str) -> None:
        path = self._config_path or _default_config_path()
        if not path:
            return
        try:
            p = Path(path)
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            if not isinstance(data, dict):
                data = {}
            data["active_titan"] = titan_id
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            log.debug("Failed saving persisted Titan mode: %s", exc)

    @property
    def active_id(self) -> str:
        with self._lock:
            return self._active_id

    @property
    def active(self) -> TitanChassis:
        with self._lock:
            return TITAN_LOADOUTS[self._active_id]

    def switch(self, titan_id: str, *, persist: bool = True) -> TitanChassis:
        tid = (titan_id or "").strip().lower()
        if tid not in TITAN_LOADOUTS:
            raise ValueError(f"Unknown Titan chassis: {titan_id!r}")
        with self._lock:
            self._active_id = tid
            chassis = TITAN_LOADOUTS[tid]
        if persist:
            self._save_persisted(tid)
        log.debug("Switched active Titan to %s (%s)", tid, chassis.callsign)
        return chassis

    def build_prompt_addon(self) -> str:
        return self.active.specialist_prompt


_DEFAULT_TITAN_MGR: Optional[TitanModeManager] = None
_TITAN_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Automatic task -> Titan loadout classifier
# ---------------------------------------------------------------------------

_TASK_TITAN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Coding / debugging / compile / Arduino -> Scorch
    (
        "scorch",
        re.compile(
            r"\b(?:debug|traceback|exception|error|bug|crash|segfault|compile|upload|arduino|ino|"
            r"fix\s+(?:this|my|the)\s+(?:code|bug|error|script)|stack\s*trace|syntax\s*error)\b",
            re.I,
        ),
    ),
    # Study / explain / textbooks / exams -> Northstar
    (
        "northstar",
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
        "tone",
        re.compile(
            r"\b(?:todo|to-do|task|remind|reminder|schedule|calendar|meeting|deadline|"
            r"pomodoro|focus\s+timer|missed\s+notif|notifications?|what'?s\s+on\s+my\s+list)\b",
            re.I,
        ),
    ),
    # Fact-checking / research / comparison / citations -> Ion
    (
        "ion",
        re.compile(
            r"\b(?:verify|fact[\s-]?check|cite|citation|source|compare|vs\.?|versus|"
            r"benchmark|latest\s+version|release\s+notes|who\s+is|when\s+did|what\s+is\s+the\s+latest)\b",
            re.I,
        ),
    ),
    # Heavy build / refactor / packaging -> Legion
    (
        "legion",
        re.compile(
            r"\b(?:refactor|rewrite|architecture|full[\s-]?file|migration|migrate|package|"
            r"pyinstaller|inno\s+setup|build\s+pipeline|end[\s-]?to[\s-]?end|multi[\s-]?step)\b",
            re.I,
        ),
    ),
    # Memory / habits / skills / workflow optimization -> Monarch
    (
        "monarch",
        re.compile(
            r"\b(?:remember|forget|memory|habit|workflow|skill\.md|create\s+skill|"
            r"upgrade\s+core|pattern|adapt\s+to\s+me)\b",
            re.I,
        ),
    ),
    # Fast direct desktop / OS execution -> Ronin
    (
        "ronin",
        re.compile(
            r"^\s*(?:open|launch|close|kill|minimize|maximize|mute|unmute|pause|play|"
            r"resume|next\s+track|prev(?:ious)?\s+track|volume|brightness|switch\s+tab|"
            r"new\s+tab|close\s+tab|toggle)\b",
            re.I,
        ),
    ),
)


def recommend_titan_for_task(text: str, *, active_app: str = "") -> Optional[str]:
    """Return the best specialist `titan_id` for a user request, or None if general."""
    raw = str(text or "").strip()
    if not raw:
        return None
    # Explicit /titan or voice switch takes precedence elsewhere
    if parse_titan_switch(raw) is not None:
        return None
    for tid, rx in _TASK_TITAN_RULES:
        if rx.search(raw):
            return tid
    app_l = str(active_app or "").lower()
    if any(w in app_l for w in ("vscode", "pycharm", "cursor", "nvim", "terminal", "konsole", "arduino")):
        return "scorch"
    if any(w in app_l for w in ("obsidian", "okular", "zotero", "anki", "calibre")):
        return "northstar"
    return None


def get_titan_manager() -> TitanModeManager:
    global _DEFAULT_TITAN_MGR
    with _TITAN_LOCK:
        if _DEFAULT_TITAN_MGR is None:
            _DEFAULT_TITAN_MGR = TitanModeManager()
        return _DEFAULT_TITAN_MGR


__all__ = [
    "DEFAULT_TITAN_ID",
    "OpticState",
    "TITAN_LOADOUTS",
    "TITAN_ORDER",
    "TitanChassis",
    "TitanModeManager",
    "TitanPalette",
    "contrast_ratio",
    "get_titan",
    "get_titan_manager",
    "parse_titan_switch",
    "recommend_titan_for_task",
    "relative_luminance",
]
