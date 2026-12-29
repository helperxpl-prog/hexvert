"""
core/companion_bridge.py — Opt-In Encrypted Mobile / Remote Companion Bridge.

Replaces open LAN Remote Control with a strictly opt-in, OFF-by-default
allowlisted bridge:
  - HMAC-SHA256 signed command envelopes (constant-time verification + replay window)
  - Optional Telegram Bot polling/sender (strict chat_id allowlist, zero open ports)
  - Rate-limiting per sender so a rogue message can never spam actions
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger("hexvert.companion_bridge")


@dataclass(frozen=True)
class CompanionMessage:
    sender_id: str
    text: str
    timestamp: float
    channel: str = "telegram"


@dataclass(frozen=True)
class CompanionReply:
    ok: bool
    reply_text: str
    blocked_reason: str = ""


def sign_envelope(secret: str, payload: str, timestamp: Optional[float] = None) -> dict[str, str]:
    ts = str(int(timestamp if timestamp is not None else time.time()))
    mac = hmac.new(secret.encode("utf-8"), f"{ts}.{payload}".encode("utf-8"), hashlib.sha256).hexdigest()
    return {"timestamp": ts, "payload": payload, "signature": mac}


def verify_envelope(secret: str, envelope: dict[str, str], *, max_skew_s: float = 120.0) -> bool:
    if not secret or not isinstance(envelope, dict):
        return False
    ts_s = str(envelope.get("timestamp", ""))
    payload = str(envelope.get("payload", ""))
    sig = str(envelope.get("signature", ""))
    try:
        ts_val = float(ts_s)
    except ValueError:
        return False
    if abs(time.time() - ts_val) > max_skew_s:
        return False
    expected = hmac.new(secret.encode("utf-8"), f"{ts_s}.{payload}".encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


class CompanionBridge:
    """Strictly allowlisted, rate-limited mobile companion dispatcher (OFF by default)."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        allowed_senders: Optional[set[str]] = None,
        shared_secret: str = "",
        telegram_token: str = "",
        rate_limit_s: float = 1.5,
        handler: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.enabled = bool(enabled)
        self._allowed = {str(s).strip() for s in (allowed_senders or set()) if str(s).strip()}
        self._secret = shared_secret or os.getenv("HEXVERT_COMPANION_SECRET", "")
        self._tg_token = telegram_token or os.getenv("HEXVERT_TELEGRAM_TOKEN", "")
        self._rate_limit_s = max(0.0, float(rate_limit_s))
        self._handler = handler
        self._lock = threading.RLock()
        self._last_seen: dict[str, float] = {}

    def allow_sender(self, sender_id: str) -> None:
        with self._lock:
            self._allowed.add(str(sender_id).strip())

    def handle_message(self, msg: CompanionMessage) -> CompanionReply:
        if not self.enabled:
            return CompanionReply(ok=False, reply_text="", blocked_reason="bridge_disabled")
        sid = str(msg.sender_id or "").strip()
        if not sid or sid not in self._allowed:
            return CompanionReply(ok=False, reply_text="", blocked_reason="sender_not_allowlisted")
        now = time.monotonic()
        with self._lock:
            last = self._last_seen.get(sid, 0.0)
            if self._rate_limit_s > 0.0 and (now - last) < self._rate_limit_s:
                return CompanionReply(ok=False, reply_text="", blocked_reason="rate_limited")
            self._last_seen[sid] = now
        if self._handler is None:
            return CompanionReply(ok=False, reply_text="", blocked_reason="no_handler")
        try:
            out = str(self._handler(msg.text) or "").strip()
            return CompanionReply(ok=True, reply_text=out)
        except Exception as exc:
            log.debug("Companion handler error: %s", exc)
            return CompanionReply(ok=False, reply_text="", blocked_reason=f"handler_error:{type(exc).__name__}")

    def handle_signed_envelope(self, sender_id: str, envelope: dict[str, str]) -> CompanionReply:
        if not self.enabled:
            return CompanionReply(ok=False, reply_text="", blocked_reason="bridge_disabled")
        if not verify_envelope(self._secret, envelope):
            return CompanionReply(ok=False, reply_text="", blocked_reason="invalid_signature")
        return self.handle_message(
            CompanionMessage(
                sender_id=sender_id,
                text=str(envelope.get("payload", "")),
                timestamp=float(envelope["timestamp"]),
                channel="signed_webhook",
            )
        )

    def send_telegram_alert(self, chat_id: str, text: str) -> bool:
        if not (self.enabled and self._tg_token and str(chat_id).strip() in self._allowed):
            return False
        url = f"https://api.telegram.org/bot{self._tg_token}/sendMessage"
        body = json.dumps({"chat_id": str(chat_id), "text": str(text)[:3500]}).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=5.0) as r:
                return r.status == 200
        except Exception as exc:
            log.debug("Telegram send failed: %s", exc)
            return False


_DEFAULT_COMPANION: Optional[CompanionBridge] = None
_COMP_LOCK = threading.Lock()


def get_companion_bridge() -> CompanionBridge:
    global _DEFAULT_COMPANION
    with _COMP_LOCK:
        if _DEFAULT_COMPANION is None:
            _DEFAULT_COMPANION = CompanionBridge(enabled=False)
        return _DEFAULT_COMPANION


__all__ = [
    "CompanionBridge",
    "CompanionMessage",
    "CompanionReply",
    "get_companion_bridge",
    "sign_envelope",
    "verify_envelope",
]
