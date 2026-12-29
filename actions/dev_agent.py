"""actions/dev_agent.py — Programs of several files: write them, install what they need, and get them to run."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

from core import confirm, workshop
from core.tool_host import ToolError
from core.user_folders import folder

ATTEMPTS = 5


def _new_folder(name: str) -> Path:
    base = folder("desktop") / "HexvertProjects"
    plain = re.sub(r"[^\w-]+", "_", name).strip("_") or "project"
    path, n = base / plain, 2
    while path.exists() and any(path.iterdir()):        # never write over an earlier project
        path, n = base / f"{plain}_{n}", n + 1
    path.mkdir(parents=True, exist_ok=True)
    return path


def _show_in_editor(path: Path) -> bool:
    editor = shutil.which("code") or shutil.which("codium")
    if not editor:
        return False
    hidden = {"creationflags": 0x08000000} if sys.platform == "win32" else {"start_new_session": True}
    try:
        subprocess.Popen([editor, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden)
    except OSError:
        return False
    return True


def _start_page(path: Path) -> workshop.Run:
    return workshop.Run(True, "", f"Open {path.name} in a browser to use it.")


def _build(task: str, language: str, name: str, seconds: float, player=None) -> str:
    def tell(text: str) -> None:
        if player:
            player.write_log(f"[project] {text}")

    tell("Writing the files")
    suggested, files = workshop.write_project(task, language)
    place = _new_folder(name or suggested)

    def save(path: str, body: str) -> None:
        target = place / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
        if target.name in ("requirements.txt", "package.json"):
            tell("Installing what it needs")
            problems[target.name] = workshop.install_needs(place)

    problems: dict[str, str] = {}
    for path, body in files.items():
        save(path, body)
    tell(f"{len(files)} files are in {place}")
    _show_in_editor(place)

    first = place / next(iter(files))
    startable = workshop.LANGUAGES.get(first.suffix.lower(), ("", ()))[1]

    def start() -> workshop.Run:
        missing = "; ".join(filter(None, problems.values()))
        if missing:
            return workshop.Run(False, missing, "What the project needs could not be installed.")
        if first.suffix.lower() == ".html":
            return _start_page(first)
        return workshop.run(workshop.command_for(first), place, seconds)

    listing = ", ".join(files)
    if not startable and first.suffix.lower() != ".html":
        return f"The project is in {place} ({listing}). It has to be compiled before it can run, so it was not tried out."
    result, tries = workshop.try_until_it_works(task, files, save, start, ATTEMPTS, tell)
    details = "\n".join(filter(None, (result.note, f"Output:\n{result.output[-2000:]}" if result.output else "")))
    if not result.ok:
        raise ToolError(f"The project is in {place}, but it still does not work after {tries} tries. {details}")
    return f"The project works and is in {place} ({listing}). {details}"


def dev_agent(parameters: dict, player=None) -> str:
    p = parameters
    task = str(p.get("description") or "").strip()
    if not task:
        raise ToolError("Say what the project should do.")
    seconds = max(5.0, min(float(p.get("timeout") or 30), 600.0))
    return confirm.request(
        "dev_agent", "Build a project and run its code",
        f"{task}\n\nHexvert will write the files, install the packages it needs, and run the result on this computer.",
        lambda: _build(task, str(p.get("language") or "python").strip(), str(p.get("project_name") or "").strip(), seconds, player))


TOOL = {
    "name": "dev_agent",
    "description": "Builds a whole program of several files: writes them, installs what it needs, runs it and repairs errors. "
                   "For one file use code_helper.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "description": {"type": "STRING", "description": "Everything the program should do"},
            "language": {"type": "STRING", "description": "Python if left out"},
            "project_name": {"type": "STRING"},
            "timeout": {"type": "INTEGER", "description": "Seconds a trial run may take, 30 if left out"},
        },
        "required": ["description"],
    },
    "handler": dev_agent,
}
