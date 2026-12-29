"""
core/habitat_iot.py — Hexvert Smart Home & IoT Bridge (Home Assistant + MQTT-lite).

Gracefully opt-in:
  - Uses Home Assistant REST API via stdlib `urllib` (zero extra dependencies)
  - Resolves natural commands ("dim desk lamp to 30%", "turn off fan", "focus scene")
  - Dry-run preview mode so tests and unconfigured desktops never hit the network
  - Built-in room scenes (`focus`, `gaming`, `standby`, `overwatch`)
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

log = logging.getLogger("hexvert.habitat_iot")


@dataclass(frozen=True)
class HabitatCommand:
    domain: str
    service: str
    entity_id: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class HabitatResult:
    ok: bool
    command: HabitatCommand
    dry_run: bool
    message: str


DEFAULT_SCENES: dict[str, list[dict[str, Any]]] = {
    "focus": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.desk_lamp", "brightness_pct": 85},
        {"domain": "switch", "service": "turn_off", "entity_id": "switch.room_distractions"},
    ],
    "gaming": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.desk_lamp", "brightness_pct": 35},
    ],
    "standby": [
        {"domain": "light", "service": "turn_off", "entity_id": "light.desk_lamp"},
    ],
    "overwatch": [
        {"domain": "light", "service": "turn_on", "entity_id": "light.desk_lamp", "brightness_pct": 100},
    ],
}

# What Hexvert may switch. Locks, covers, alarms and the like stay out of reach.
SAFE_DOMAINS = ("light", "switch", "fan", "media_player", "scene", "input_boolean")

_PCT_RE = re.compile(r"\b(\d{1,3})\s*%")
_ACTION_RE = re.compile(r"\b(turn\s+on|turn\s+off|dim|brighten|set|toggle|switch\s+on|switch\s+off)\b", re.I)


def slug_entity(name: str, default_domain: str = "light") -> str:
    clean = re.sub(r"[^a-z0-9_]+", "_", str(name or "").strip().lower()).strip("_")
    if "." in str(name):
        return str(name).strip().lower()
    if any(w in clean for w in ("fan", "plug", "ac", "heater", "charger", "switch")):
        default_domain = "switch"
    elif any(w in clean for w in ("speaker", "tv", "media")):
        default_domain = "media_player"
    return f"{default_domain}.{clean or 'desk_lamp'}"


def parse_habitat_intent(text: str, aliases: Optional[dict[str, str]] = None) -> Optional[HabitatCommand]:
    """Parse natural speech into a structured Home Assistant service command."""
    raw = str(text or "").strip()
    if not raw:
        return None
    low = raw.lower()
    alias_map = {k.lower(): v for k, v in (aliases or {}).items()}

    # Scene check
    m_sc = re.search(r"\b(focus|gaming|standby|overwatch)\s+(?:room|scene|lights?)\b", low)
    if m_sc:
        scene_name = m_sc.group(1).lower()
        return HabitatCommand(domain="scene", service="turn_on", entity_id=f"scene.{scene_name}", payload={"entity_id": f"scene.{scene_name}"})

    m_act = _ACTION_RE.search(low)
    if not m_act:
        return None
    verb = m_act.group(1).lower()
    pct_m = _PCT_RE.search(low)
    pct = max(0, min(100, int(pct_m.group(1)))) if pct_m else None

    target_raw = low[m_act.end():]
    target_raw = re.sub(r"\bto\s+\d{1,3}\s*%", "", target_raw).strip(" .,!?")
    target_raw = re.sub(r"^(?:the|my)\s+", "", target_raw).strip()
    if not target_raw:
        return None

    entity_id = alias_map.get(target_raw) or slug_entity(target_raw)
    domain = entity_id.split(".", 1)[0]

    payload: dict[str, Any] = {"entity_id": entity_id}
    if "off" in verb:
        service = "turn_off"
    elif "toggle" in verb:
        service = "toggle"
    elif "dim" in verb:
        service = "turn_on"
        payload["brightness_pct"] = pct if pct is not None else 30
    elif "brighten" in verb:
        service = "turn_on"
        payload["brightness_pct"] = pct if pct is not None else 90
    else:
        service = "turn_on"
        if pct is not None and domain == "light":
            payload["brightness_pct"] = pct
    return HabitatCommand(domain=domain, service=service, entity_id=entity_id, payload=payload)


class HabitatIoTBridge:
    """Home Assistant REST bridge with dry-run support and scene presets."""

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        aliases: Optional[dict[str, str]] = None,
        http_poster: Optional[Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]] = None,
    ) -> None:
        self._base_url = (base_url if base_url is not None else os.getenv("HEXVERT_HA_URL", "")).rstrip("/")
        self._token = token if token is not None else os.getenv("HEXVERT_HA_TOKEN", "")
        self._aliases = dict(aliases or {})
        self._http_poster = http_poster
        self._lock = threading.RLock()
        self._last_states: dict[str, dict[str, Any]] = {}

    @property
    def configured(self) -> bool:
        return bool(self._base_url and self._token) or (self._http_poster is not None)

    def register_alias(self, friendly_name: str, entity_id: str) -> None:
        with self._lock:
            self._aliases[friendly_name.strip().lower()] = entity_id.strip().lower()

    def execute(self, cmd: HabitatCommand, *, dry_run: bool = False) -> HabitatResult:
        if dry_run or not self.configured:
            mode = "dry-run" if dry_run else "unconfigured-preview"
            return HabitatResult(
                ok=True if dry_run else False,
                command=cmd,
                dry_run=True,
                message=f"[{mode}] {cmd.domain}.{cmd.service} -> {cmd.entity_id} {cmd.payload}",
            )
        if cmd.domain not in SAFE_DOMAINS:
            return HabitatResult(False, cmd, False, f"Hexvert does not control '{cmd.domain}' devices. It can switch: "
                                 + ", ".join(SAFE_DOMAINS) + ".")
        url = f"{self._base_url}/api/services/{cmd.domain}/{cmd.service}"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        try:
            if self._http_poster is not None:
                resp = self._http_poster(url, cmd.payload, headers)
            else:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(cmd.payload).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=4.0) as r:
                    raw = r.read().decode("utf-8", errors="replace")
                    resp = json.loads(raw) if raw.strip() else {}
            with self._lock:
                self._last_states[cmd.entity_id] = {"service": cmd.service, "payload": dict(cmd.payload), "resp": resp}
            return HabitatResult(ok=True, command=cmd, dry_run=False, message=f"Executed {cmd.domain}.{cmd.service} on {cmd.entity_id}.")
        except Exception as exc:
            log.debug("Habitat IoT call failed: %s", exc)
            return HabitatResult(ok=False, command=cmd, dry_run=False, message=f"IoT error: {exc}")

    def configure(self, base_url: str, token: str) -> None:
        with self._lock:
            base_url = str(base_url or "").strip().rstrip("/")
            if (base_url, token) != (self._base_url, self._token):
                self._base_url, self._token = base_url, token
                self._devices = None

    def devices(self) -> dict[str, str]:
        """entity id -> friendly name of everything Hexvert may switch, from Home Assistant."""
        with self._lock:
            known = getattr(self, "_devices", None)
            if known and time.monotonic() - known[0] < 60:
                return known[1]
        req = urllib.request.Request(f"{self._base_url}/api/states",
                                     headers={"Authorization": f"Bearer {self._token}"})
        with urllib.request.urlopen(req, timeout=4.0) as r:
            states = json.loads(r.read().decode("utf-8", errors="replace"))
        found = {str(s["entity_id"]): str((s.get("attributes") or {}).get("friendly_name") or s["entity_id"])
                 for s in states if str(s.get("entity_id", "")).split(".")[0] in SAFE_DOMAINS}
        with self._lock:
            self._devices = (time.monotonic(), found)
        return found

    def _match_device(self, cmd: HabitatCommand) -> HabitatCommand | HabitatResult:
        """Swap the guessed entity id for the real device with that name."""
        try:
            devices = self.devices()
        except Exception as exc:
            return HabitatResult(False, cmd, False, f"Could not reach Home Assistant: {exc}")
        if cmd.entity_id in devices:
            return cmd
        want = set(cmd.entity_id.split(".", 1)[1].split("_"))
        if cmd.domain == "scene":
            devices = {e: n for e, n in devices.items() if e.startswith("scene.")}
        hits = [e for e, n in devices.items()
                if want <= set(re.sub(r"[^a-z0-9]+", " ", f"{n} {e.split('.', 1)[1]}".lower()).split())]
        if len(hits) != 1:
            names = ", ".join(sorted(devices[e] for e in (hits or devices))[:12]) or "none"
            why = "Several devices match" if hits else "No device has that name"
            return HabitatResult(False, cmd, False, f"{why}. Devices: {names}.")
        domain = hits[0].split(".")[0]
        payload = {**cmd.payload, "entity_id": hits[0]}
        if domain != "light":
            payload.pop("brightness_pct", None)
        return HabitatCommand(domain, cmd.service, hits[0], payload)

    def run_text_command(self, text: str, *, dry_run: bool = False) -> Optional[HabitatResult]:
        cmd = parse_habitat_intent(text, aliases=self._aliases)
        if cmd is None:
            return None
        if not dry_run and not self.configured:
            return HabitatResult(False, cmd, False, "Smart home is not set up. Add the Home Assistant address and "
                                 "token in Settings, System, units, notes, smart home.")
        if not dry_run and self._http_poster is None:
            match = self._match_device(cmd)
            if isinstance(match, HabitatResult):
                return match
            cmd = match
        return self.execute(cmd, dry_run=dry_run)

    def run_scene(self, scene_name: str, *, dry_run: bool = False) -> list[HabitatResult]:
        steps = DEFAULT_SCENES.get(str(scene_name or "").strip().lower(), [])
        results: list[HabitatResult] = []
        for st in steps:
            payload = {k: v for k, v in st.items() if k not in ("domain", "service")}
            cmd = HabitatCommand(domain=st["domain"], service=st["service"], entity_id=st["entity_id"], payload=payload)
            results.append(self.execute(cmd, dry_run=dry_run))
        return results


_DEFAULT_HABITAT: Optional[HabitatIoTBridge] = None
_HAB_LOCK = threading.Lock()


def get_habitat_bridge() -> HabitatIoTBridge:
    global _DEFAULT_HABITAT
    with _HAB_LOCK:
        if _DEFAULT_HABITAT is None:
            _DEFAULT_HABITAT = HabitatIoTBridge()
        try:        # the address and token saved in Settings; the environment wins
            from core.suite_tab import load_suite_prefs
            from core.secrets_store import get_secret
            _DEFAULT_HABITAT.configure(
                os.getenv("HEXVERT_HA_URL", "") or str(load_suite_prefs().get("ha_url") or ""),
                os.getenv("HEXVERT_HA_TOKEN", "") or get_secret("ha_token"))
        except Exception as exc:
            log.debug("Smart home settings not read: %s", exc)
        return _DEFAULT_HABITAT


__all__ = [
    "DEFAULT_SCENES",
    "HabitatCommand",
    "HabitatIoTBridge",
    "HabitatResult",
    "get_habitat_bridge",
    "parse_habitat_intent",
    "slug_entity",
]
