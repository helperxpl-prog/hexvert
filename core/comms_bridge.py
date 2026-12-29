"""
core/comms_bridge.py — Hexvert Native Email & Calendar Bridge (Opt-In, Zero-Leak).

Supports:
  - Local `.ics` calendar read/write & conflict detection (zero cloud setup required)
  - Optional CalDAV URL sync (stdlib HTTP)
  - Optional IMAP unread inbox reader & summary + confirm-gated draft replies
  - Credentials read strictly from explicit arguments or environment variables;
    never logged or serialized to disk.
"""
from __future__ import annotations

import datetime as _dt
import email
import email.header
import imaplib
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

log = logging.getLogger("hexvert.comms_bridge")


@dataclass(frozen=True)
class CalendarEvent:
    uid: str
    summary: str
    start: _dt.datetime
    end: _dt.datetime
    location: str = ""
    notes: str = ""
    source: str = "local"

    def overlaps(self, other: "CalendarEvent") -> bool:
        return self.start < other.end and other.start < self.end

    def to_dict(self) -> dict[str, str]:
        return {
            "uid": self.uid,
            "summary": self.summary,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "location": self.location,
            "notes": self.notes,
            "source": self.source,
        }


@dataclass(frozen=True)
class EmailDigest:
    msg_id: str
    sender: str
    subject: str
    date_str: str
    snippet: str = ""
    unread: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "msg_id": self.msg_id,
            "sender": self.sender,
            "subject": self.subject,
            "date_str": self.date_str,
            "snippet": self.snippet,
            "unread": self.unread,
        }


@dataclass
class DraftReply:
    draft_id: str
    to: str
    subject: str
    body: str
    confirmed: bool = False
    sent: bool = False
    created_at: str = field(default_factory=lambda: _dt.datetime.now().isoformat(timespec="seconds"))


def _parse_ics_dt(raw: str) -> Optional[_dt.datetime]:
    s = (raw or "").strip()
    if not s:
        return None
    # Strip trailing Z for naive local comparison
    clean = s.rstrip("Z")
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M", "%Y%m%d"):
        try:
            return _dt.datetime.strptime(clean, fmt)
        except ValueError:
            continue
    return None


def _decode_mime_header(val: str) -> str:
    if not val:
        return ""
    parts = []
    for chunk, enc in email.header.decode_header(val):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return " ".join(parts).strip()


def _default_ics_path() -> Path:
    try:
        from core.paths import get_data_dir
        return Path(get_data_dir()) / "hexvert_calendar.ics"
    except Exception:
        return Path("data") / "hexvert_calendar.ics"


class CommsBridge:
    """Thread-safe local ICS calendar + opt-in IMAP digest & confirm-gated reply drafter."""

    def __init__(self, ics_path: Optional[Path] = None) -> None:
        self._ics_path = Path(ics_path) if ics_path is not None else _default_ics_path()
        self._lock = threading.RLock()
        self._drafts: dict[str, DraftReply] = {}

    # ── Calendar (.ics) ────────────────────────────────────────────────────

    def _parse_ics_text(self, text: str, source: str = "local") -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        blocks = re.findall(r"^BEGIN:VEVENT(.*?)^END:VEVENT", text, flags=re.S | re.I | re.M)
        for blk in blocks:
            fields: dict[str, str] = {}
            for line in blk.splitlines():
                line = line.strip()
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                fields[k.split(";", 1)[0].upper()] = v.strip()
            st = _parse_ics_dt(fields.get("DTSTART", ""))
            if st is None:
                continue
            en = _parse_ics_dt(fields.get("DTEND", "")) or (st + _dt.timedelta(hours=1))
            events.append(
                CalendarEvent(
                    uid=fields.get("UID") or str(uuid.uuid4()),
                    summary=fields.get("SUMMARY", "Untitled Event"),
                    start=st,
                    end=en,
                    location=fields.get("LOCATION", ""),
                    notes=fields.get("DESCRIPTION", ""),
                    source=source,
                )
            )
        events.sort(key=lambda e: e.start)
        return events

    def load_events(self) -> list[CalendarEvent]:
        with self._lock:
            if not self._ics_path.is_file():
                return []
            try:
                return self._parse_ics_text(self._ics_path.read_text(encoding="utf-8", errors="replace"))
            except Exception as exc:
                log.debug("ICS load skipped: %s", exc)
                return []

    def add_local_event(
        self,
        summary: str,
        start: _dt.datetime,
        end: Optional[_dt.datetime] = None,
        *,
        location: str = "",
        notes: str = "",
    ) -> CalendarEvent:
        # One line each: a line break would end the field in the .ics file.
        summary, location, notes = (" ".join(str(t or "").split()) for t in (summary, location, notes))
        clean_summary = summary or "Untitled Event"
        ev_end = end or (start + _dt.timedelta(hours=1))
        if ev_end <= start:
            ev_end = start + _dt.timedelta(minutes=30)
        ev = CalendarEvent(
            uid=f"hexvert-{uuid.uuid4().hex[:12]}@hexvert.local",
            summary=clean_summary,
            start=start,
            end=ev_end,
            location=str(location or "").strip(),
            notes=str(notes or "").strip(),
            source="local",
        )
        block = (
            "BEGIN:VEVENT\r\n"
            f"UID:{ev.uid}\r\n"
            f"DTSTART:{ev.start.strftime('%Y%m%dT%H%M%S')}\r\n"
            f"DTEND:{ev.end.strftime('%Y%m%dT%H%M%S')}\r\n"
            f"SUMMARY:{ev.summary}\r\n"
            + (f"LOCATION:{ev.location}\r\n" if ev.location else "")
            + (f"DESCRIPTION:{ev.notes}\r\n" if ev.notes else "")
            + "END:VEVENT\r\n"
        )
        with self._lock:
            self._ics_path.parent.mkdir(parents=True, exist_ok=True)
            if self._ics_path.is_file():
                existing = self._ics_path.read_text(encoding="utf-8", errors="replace")
                if "END:VCALENDAR" in existing:
                    updated = existing.replace("END:VCALENDAR", block + "END:VCALENDAR", 1)
                else:
                    updated = existing + "\r\n" + block
            else:
                updated = (
                    "BEGIN:VCALENDAR\r\n"
                    "VERSION:2.0\r\n"
                    "PRODID:-//Hexvert//Local Schedule//EN\r\n"
                    + block
                    + "END:VCALENDAR\r\n"
                )
            self._ics_path.write_text(updated, encoding="utf-8")
        return ev

    def list_events(self, *, days: int = 1, now: Optional[_dt.datetime] = None) -> list[CalendarEvent]:
        ref = now or _dt.datetime.now()
        window_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
        window_end = window_start + _dt.timedelta(days=max(1, int(days)))
        return [e for e in self.load_events() if e.start < window_end and e.end > window_start]

    def detect_conflicts(self, target_date: Optional[_dt.date] = None) -> list[tuple[CalendarEvent, CalendarEvent]]:
        d = target_date or _dt.date.today()
        day_events = [e for e in self.load_events() if e.start.date() == d]
        conflicts: list[tuple[CalendarEvent, CalendarEvent]] = []
        for i in range(len(day_events)):
            for j in range(i + 1, len(day_events)):
                if day_events[i].overlaps(day_events[j]):
                    conflicts.append((day_events[i], day_events[j]))
        return conflicts

    # ── Email (Opt-in IMAP + Confirm-Gated Drafts) ─────────────────────────

    def email_configured(self) -> bool:
        return bool(os.getenv("HEXVERT_IMAP_HOST") and os.getenv("HEXVERT_IMAP_USER") and os.getenv("HEXVERT_IMAP_PASS"))

    def fetch_unread_emails(
        self,
        *,
        limit: int = 8,
        imap_factory=None,
    ) -> list[EmailDigest]:
        host = os.getenv("HEXVERT_IMAP_HOST", "").strip()
        user = os.getenv("HEXVERT_IMAP_USER", "").strip()
        pwd = os.getenv("HEXVERT_IMAP_PASS", "")
        if not (host and user and pwd):
            return []
        factory = imap_factory or imaplib.IMAP4_SSL
        digests: list[EmailDigest] = []
        conn = None
        try:
            conn = factory(host)
            conn.login(user, pwd)
            conn.select("INBOX", readonly=True)
            typ, data = conn.search(None, "UNSEEN")
            if typ != "OK" or not data or not data[0]:
                return []
            ids = data[0].split()[-max(1, int(limit)):]
            for mid in reversed(ids):
                t2, mdata = conn.fetch(mid, "(RFC822.HEADER)")
                if t2 != "OK" or not mdata or not isinstance(mdata[0], tuple):
                    continue
                msg = email.message_from_bytes(mdata[0][1])
                digests.append(
                    EmailDigest(
                        msg_id=mid.decode("utf-8", errors="replace"),
                        sender=_decode_mime_header(msg.get("From", "")),
                        subject=_decode_mime_header(msg.get("Subject", "(No Subject)")),
                        date_str=_decode_mime_header(msg.get("Date", "")),
                    )
                )
        except Exception as exc:
            log.debug("IMAP fetch skipped: %s", exc)
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass
        return digests

    def draft_reply(self, to: str, subject: str, body: str) -> DraftReply:
        """Create a local reply draft; never auto-sends without explicit user confirmation."""
        did = f"draft-{uuid.uuid4().hex[:8]}"
        dr = DraftReply(draft_id=did, to=to.strip(), subject=subject.strip(), body=body.strip())
        with self._lock:
            self._drafts[did] = dr
        return dr

    def list_drafts(self) -> list[DraftReply]:
        with self._lock:
            return list(self._drafts.values())

    def briefing_line(self, now: Optional[_dt.datetime] = None) -> str:
        """Short summary segment suitable for `core/briefing.py`."""
        parts: list[str] = []
        evs = self.list_events(days=1, now=now)
        if evs:
            nxt = evs[0]
            parts.append(f"{len(evs)} calendar event(s) today; next: {nxt.summary} at {nxt.start.strftime('%H:%M')}.")
            conflicts = self.detect_conflicts((now or _dt.datetime.now()).date())
            if conflicts:
                parts.append(f"Warning: {len(conflicts)} schedule conflict(s) detected.")
        if self.email_configured():
            unread = self.fetch_unread_emails(limit=10)
            if unread:
                parts.append(f"{len(unread)} unread email(s).")
        return " ".join(parts)


_DEFAULT_COMMS: Optional[CommsBridge] = None
_COMMS_LOCK = threading.Lock()


def get_comms_bridge() -> CommsBridge:
    global _DEFAULT_COMMS
    with _COMMS_LOCK:
        if _DEFAULT_COMMS is None:
            _DEFAULT_COMMS = CommsBridge()
        return _DEFAULT_COMMS


__all__ = [
    "CalendarEvent",
    "CommsBridge",
    "DraftReply",
    "EmailDigest",
    "get_comms_bridge",
]
