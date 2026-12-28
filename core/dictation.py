"""
core/dictation.py — System-Wide Dictation Cleaner & Cursor-Typing Controller.

Provides a Wispr-style hold-to-dictate flow built directly on BT-7274's
zero-clipboard `core/live_typer.py`:
  - Strips filler words ("um", "uh", "er", "like you know")
  - Normalizes spacing, capitalizes first character, adds smart period
  - Types cleanly at the active OS cursor without overwriting clipboard
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Callable, Optional

_FILLERS_RE = re.compile(r"\b(?:um+|uh+|er+|ah+|hmm+|you know|sort of like)\b[, ]*", re.I)
_MULTI_SPACE_RE = re.compile(r"\s{2,}")


def polish_dictation(raw_text: str, *, auto_punctuate: bool = True, trailing_space: bool = False) -> str:
    """Clean raw STT output into crisp, punctuated dictation text."""
    txt = str(raw_text or "").strip()
    if not txt:
        return ""
    txt = _FILLERS_RE.sub("", txt)
    txt = _MULTI_SPACE_RE.sub(" ", txt).strip()
    txt = re.sub(r"\s+([,.!?;:])", r"\1", txt)
    if not txt:
        return ""
    # Capitalize start of sentence
    txt = txt[0].upper() + txt[1:]
    txt = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), txt)
    # Standalone 'i' -> 'I'
    txt = re.sub(r"\bi\b", "I", txt)
    if auto_punctuate and txt[-1] not in ".!?,;:":
        txt += "."
    if trailing_space:
        txt += " "
    return txt


@dataclass(frozen=True)
class DictationResult:
    ok: bool
    raw: str
    polished: str
    typed: bool
    reason: str = ""


class DictationController:
    """State machine for push-to-dictate capture -> clean -> type at cursor."""

    def __init__(self, *, typer: Optional[Callable[[str], bool]] = None) -> None:
        self._lock = threading.RLock()
        self._active = False
        self._typer = typer or self._default_typer

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def _default_typer(self, text: str) -> bool:
        try:
            from core.live_typer import LiveTyper
            res = LiveTyper().type_text(text)
            return bool(res.ok)
        except Exception:
            return False

    def begin(self) -> None:
        with self._lock:
            self._active = True

    def finish(
        self,
        raw_transcript: str,
        *,
        auto_punctuate: bool = True,
        trailing_space: bool = False,
        dry_run: bool = False,
    ) -> DictationResult:
        with self._lock:
            self._active = False
        polished = polish_dictation(raw_transcript, auto_punctuate=auto_punctuate, trailing_space=trailing_space)
        if not polished:
            return DictationResult(ok=False, raw=raw_transcript, polished="", typed=False, reason="empty_transcript")
        if dry_run:
            return DictationResult(ok=True, raw=raw_transcript, polished=polished, typed=False, reason="dry_run")
        ok = bool(self._typer(polished))
        return DictationResult(ok=ok, raw=raw_transcript, polished=polished, typed=ok, reason="" if ok else "type_failed")


_DEFAULT_DICTATION: Optional[DictationController] = None
_DICT_LOCK = threading.Lock()


def get_dictation_controller() -> DictationController:
    global _DEFAULT_DICTATION
    with _DICT_LOCK:
        if _DEFAULT_DICTATION is None:
            _DEFAULT_DICTATION = DictationController()
        return _DEFAULT_DICTATION


__all__ = ["DictationController", "DictationResult", "get_dictation_controller", "polish_dictation"]
