"""
core/organizer.py — Sorting a folder, such as Downloads.

`plan` only looks. It gives every file a folder by what it is (a bill, something
for school, a photo) and leaves downloads that are still running where they are.
`apply` moves one file after the other. A file that is stuck stays behind with
its reason and the rest goes on. Every move is written down before it is made,
so all of it can be undone, even after Hexvert was closed in the middle.
Nothing is ever deleted or overwritten.
"""
from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

from core.tool_host import ToolError
from core.undo import push_undo
from core.user_folders import allowed, find_path

log = logging.getLogger("hexvert.organizer")

MODES = ("smart", "by_type", "by_date")
READING_SECONDS = 6.0           # for looking into PDF files whose name says nothing

_TYPES = {
    "Documents": "pdf doc docx odt txt md rtf epub",
    "Presentations": "ppt pptx odp key",
    "Spreadsheets": "xls xlsx ods csv tsv",
    "Images": "png jpg jpeg gif webp svg bmp heic heif avif tiff ico",
    "Audio": "mp3 wav flac ogg m4a aac opus wma",
    "Video": "mp4 mkv mov avi webm m4v wmv flv",
    "Code": "py js ts tsx jsx rs go cpp c h java cs sh json yaml yml html css ino xml sql",
    "Archives": "zip tar gz 7z rar zst xz bz2 tgz",
    "Installers": "exe msi msix dmg pkg deb rpm appimage flatpakref apk iso img",
}
_TYPE_OF = {f".{ending}": name for name, endings in _TYPES.items() for ending in endings.split()}
_PAPERS = {"Documents", "Presentations", "Spreadsheets"}

# Words that say what a paper is about. They must stand alone: "bill" is not in "billion".
_ABOUT = {
    "Bills": r"bills?|invoices?|receipts?|payslips?|salary slip|statements?|fee receipt|recharge|rent receipt|tax invoice|gst|challan",
    "Warranties": r"warrant(?:y|ies)|guarantee",
    "School": r"homework|assignments?|syllabus|notes|worksheets?|question papers?|sample papers?|exams?|chapter|ch ?\d{1,2}|unit ?\d{1,2}|lectures?"
              r"|ncert|cbse|icse|jee|neet|physics|chemistry|maths?|mathematics|biology|history|geography|class ?(?:\d{1,2}|[ivx]+)"
              r"|semester|school|college|university|lab report|project report|textbook|tutorial",
    "Tickets": r"tickets?|boarding pass|itinerary|booking|reservation|e ?ticket|irctc|pnr",
    "Resumes": r"resume|cv|curriculum vitae|cover letter",
}
_ABOUT_RE = {name: re.compile(rf"(?<![a-z0-9])(?:{words})(?![a-z])", re.I) for name, words in _ABOUT.items()}
# Inside a paper these words can appear by chance, so only telling ones count, near the top.
_INSIDE = {
    "Bills": re.compile(r"\b(?:tax invoice|invoice (?:no|number|date)|amount (?:due|payable|paid)|bill (?:no|number|date)|total payable|payment receipt)\b", re.I),
    "Warranties": re.compile(r"\bwarranty (?:card|period|certificate)\b", re.I),
    "School": re.compile(r"\b(?:question paper|worksheet|syllabus|assignment (?:no|number)?|maximum marks|max\.? marks|time allowed)\b", re.I),
    "Tickets": re.compile(r"\b(?:boarding pass|pnr|booking (?:id|reference)|e-?ticket)\b", re.I),
}
_SCREENSHOT = re.compile(r"screen ?shot|screen ?capture|bildschirmfoto|^spectacle", re.I)
_CAMERA = re.compile(r"^(?:img|dsc|pxl|dcim|photo|whatsapp image|signal)[ _-]?\d|^\d{8}[ _-]\d{6}", re.I)

_UNFINISHED = {".part", ".crdownload", ".download", ".partial", ".opdownload", ".aria2", ".ytdl", ".filepart", ".!qb", ".!ut", ".bc!", ".tmp"}
_SYSTEM = {"desktop.ini", "thumbs.db"}
_LAUNCHERS = {".desktop", ".lnk", ".url", ".webloc"}        # they belong where the user clicks them


# What people call kinds of files, besides the names of the folders and the endings themselves.
_CALLED = {
    "Images": "image picture pic photo wallpaper", "Audio": "audio music song sound", "Video": "video movie film clip",
    "Archives": "archive compressed", "Installers": "installer app program setup software", "Code": "code script source",
    "Spreadsheets": "spreadsheet sheet table", "Presentations": "presentation slide slideshow", "Documents": "document doc",
}
_KIND_CALLED = {word: kind for kind, called in _CALLED.items() for word in called.split()}
_ENDINGS_CALLED = {"word": {".doc", ".docx"}, "excel": {".xls", ".xlsx"}, "powerpoint": {".ppt", ".pptx"}, "text": {".txt"}, "jpg": {".jpg", ".jpeg"},
                   "jpeg": {".jpg", ".jpeg"}, "python": {".py"}, "zip": {".zip"}}


# ── Looking ──────────────────────────────────────────────────────────────────

def _plain_name(file: Path) -> str:
    return " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[_\-.()\[\]+]+", " ", file.stem)).split())


def _first_page(file: Path) -> str:
    try:
        import pypdf
        reader = pypdf.PdfReader(str(file))
        return (reader.pages[0].extract_text() or "")[:3000] if reader.pages else ""
    except Exception:               # damaged, locked with a password, or a kind nobody can read
        return ""


def group_of(file: Path, *, may_read: bool = False) -> str:
    """The folder a file belongs in, by its name, its kind and, for a PDF, its first page."""
    kind = _TYPE_OF.get(file.suffix.lower(), "Other")
    name = _plain_name(file)
    if kind in _PAPERS or kind == "Images":
        for group, words in _ABOUT_RE.items():
            if words.search(name) and (kind in _PAPERS or group in ("Bills", "Tickets", "Warranties")):
                return group
    if kind == "Images":
        return "Screenshots" if _SCREENSHOT.search(name) else "Photos" if _CAMERA.search(file.stem) else "Images"
    if may_read and file.suffix.lower() == ".pdf":
        text = _first_page(file)
        for group, words in _INSIDE.items():
            if words.search(text):
                return group
    return kind


def _terms(given: Any) -> list[str]:
    """"zip files, *.PDF" and ["zip", ".pdf"] mean the same."""
    parts = given if isinstance(given, (list, tuple)) else re.split(r"[,;]|\band\b|\bor\b", str(given or ""))
    found = (re.sub(r"^(?:the|all|my)\s+|\s+(?:files?|folders?)$", "", str(p).strip().strip("\"'").lower()).strip() for p in parts)
    return [t for t in dict.fromkeys(found) if t and t not in ("file", "files", "everything", "all", "*", "*.*")]


def _fits(file: Path, term: str, until: float = 0) -> bool:
    """Is this one of the "zip", "photos", "School" or "invoice 2026" files?"""
    ending, name = file.suffix.lower(), file.name.lower()
    bare = re.sub(r"^\*?\.", "", term)
    one = bare[:-1] if len(bare) > 3 and bare.endswith("s") else bare
    if bare != term:                                    # ".zip" or "*.zip"
        return name.endswith(f".{bare}") or ("*" in bare and fnmatch.fnmatch(name, term))
    if "*" in term or "?" in term:
        return fnmatch.fnmatch(name, term)
    for word in (bare, one):
        if word in _ENDINGS_CALLED:
            return ending in _ENDINGS_CALLED[word]
        if f".{word}" in _TYPE_OF:
            return ending == f".{word}"
        if word in _KIND_CALLED:
            return _TYPE_OF.get(ending) == _KIND_CALLED[word]
    group = next((g for g in (*_ABOUT, "Screenshots", "Other") if g.lower().rstrip("s") == one or g.lower() == bare), "")
    if group:
        return group_of(file, may_read=time.monotonic() < until) == group
    said = f" {_plain_name(file).lower()} {name} "
    return all(word in said for word in term.split())


def _chosen(files: list[Path], only: list[str], without: list[str], days: float, older: float) -> list[Path]:
    """The files that the user meant. A word that fits no file is told, and never widens the choice."""
    until = time.monotonic() + READING_SECONDS
    fitting = {term: {f for f in files if _fits(f, term, until)} for term in (*only, *without)}
    for words, label in ((only, "only"), (without, "except")):
        for term in words:
            if not fitting[term]:
                raise ToolError(f"Nothing was planned: no file there fits '{term}' ({label}). Look with file_controller what there is, or ask the user.")
    now = time.time()
    return [f for f in files if (not only or any(f in fitting[t] for t in only)) and not any(f in fitting[t] for t in without)
            and (not days or now - f.lstat().st_mtime <= days * 86400) and (not older or now - f.lstat().st_mtime >= older * 86400)]


def _why_left(file: Path, names: set[str]) -> str:
    """Why a file must stay where it is, or ''."""
    low = file.name.lower()
    if file.suffix.lower() in _UNFINISHED or any(f"{low}{ending}" in names for ending in _UNFINISHED):
        return "still downloading"              # Firefox keeps an empty file with the final name beside it
    return "a link to another place" if file.is_symlink() else ""


def _same_folder(root: Path, name: str) -> str:
    """"documents" is used when it is already there, instead of a second folder "Documents"."""
    return next((d.name for d in root.iterdir() if d.is_dir() and d.name.lower() == name.lower()), name)


def _mark(file: Path) -> list[int]:
    info = file.stat()
    return [info.st_size, info.st_mtime_ns]


_NOT_THESE = ("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/var", "/opt", "/sys", "/proc", "/dev", "/System", "/Library", "/Applications")


def _sortable(root: Path) -> None:
    """A disk or a stick may be sorted too, but not the system, nor the home folder itself."""
    system = [Path(p) for p in _NOT_THESE] + [Path(os.environ[v]) for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(v)]
    temporary = Path(tempfile.gettempdir()).resolve()       # on a Mac it lies in /var
    if root == Path(root.anchor) or root == Path.home().resolve() or (
            temporary not in root.parents and any(place.resolve() in (root, *root.parents) for place in system)):
        raise ToolError(f"{root} holds files that programs need in their place, so Hexvert does not sort it. Choose a folder in it, such as Downloads.")


def plan(folder: str | Path, mode: str = "smart", operations: Optional[Iterable[dict]] = None, *, only: Any = None, without: Any = None,
         days: float = 0, older: float = 0, into: str = "") -> dict[str, Any]:
    """What would be moved where. Changes nothing. `only`, `without`, `days` and `older` limit it; `into` is one folder for all of them."""
    root = (folder if isinstance(folder, Path) else find_path(folder)).resolve()
    if not root.is_dir():
        raise ToolError(f"There is no folder {root}.")
    _sortable(root)
    mode = str(mode or "smart").strip().lower()
    if mode not in MODES:
        mode = "smart"
    moves: list[dict] = []
    left: list[dict] = []

    def add(file: Path, goal: Path) -> None:
        try:
            moves.append({"src": str(file), "dst": str(goal), "mark": _mark(file)})
        except OSError as exc:
            left.append({"name": file.name, "why": exc.strerror or "it cannot be read"})

    if operations:
        for one in operations:
            source, goal = (str(one.get(a) or one.get(b) or "").strip() for a, b in (("src", "source"), ("dst", "destination")))
            if not source or not goal:
                continue
            file, to_folder = root / Path(source).expanduser(), goal.endswith(("/", "\\"))
            goal_path = root / Path(goal).expanduser()
            if to_folder or goal_path.is_dir():
                goal_path = goal_path / file.name
            file, goal_path = (Path(os.path.normpath(p)) for p in (file, goal_path))
            for path in (file, goal_path):
                if root not in path.parents:
                    allowed(path)
            why = _why_left(file, {f.name.lower() for f in file.parent.iterdir()}) if file.is_file() else "not there" if not file.exists() else "a folder"
            if why:
                left.append({"name": source, "why": why})
            elif file.absolute() != goal_path.absolute():
                add(file, goal_path)
        mode = "custom"
    else:
        files = sorted((f for f in root.iterdir() if f.is_file() or f.is_symlink()), key=lambda f: f.name.lower())
        names = {f.name.lower() for f in files}
        files = [f for f in files if not f.name.startswith((".", "~$")) and f.name.lower() not in _SYSTEM and f.suffix.lower() not in _LAUNCHERS]
        only, without = _terms(only), _terms(without)
        files = _chosen(files, only, without, days, older)
        one_place = Path(os.path.normpath(root / Path(into).expanduser())) if into else None
        if one_place and one_place != root and root not in one_place.parents:
            allowed(one_place)
        stop = time.monotonic() + READING_SECONDS
        for file in files:
            why = _why_left(file, names)
            if why:
                left.append({"name": file.name, "why": why})
                continue
            if one_place:
                if one_place != root:
                    add(file, (root / _same_folder(root, one_place.name) if one_place.parent == root else one_place) / file.name)
                continue
            try:
                if mode == "by_date":
                    group = f"{datetime.fromtimestamp(file.stat().st_mtime):%Y-%m}"
                elif mode == "by_type":
                    group = _TYPE_OF.get(file.suffix.lower(), "Other")
                else:
                    group = group_of(file, may_read=time.monotonic() < stop)
            except OSError as exc:
                left.append({"name": file.name, "why": exc.strerror or "it cannot be read"})
                continue
            add(file, root / _same_folder(root, group) / file.name)
    limits = [] if operations else [text for text in (", ".join(only), without and f"without {', '.join(without)}", days and f"from the last {days:g} days",
                                                     older and f"older than {older:g} days") if text]
    made = {"ok": True, "folder": str(root), "mode": mode, "limits": "; ".join(limits), "count": len(moves), "moves": moves, "left": left}
    return {**made, "preview": describe(made)}


def _place(root: Path, goal: Path) -> str:
    parent = goal.parent
    return "the folder itself" if parent == root else parent.relative_to(root).as_posix() if root in parent.parents else str(parent)


def describe(made: dict, files_each: int = 6) -> str:
    """The plan for the user: each folder with what goes into it."""
    root = Path(made["folder"])
    groups: dict[str, list[str]] = {}
    for move in made["moves"]:
        source, goal = Path(move["src"]), Path(move["dst"])
        label = source.name if source.name == goal.name else f"{source.name} as {goal.name}"
        groups.setdefault(_place(root, goal), []).append(label)
    lines = []
    for place, names in sorted(groups.items(), key=lambda g: -len(g[1])):
        more = f" and {len(names) - files_each} more" if len(names) > files_each else ""
        lines.append(f"{place} ({len(names)}): {', '.join(names[:files_each])}{more}")
    if made["left"]:
        lines.append(f"Stays where it is: {_reasons(made['left'])}")
    return "\n".join(lines) or "Everything is in its place."


def _reasons(left: list[dict], most: int = 8) -> str:
    said = "; ".join(f"{one['name']} ({one['why']})" for one in left[:most])
    return said + (f"; and {len(left) - most} more" if len(left) > most else "")


# ── Moving ───────────────────────────────────────────────────────────────────

_writing = threading.Lock()


def _journal() -> Path:
    from core.paths import get_user_data_dir
    return get_user_data_dir() / "undo" / "last_sorting.json"


def _write_down(job: dict) -> None:
    file = _journal()
    file.parent.mkdir(parents=True, exist_ok=True)
    fresh = file.with_suffix(".new")
    fresh.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    os.replace(fresh, file)


def _free_name(goal: Path) -> Path:
    number, free = 2, goal
    while os.path.lexists(free):
        free = goal.with_name(f"{goal.stem} ({number}){goal.suffix}")
        number += 1
    return free


def _move(source: Path, goal: Path) -> None:
    """Move one file and see to it that it arrived. Leaves no half copy behind."""
    size = source.stat().st_size
    try:
        os.rename(source, goal)
    except OSError:
        if source.stat().st_dev == goal.parent.stat().st_dev:
            raise
        try:                                    # another disk: copy, compare, and only then remove the original
            shutil.copy2(source, goal)
            if goal.stat().st_size != size:
                raise OSError("the copy is not complete")
            source.unlink()
        except OSError:
            if source.exists():
                goal.unlink(missing_ok=True)
            raise
    if not goal.is_file() or goal.stat().st_size != size:
        raise OSError("it did not arrive completely")


def _make_folder(folder: Path) -> list[str]:
    """Make it, and give the ones that are new, the innermost first."""
    new = [str(p) for p in (folder, *folder.parents) if not p.exists()]
    folder.mkdir(parents=True, exist_ok=True)
    return new


def apply(made: dict) -> dict[str, Any]:
    """Carry out a plan. One file that is stuck does not stop the others."""
    job = {"folder": made["folder"], "when": datetime.now().isoformat(timespec="seconds"), "moves": [], "made": []}
    moved: Counter[str] = Counter()
    left = list(made.get("left") or [])
    root, started = Path(made["folder"]), time.monotonic()
    with _writing:
        # All of it is written down first. What did not happen is seen from the disk when it is undone.
        goals: set[Path] = set()
        todo: list[tuple[Path, Path, Optional[list]]] = []
        for move in made["moves"]:
            goal = _free_name(Path(move["dst"]))
            while goal in goals:
                goal = _free_name(goal.with_name(f"{goal.stem} (2){goal.suffix}"))
            goals.add(goal)
            todo.append((Path(move["src"]), goal, move.get("mark")))
        job["moves"] = [[str(a), str(b)] for a, b, _ in todo]
        job["made"] = sorted({str(p) for _, b, _ in todo for p in (b.parent, *b.parent.parents) if not p.exists()}, key=len, reverse=True)
        try:
            _write_down(job)
        except OSError as exc:
            log.warning("The moves were not written down: %s", exc)
        done: list[list[str]] = []
        for source, goal, mark in todo:
            try:
                if not source.exists():
                    left.append({"name": source.name, "why": "no longer there"})
                elif mark and _mark(source) != list(mark):
                    left.append({"name": source.name, "why": "it changed in the meantime, so it may still be in use"})
                elif os.path.lexists(goal):
                    left.append({"name": source.name, "why": f"there is a new {goal.name} in {goal.parent.name}"})
                else:
                    _make_folder(goal.parent)
                    _move(source, goal)
                    done.append([str(source), str(goal)])
                    moved[_place(root, goal)] += 1
            except PermissionError:
                left.append({"name": source.name, "why": "open in another program or locked"})
            except OSError as exc:
                left.append({"name": source.name, "why": exc.strerror or str(exc)})
        for folder in job["made"]:              # made for a file that then did not move
            _remove_if_empty(Path(folder))
        job["moves"] = done
        try:
            _write_down(job) if done else _journal().unlink(missing_ok=True)
        except OSError as exc:
            log.warning("The moves were not written down: %s", exc)
    if done:
        push_undo(f"sorted {len(done)} files in {root.name}", lambda: put_back(job))
    log.info("Sorted %d files, %d stayed, %.1f s", len(done), len(left), time.monotonic() - started)
    where = ", ".join(f"{count} to {place}" for place, count in moved.most_common())
    said = f"Moved {len(done)} of {len(made['moves'])} files in {root.name}: {where}." if done else f"No file in {root.name} was moved."
    if left:
        said += f" Left where they are: {_reasons(left)}."
    if done:
        said += " Undo puts everything back."
    return {"ok": bool(done) or not made["moves"], "moved_count": len(done), "folder": str(root), "left": left, "summary": said}


def _remove_if_empty(folder: Path) -> None:
    try:
        folder.rmdir()                          # refuses by itself when something is in it
    except OSError:
        pass


def put_back(job: dict) -> str:
    """Everything to where it was, as far as it is still there."""
    back, stuck = 0, []
    with _writing:
        for before, now in reversed([(Path(a), Path(b)) for a, b in job["moves"]]):
            try:
                if not now.exists():
                    if not before.exists():
                        stuck.append({"name": now.name, "why": "it was moved or deleted since"})
                elif os.path.lexists(before):
                    stuck.append({"name": now.name, "why": f"there is a new {before.name}"})
                else:
                    before.parent.mkdir(parents=True, exist_ok=True)
                    _move(now, before)
                    back += 1
            except OSError as exc:
                stuck.append({"name": now.name, "why": exc.strerror or str(exc)})
        for folder in job.get("made") or []:
            _remove_if_empty(Path(folder))
        try:
            if stuck:                           # the rest can be tried again
                _write_down(job)
            else:
                _journal().unlink(missing_ok=True)
        except OSError:
            pass
    return f"{back} files are back where they were." + (f" Not put back: {_reasons(stuck)}." if stuck else "")


def unfinished_undo() -> Optional[dict]:
    """The last sorting, if it is from an earlier start of Hexvert and can still be undone."""
    try:
        job = json.loads(_journal().read_text(encoding="utf-8"))
        return job if job.get("moves") else None
    except (OSError, ValueError, AttributeError):
        return None
