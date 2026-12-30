"""actions/look_up.py — Answers from the handbook that ships with Hexvert (core/handbook)."""
from __future__ import annotations

from core import handbook
from core.tool_host import ToolError


def look_up(parameters: dict, player=None) -> str:
    question = str(parameters.get("question") or "").strip()
    if not question:
        raise ToolError("Say what to look up.")
    found = handbook.search(question)
    if not found:
        return "The handbook has nothing about this. Answer from what you know, or use web_search."
    if player:
        player.write_log(f"[Handbook] {question}")
    return "\n\n".join(f"{s.title}: {s.text}" for s in found)


TOOL = {
    "name": "look_up",
    "description": "Your built-in handbook, instant and offline: how Hexvert itself works and where its settings are, keyboard "
                   "shortcuts of common programs, fixes for common computer problems, terminal commands. Use it before you answer "
                   "such a question or try a fix.",
    "parameters": {
        "type": "OBJECT",
        "properties": {"question": {"type": "STRING", "description": "A few English words, such as 'bluetooth headset will not connect'"}},
        "required": ["question"],
    },
    "handler": look_up,
}
