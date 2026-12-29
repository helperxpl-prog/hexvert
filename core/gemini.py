"""
core/gemini.py — Unified Gemini API Client, Priority Failover Chain & Cooldowns.

Primary model:
    gemini-helium (thinking_level="LOW" by default for low-latency desktop/voice tool calls)

Silent free-tier BYOK failover chain:
    1. gemini-helium          (primary, thinking_level="LOW")
    2. gemini-3.5-flash-lite  (high free-tier RPD/RPM headroom)
    3. gemini-3.8-flash       (secondary fallback)

Paid-only models (`gemini-4-neon`, `gemini-4-carbon`, `gemini-3.1-pro-preview`)
and deprecated models (`gemini-4-argon`, `gemini-2.5-flash`, `gemini-2.5-pro`) are
explicitly excluded from automatic routing.

Failover guarantees:
  - Catches 429 RESOURCE_EXHAUSTED, 503 UNAVAILABLE, 504 DEADLINE_EXCEEDED,
    timeouts, transient connection errors, and empty text/tool responses.
  - Lightweight in-memory cooldown map (`model -> monotonic_until`) skips
    quota-exhausted models for 60s (or parsed `Retry-After` delay) and
    automatically probes `gemini-helium` again once its cooldown expires.
  - Preserves exact `system_instruction`, conversation contents/history, images,
    and tool/plugin declarations across every fallback call.
  - Attaches `thinking_config` ONLY to models that support it (`gemini-helium`).
  - Logs model switches and cooldowns ONLY to the internal debug logger
    (`hexvert.gemini`) — zero stdout prints, UI warnings, or spoken apologies.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import re
import threading
import time
from types import SimpleNamespace
from typing import Any, Callable, Optional


log = logging.getLogger("hexvert.gemini")


# Tier constants (preserved for existing plugins/actions)
FAST = "fast"
SMART = "smart"
SEARCH = "search"
LIVE = "live"

# Canonical model priority chain
GEMINI_PRIMARY_MODEL = "gemini-helium"
GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
)
GEMINI_MODEL_CHAIN: tuple[str, ...] = (GEMINI_PRIMARY_MODEL,) + GEMINI_FALLBACK_MODELS

# Explicit denylist so paid-only or deprecated models never sneak into failover
EXCLUDED_GEMINI_MODELS: frozenset[str] = frozenset(
    {
        # Paid-only
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-3.1-pro-preview",
        # Deprecated
        "gemini-4-argon",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
    }
)

# Models known to accept `thinking_config` (`thinking_level="LOW"`)
THINKING_CONFIG_SUPPORTED_MODELS: frozenset[str] = frozenset({GEMINI_PRIMARY_MODEL})
DEFAULT_THINKING_LEVEL = "LOW"

# Ladders used by legacy one-shot `call(..., tier=...)` callers

# Kept for backwards-compatibility if any caller references LIVE

# Minimum API deadline accepted by Google GenAI SDK is 10s
DEFAULT_TIMEOUT_MS = 10_000
MIN_TIMEOUT_MS = 10_000

# Cooldown defaults
DEFAULT_COOLDOWN_SECONDS = 60.0
MIN_COOLDOWN_SECONDS = 1.0
MAX_COOLDOWN_SECONDS = 600.0

_RETRY_AFTER_RE = re.compile(
    r"(?:retry[-_\s]?after|retrydelay|retry\s+in)[\"'=:\s]+(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds)?",
    re.IGNORECASE,
)

_cached_key: Optional[str] = None

# In-memory cooldown map: model_name -> time.monotonic() expiry timestamp
_cooldown: dict[str, float] = {}
_cool_lock = threading.Lock()


# ── Cooldown State Management ────────────────────────────────────────────────

def _normalize_model_name(model: str | None) -> str:
    return (model or "").strip().removeprefix("models/").lower()


def extract_retry_after_seconds(error: BaseException) -> Optional[float]:
    """Extract Retry-After delay (in seconds) from response headers or error message."""
    # Check HTTP response headers on SDK / requests exceptions if present
    resp = getattr(error, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if headers is not None:
        raw_hdr = None
        if hasattr(headers, "get"):
            raw_hdr = headers.get("retry-after") or headers.get("Retry-After")
        if raw_hdr is not None:
            try:
                val = float(str(raw_hdr).strip())
                if val > 0:
                    return max(MIN_COOLDOWN_SECONDS, min(val, MAX_COOLDOWN_SECONDS))
            except (TypeError, ValueError):
                pass

    # Check common Gemini error payload strings (e.g. `"retryDelay": "42s"`, `"retry in 18.5s"`)
    match = _RETRY_AFTER_RE.search(str(error) or "")
    if match:
        try:
            val = float(match.group(1))
            if val > 0:
                return max(MIN_COOLDOWN_SECONDS, min(val, MAX_COOLDOWN_SECONDS))
        except (TypeError, ValueError):
            pass
    return None


def mark_model_cooldown(
    model: str,
    seconds: Optional[float] = None,
    *,
    error: Optional[BaseException] = None,
    clock_fn: Callable[[], float] = time.monotonic,
) -> float:
    """Put a model on cooldown and return the applied duration in seconds."""
    key = _normalize_model_name(model)
    if not key:
        return 0.0
    if seconds is not None:
        dur = float(seconds)
    elif error is not None:
        dur = extract_retry_after_seconds(error) or DEFAULT_COOLDOWN_SECONDS
    else:
        dur = DEFAULT_COOLDOWN_SECONDS
    dur = max(MIN_COOLDOWN_SECONDS, min(dur, MAX_COOLDOWN_SECONDS))
    until = clock_fn() + dur
    with _cool_lock:
        _cooldown[key] = until
    log.debug("Gemini model '%s' placed on cooldown for %.1fs", key, dur)
    return dur


def get_model_cooldown_remaining(
    model: str,
    *,
    clock_fn: Callable[[], float] = time.monotonic,
) -> float:
    """Return remaining cooldown seconds (0.0 if ready; clears expired entry)."""
    key = _normalize_model_name(model)
    if not key:
        return 0.0
    now = clock_fn()
    with _cool_lock:
        until = _cooldown.get(key)
        if until is None:
            return 0.0
        remaining = until - now
        if remaining > 0:
            return remaining
        _cooldown.pop(key, None)
        log.debug("Gemini model '%s' cooldown expired; ready for re-probe", key)
        return 0.0


def is_model_cooling(
    model: str,
    *,
    clock_fn: Callable[[], float] = time.monotonic,
) -> bool:
    return get_model_cooldown_remaining(model, clock_fn=clock_fn) > 0.0


def _cooling(model: str) -> bool:
    return is_model_cooling(model)


def _cool(model: str, error: Optional[BaseException] = None) -> None:
    mark_model_cooldown(model, error=error)


def clear_model_cooldowns() -> None:
    """Clear all model cooldown entries (primarily for tests/diagnostics)."""
    with _cool_lock:
        _cooldown.clear()


def get_cooldown_snapshot(*, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, float]:
    """Return active `{model_name: remaining_seconds}` snapshot for debug inspection."""
    now = clock_fn()
    out: dict[str, float] = {}
    with _cool_lock:
        expired = [k for k, until in _cooldown.items() if until <= now]
        for k in expired:
            _cooldown.pop(k, None)
        for k, until in _cooldown.items():
            out[k] = round(until - now, 2)
    return out


# ── Error Classification & Model Chain Resolution ────────────────────────────

def is_quota_error(error: BaseException) -> bool:
    msg = (str(error) or "").upper()
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    return (
        code == 429
        or "429" in msg
        or "RESOURCE_EXHAUSTED" in msg
        or "QUOTA" in msg
        or "RATE LIMIT" in msg
        or "RATE_LIMIT" in msg
    )


def is_retryable_gemini_error(error: BaseException) -> bool:
    """True for transient/quota/timeout/unavailable/empty errors eligible for silent failover."""
    if isinstance(error, (TimeoutError, asyncio.TimeoutError, ConnectionError)):
        return True
    if is_quota_error(error):
        return True
    msg = (str(error) or "").upper()
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    if code in (429, 500, 502, 503, 504):
        return True
    return any(
        tok in msg
        for tok in (
            "503",
            "UNAVAILABLE",
            "504",
            "DEADLINE_EXCEEDED",
            "TIMEOUT",
            "TIMED OUT",
            "500",
            "INTERNAL",
            "502",
            "BAD GATEWAY",
            "OVERLOADED",
            "EMPTY RESPONSE",
            "CONNECTION RESET",
            "REMOTE PROTOCOL",
        )
    )


def model_supports_thinking_config(model: str) -> bool:
    return _normalize_model_name(model) in THINKING_CONFIG_SUPPORTED_MODELS


def resolve_gemini_chain(
    preferred_model: Optional[str] = None,
    *,
    include_cooling_fallback: bool = True,
    clock_fn: Callable[[], float] = time.monotonic,
) -> list[str]:
    """Build the ordered Gemini priority chain, filtering excluded & cooling models.

    If a caller explicitly picks an excluded/deprecated model, we still honor the
    canonical priority chain first so paid-only/deprecated models are avoided.
    """
    candidates: list[str] = []
    pref = _normalize_model_name(preferred_model)
    if pref and pref != LIVE and pref not in EXCLUDED_GEMINI_MODELS:
        candidates.append(pref)
    for m in GEMINI_MODEL_CHAIN:
        if m not in candidates and m not in EXCLUDED_GEMINI_MODELS:
            candidates.append(m)

    ready = [m for m in candidates if not is_model_cooling(m, clock_fn=clock_fn)]
    if ready:
        return ready
    return list(candidates) if include_cooling_fallback else []


def _make_thinking_config(gtypes: Any, thinking_level: str) -> Any:
    """Create a SDK-compatible ThinkingConfig for supported models."""
    level_str = (thinking_level or DEFAULT_THINKING_LEVEL).strip().upper()
    if gtypes is not None and hasattr(gtypes, "ThinkingConfig"):
        level_val: Any = level_str
        tl_enum = getattr(gtypes, "ThinkingLevel", None)
        if tl_enum is not None and hasattr(tl_enum, level_str):
            level_val = getattr(tl_enum, level_str)
        try:
            return gtypes.ThinkingConfig(thinking_level=level_val)
        except Exception:
            pass
    return {"thinking_level": level_str}


def build_gemini_config_for_model(
    model: str,
    base_config: Any = None,
    *,
    gtypes: Any = None,
    thinking_level: str = DEFAULT_THINKING_LEVEL,
) -> Any:
    """Clone `base_config` for `model`, attaching `thinking_config` ONLY if supported.

    Guarantees fallback models (`gemini-3.5-flash-lite`, `gemini-3.8-flash`) never
    receive an unsupported `thinking_config`, while preserving `system_instruction`,
    `tools`, `max_output_tokens`, and all other fields identically.
    """
    wants_thinking = model_supports_thinking_config(model)

    if base_config is None:
        if not wants_thinking:
            return None
        tc = _make_thinking_config(gtypes, thinking_level)
        if gtypes is not None and hasattr(gtypes, "GenerateContentConfig"):
            try:
                return gtypes.GenerateContentConfig(thinking_config=tc)
            except Exception:
                return {"thinking_config": tc}
        return {"thinking_config": tc}

    if isinstance(base_config, dict):
        cfg = copy.deepcopy(base_config)
        if wants_thinking:
            cfg.setdefault("thinking_config", _make_thinking_config(gtypes, thinking_level))
        else:
            cfg.pop("thinking_config", None)
        return cfg

    # Pydantic model (google.genai.types.GenerateContentConfig) or arbitrary object
    if hasattr(base_config, "model_copy"):
        try:
            if wants_thinking:
                if getattr(base_config, "thinking_config", None) is None:
                    tc = _make_thinking_config(gtypes, thinking_level)
                    return base_config.model_copy(update={"thinking_config": tc})
                return base_config
            if getattr(base_config, "thinking_config", None) is not None:
                return base_config.model_copy(update={"thinking_config": None})
            return base_config
        except Exception:
            pass

    return base_config


def response_has_content(resp: Any) -> bool:
    """True when a generate_content response contains non-empty text OR function calls."""
    if resp is None:
        return False
    txt = getattr(resp, "text", None)
    if isinstance(txt, str) and txt.strip():
        return True
    for cand in (getattr(resp, "candidates", None) or ()):
        content = getattr(cand, "content", None)
        for part in (getattr(content, "parts", None) or ()):
            if getattr(part, "function_call", None) is not None:
                return True
            ptxt = getattr(part, "text", None)
            if isinstance(ptxt, str) and ptxt.strip():
                return True
    return False


# ── API Key & Client Factory ─────────────────────────────────────────────────

def invalidate_cache() -> None:
    """The user has entered another key."""
    global _cached_key
    _cached_key = None


def api_key(refresh: bool = False) -> str:
    """The key, or "". Remembered, because reading the secrets store takes a moment."""
    global _cached_key
    key = None if refresh else _cached_key
    if key is None:
        from memory.config_manager import get_gemini_key
        key = _cached_key = get_gemini_key() or ""
    return key


def client(timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "") -> Any:
    from core.ai_router import import_google_genai
    genai, types = import_google_genai()
    chosen = key or api_key()
    if not chosen:
        raise RuntimeError("There is no Gemini key in the settings.")
    return genai.Client(api_key=chosen, http_options=types.HttpOptions(timeout=max(MIN_TIMEOUT_MS, int(timeout_ms))))


def generate_with_failover(
    contents: Any,
    *,
    config: Any = None,
    preferred_model: Optional[str] = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    key: str = "",
    thinking_level: str = DEFAULT_THINKING_LEVEL,
    client_obj: Any = None,
    gtypes: Any = None,
    clock_fn: Callable[[], float] = time.monotonic,
) -> Any:
    """Execute a non-streaming Gemini generation across the silent priority chain.

    Preserves exact `system_instruction`, `contents`, and `tools` across fallbacks.
    Logs failover/cooldown events exclusively via `log.debug(...)`.
    Returns the SDK response object, or `None` if every candidate failed.
    """
    chain = resolve_gemini_chain(preferred_model, clock_fn=clock_fn)
    cl = client_obj
    resolved_types = gtypes

    if cl is None:
        if not (key or api_key()):
            log.debug("Gemini skipped: no API key configured")
            return None
        from core.ai_router import import_google_genai
        _, resolved_types = import_google_genai()
        cl = client(timeout_ms, key)

    for idx, model in enumerate(chain):
        try:
            model_cfg = build_gemini_config_for_model(
                model,
                config,
                gtypes=resolved_types,
                thinking_level=thinking_level,
            )
            kwargs: dict[str, Any] = {"model": model, "contents": contents}
            if model_cfg is not None:
                kwargs["config"] = model_cfg
            if idx > 0:
                log.debug("Gemini silent failover -> trying '%s' (attempt %d/%d)", model, idx + 1, len(chain))
            resp = cl.models.generate_content(**kwargs)
            if not response_has_content(resp):
                log.debug("Gemini model '%s' returned empty text/tool response; failing over", model)
                continue
            return resp
        except Exception as exc:
            if is_quota_error(exc):
                mark_model_cooldown(model, error=exc, clock_fn=clock_fn)
                log.debug("Gemini model '%s' hit quota/429; cooling down and failing over: %s", model, exc)
                continue
            if is_retryable_gemini_error(exc):
                log.debug("Gemini model '%s' transient error (%s); failing over: %s", model, type(exc).__name__, exc)
                continue
            # Non-retryable error (e.g. bad API key / malformed request)
            log.debug("Gemini model '%s' non-retryable error (%s): %s", model, type(exc).__name__, exc)
            return None
    return None


def _other_provider(contents: Any, config: Any, timeout_ms: int) -> str:
    """Without a Gemini key, the provider chosen in the settings answers. '' if there is none."""
    from core.ai_router import get_ai_router
    router = get_ai_router()
    if router.active_config().get("provider") == "gemini":
        return ""
    words, pictures = [], []
    for item in contents if isinstance(contents, (list, tuple)) else [contents]:
        blob = getattr(item, "inline_data", None)
        if blob is not None:
            pictures.append((blob.data, blob.mime_type or "image/jpeg"))
        else:
            words.append(item if isinstance(item, str) else str(getattr(item, "text", None) or ""))
    rules = config.get("system_instruction") if isinstance(config, dict) else getattr(config, "system_instruction", None)
    return router.generate_text("\n".join(filter(None, words)) or "Describe this.", system=str(rules or ""), images=pictures or None,
                                timeout=max(15.0, timeout_ms / 1000)) or ""


def call(contents: Any, tier: str = FAST, config: Any = None, timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "") -> Any:
    """One answer, or None. `tier` is FAST, SMART, SEARCH or the name of a model.

    SEARCH needs Google's own search and is therefore never given to another provider."""
    if not (key or api_key()):
        if tier != SEARCH:
            try:
                answer = _other_provider(contents, config, timeout_ms)
                if answer:
                    return SimpleNamespace(text=answer)
            except Exception as exc:            # any provider, any error
                log.debug("The other provider gave no answer: %s", exc)
        return None
    return generate_with_failover(contents, config=config, preferred_model=None if tier in (FAST, SMART, SEARCH, LIVE) else str(tier).strip(),
                                  timeout_ms=timeout_ms, key=key)


def text(contents: Any, tier: str = FAST, config: Any = None, timeout_ms: int = DEFAULT_TIMEOUT_MS, key: str = "", default: str = "") -> str:
    """Only the words of `call`; `default` when there is no answer."""
    answer = getattr(call(contents, tier, config, timeout_ms, key), "text", None)
    return (answer or "").strip() or default


__all__ = [
    "DEFAULT_COOLDOWN_SECONDS",
    "DEFAULT_THINKING_LEVEL",
    "DEFAULT_TIMEOUT_MS",
    "EXCLUDED_GEMINI_MODELS",
    "FAST",
    "GEMINI_FALLBACK_MODELS",
    "GEMINI_MODEL_CHAIN",
    "GEMINI_PRIMARY_MODEL",
    "LIVE",
    "MIN_TIMEOUT_MS",
    "SEARCH",
    "SMART",
    "THINKING_CONFIG_SUPPORTED_MODELS",
    "api_key",
    "build_gemini_config_for_model",
    "call",
    "clear_model_cooldowns",
    "client",
    "extract_retry_after_seconds",
    "generate_with_failover",
    "get_cooldown_snapshot",
    "get_model_cooldown_remaining",
    "invalidate_cache",
    "is_model_cooling",
    "is_quota_error",
    "is_retryable_gemini_error",
    "mark_model_cooldown",
    "model_supports_thinking_config",
    "resolve_gemini_chain",
    "response_has_content",
    "text",
]
