"""
actions/terminal_agent.py — Bundled Smart Terminal, Error-Fixing & Live-Typing Tool.

Discovered automatically by `core.tool_host`. Exposes one unified entry point
(`terminal_agent`) supporting:
- diagnose_and_fix: Run read-only system/error diagnostics -> plan fix -> open/focus native
  terminal -> type command character-by-character -> verify (max 3 retries).
- diagnose_only: Run bounded Tier-1 read-only diagnostics and return environment fingerprint + output.
- type_command: Risk-classify an explicit command, back up user configs, focus terminal,
  and live-type char-by-char (never uses clipboard; holds before Enter on Tier 3).
- send_ctrl_c / abort / status: Live execution controls. Approving Enter is the user's alone.
"""
from __future__ import annotations

import json
from typing import Optional

from core.env_fingerprint import collect_env_fingerprint, format_env_prompt, pull_error_context
from core.terminal_agent import get_terminal_agent


def terminal_agent(
    parameters: dict,
    player=None,
    speak=None,
    response=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    action = str(params.get("action") or "").strip().lower()
    command = str(params.get("command") or "").strip()
    goal = str(params.get("goal") or params.get("issue") or params.get("error") or "").strip()
    error_text = str(params.get("error_text") or params.get("error") or "").strip()
    cwd = str(params.get("cwd") or "").strip() or None
    session_mode = str(params.get("session_mode") or "auto").strip().lower()
    preferred = str(params.get("preferred_terminal") or "").strip()
    explanation = str(params.get("explanation") or "").strip()
    rollback_note = str(params.get("rollback_note") or "").strip()
    verify_command = str(params.get("verify_command") or "").strip()
    diag_cmds = params.get("diagnostic_commands")
    if isinstance(diag_cmds, str):
        diag_cmds = [x.strip() for x in diag_cmds.splitlines() if x.strip()]

    agent = get_terminal_agent()

    if not action:
        if command:
            action = "type_command"
        elif goal or error_text:
            action = "diagnose_and_fix"
        else:
            action = "diagnose_only"

    if action in ("abort", "stop", "kill"):
        return agent.abort("AI tool abort call")

    if action in ("ctrl_c", "send_ctrl_c", "interrupt_command"):
        return agent.send_ctrl_c()

    if action in ("approve", "approve_enter", "press_enter"):
        # Only the HUD button (or the user's own Enter key) may approve a command.
        return ("Only the user can approve this. Ask them to press APPROVE / ENTER on the HUD, "
                "or Enter in the terminal.")

    if action == "status":
        snap = agent.snapshot().to_dict()
        fp = collect_env_fingerprint(refresh=False, cwd=cwd)
        return json.dumps({"state": snap, "typing_ready": fp.typing_ready, "typing_backend": fp.typing_backend, "terminals": fp.installed_terminals}, indent=2)

    if action in ("diagnose", "diagnose_only", "fingerprint", "inspect"):
        fp, results = agent.run_diagnostics_only(
            goal=goal or "Inspect system & environment",
            commands=diag_cmds,
            cwd=cwd,
            error_text=error_text,
        )
        err_ctx = pull_error_context(explicit_error=error_text)
        lines = [format_env_prompt(fp, err_ctx), "", "[DIAGNOSTIC OUTPUTS]"]
        for r in results:
            lines.append(f"$ {r.command} (exit={r.exit_code}, {r.duration_ms}ms)")
            if r.stdout.strip():
                lines.append(f"STDOUT:\n{r.stdout.strip()}")
            if r.stderr.strip():
                lines.append(f"STDERR:\n{r.stderr.strip()}")
        return "\n".join(lines)

    if action in ("type", "type_command", "run_command", "live_type"):
        if not command:
            return "Missing `command` parameter for live terminal typing."
        res = agent.type_command_safely(
            command,
            explanation=explanation or f"Running command: {command}",
            rollback_note=rollback_note,
            cwd=cwd,
            session_mode=session_mode,
            preferred_terminal=preferred,
            verify_command=verify_command,
        )
        return json.dumps(res, indent=2)

    if action in ("diagnose_and_fix", "fix", "troubleshoot", "debug"):
        target_goal = goal or error_text or command or "Diagnose and fix reported issue"
        res = agent.diagnose_and_fix(
            target_goal,
            error_text=error_text or goal,
            diagnostic_commands=diag_cmds,
            cwd=cwd,
            session_mode=session_mode,
            preferred_terminal=preferred,
        )
        return json.dumps(res, indent=2)

    return f"Unsupported terminal_agent action '{action}'."


TOOL = {
    "name": "terminal_agent",
    "description": (
            "Finds out what is wrong with the computer or a program, and types commands into a terminal. It runs "
            "harmless checks itself and gives you their output; a command that changes something is typed, and the "
            "user presses Enter."
        ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "diagnose_and_fix (default), diagnose_only, type_command, send_ctrl_c, abort or status",
            },
            "goal": {
                "type": "STRING",
                "description": "The problem or the aim in words",
            },
            "error_text": {
                "type": "STRING",
                "description": "The exact error, if there is one",
            },
            "command": {
                "type": "STRING",
                "description": "For type_command: the command",
            },
            "explanation": {
                "type": "STRING",
                "description": "What the command does, in one line for the user",
            },
            "rollback_note": {
                "type": "STRING",
                "description": "How to take it back",
            },
            "diagnostic_commands": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Harmless commands to run first, such as ip addr",
            },
            "verify_command": {
                "type": "STRING",
                "description": "Harmless command that shows it worked",
            },
            "cwd": {
                "type": "STRING",
                "description": "Folder to work in",
            },
            "session_mode": {
                "type": "STRING",
                "description": "auto, existing or dedicated (a new window)",
            },
            "preferred_terminal": {
                "type": "STRING",
                "description": "Only if the user names one",
            },
        },
        "required": [],
    },
    "handler": terminal_agent,
}
