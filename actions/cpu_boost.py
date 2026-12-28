"""
actions/cpu_boost.py — Direct cross-platform CPU Boost / Turbo tool for Gemini Live.

Wraps `core.qol.cpu_boost.toggle_cpu_boost()` so voice/text requests like
"turn off cpu boost", "toggle cpu boost", or "is cpu boost on" execute the
real OS-specific command (Linux sysfs / pkexec tee, Windows powercfg) instead
of opening KRunner or typing text.
"""
from __future__ import annotations

from core.qol.cpu_boost import toggle_cpu_boost as _toggle_cpu_boost


def toggle_cpu_boost(
    parameters=None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    state = str(params.get("state") or "toggle").strip().lower()
    res = _toggle_cpu_boost(state)
    msg = str(res.get("message") or ("CPU Boost updated." if res.get("ok") else "CPU Boost toggle failed."))
    if player:
        try:
            player.write_log(f"[cpu_boost] {msg}")
        except Exception:
            pass
    return msg


TOOL = {
    "name": "toggle_cpu_boost",
    "description": (
        "Turns CPU Boost / Turbo Boost ON, OFF, toggles it, or checks its status directly using "
        "OS-specific commands (Linux sysfs `/sys/devices/system/cpu/cpufreq/boost` or Intel `no_turbo` "
        "with pkexec tee if needed; Windows `powercfg` PERFBOOSTMODE). "
        "ALWAYS call this tool for any CPU boost / turbo boost request — NEVER use KRunner or open_app."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "state": {
                "type": "STRING",
                "description": "Desired action: 'on', 'off', 'toggle', or 'status'. Defaults to 'toggle'.",
                "enum": ["on", "off", "toggle", "status"],
            },
        },
        "required": [],
    },
    "handler": toggle_cpu_boost,
}
