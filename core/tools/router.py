"""
core/tools/router.py — Typed ToolResult & Safe Tool Dispatcher for Hexvert.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.tools.schemas import validate_tool_args

log = logging.getLogger("hexvert.tools.router")


@dataclass
class ToolResult:
    ok: bool
    tool_name: str
    data: dict[str, Any] = field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    error_code: Optional[str] = None
    retryable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "tool_name": self.tool_name,
            "data": dict(self.data),
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error_code": self.error_code,
            "retryable": self.retryable,
        }


ToolHandler = Callable[[dict[str, Any]], ToolResult]


class ToolRouter:
    """Strict validating dispatcher mapping tool_name -> handler."""

    def __init__(self) -> None:
        self._handlers: dict[str, ToolHandler] = {}

    def register(self, tool_name: str, handler: ToolHandler) -> None:
        self._handlers[str(tool_name).strip()] = handler

    def registered_tools(self) -> list[str]:
        return sorted(self._handlers.keys())

    def dispatch(self, tool_name: str, args: Optional[dict[str, Any]] = None) -> ToolResult:
        name = (tool_name or "").strip()
        ok, clean_args, err = validate_tool_args(name, args)
        if not ok:
            return ToolResult(
                ok=False,
                tool_name=name,
                data={"invalid_args": args if isinstance(args, dict) else str(args)},
                stdout="",
                stderr=err,
                error_code="VALIDATION_ERROR",
                retryable=True,
            )

        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult(
                ok=False,
                tool_name=name,
                data={},
                stdout="",
                stderr=f"No handler registered for tool '{name}'.",
                error_code="HANDLER_NOT_FOUND",
                retryable=False,
            )

        try:
            res = handler(clean_args)
            if isinstance(res, ToolResult):
                return res
            return ToolResult(
                ok=True,
                tool_name=name,
                data=res if isinstance(res, dict) else {"result": res},
            )
        except Exception as exc:
            log.exception("Tool '%s' raised an unexpected exception", name)
            return ToolResult(
                ok=False,
                tool_name=name,
                data={},
                stdout="",
                stderr=f"{type(exc).__name__}: {exc}",
                error_code="EXECUTION_EXCEPTION",
                retryable=False,
            )


def build_default_router(*, player=None, say: Optional[Callable[[str], None]] = None) -> ToolRouter:
    """Build a ToolRouter wired to Hexvert's standard tool handlers.
    `player` is the UI and `say` speaks a line; routines use both."""
    from core.qol.gaming_mode import get_system_thermals, run_gaming_mode
    from core.tools.arduino_tool import arduino_compile_and_upload, arduino_list_boards
    from core.vision.screen_capture import capture_active_screen

    router = ToolRouter()
    router.register("arduino_list_boards", lambda _args: arduino_list_boards())
    router.register(
        "arduino_compile_and_upload",
        lambda args: arduino_compile_and_upload(
            sketch_name=args["sketch_name"],
            code=args["code"],
            fqbn=args.get("fqbn"),
            port=args.get("port"),
            upload=bool(args.get("upload", False)),
        ),
    )
    router.register(
        "capture_active_screen",
        lambda args: _handle_capture_screen(include_clipboard=bool(args.get("include_clipboard", True))),
    )
    router.register("get_system_thermals", lambda _args: _handle_thermals(get_system_thermals))
    router.register(
        "run_gaming_mode",
        lambda args: _handle_gaming_mode(run_gaming_mode, dry_run=bool(args.get("dry_run", True))),
    )
    router.register("undo_last_action", lambda _args: _handle_undo_last_action())
    router.register(
        "toggle_cpu_boost",
        lambda args: _handle_cpu_boost(str(args.get("state") or "toggle")),
    )
    from core.tasks.todo_store import (
        add_task as _td_add,
        complete_task as _td_done,
        delete_task as _td_del,
        list_tasks as _td_list,
        snooze_task as _td_snooze,
    )
    router.register(
        "add_task",
        lambda args: ToolResult(True, "add_task", _td_add(
            args["title"],
            due_at=args.get("due_at"),
            priority=str(args.get("priority") or "normal"),
            recurrence=str(args.get("recurrence") or "none"),
            tags=args.get("tags"),
            notes=args.get("notes"),
        )),
    )
    router.register(
        "list_tasks",
        lambda args: ToolResult(True, "list_tasks", {"tasks": _td_list(
            filter=str(args.get("filter") or "active"),
            due_before=args.get("due_before"),
            tag=args.get("tag"),
        )}),
    )
    router.register(
        "complete_task",
        lambda args: (lambda r: ToolResult(bool(r.get("ok")), "complete_task", r, stderr="" if r.get("ok") else str(r.get("error") or "")))(
            _td_done(args["task_id_or_title"])
        ),
    )
    router.register(
        "snooze_task",
        lambda args: (lambda r: ToolResult(bool(r.get("ok")), "snooze_task", r, stderr="" if r.get("ok") else str(r.get("error") or "")))(
            _td_snooze(args["task_id_or_title"], minutes=int(args.get("minutes") or 15))
        ),
    )
    router.register(
        "delete_task",
        lambda args: (lambda r: ToolResult(bool(r.get("ok")), "delete_task", r, stderr="" if r.get("ok") else str(r.get("error") or "")))(
            _td_del(args["task_id_or_title"])
        ),
    )

    def _h_cal_list(args: dict[str, Any]) -> ToolResult:
        from core.comms_bridge import get_comms_bridge
        cb = get_comms_bridge()
        evs = [e.to_dict() for e in cb.list_events(days=int(args.get("days") or 1))]
        return ToolResult(True, "calendar_list", {"events": evs}, stdout=json.dumps(evs, ensure_ascii=False) if evs else "Nothing on the calendar.")

    def _h_cal_add(args: dict[str, Any]) -> ToolResult:
        import datetime as _dt
        from core.comms_bridge import get_comms_bridge
        from core.tasks.todo_store import parse_due
        st = _dt.datetime.fromisoformat(parse_due(args["start_iso"]) or "")
        dur = max(5, int(args.get("duration_minutes") or 60))
        ev = get_comms_bridge().add_local_event(
            str(args["summary"]),
            st,
            st + _dt.timedelta(minutes=dur),
            location=str(args.get("location") or ""),
        )
        clash = [e.summary for e in get_comms_bridge().load_events() if e.uid != ev.uid and e.overlaps(ev)]
        return ToolResult(True, "calendar_add", ev.to_dict(),
                          stdout=f"Added '{ev.summary}' on {ev.start:%A %d %B at %H:%M}."
                                 + (f" It overlaps with: {', '.join(clash)}." if clash else ""))

    def _h_habitat(args: dict[str, Any]) -> ToolResult:
        from core.habitat_iot import get_habitat_bridge
        res = get_habitat_bridge().run_text_command(str(args["command"]), dry_run=bool(args.get("dry_run", False)))
        if res is None:
            return ToolResult(False, "habitat_control", {}, stderr="Could not parse smart home command.", error_code="PARSE_FAILED")
        return ToolResult(res.ok, "habitat_control", {"message": res.message, "dry_run": res.dry_run}, stdout=res.message, stderr="" if res.ok else res.message)

    def _h_vault(args: dict[str, Any]) -> ToolResult:
        from core.vault_sync import get_vault_sync
        vs = get_vault_sync()
        if str(args.get("action")) == "search":
            hits = vs.search_notes(str(args.get("text") or ""), tag=str(args.get("tag") or ""))
            return ToolResult(True, "vault_note", {"results": hits},
                              stdout="\n".join(f"{h['path']}: {h['snippet']}" for h in hits) or "No note matches.")
        if not str(args.get("text") or "").strip():
            return ToolResult(False, "vault_note", {}, stderr="The note has no text.")
        path = vs.append_daily(str(args.get("text") or ""))
        return ToolResult(True, "vault_note", {"path": str(path)}, stdout=f"Appended to {path.name}.")

    def _h_git(args: dict[str, Any]) -> ToolResult:
        from pathlib import Path as _P
        from core.git_copilot import GitCopilot
        rp = str(args.get("repo_path") or "").strip()
        gc = GitCopilot(_P(rp) if rp else None)
        mode = str(args.get("mode") or "status")
        r = gc.status() if mode == "status" else (gc.diff(stat_only=True) if mode == "diff_stat" else gc.recent_log())
        return ToolResult(r.ok, "git_inspect", {"command": r.command, "stdout": r.stdout}, stdout=r.stdout, stderr=r.stderr)

    def _h_notif(args: dict[str, Any]) -> ToolResult:
        from core import notif_watch
        from core.notif_radar import get_notification_radar
        if not notif_watch.listening():
            return ToolResult(False, "notification_digest", {}, stderr=(
                "Hexvert is not collecting notifications. The user can switch it on in Settings, System, units, notes, smart home."
                if notif_watch.supported() else "Reading notifications only works on Linux."))
        msg = get_notification_radar().summarize_missed(mark_read=bool(args.get("mark_read", True)))
        return ToolResult(True, "notification_digest", {"summary": msg}, stdout=msg)

    def _h_trace(_args: dict[str, Any]) -> ToolResult:
        from core.trace_telemetry import get_trace_telemetry
        s = get_trace_telemetry().summary()
        return ToolResult(True, "trace_summary", s, stdout=str(s))

    def _h_hw(_args: dict[str, Any]) -> ToolResult:
        from dataclasses import asdict
        from core.resilience_tuner import detect_hardware_profile
        hp = asdict(detect_hardware_profile())
        return ToolResult(True, "hardware_recommend", hp, stdout=f"{hp['gpu_name']} -> {hp['recommended_model']} ({hp['recommended_quant']})")

    def _h_docs(args: dict[str, Any]) -> ToolResult:
        from core.file_rag import find_in_documents
        return ToolResult(True, "search_documents", {}, stdout=find_in_documents(str(args["query"])))

    def _h_routine(args: dict[str, Any]) -> ToolResult:
        from core import routines
        name, action = str(args.get("name") or ""), args.get("action")
        if action == "list":
            return ToolResult(True, "routine", {}, stdout="\n".join(
                f"{n}: {'; '.join(s)}" for n, s in routines.load().items()) or "There are no routines.")
        if action == "save":
            try:
                return ToolResult(True, "routine", {}, stdout=f"Saved the routine '{routines.save(name, args['steps'])}'.")
            except ValueError as exc:
                return ToolResult(False, "routine", {}, stderr=str(exc))
        if action == "delete":
            ok = routines.delete(name)
            return ToolResult(ok, "routine", {}, stdout=f"Deleted '{name}'." if ok else "",
                              stderr="" if ok else f"There is no routine called '{name}'.")
        return ToolResult(True, "routine", {}, stdout=routines.run(name, player=player, say=say))

    router.register("search_documents", _h_docs)
    router.register("routine", _h_routine)
    router.register("calendar_list", _h_cal_list)
    router.register("calendar_add", _h_cal_add)
    router.register("habitat_control", _h_habitat)
    router.register("vault_note", _h_vault)
    router.register("git_inspect", _h_git)
    router.register("notification_digest", _h_notif)
    router.register("trace_summary", _h_trace)
    router.register("hardware_recommend", _h_hw)
    router.register("list_available_skills", lambda _args: _handle_list_skills())
    router.register(
        "load_skill",
        lambda args: _handle_load_skill(str(args.get("skill_name") or "")),
    )
    router.register(
        "create_skill",
        lambda args: _handle_create_skill(args),
    )
    return router


def _handle_capture_screen(include_clipboard: bool = True) -> ToolResult:
    from core.vision.screen_capture import capture_active_screen

    ctx = capture_active_screen(include_clipboard=include_clipboard)
    return ToolResult(
        ok=True,
        tool_name="capture_active_screen",
        data=ctx.to_dict(),
        stdout=f"Captured screen context via {ctx.source_mode} (window='{ctx.window_title}').",
        stderr="; ".join(ctx.warnings),
        error_code=None,
        retryable=False,
    )


def _handle_thermals(fn: Callable[[], dict[str, Any]]) -> ToolResult:
    report = fn()
    return ToolResult(
        ok=bool(report.get("ok", True)),
        tool_name="get_system_thermals",
        data=report,
        stdout=str(report.get("summary", "")),
        stderr="; ".join(report.get("warnings", [])),
        error_code=report.get("error_code"),
        retryable=False,
    )


def _handle_gaming_mode(fn: Callable[..., dict[str, Any]], dry_run: bool = True) -> ToolResult:
    report = fn(dry_run=dry_run)
    return ToolResult(
        ok=bool(report.get("ok", True)),
        tool_name="run_gaming_mode",
        data=report,
        stdout=str(report.get("summary", "")),
        stderr="; ".join(report.get("errors", [])),
        error_code=report.get("error_code"),
        retryable=False,
    )


def _handle_undo_last_action() -> ToolResult:
    from core.undo.ledger import get_default_ledger

    res = get_default_ledger().undo_last()
    return ToolResult(
        ok=res.ok,
        tool_name="undo_last_action",
        data={
            "entry_id": res.entry_id,
            "action_type": res.action_type,
            "target": res.target,
            "relaunched": list(res.relaunched),
        },
        stdout=res.message,
        stderr="; ".join(res.errors),
        error_code=None if res.ok else "UNDO_FAILED",
        retryable=False,
    )


def _handle_cpu_boost(state: str = "toggle") -> ToolResult:
    from core.qol.cpu_boost import toggle_cpu_boost

    res = toggle_cpu_boost(state)
    return ToolResult(
        ok=bool(res.get("ok")),
        tool_name="toggle_cpu_boost",
        data=res,
        stdout=str(res.get("message") or ""),
        stderr="" if res.get("ok") else str(res.get("message") or ""),
        error_code=None if res.get("ok") else "CPU_BOOST_FAILED",
        retryable=False,
    )


def _handle_list_skills() -> ToolResult:
    from core.skills.runtime import format_skill_list_payload

    payload = format_skill_list_payload()
    lines = [
        f"- {s['name']} [{s['status']}] ({s['source']}): {s['description']}"
        for s in payload.get("skills", [])
    ]
    return ToolResult(
        ok=True,
        tool_name="list_available_skills",
        data=payload,
        stdout="\n".join(lines) or "No skills discovered.",
    )


def _handle_load_skill(skill_name: str) -> ToolResult:
    from core.skills.runtime import load_skill_payload

    payload = load_skill_payload(skill_name)
    ok = bool(payload.get("ok"))
    return ToolResult(
        ok=ok,
        tool_name="load_skill",
        data=payload,
        stdout=str(payload.get("instructions") or "") if ok else "",
        stderr="" if ok else str(payload.get("error") or "Skill unavailable."),
        error_code=None if ok else "SKILL_LOAD_FAILED",
        retryable=False,
    )


def _handle_create_skill(args: dict[str, Any]) -> ToolResult:
    from core.skills.creator import create_skill

    res = create_skill(
        name=str(args.get("name") or ""),
        display_name=str(args.get("display_name") or ""),
        description=str(args.get("description") or ""),
        triggers=list(args.get("triggers") or []),
        instructions=str(args.get("instructions") or ""),
        allowed_tools=list(args.get("allowed_tools") or []),
        platforms=list(args.get("platforms") or ["win32", "linux"]),
    )
    ok = bool(res.get("ok"))
    return ToolResult(
        ok=ok,
        tool_name="create_skill",
        data=res,
        stdout=f"Created skill '{res.get('name')}' at {res.get('path')}." if ok else "",
        stderr="" if ok else str(res.get("error") or "Failed to create skill."),
        error_code=None if ok else "SKILL_CREATE_FAILED",
        retryable=False,
    )


__all__ = ["ToolHandler", "ToolResult", "ToolRouter", "build_default_router"]
