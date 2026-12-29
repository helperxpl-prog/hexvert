"""
core/privacy.py — Secret-Redaction Privacy Modes for Hexvert.

Three modes exposed in Settings and HUD:
  - ``relaxed`` — normal cloud requests (no redaction).
  - ``guarded`` — (default) regex + Shannon entropy redaction strips API keys,
                  Bearer tokens, passwords, `.env` secrets, and private keys
                  before any text leaves the device.
  - ``strict``  — local-only inference (Ollama / LM Studio); blocks all cloud
                  API calls cleanly.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import Optional

log = logging.getLogger("hexvert.privacy")

_LOCAL_PROVIDERS: frozenset[str] = frozenset({"ollama", "lmstudio", "local", "llamacpp"})


class PrivacyMode(str, Enum):
    RELAXED = "relaxed"
    GUARDED = "guarded"
    STRICT = "strict"


@dataclass(frozen=True)
class RedactionResult:
    text: str
    redacted_count: int
    categories: tuple[str, ...]
    mode: PrivacyMode


_SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[0-9A-Za-z\-_]{16,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[0-9A-Za-z\-_]{16,}\b")),
    ("groq_key", re.compile(r"\bgsk_[0-9A-Za-z\-_]{16,}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[0-9A-Za-z_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[0-9A-Za-z\-\._~\+\/]{12,}=*")),
    (
        "env_or_kv_secret",
        re.compile(
            r"(?im)^(\s*(?:export\s+)?[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY)[A-Z0-9_]*\s*=\s*)['\"]?([^\r\n'\"#]{6,})['\"]?"
        ),
    ),
    (
        "inline_password",
        re.compile(r"(?i)(\b(?:password|passwd|pwd|api[_\- ]?key|client[_\- ]?secret)\s*[:=]\s*['\"]?)([^\s'\",;]{6,})"),
    ),
)

_HIGH_ENTROPY_TOKEN_RE = re.compile(r"\b[A-Za-z0-9+/_\-]{28,}\b")


def shannon_entropy(token: str) -> float:
    """Calculate Shannon entropy in bits per character."""
    if not token:
        return 0.0
    counts = Counter(token)
    n = float(len(token))
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _looks_like_high_entropy_secret(token: str) -> bool:
    if "/" in token and token.count("/") >= 3:
        return False  # typical file path
    if token.startswith(("http", "https")):
        return False
    has_digit = any(ch.isdigit() for ch in token)
    has_alpha = any(ch.isalpha() for ch in token)
    return has_digit and has_alpha and shannon_entropy(token) >= 4.2


def redact_secrets(text: str, mode: PrivacyMode | str = PrivacyMode.GUARDED) -> RedactionResult:
    """Redact credentials/secrets according to `mode`."""
    m = PrivacyMode(mode)
    raw = str(text or "")
    if m == PrivacyMode.RELAXED or not raw:
        return RedactionResult(raw, 0, (), m)

    out = raw
    total = 0
    cats: list[str] = []

    for cat, rx in _SECRET_RULES:
        if cat in ("env_or_kv_secret", "inline_password"):
            def _kv_sub(match: re.Match[str], _c: str = cat) -> str:
                nonlocal total
                val = match.group(2)
                if val.startswith("[REDACTED"):
                    return match.group(0)
                total += 1
                if _c not in cats:
                    cats.append(_c)
                return f"{match.group(1)}[REDACTED:{_c.upper()}]"

            out = rx.sub(_kv_sub, out)
        else:
            def _plain_sub(match: re.Match[str], _c: str = cat) -> str:
                nonlocal total
                total += 1
                if _c not in cats:
                    cats.append(_c)
                return f"[REDACTED:{_c.upper()}]"

            out = rx.sub(_plain_sub, out)

    def _ent_sub(match: re.Match[str]) -> str:
        nonlocal total
        tok = match.group(0)
        if tok.startswith("[REDACTED"):
            return tok
        if _looks_like_high_entropy_secret(tok):
            total += 1
            if "high_entropy_token" not in cats:
                cats.append("high_entropy_token")
            return "[REDACTED:SECRET_TOKEN]"
        return tok

    out = _HIGH_ENTROPY_TOKEN_RE.sub(_ent_sub, out)
    if total:
        log.debug("Redacted %d secret(s) (%s) under mode=%s", total, ", ".join(cats), m.value)
    return RedactionResult(out, total, tuple(cats), m)


class PrivacyManager:
    """Thread-safe active privacy mode controller."""

    def __init__(self, initial_mode: PrivacyMode = PrivacyMode.GUARDED) -> None:
        self._lock = threading.Lock()
        self._mode = PrivacyMode(initial_mode)

    @property
    def mode(self) -> PrivacyMode:
        with self._lock:
            return self._mode

    def set_mode(self, mode: PrivacyMode | str) -> PrivacyMode:
        with self._lock:
            self._mode = PrivacyMode(mode)
            log.debug("Privacy mode set to %s", self._mode.value)
            return self._mode

    def allow_cloud_provider(self, provider: str) -> bool:
        """Return False in `strict` mode for any non-local cloud provider."""
        if self.mode != PrivacyMode.STRICT:
            return True
        return (provider or "").strip().lower() in _LOCAL_PROVIDERS

    def sanitize_for_provider(self, text: str, provider: str = "gemini") -> RedactionResult:
        """Block cloud calls under `strict`, or redact secrets under `guarded`."""
        is_local = (provider or "").strip().lower() in _LOCAL_PROVIDERS
        if is_local:
            return RedactionResult(str(text or ""), 0, (), self.mode)
        return redact_secrets(text, self.mode)


_DEFAULT_PRIVACY: Optional[PrivacyManager] = None
_PRIVACY_LOCK = threading.Lock()


def get_privacy_manager() -> PrivacyManager:
    global _DEFAULT_PRIVACY
    with _PRIVACY_LOCK:
        if _DEFAULT_PRIVACY is None:
            _DEFAULT_PRIVACY = PrivacyManager()
        return _DEFAULT_PRIVACY


__all__ = [
    "PrivacyManager",
    "PrivacyMode",
    "RedactionResult",
    "get_privacy_manager",
    "redact_secrets",
    "shannon_entropy",
]
