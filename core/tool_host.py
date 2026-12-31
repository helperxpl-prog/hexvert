"""
core/tool_host.py — Finds the assistant's tools and runs them.

A tool is a Python file in `actions/` (part of the app) or `plugins/` (added by
the user). An action file has `TOOL`, or a list `TOOLS`:

    TOOL = {"name": "open_app", "description": "...", "parameters": {...}, "handler": open_app}

A plugin file has `PLUGIN` with the same keys but no handler, and a function
`run(parameters)`. Both may also take `player` (the window) and `session_memory`,
and an action may take `speak`.

A tool answers with a sentence. If it could not do the job it raises
`ToolError` with the reason, so the model is told plainly that nothing happened.
"""
from __future__ import annotations

import importlib
import importlib.util
import inspect
import json
import logging
import pkgutil
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

log = logging.getLogger("hexvert.tools")

DONE, FAILED, WAITING = "done", "failed", "waiting_for_user"

_IDENTIFIER = re.compile(r"[A-Za-z_]\w{0,63}", re.ASCII)
PENDING = "[CONFIRMATION_PENDING]"
# Older plugins return their errors as ordinary text.
_SOUNDS_FAILED = re.compile(
    r"^\W*(?:ERR(?:OR)?\b|failed\b|could ?n[o']t\b|cannot\b|can't\b|unable to\b|unknown (?:action|tool|command)\b"
    r"|tool '[^']*' failed|no such\b|invalid\b|missing\b)|\b(?:action|operation|command|request) failed\b|\bfailed: ", re.I)

_NON_BLOCKING_CHOICES = {"behavior": {"BLOCKING", "NON_BLOCKING"},
                         "scheduling": {"WHEN_IDLE", "SILENT", "INTERRUPT"}}


class ToolError(Exception):
    """The tool could not do what was asked. The message says why, for the model."""


_NEXT = {
    FAILED: "This has not happened. If the reason may have passed, call the tool again now, before you answer. If "
            "something else can do it, use that. Otherwise tell the user what did not work.",
    WAITING: "This has not happened yet. Say out loud now, in one sentence, what the user needs to answer or confirm, as the result says.",
}


@dataclass
class Outcome:
    status: str
    text: str

    @property
    def ok(self) -> bool:
        return self.status != FAILED

    @property
    def next_step(self) -> str:
        """What the model should do about a result that is not simply done."""
        return _NEXT.get(self.status, "")

    def for_model(self) -> dict:
        answer = {"status": self.status, "result": self.text}
        if self.next_step:
            answer["next"] = self.next_step
        return answer


def judge(text: Any) -> Outcome:
    """Work out from a tool's plain answer whether the job got done."""
    said = "" if text is None else str(text)
    if PENDING in said:
        return Outcome(WAITING, said)
    if said.lstrip().startswith("{") and '"ok"' in said:
        # Some tools answer with a record, and "Typing stopped" was taken for done
        try:
            record = json.loads(said)
        except ValueError:
            record = None
        if isinstance(record, dict) and record.get("ok") is False:
            why = str(record.get("message") or record.get("error") or "It did not work.")
            if record.get("chars_typed"):
                why += f" {record['chars_typed']} of {record.get('total_chars')} characters are in {record.get('target_app') or 'the program'}."
            return Outcome(FAILED, " ".join(p for p in (why, str(record.get("setup_hint") or "")) if p))
    first_line = said.strip().split("\n", 1)[0][:300]
    return Outcome(FAILED if _SOUNDS_FAILED.search(first_line) else DONE, said or "Done.")


def worked(result: Any) -> str:
    """What a platform action said, or ToolError if it did not work."""
    if not result.ok:
        raise ToolError(result.message or "That did not work.")
    return result.message or "Done."


def clean_schema(node: Any) -> Any:
    """Gemini refuses a list parameter that does not say what the list holds."""
    if isinstance(node, list):
        return [clean_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    fixed = {key: clean_schema(value) for key, value in node.items()}
    if str(fixed.get("type", "")).upper() == "ARRAY":
        fixed.setdefault("items", {"type": "STRING"})
    return fixed


@dataclass
class Tool:
    name: str
    file: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: {"type": "OBJECT", "properties": {}})
    call: Optional[Callable] = None
    accepts: frozenset = frozenset()
    behavior: Optional[str] = None
    scheduling: Optional[str] = None
    settings: Optional[dict] = None
    problem: str = ""

    def declaration(self) -> dict:
        d = {"name": self.name, "description": self.description, "parameters": self.parameters}
        if self.behavior:
            d["behavior"] = self.behavior
        return d

    def missing(self, given: dict) -> list[str]:
        return [k for k in self.parameters.get("required") or [] if given.get(k) in (None, "", [])]


def _accepted_extras(fn: Callable) -> frozenset:
    params = inspect.signature(fn).parameters.values()
    extras = {"player", "speak", "response", "session_memory"}
    if any(p.kind is p.VAR_KEYWORD for p in params):
        return frozenset(extras)
    return frozenset(extras & {p.name for p in params})


def read_tool(spec: Any, call: Optional[Callable], file: str, fallback: str) -> Tool:
    """Turn a TOOL or PLUGIN dict into a Tool; `problem` says what is wrong with it."""
    if not isinstance(spec, dict):
        return Tool(fallback, file, problem="The tool description must be a dict.")
    name = spec.get("name")
    if not (isinstance(name, str) and _IDENTIFIER.fullmatch(name)):
        return Tool(str(name or fallback), file, problem="'name' must be letters, digits and underscores.")
    about, params = spec.get("description"), spec.get("parameters") or {"type": "OBJECT", "properties": {}}
    if not (isinstance(about, str) and about.strip()):
        return Tool(name, file, problem="'description' is empty.")
    if not (isinstance(params, dict) and params.get("type") == "OBJECT"):
        return Tool(name, file, problem="'parameters' must be a dict whose type is OBJECT.")
    if not callable(call):
        return Tool(name, file, problem="There is no function to run.")
    extra = {}
    for key, allowed in _NON_BLOCKING_CHOICES.items():
        value = str(spec.get(key) or "").strip().upper()
        extra[key] = value if value in allowed else None
    return Tool(name, file, about.strip(), clean_schema(params), call, _accepted_extras(call), **extra)


class ToolSet:
    """The tools from one folder."""

    def __init__(self, tools: Iterable[Tool], *, is_enabled: Callable[[str], bool] = lambda _name: True) -> None:
        self.everything = list(tools)
        self._ready = {t.name: t for t in self.everything if not t.problem}
        self._is_enabled = is_enabled

    def __len__(self) -> int:
        return len(self._ready)

    def has(self, name: str) -> bool:
        return name in self._ready

    def usable(self, name: str) -> bool:
        return name in self._ready and self._is_enabled(name)

    def names(self) -> set[str]:
        return set(self._ready)

    def declarations(self) -> list[dict]:
        return [t.declaration() for t in self._ready.values() if self._is_enabled(t.name)]

    def scheduling(self, name: str) -> Optional[str]:
        return self._ready[name].scheduling if name in self._ready else None

    def run(self, name: str, parameters: Optional[dict] = None, **context: Any) -> Outcome:
        tool, given = self._ready.get(name), dict(parameters or {})
        if tool is None:
            return Outcome(FAILED, f"There is no tool called {name}.")
        if not self._is_enabled(name):
            return Outcome(FAILED, f"The user has switched the {name} plugin off.")
        lacking = tool.missing(given)
        if lacking:
            fields = tool.parameters["properties"]
            about = "; ".join(f"{k} ({fields.get(k, {}).get('description') or 'required'})" for k in lacking)
            return Outcome(FAILED, f"Nothing was done: {name} also needs {about}. Call it again with that.")
        started = time.monotonic()
        try:
            outcome = judge(tool.call(given, **{k: context.get(k) for k in tool.accepts}))
        except ToolError as exc:
            outcome = Outcome(FAILED, str(exc))
        except Exception as exc:
            log.exception("%s broke", name)
            outcome = Outcome(FAILED, f"{name} hit an error and may not have finished: {type(exc).__name__}: {exc}")
        log.info("%s %s %s in %.1fs", name, given.get("action") or "", outcome.status, time.monotonic() - started)
        return outcome

    # ── For the settings window ──

    def overview(self) -> list[dict]:
        return [{"name": t.name, "description": t.description, "file": t.file, "valid": not t.problem,
                 "error": t.problem, "enabled": not t.problem and self._is_enabled(t.name)}
                for t in self.everything]

    def settings_forms(self) -> list[dict]:
        """One form per namespace; plugins that work together may share one."""
        from memory.config_manager import get_plugin_config
        forms: dict[str, dict] = {}
        for tool in self._ready.values():
            if not tool.settings or not self._is_enabled(tool.name):
                continue
            space = tool.settings.get("namespace") or tool.name
            if space not in forms:
                forms[space] = {"plugin": tool.name, "namespace": space,
                                "title": tool.settings.get("title") or tool.name,
                                "fields": tool.settings["fields"], "values": get_plugin_config(space),
                                "action": tool.settings.get("action")}
        return list(forms.values())


# ── Finding the files ────────────────────────────────────────────────────────

def _module_files(package: str, folder: Path) -> dict[str, Optional[Path]]:
    """Module name -> its file, or None for one that is built into the program."""
    found: dict[str, Optional[Path]] = {}
    if folder.is_dir():
        found = {f"{package}.{p.stem}": p for p in sorted(folder.glob("*.py")) if not p.name.startswith("_")}
    if getattr(sys, "frozen", False) or not found:
        try:
            for item in pkgutil.iter_modules(importlib.import_module(package).__path__):
                if not item.ispkg and not item.name.startswith("_"):
                    found.setdefault(f"{package}.{item.name}", None)
        except ImportError:
            pass
    return found


def _load(module_name: str, path: Optional[Path]):
    if module_name in sys.modules:
        return sys.modules[module_name]
    if path is None:
        return importlib.import_module(module_name)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[module_name]
        raise
    return module


def _why_not_loaded(exc: Exception, file: str) -> str:
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        package, _, rest = exc.name.partition(".")
        if package == "plugins" and rest:
            return f"{file} needs {rest}.py in the same folder. Copy that file there too and restart Hexvert."
        return f"{file} needs a Python package that is not installed: pip install {package}"
    return f"{file} could not be loaded: {exc}"


def _collect(package: str, folder: Path, taken: set[str], read: Callable[[Any, str, str], list[Tool]]) -> list[Tool]:
    tools: list[Tool] = []
    owner: dict[str, str] = {}
    for module_name, path in _module_files(package, folder).items():
        stem = module_name.rpartition(".")[2]
        file = f"{stem}.py"
        try:
            batch = read(_load(module_name, path), file, stem)
        except Exception as exc:
            log.warning("%s", _why_not_loaded(exc, file), exc_info=not isinstance(exc, ModuleNotFoundError))
            batch = [Tool(stem, file, problem=_why_not_loaded(exc, file))]
        for tool in batch:
            if not tool.problem and tool.name in taken:
                tool.problem = f"Hexvert already has a built-in tool called {tool.name}."
            elif not tool.problem and tool.name in owner:
                tool.problem = f"{owner[tool.name]} already has a tool called {tool.name}."
            elif not tool.problem:
                owner[tool.name] = file
            if tool.problem:
                log.warning("Tool %s not used: %s", tool.name, tool.problem)
        tools += batch
    log.info("%s: %d ready, %d not", package, len(owner), len(tools) - len(owner))
    return tools


def load_actions(folder: Path, taken: Iterable[str] = ()) -> ToolSet:
    def read(module, file: str, stem: str) -> list[Tool]:
        specs = getattr(module, "TOOLS", None) or [s for s in [getattr(module, "TOOL", None)] if s is not None]
        return [read_tool(s, s.get("handler") if isinstance(s, dict) else None, file, stem) for s in specs]

    return ToolSet(_collect("actions", folder, set(taken), read))


def load_plugins(folder: Path, taken: Iterable[str] = (), notify: Callable[[str], None] = lambda _t: None) -> ToolSet:
    from memory.config_manager import get_plugin_enabled

    def read(module, file: str, stem: str) -> list[Tool]:
        spec = getattr(module, "PLUGIN", None)
        if spec is None:
            return [Tool(stem, file, problem="The file has no PLUGIN description.")]
        tool = read_tool(spec, getattr(module, "run", None), file, stem)
        form = getattr(module, "PLUGIN_SETTINGS", None)
        if isinstance(form, dict) and isinstance(form.get("fields"), list):
            tool.settings = form
        return [tool]

    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    tools = ToolSet(_collect("plugins", folder, set(taken), read), is_enabled=get_plugin_enabled)
    broken = [t.file for t in tools.everything if t.problem]
    if broken:
        notify(f"{len(broken)} plugin(s) could not be used: {', '.join(broken)}. Settings, Plugins says why.")
    return tools
