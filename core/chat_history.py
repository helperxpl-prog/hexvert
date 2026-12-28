"""
core/chat_history.py — Local Chat Search, Markdown Export & Safe Session Clear.

Clearing the active chat view NEVER touches saved tasks, notes, memories,
or Titan settings.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Sequence


def search_chat_lines(lines: Sequence[str], query: str) -> list[tuple[int, str]]:
    """Return `(index, line)` matches for case-insensitive substring search."""
    q = (query or "").strip().lower()
    if not q:
        return [(i, ln) for i, ln in enumerate(lines)]
    return [(i, ln) for i, ln in enumerate(lines) if q in str(ln).lower()]


def export_chat_markdown(lines: Sequence[str], output_path: Path | str, *, title: str = "BT-7274 Session") -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    body = [
        f"# {title}",
        f"_Exported: {datetime.now().isoformat(timespec='seconds')}_",
        "",
    ]
    for ln in lines:
        body.append(str(ln))
        body.append("")
    out.write_text("\n".join(body), encoding="utf-8")
    return out


def clear_session_chat_buffer(session_log: list[str]) -> int:
    """Safely clear only the active in-memory session chat list."""
    count = len(session_log)
    session_log.clear()
    return count


__all__ = ["clear_session_chat_buffer", "export_chat_markdown", "search_chat_lines"]
