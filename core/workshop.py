"""
core/workshop.py — Writing programs with the language model, running them, and repairing them.

Used by code_helper (one file) and dev_agent (a folder of files). Whether a
program works is decided by its exit code, never by words in its output.
"""
from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Optional, Sequence

from core import gemini
from core.tool_host import ToolError

log = logging.getLogger("hexvert.workshop")

WRITE_SECONDS = 120             # a long file takes the model a while

# suffix -> (names people use, how to start it)
LANGUAGES = {
    ".py": ("python py", ("python",)), ".js": ("javascript js node", ("node",)),
    ".ts": ("typescript ts", ("npx", "--yes", "tsx")), ".sh": ("bash shell sh", ("bash",)),
    ".ps1": ("powershell ps1", ("powershell", "-ExecutionPolicy", "Bypass", "-File")), ".rb": ("ruby rb", ("ruby",)),
    ".php": ("php", ("php",)), ".go": ("go golang", ("go", "run")), ".lua": ("lua", ("lua",)),
    ".html": ("html", ()), ".css": ("css", ()), ".sql": ("sql", ()), ".json": ("json", ()), ".java": ("java", ("java",)),
    ".cpp": ("cpp c++", ()), ".c": ("c", ()), ".rs": ("rust rs", ()), ".cs": ("c# csharp", ()), ".kt": ("kotlin", ()),
}


def suffix_for(language: str) -> str:
    wanted = (language or "python").strip().lower()
    return next((suffix for suffix, (names, _) in LANGUAGES.items() if wanted in names.split()), ".txt")


# ── Asking the model ─────────────────────────────────────────────────────────

def ask(request: str, *more: object) -> str:
    """One question to the stronger model. `more` can hold pictures."""
    answer = gemini.text([request, *more] if more else request, tier=gemini.SMART, timeout_ms=WRITE_SECONDS * 1000)
    if not answer:
        raise ToolError("The language model gave no answer; its limit may be used up for a minute. Nothing was changed.")
    return answer


def only_code(answer: str) -> str:
    """The code without the Markdown frame a model likes to put around it."""
    framed = re.search(r"^```[^\n]*\n(.*?)^```\s*$", answer, re.S | re.M)
    return (framed[1] if framed else answer).strip("\n") + "\n"


_CODE_ONLY = "Answer with the complete file and nothing else: no introduction, no Markdown."


def write_code(task: str, language: str) -> str:
    return only_code(ask(
        f"Write one {language} file that does the following.\n\n{task}\n\n"
        "It must work as it is: no gaps left to fill in, sensible messages when something goes wrong, short comments where "
        f"the reason is not obvious. Prefer what comes with the language over extra packages.\n{_CODE_ONLY}"))


def change_code(code: str, change: str, name: str = "the file") -> str:
    return only_code(ask(f"Here is {name}:\n\n{code}\n\nChange this about it: {change}\n"
                         f"Leave everything else exactly as it is. {_CODE_ONLY}"))


def write_project(task: str, language: str) -> tuple[str, dict[str, str]]:
    """(folder name, {path: contents}) for a program of several files."""
    answer = ask(
        f"Write a complete, small {language} project that does the following.\n\n{task}\n\n"
        "Use as few files as make sense. Files are found from the project folder, which is also where it is started. "
        "List packages that are not part of the language in requirements.txt (Python) or package.json (JavaScript).\n"
        "Answer in exactly this form, and add nothing else:\n"
        "NAME: short_name\nSTART: the file that starts the program\n"
        "=== path/of/first_file\nits complete contents\n=== path/of/second_file\nits complete contents")
    head, *parts = re.split(r"^=== *", answer, flags=re.M)
    files: dict[str, str] = {}
    for part in parts:
        path, _, body = part.partition("\n")
        files[_inside(path.strip(" `="))] = only_code(body)
    if not files:
        raise ToolError("The language model did not return a usable project. Try again, or describe it in more detail.")
    name = re.search(r"^NAME:\s*(.+)$", head, re.M)
    start = re.search(r"^START:\s*(.+)$", head, re.M)
    first = _inside(start[1].strip(" `")) if start else ""
    if first in files:                                  # the starting file goes first
        files = {first: files.pop(first), **files}
    return (name[1].strip() if name else "project"), files


def _inside(path: str) -> str:
    """A path from the model, held inside the project folder."""
    parts = [p for p in PurePosixPath(path.replace("\\", "/")).parts if p not in ("/", ".", "..") and ":" not in p]
    if not parts:
        raise ToolError("The language model named a file that cannot be written. Nothing was built.")
    return "/".join(parts)


# ── Running ──────────────────────────────────────────────────────────────────

@dataclass
class Run:
    ok: bool
    output: str
    note: str = ""


def _python() -> str:
    """In the packaged app sys.executable is Hexvert itself, not Python."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    found = shutil.which("python3") or shutil.which("python") or shutil.which("py")
    if not found:
        raise ToolError("Python is not installed on this computer, so the program cannot be started.")
    return found


def _words(line: str) -> list[str]:
    """Split "'a b' c" into its arguments. On Windows a backslash belongs to a path and escapes nothing."""
    parts = shlex.shlex(line, posix=True, punctuation_chars=False)
    parts.whitespace_split, parts.commenters = True, ""
    if sys.platform == "win32":
        parts.escape = ""
    return list(parts)


def command_for(path: Path, arguments: str | Sequence[str] = ()) -> list[str]:
    """How to start this file, using the project's own packages if it has any."""
    start = LANGUAGES.get(path.suffix.lower(), ("", ()))[1]
    if not start:
        raise ToolError(f"A {path.suffix or 'plain'} file cannot be started directly.")
    if start == ("python",):
        own = path.parent / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        start = (str(own) if own.exists() else _python(),)
    elif not shutil.which(start[0]):
        raise ToolError(f"{start[0]} is needed to run {path.name}, and it is not installed.")
    if isinstance(arguments, str):
        arguments = _words(arguments)
    return [*start, str(path), *map(str, arguments)]


def run(command: Sequence[str], folder: Path, seconds: float) -> Run:
    """Run it without a keyboard. Still running at the end is fine: that is what windows and servers do."""
    quiet = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(list(command), cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=seconds, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, **quiet)
    except subprocess.TimeoutExpired as exc:
        said = (exc.stdout or b"").decode("utf-8", "replace").strip()
        return Run("Traceback (most recent call last)" not in said, said,
                   f"It was still running after {seconds:.0f} seconds and was stopped, which is normal for a window or a server.")
    except OSError as exc:
        return Run(False, str(exc))
    said = done.stdout.decode("utf-8", "replace").strip()
    if done.returncode and "EOFError" in said[-300:]:
        return Run(True, said, "It asks for keyboard input, so the user has to start it in a terminal.")
    return Run(done.returncode == 0, said, "" if done.returncode == 0 else f"It ended with error code {done.returncode}.")


def install_needs(folder: Path) -> str:
    """Install what the project lists, into the project folder. Returns what went wrong, or ''."""
    if (folder / "requirements.txt").is_file() and (folder / "requirements.txt").read_text(encoding="utf-8").strip():
        made = run([_python(), "-m", "venv", ".venv"], folder, 120)
        inside = folder / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        if not made.ok or not inside.exists():
            return f"no place for packages could be made: {made.output[-300:]}"
        result = run([str(inside), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", "requirements.txt"],
                     folder, 300)
    elif (folder / "package.json").is_file() and '"dependencies"' in (folder / "package.json").read_text(encoding="utf-8"):
        npm = shutil.which("npm")
        if not npm:
            return "npm is not installed"
        result = run([npm, "install", "--no-fund", "--no-audit", "--loglevel=error"], folder, 300)
    else:
        return ""
    return "" if result.ok and not result.note else result.output[-500:] or result.note


# ── Trying until it works ────────────────────────────────────────────────────

def repair(task: str, files: dict[str, str], result: Run) -> dict[str, str]:
    """The files that have to change so that the error in `result` goes away."""
    listing = "\n".join(f"=== {path}\n{body}" for path, body in files.items())
    answer = ask(
        f"This program should do the following: {task}\n\n{listing}\n\n"
        f"Starting it gave this error:\n{result.note}\n{result.output[-3000:]}\n\n"
        "Find the cause and correct it. Answer only with the files that change, each one complete, in this form:\n"
        "=== path/of/file\nits complete contents")
    parts = re.split(r"^=== *", answer, flags=re.M)[1:]
    if not parts and len(files) == 1:
        return {next(iter(files)): only_code(answer)}
    changed = {}
    for part in parts:
        path, _, body = part.partition("\n")
        changed[_inside(path.strip(" `="))] = only_code(body)
    return {path: body for path, body in changed.items() if files.get(path) != body}


def try_until_it_works(task: str, files: dict[str, str], save: Callable[[str, str], object], start: Callable[[], Run],
                       attempts: int, tell: Optional[Callable[[str], None]] = None) -> tuple[Run, int]:
    """Run, repair, run again. Returns the last run and how many it took."""
    tell = tell or log.info
    for attempt in range(1, attempts + 1):
        tell(f"Trying it out ({attempt} of {attempts})")
        result = start()
        if result.ok or attempt == attempts:
            return result, attempt
        tell("It does not work yet, looking for the cause")
        changed = repair(task, files, result)
        if not changed:
            return result, attempt
        for path, body in changed.items():
            files[path] = body
            save(path, body)
    raise AssertionError("attempts must be at least 1")
