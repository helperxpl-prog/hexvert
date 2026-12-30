"""
plugins/window_control.py — Cross-platform desktop window management for Hexvert.
"""
from __future__ import annotations

from core.platform import get_platform_adapter
from core.tool_host import worked

PLUGIN = {
    "name": "window_control",
    "description": (
            "Program windows: bring one to the front, list, minimize, maximize, close or snap them. Without a target "
            "it means the window in front."
        ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "focus, list, alt_tab, minimize, maximize, fullscreen, close, snap_left, snap_right or show_desktop",
            },
            "target": {
                "type": "STRING",
                "description": "Program or part of the window title",
            },
        },
        "required": ["action"],
    },
}


def run(parameters: dict, **kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "focus")).strip().lower()
    target = str(params.get("target", "")).strip()
    return worked(get_platform_adapter().window_action(action, target=target))
