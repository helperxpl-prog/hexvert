"""
core/tools/schemas.py — Canonical JSON Tool Schemas, Gemini & OpenAI Converters,
and Strict Pure-Python Argument Validation.

Uses zero extra runtime dependencies so PyInstaller bundles stay minimal.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Optional

from core.ai_router import to_openai_tools as _router_to_openai_tools

_SKETCH_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

# Tools the AI is offered from this module, on top of actions/ and plugins/.
AI_TOOLS = (
    "list_available_skills", "load_skill", "create_skill",
    "add_task", "list_tasks", "complete_task", "snooze_task", "delete_task",
    "calendar_list", "calendar_add", "vault_note", "search_documents",
    "routine", "habitat_control", "notification_digest",
    "arduino_list_boards", "arduino_compile_and_upload",
)

TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "arduino_list_boards": {
        "name": "arduino_list_boards",
        "description": "List connected Arduino/microcontroller boards and serial ports via `arduino-cli board list --format json`.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    "arduino_compile_and_upload": {
        "name": "arduino_compile_and_upload",
        "description": (
            "Write an Arduino sketch into a sanitized subfolder `<sketches_root>/<sketch_name>/<sketch_name>.ino`, "
            "compile it with `arduino-cli`, and optionally upload when `upload=true` and valid `fqbn` + `port` are provided."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sketch_name": {
                    "type": "string",
                    "description": "Sanitized identifier starting with a letter (letters, digits, '_', '-', max 64 chars). No paths.",
                },
                "code": {
                    "type": "string",
                    "description": "Full Arduino `.ino` source code.",
                },
                "fqbn": {
                    "type": ["string", "null"],
                    "description": "Fully Qualified Board Name (e.g. 'arduino:avr:uno'). Required when uploading.",
                },
                "port": {
                    "type": ["string", "null"],
                    "description": "Serial port (e.g. 'COM3' or '/dev/ttyACM0'). Required when uploading.",
                },
                "upload": {
                    "type": "boolean",
                    "description": "Set true only to upload after a clean compile.",
                    "default": False,
                },
            },
            "required": ["sketch_name", "code"],
            "additionalProperties": False,
        },
    },
    "capture_active_screen": {
        "name": "capture_active_screen",
        "description": "Capture the active window (excluding Hexvert itself) in memory with optional clipboard context.",
        "parameters": {
            "type": "object",
            "properties": {
                "include_clipboard": {
                    "type": "boolean",
                    "description": "Include current clipboard text in the returned ScreenContext.",
                    "default": True,
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    "get_system_thermals": {
        "name": "get_system_thermals",
        "description": "Query NVIDIA GPU temperature/VRAM/utilization (via nvidia-smi) and Linux CPU package temperature (k10temp/Tctl).",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    "run_gaming_mode": {
        "name": "run_gaming_mode",
        "description": "Scan and optionally terminate safe idle background RAM hogs using a strict allowlist + never-kill denylist.",
        "parameters": {
            "type": "object",
            "properties": {
                "dry_run": {
                    "type": "boolean",
                    "description": "When true (default), preview candidate processes and RAM savings without killing anything.",
                    "default": True,
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    "undo_last_action": {
        "name": "undo_last_action",
        "description": "Roll back the most recent reversible action recorded in Hexvert's Undo Ledger (file/sketch/config/Gaming Mode).",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    "toggle_cpu_boost": {
        "name": "toggle_cpu_boost",
        "description": "Query or toggle CPU Boost / Turbo mode (Linux sysfs cpufreq/boost or intel_pstate/no_turbo; Windows powercfg PERFBOOSTMODE).",
        "parameters": {
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "description": "Desired CPU Boost action: 'on', 'off', 'toggle', or 'status'.",
                    "enum": ["on", "off", "toggle", "status"],
                    "default": "toggle",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    "list_available_skills": {
        "name": "list_available_skills",
        "description": "List discovered Hexvert skills with compact name, description, source, and status.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    "load_skill": {
        "name": "load_skill",
        "description": "Dynamically load a skill's full Markdown instructions and unlock its allowed_tools mid-turn.",
        "parameters": {
            "type": "object",
            "properties": {
                "skill_name": {
                    "type": "string",
                    "description": "Canonical snake_case skill identifier (e.g. 'arduino_builder', 'study_tutor').",
                },
            },
            "required": ["skill_name"],
            "additionalProperties": False,
        },
    },
    "create_skill": {
        "name": "create_skill",
        "description": "Create and validate a new user SKILL.md in the writable user skills directory, record an Undo Ledger entry, and hot-reload the registry.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Unique skill slug matching ^[a-z0-9_]{2,48}$.",
                },
                "display_name": {
                    "type": "string",
                    "description": "Human-readable skill title.",
                },
                "description": {
                    "type": "string",
                    "description": "Short 1-line description used in the idle catalog.",
                },
                "triggers": {
                    "type": "array",
                    "description": "Trigger phrases that auto-activate the skill.",
                    "items": {"type": "string"},
                },
                "instructions": {
                    "type": "string",
                    "description": "Markdown instruction body (capped by max_prompt_chars).",
                },
                "allowed_tools": {
                    "type": "array",
                    "description": "Optional list of canonical Hexvert tool names unlocked by this skill.",
                    "items": {"type": "string"},
                    "default": [],
                },
                "platforms": {
                    "type": "array",
                    "description": "Supported platforms (e.g. ['win32', 'linux']).",
                    "items": {"type": "string"},
                    "default": ["win32", "linux"],
                },
            },
            "required": ["name", "display_name", "description", "triggers", "instructions"],
            "additionalProperties": False,
        },
    },
    "add_task": {
        "name": "add_task",
        "description": "Add something to the user's to-do list, optionally with a time to be reminded. For a plain one-off alarm with nothing to tick off, use the reminder tool instead.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short task title."},
                "due_at": {"type": "string", "description": "When to remind: local ISO time, no time zone (2026-01-31T18:30)."},
                "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"], "default": "normal"},
                "recurrence": {"type": "string", "description": "none, daily, weekdays, weekly, monthly, or custom (e.g. 'every 3d').", "default": "none"},
                "tags": {"type": "array", "items": {"type": "string"}, "default": []},
                "notes": {"type": "string", "default": ""},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
    "list_tasks": {
        "name": "list_tasks",
        "description": "Read the user's to-do list.",
        "parameters": {
            "type": "object",
            "properties": {
                "filter": {"type": "string", "enum": ["active", "today", "upcoming", "overdue", "all", "done"], "default": "active"},
                "due_before": {"type": "string", "description": "Optional ISO upper bound."},
                "tag": {"type": "string", "description": "Optional tag filter."},
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    "complete_task": {
        "name": "complete_task",
        "description": "Mark a task done (recurring tasks automatically roll forward).",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id_or_title": {"type": "string", "description": "Task numeric ID or fuzzy title."},
            },
            "required": ["task_id_or_title"],
            "additionalProperties": False,
        },
    },
    "snooze_task": {
        "name": "snooze_task",
        "description": "Snooze a task reminder forward by N minutes.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id_or_title": {"type": "string", "description": "Task numeric ID or fuzzy title."},
                "minutes": {"type": "integer", "default": 15},
            },
            "required": ["task_id_or_title"],
            "additionalProperties": False,
        },
    },
    "delete_task": {
        "name": "delete_task",
        "description": "Delete a task from the to-do list. To tick one off, use complete_task.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id_or_title": {"type": "string", "description": "Task numeric ID or fuzzy title."},
            },
            "required": ["task_id_or_title"],
            "additionalProperties": False,
        },
    },
    "search_documents": {
        "name": "search_documents",
        "description": "Find passages in the user's own documents and notes on this computer (PDF, text, Markdown, code, CSV), with file name and page.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to look for."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "routine": {
        "name": "routine",
        "description": (
            "Run, list, save or delete a routine: one phrase that does several things, such as 'study mode'. "
            "Each step is one line: open <app>; web <address>; timer <minutes>; timer off; silence on; silence off; "
            "volume <0-100>; unit <name>; lights <what to do>; say <words>. Saving replaces a routine of the same name."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["run", "list", "save", "delete"], "default": "run"},
                "name": {"type": "string", "default": ""},
                "steps": {"type": "array", "items": {"type": "string"}, "description": "Only for save.", "default": []},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    "calendar_list": {
        "name": "calendar_list",
        "description": "Read Hexvert's own calendar for the next days (1 = today). It is not connected to Google or Outlook calendars.",
        "parameters": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "default": 1},
            },
            "additionalProperties": False,
        },
    },
    "calendar_add": {
        "name": "calendar_add",
        "description": "Add an event to Hexvert's own calendar on this computer.",
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "start_iso": {"type": "string", "description": "ISO datetime (YYYY-MM-DDTHH:MM)."},
                "duration_minutes": {"type": "integer", "default": 60},
                "location": {"type": "string", "default": ""},
            },
            "required": ["summary", "start_iso"],
            "additionalProperties": False,
        },
    },
    "habitat_control": {
        "name": "habitat_control",
        "description": "Switch smart home lights, plugs, fans, speakers and scenes through Home Assistant. Begin with the action: 'turn on desk lamp', 'turn off fan', 'dim bedroom light to 30%'.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Natural smart home command, e.g. 'dim desk lamp to 30%'."},
                "dry_run": {"type": "boolean", "description": "Only say what would happen.", "default": False},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
    "vault_note": {
        "name": "vault_note",
        "description": "Write a line in today's note (action daily) or search the user's notes (action search).",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["daily", "search"], "default": "daily"},
                "text": {"type": "string", "default": ""},
                "tag": {"type": "string", "default": ""},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    "git_inspect": {
        "name": "git_inspect",
        "description": "Read-only Git status, recent log, or diff summary for a repository.",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["status", "diff_stat", "log"], "default": "status"},
                "repo_path": {"type": "string", "default": ""},
            },
            "additionalProperties": False,
        },
    },
    "notification_digest": {
        "name": "notification_digest",
        "description": "What the user missed: desktop notifications since they last asked.",
        "parameters": {
            "type": "object",
            "properties": {
                "mark_read": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
    "trace_summary": {
        "name": "trace_summary",
        "description": "Return local eval/trace metrics (latency, failover count, unit usage).",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    "hardware_recommend": {
        "name": "hardware_recommend",
        "description": "Detect GPU VRAM/RAM/CPU and recommend the optimal local quantized LLM.",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
}


def get_tool_schema(tool_name: str) -> Optional[dict[str, Any]]:
    schema = TOOL_SCHEMAS.get((tool_name or "").strip())
    return copy.deepcopy(schema) if schema else None


def sanitize_sketch_name(raw_name: str) -> tuple[bool, str, str]:
    """Validate and sanitize an Arduino sketch name (rejects path traversal)."""
    name = (raw_name or "").strip()
    if not name:
        return False, "", "sketch_name must be a non-empty string."
    if any(tok in name for tok in ("/", "\\", "..", "\x00", ":")):
        return False, "", f"sketch_name '{name}' contains forbidden path characters."
    if name.endswith(".ino"):
        name = name[:-4]
    if not _SKETCH_NAME_RE.match(name):
        return (
            False,
            "",
            f"sketch_name '{name}' is invalid (must start with a letter and contain only A-Z, a-z, 0-9, '_', '-', max 64 chars).",
        )
    return True, name, ""


def _gemini_schema_node(node: Any) -> Any:
    """Convert canonical JSON Schema node into Gemini function-declaration format."""
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k == "additionalProperties":
            continue
        if k == "type":
            if isinstance(v, list):
                non_null = [t for t in v if t != "null"]
                if non_null:
                    out["type"] = str(non_null[0]).upper()
                if "null" in v:
                    out["nullable"] = True
            elif isinstance(v, str):
                out["type"] = v.upper()
        elif k == "properties" and isinstance(v, dict):
            out["properties"] = {pk: _gemini_schema_node(pv) for pk, pv in v.items()}
        elif k == "items":
            out["items"] = _gemini_schema_node(v)
        elif k == "required" and isinstance(v, list):
            if v:
                out["required"] = list(v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def to_gemini_function_declarations(names: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Return tool declarations formatted for Gemini 3 Flash `function_declarations`."""
    selected = names if names is not None else list(TOOL_SCHEMAS.keys())
    decls: list[dict[str, Any]] = []
    for name in selected:
        schema = TOOL_SCHEMAS.get(name)
        if not schema:
            continue
        decls.append(
            {
                "name": schema["name"],
                "description": schema["description"],
                "parameters": _gemini_schema_node(schema["parameters"]),
            }
        )
    return decls


def to_openai_tools(names: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Return tool definitions formatted for OpenAI-compatible & Ollama `/api/chat`."""
    selected = names if names is not None else list(TOOL_SCHEMAS.keys())
    raw_list: list[dict[str, Any]] = []
    for name in selected:
        schema = TOOL_SCHEMAS.get(name)
        if not schema:
            continue
        params = copy.deepcopy(schema["parameters"])
        # Normalize nullable union types cleanly while preserving JSON Schema validity
        props = params.get("properties", {})
        for pk, pv in props.items():
            if isinstance(pv, dict) and isinstance(pv.get("type"), list):
                props[pk] = dict(pv)
        raw_list.append(
            {
                "name": schema["name"],
                "description": schema["description"],
                "parameters": params,
            }
        )
    return _router_to_openai_tools(raw_list)


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    return True


def validate_tool_args(tool_name: str, args: Any) -> tuple[bool, dict[str, Any], str]:
    """Validate LLM-supplied tool arguments against the canonical JSON Schema.

    Returns `(ok, normalized_args, error_message)`.
    """
    schema = TOOL_SCHEMAS.get((tool_name or "").strip())
    if schema is None:
        return False, {}, f"Unknown tool '{tool_name}'. Available tools: {', '.join(sorted(TOOL_SCHEMAS))}."

    if args is None:
        raw_args: dict[str, Any] = {}
    elif isinstance(args, dict):
        raw_args = dict(args)
    else:
        return False, {}, f"Tool '{tool_name}' arguments must be a JSON object, got {type(args).__name__}."

    params = schema.get("parameters", {})
    properties: dict[str, Any] = params.get("properties", {})
    required: list[str] = list(params.get("required", []))
    allow_extra = bool(params.get("additionalProperties", True))

    if not allow_extra:
        extras = [k for k in raw_args.keys() if k not in properties]
        if extras:
            return (
                False,
                {},
                f"Tool '{tool_name}' received unexpected argument(s): {', '.join(sorted(extras))}.",
            )

    missing = [k for k in required if k not in raw_args or raw_args[k] is None]
    if missing:
        return (
            False,
            {},
            f"Tool '{tool_name}' missing required argument(s): {', '.join(missing)}.",
        )

    normalized: dict[str, Any] = {}
    for prop_name, prop_schema in properties.items():
        if prop_name in raw_args:
            val = raw_args[prop_name]
            expected_type = prop_schema.get("type")
            # Models send 10.0 for 10, and 3 for the text "3".
            if expected_type == "integer" and isinstance(val, float) and val.is_integer():
                val = int(val)
            elif expected_type == "string" and isinstance(val, (int, float)) and not isinstance(val, bool):
                val = str(int(val)) if float(val).is_integer() else str(val)
            allowed_types = expected_type if isinstance(expected_type, list) else ([expected_type] if expected_type else [])
            if allowed_types and not any(_matches_type(val, t) for t in allowed_types):
                return (
                    False,
                    {},
                    f"Tool '{tool_name}' argument '{prop_name}' must be of type {'|'.join(allowed_types)}, got {type(val).__name__}.",
                )
            if "enum" in prop_schema and val not in prop_schema["enum"]:
                return (
                    False,
                    {},
                    f"Tool '{tool_name}' argument '{prop_name}' must be one of {prop_schema['enum']}.",
                )
            normalized[prop_name] = val
        elif "default" in prop_schema:
            normalized[prop_name] = copy.deepcopy(prop_schema["default"])

    # Tool-specific semantic validation
    if tool_name == "arduino_compile_and_upload":
        ok_name, clean_name, err_name = sanitize_sketch_name(normalized.get("sketch_name", ""))
        if not ok_name:
            return False, {}, err_name
        normalized["sketch_name"] = clean_name
        code = normalized.get("code", "")
        if not isinstance(code, str) or not code.strip():
            return False, {}, "Tool 'arduino_compile_and_upload' requires non-empty 'code'."
        if normalized.get("upload"):
            if not normalized.get("fqbn"):
                return False, {}, "Tool 'arduino_compile_and_upload' requires 'fqbn' when upload=true."
            if not normalized.get("port"):
                return False, {}, "Tool 'arduino_compile_and_upload' requires 'port' when upload=true."

    return True, normalized, ""


__all__ = [
    "AI_TOOLS",
    "TOOL_SCHEMAS",
    "get_tool_schema",
    "sanitize_sketch_name",
    "to_gemini_function_declarations",
    "to_openai_tools",
    "validate_tool_args",
]
