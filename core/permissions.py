"""
core/permissions.py — Action Approval Gate, Risk Classifier & Anti-Loop Budgets.

Three permission levels:
  - ``off``         — read/answer only; block all system mutations.
  - ``ask_first``   — (default) require confirmation card before destructive/external actions.
  - ``timed_allow`` — auto-approve non-destructive actions for up to 1 hour, then revert
                      automatically to ``ask_first``.

Destructive / privileged commands (``rm -rf``, shutdown, reboot, disk format,
registry/system edits, sending external messages) ALWAYS require explicit approval
regardless of ``timed_allow``.

Also provides ``ToolBudget`` to enforce a hard per-turn retry cap (default max 3
retries on the same tool) to stop runaway loops.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

log = logging.getLogger("hexvert.permissions")

MAX_TIMED_ALLOW_SECONDS = 3600.0
DEFAULT_MAX_TOOL_RETRIES = 3


class PermissionMode(str, Enum):
    OFF = "off"
    ASK_FIRST = "ask_first"
    TIMED_ALLOW = "timed_allow"


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOW = "low"
    ELEVATED = "elevated"
    DESTRUCTIVE = "destructive"


_ALWAYS_CONFIRM_RE = re.compile(
    r"(?i)("
    r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r|"
    r"\bdel\s+/[sfq]|\brmdir\s+/s|\bformat\s+[a-z]:|"
    r"\bmkfs\b|\bdd\s+if=|\bshred\b|"
    r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bhalt\b|"
    r"\breg\s+(?:add|delete)\b|\bregedit\b|\bbcdedit\b|"
    r"\bsudo\b|\bpkexec\b|\brunas\b|\bchmod\s+-R\s+777\b|"
    r"\bdocker\s+system\s+prune\b|\bgit\s+push\s+--force\b|\bgit\s+reset\s+--hard\b"
    r")"
)

_READ_ONLY_TOOLS: frozenset[str] = frozenset({
    "recall_memory",
    "list_tasks",
    "calendar_list",
    "search_documents",
    "search_local_docs",
    "web_search",
    "system_status",
    "get_system_thermals",
    "list_available_skills",
    "load_skill",
    "arduino_list_boards",
    "read_document",
    "screen_process",
    "capture_active_screen",
    "weather_report",
})

_EXTERNAL_OR_DESTRUCTIVE_TOOLS: frozenset[str] = frozenset({
    "send_message",
    "vesktop_messenger",
    "whatsappmsg",
    "shutdown",
    "restart",
    "delete_file",
})


def classify_action_risk(tool_name: str, command_or_target: str = "") -> RiskLevel:
    """Classify risk level for a proposed tool/command execution."""
    tname = (tool_name or "").strip().lower()
    raw = str(command_or_target or "")

    if _ALWAYS_CONFIRM_RE.search(raw):
        return RiskLevel.DESTRUCTIVE
    if tname in _READ_ONLY_TOOLS:
        return RiskLevel.READ_ONLY
    if tname in _EXTERNAL_OR_DESTRUCTIVE_TOOLS:
        return RiskLevel.DESTRUCTIVE
    if any(k in tname for k in ("terminal", "shell", "file_controller", "organize", "edit_", "delete", "arduino_compile")):
        return RiskLevel.ELEVATED
    return RiskLevel.LOW


@dataclass(frozen=True)
class ApprovalDecision:
    allowed: bool
    requires_prompt: bool
    risk: RiskLevel
    mode: PermissionMode
    reason: str
    preview: dict[str, Any] = field(default_factory=dict)


class PermissionManager:
    """Thread-safe permission state machine with timed-allow auto-expiry."""

    def __init__(
        self,
        initial_mode: PermissionMode = PermissionMode.ASK_FIRST,
        *,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._lock = threading.RLock()
        self._mode = PermissionMode(initial_mode)
        self._timed_until: float = 0.0
        self._clock = clock_fn

    def _refresh_locked(self) -> PermissionMode:
        if self._mode == PermissionMode.TIMED_ALLOW and self._clock() >= self._timed_until:
            log.debug("Timed allow expired — reverting to ask_first")
            self._mode = PermissionMode.ASK_FIRST
            self._timed_until = 0.0
        return self._mode

    @property
    def mode(self) -> PermissionMode:
        with self._lock:
            return self._refresh_locked()

    @property
    def timed_remaining_s(self) -> float:
        with self._lock:
            if self._refresh_locked() != PermissionMode.TIMED_ALLOW:
                return 0.0
            return max(0.0, self._timed_until - self._clock())

    def set_mode(self, mode: PermissionMode | str, *, duration_s: float = MAX_TIMED_ALLOW_SECONDS) -> PermissionMode:
        m = PermissionMode(mode)
        with self._lock:
            self._mode = m
            if m == PermissionMode.TIMED_ALLOW:
                clamped = max(1.0, min(MAX_TIMED_ALLOW_SECONDS, float(duration_s)))
                self._timed_until = self._clock() + clamped
            else:
                self._timed_until = 0.0
            log.debug("Permission mode set to %s (timed_remaining=%.1fs)", m.value, self.timed_remaining_s)
            return self._mode

    def evaluate(
        self,
        tool_name: str,
        *,
        command: str = "",
        target: str = "",
        approved_by_user: bool = False,
    ) -> ApprovalDecision:
        """Evaluate whether `tool_name` may execute immediately or needs confirmation."""
        risk = classify_action_risk(tool_name, f"{command} {target}")
        mode = self.mode
        preview = {
            "tool": tool_name,
            "command": command,
            "target": target,
            "risk": risk.value,
        }

        if risk == RiskLevel.READ_ONLY:
            return ApprovalDecision(True, False, risk, mode, "read_only_allowed", preview)

        if mode == PermissionMode.OFF:
            return ApprovalDecision(False, False, risk, mode, "blocked_by_off_mode", preview)

        if approved_by_user:
            return ApprovalDecision(True, False, risk, mode, "user_approved", preview)

        # Destructive / privileged / external actions ALWAYS require explicit approval
        if risk == RiskLevel.DESTRUCTIVE:
            return ApprovalDecision(False, True, risk, mode, "destructive_requires_approval", preview)

        if mode == PermissionMode.TIMED_ALLOW:
            return ApprovalDecision(True, False, risk, mode, "timed_allow_active", preview)

        if risk == RiskLevel.LOW:
            return ApprovalDecision(True, False, risk, mode, "low_risk_allowed", preview)

        return ApprovalDecision(False, True, risk, mode, "ask_first_requires_approval", preview)


class ToolBudget:
    """Hard per-turn retry cap to prevent runaway tool loops."""

    def __init__(self, max_retries: int = DEFAULT_MAX_TOOL_RETRIES) -> None:
        self.max_retries = max(1, int(max_retries))
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()

    def allow_call(self, tool_name: str) -> tuple[bool, int]:
        key = (tool_name or "").strip().lower()
        with self._lock:
            count = self._counts.get(key, 0) + 1
            if count > self.max_retries:
                log.debug("Tool budget exhausted for %r (%d/%d)", key, count - 1, self.max_retries)
                return False, count - 1
            self._counts[key] = count
            return True, count


_DEFAULT_MANAGER: Optional[PermissionManager] = None
_DEFAULT_LOCK = threading.Lock()


def get_permission_manager() -> PermissionManager:
    global _DEFAULT_MANAGER
    with _DEFAULT_LOCK:
        if _DEFAULT_MANAGER is None:
            _DEFAULT_MANAGER = PermissionManager()
        return _DEFAULT_MANAGER


__all__ = [
    "ApprovalDecision",
    "DEFAULT_MAX_TOOL_RETRIES",
    "MAX_TIMED_ALLOW_SECONDS",
    "PermissionManager",
    "PermissionMode",
    "RiskLevel",
    "ToolBudget",
    "classify_action_risk",
    "get_permission_manager",
]
