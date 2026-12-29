"""actions/code_helper.py — Programs of one file: write, change, explain, tidy up, run, and find errors on screen."""
from __future__ import annotations

import re
from pathlib import Path

from actions.file_controller import save_text
from core import confirm, workshop
from core.platform import get_platform_adapter
from core.tool_host import ToolError
from core.user_folders import find_path

ATTEMPTS = 3


def _existing(p: dict) -> Path:
    given = str(p.get("file_path") or "").strip()
    if not given:
        raise ToolError("Give the path of the file.")
    path = Path(given).expanduser()
    path = path if path.is_absolute() and path.is_file() else find_path(given)
    if not path.is_file():
        raise ToolError(f"There is no file {path}. Look for it with file_controller find.")
    return path


def _contents(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ToolError(f"{path.name} cannot be read as text: {exc}") from exc


def _place(p: dict) -> Path:
    """Where a new file goes: the path given, or Hexvert's output folder."""
    from memory.config_manager import get_workspace_output_dir
    suffix = workshop.suffix_for(p.get("language") or "")
    given = str(p.get("output_path") or p.get("file_path") or "").strip()
    if not given:
        words = re.findall(r"[a-z0-9]+", str(p.get("description") or "").lower())
        name = "_".join([w for w in words if w not in ("a", "an", "the", "that", "write", "me", "code", "program", "script")][:4])
        path = Path(get_workspace_output_dir()) / f"{name or 'program'}{suffix}"
        n = 2
        while path.exists():
            path, n = path.with_name(f"{name or 'program'}_{n}{suffix}"), n + 1
        return path
    path = find_path(given) if re.search(r"[/\\~]", given) else Path(get_workspace_output_dir()) / given
    if path.is_dir():
        path = path / f"program{suffix}"
    path = path.with_name(re.sub(r'[<>:"|?*\x00-\x1f]', "_", path.name))
    return path if path.suffix else path.with_suffix(suffix)


def _beginning(code: str) -> str:
    lines = code.splitlines()
    more = f"\n... and {len(lines) - 10} more lines" if len(lines) > 10 else ""
    return "\n".join(lines[:10]) + more


def _check(path: Path, code: str, task: str) -> str:
    """Repair a slip of the pen before the user finds it. Returns a warning, or ''."""
    from core.intent_router import verify_code_syntax
    fine, problem = verify_code_syntax(path)
    if fine:
        return ""
    fixed = workshop.repair(task, {path.name: code}, workshop.Run(False, problem)).get(path.name)
    if fixed:
        save_text(path, fixed)
        fine, problem = verify_code_syntax(path)
    return "" if fine else f"\nWarning: it still has an error: {problem}"


def _write(p: dict) -> str:
    given, task = str(p.get("code") or ""), str(p.get("description") or "").strip()
    if not given.strip() and not task:
        raise ToolError("Say what the code should do.")
    path = _place(p)
    code = workshop.only_code(given) if given.strip() else workshop.write_code(task, p.get("language") or "python")
    said = save_text(path, code)
    warning = "" if given.strip() else _check(path, code, task)
    return f"{said}{warning}\nIt begins:\n{_beginning(code)}"


def _edit(p: dict) -> str:
    path, change = _existing(p), str(p.get("description") or p.get("instruction") or "").strip()
    if not change:
        raise ToolError("Say what to change in the file.")
    before = _contents(path)
    after = workshop.change_code(before, change, path.name)
    if after.strip() == before.strip():
        raise ToolError(f"Nothing in {path.name} had to change for that.")
    said = save_text(path, after)
    return f"{said}{_check(path, after, change)}\nIt begins:\n{_beginning(after)}"


def _given_code(p: dict) -> str:
    code = str(p.get("code") or "")
    return code if code.strip() else _contents(_existing(p))


def _explain(p: dict) -> str:
    question = str(p.get("description") or "").strip()
    return workshop.ask("Explain in three to six plain sentences what this code does and how. "
                        + (f"Answer this about it: {question}\n" if question else "") + f"\n{_given_code(p)[:60_000]}")


def _optimize(p: dict) -> str:
    before = _given_code(p)
    wish = str(p.get("description") or "").strip()
    after = workshop.change_code(before, "make it faster where that matters and easier to read, and remove what is not used. "
                                 f"What it does must stay the same. {wish}")
    path = _existing(p) if p.get("file_path") else _place(p)
    said = save_text(path, after)
    return (f"{said}{_check(path, after, 'the same as before, but faster and clearer')}\n"
            f"It had {len(before.splitlines())} lines and now has {len(after.splitlines())}.")


def _report(result: workshop.Run) -> str:
    return "\n".join(filter(None, (result.note, f"Output:\n{result.output[-3000:]}" if result.output else "It printed nothing.")))


def _run_file(path: Path, arguments, seconds: float) -> str:
    result = workshop.run(workshop.command_for(path, arguments or ()), path.parent, seconds)
    if not result.ok:
        raise ToolError(f"{path.name} failed. {_report(result)}")
    return f"Ran {path.name}. {_report(result)}"


def _build(p: dict, seconds: float, player=None) -> str:
    def tell(text: str) -> None:
        if player:
            player.write_log(f"[code] {text}")
    task, path = str(p["description"]).strip(), _place(p)
    tell(f"Writing {path.name}")
    files = {path.name: workshop.write_code(task, p.get("language") or "python")}
    save_text(path, files[path.name])
    save = lambda _name, body: save_text(path, body)
    result, tries = workshop.try_until_it_works(
        task, files, save, lambda: workshop.run(workshop.command_for(path, p.get("args") or ()), path.parent, seconds), ATTEMPTS, tell)
    if not result.ok:
        raise ToolError(f"{path} is written, but it still does not work after {tries} tries. {_report(result)}")
    return f"{path} is written and works. {_report(result)}"


def _screen(p: dict) -> str:
    """Look at the error on the screen; correct the file it belongs to, if that is given."""
    from core.ai_router import import_google_genai
    try:
        picture, kind = get_platform_adapter().capture_screen("full")
    except Exception as exc:
        raise ToolError(f"The screen could not be captured: {exc}") from exc
    path = _existing(p) if p.get("file_path") else None
    code = _contents(path) if path else ""
    image = import_google_genai()[1].Part.from_bytes(data=picture, mime_type=kind)
    said = workshop.ask(f"This is the user's screen. {p.get('description') or 'What is going wrong here, and how is it fixed?'}\n"
                        "Quote the error, name its cause and give the fix, in a few plain sentences."
                        + (f"\nThe file it belongs to, {path.name}:\n{code[:60_000]}" if path else ""), image)
    if path:
        fixed = workshop.change_code(code, f"correct this problem: {said}", path.name)
        if fixed.strip() != code.strip():
            said += f"\n{save_text(path, fixed)}"
    return said


_DO = {"write": _write, "edit": _edit, "explain": _explain, "optimize": _optimize, "screen_debug": _screen}


def _what_is_meant(p: dict) -> str:
    """For 'auto': decided by what was handed over, and by the model only if that leaves a choice."""
    has_file, has_code = bool(p.get("file_path")), bool(p.get("code"))
    task = str(p.get("description") or "").strip()
    if not task:
        return "explain" if has_file or has_code else "write"
    answer = workshop.ask(
        f"A user of a coding tool asks: {task}\nThey {'name a file' if has_file else 'paste code' if has_code else 'give no file'}. "
        "Which one fits? write (new code), edit (change the file), explain, run (start the file), build (write new code and get it "
        "to run), optimize (improve existing code), screen_debug (an error on their screen). Answer with that one word.").lower()
    found = re.search(r"write|edit|explain|run|build|optimize|screen_debug", answer)
    return found[0] if found else "edit" if has_file else "write"


def code_helper(parameters: dict, player=None) -> str:
    p = parameters
    action = str(p.get("action") or "auto").strip().lower()
    if action == "auto":
        action = _what_is_meant(p)
    seconds = max(5.0, min(float(p.get("timeout") or 30), 600.0))
    if player and action in _DO:
        player.write_log(f"[code] {action.replace('_', ' ')}")
    if action in _DO:
        return _DO[action](p)
    if action == "run":
        path = _existing(p)
        return confirm.request("code_run", f"Run {path.name}", f"{path}\nArguments: {p.get('args') or 'none'}",
                               lambda: _run_file(path, p.get("args"), seconds))
    if action == "build":
        if not str(p.get("description") or "").strip():
            raise ToolError("Say what the program should do.")
        return confirm.request("code_build", "Write a program and run it",
                               f"{p['description']}\n\nHexvert will run the code it writes on this computer.",
                               lambda: _build(p, seconds, player))
    raise ToolError(f"There is no action '{action}'. Choose one of: {', '.join(_DO)}, run, build.")


TOOL = {
    "name": "code_helper",
    "description": "Programs of one file: write, edit, explain, optimize, run, build (write it and get it to run), or "
                   "screen_debug (an error on the user's screen). For several files use dev_agent.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": [*_DO, "run", "build", "auto"]},
            "description": {"type": "STRING", "description": "What the code should do, or what to change"},
            "language": {"type": "STRING", "description": "Python if left out"},
            "output_path": {"type": "STRING", "description": "Where to save a new file, if the user says"},
            "file_path": {"type": "STRING", "description": "The existing file"},
            "code": {"type": "STRING", "description": "Code to save or explain, if there is no file"},
            "args": {"type": "STRING", "description": "Arguments for run and build"},
            "timeout": {"type": "INTEGER", "description": "Seconds it may run, 30 if left out"},
        },
        "required": ["action"],
    },
    "handler": code_helper,
}
