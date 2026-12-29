"""
core/session_scribe.py — Meeting / Lecture Recorder, Summary & Action-Item Extractor.

Accumulates timestamped transcript segments, discovers optional system audio
loopback sources (PipeWire on Linux / WASAPI on Windows), produces crisp
Summary + Decisions + Action Items, and exports directly into:
  - `core/tasks/todo_store.py` (auto-adds action items)
  - `core/vault_sync.py` (saves formatted Markdown meeting note)
"""
from __future__ import annotations

import datetime as _dt
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

_ACTION_LINE_RE = re.compile(
    r"\b(?:todo|action\s+item|we\s+need\s+to|i\s+need\s+to|please\s+finish|remember\s+to|follow\s+up\s+on|deadline)\b[:\s-]*(.+)",
    re.I,
)
_DECISION_RE = re.compile(
    r"\b(?:decided\s+to|agreed\s+(?:to|on)|we'?ll\s+go\s+with|final\s+decision)\b[:\s-]*(.+)",
    re.I,
)


@dataclass
class TranscriptSegment:
    speaker: str
    text: str
    timestamp: float = field(default_factory=time.time)


@dataclass
class ScribeSummary:
    title: str
    started_at: str
    ended_at: str
    segment_count: int
    key_points: list[str]
    decisions: list[str]
    action_items: list[str]
    markdown: str


class SessionScribe:
    """Thread-safe meeting/lecture transcript collector & action-item extractor."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active = False
        self._title = ""
        self._started_at: Optional[_dt.datetime] = None
        self._segments: list[TranscriptSegment] = []

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def list_audio_loopbacks(self):
        """Discover OS system audio monitor/loopback devices (PipeWire/WASAPI/CoreAudio)."""
        try:
            from core.audio_loopback import discover_loopback_devices
            return discover_loopback_devices()
        except Exception:
            return []

    def start(self, title: str = "Untitled Session") -> None:
        with self._lock:
            self._active = True
            self._title = str(title or "Untitled Session").strip()
            self._started_at = _dt.datetime.now()
            self._segments = []

    def add_segment(self, text: str, speaker: str = "Speaker") -> bool:
        clean = str(text or "").strip()
        if not clean:
            return False
        with self._lock:
            if not self._active:
                return False
            self._segments.append(TranscriptSegment(speaker=speaker.strip() or "Speaker", text=clean))
            return True

    def stop_and_summarize(
        self,
        *,
        push_tasks: bool = False,
        todo_store=None,
        save_to_vault: bool = False,
        vault_sync=None,
    ) -> ScribeSummary:
        with self._lock:
            title = self._title or "Untitled Session"
            started = self._started_at or _dt.datetime.now()
            segs = list(self._segments)
            self._active = False
        ended = _dt.datetime.now()

        decisions: list[str] = []
        actions: list[str] = []
        key_points: list[str] = []

        for seg in segs:
            txt = seg.text.strip()
            ma = _ACTION_LINE_RE.search(txt)
            if ma:
                item = ma.group(1).strip(" .,;")
                if item and item not in actions:
                    actions.append(item)
            md = _DECISION_RE.search(txt)
            if md:
                dec = md.group(1).strip(" .,;")
                if dec and dec not in decisions:
                    decisions.append(dec)
            if len(key_points) < 6 and len(txt) >= 18:
                key_points.append(f"{seg.speaker}: {txt[:140]}")

        md_lines = [
            f"# {title}",
            f"*Recorded: {started.strftime('%Y-%m-%d %H:%M')} – {ended.strftime('%H:%M')} ({len(segs)} segments)*",
            "",
            "## Key Points",
        ]
        md_lines.extend(f"- {kp}" for kp in (key_points or ["No substantial segments captured."]))
        if decisions:
            md_lines.append("\n## Decisions")
            md_lines.extend(f"- {d}" for d in decisions)
        if actions:
            md_lines.append("\n## Action Items")
            md_lines.extend(f"- [ ] {a}" for a in actions)
        markdown = "\n".join(md_lines) + "\n"

        if push_tasks and actions:
            store = todo_store
            if store is None:
                try:
                    from core.tasks.todo_store import get_todo_store
                    store = get_todo_store()
                except Exception:
                    store = None
            if store is not None:
                for act in actions:
                    try:
                        store.add_task(title=act[:120], notes=f"From session: {title}", tags=["scribe"])
                    except Exception:
                        pass

        if save_to_vault:
            vs = vault_sync
            if vs is None:
                try:
                    from core.vault_sync import get_vault_sync
                    vs = get_vault_sync()
                except Exception:
                    vs = None
            if vs is not None:
                slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "session"
                vs.write_note(
                    f"Meetings/{started.strftime('%Y-%m-%d')}_{slug}",
                    markdown,
                    title=title,
                    tags=["meeting", "scribe", "hexvert"],
                )

        return ScribeSummary(
            title=title,
            started_at=started.isoformat(timespec="seconds"),
            ended_at=ended.isoformat(timespec="seconds"),
            segment_count=len(segs),
            key_points=key_points,
            decisions=decisions,
            action_items=actions,
            markdown=markdown,
        )


_DEFAULT_SCRIBE: Optional[SessionScribe] = None
_SCR_LOCK = threading.Lock()


def get_session_scribe() -> SessionScribe:
    global _DEFAULT_SCRIBE
    with _SCR_LOCK:
        if _DEFAULT_SCRIBE is None:
            _DEFAULT_SCRIBE = SessionScribe()
        return _DEFAULT_SCRIBE


__all__ = ["SessionScribe", "ScribeSummary", "TranscriptSegment", "get_session_scribe"]
