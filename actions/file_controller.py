"""actions/file_controller.py — Looking at, making and moving the user's files."""
from __future__ import annotations

import heapq
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional

from core.tool_host import ToolError
from core.undo import push_undo
from core.user_folders import allowed, find_path, folder, own_folders, readable_size

KEEP_FOR_UNDO = 1_000_000       # bytes of an overwritten file kept in memory
SEARCH_SECONDS = 8.0
_NOT_WORTH_SEARCHING = {"node_modules", "__pycache__", "site-packages", "venv"}

_SORTED_INTO = {
    "Images": "jpg jpeg png gif bmp webp svg ico heic avif",
    "Documents": "pdf doc docx txt md xls xlsx ppt pptx csv odt ods odp",
    "Videos": "mp4 avi mkv mov wmv flv webm m4v",
    "Music": "mp3 wav flac aac ogg wma m4a opus",
    "Archives": "zip rar 7z tar gz bz2 xz",
    "Code": "py js ts html css json xml cpp java cs go rs sh",
}
_FOLDER_FOR = {f".{ext}": name for name, exts in _SORTED_INTO.items() for ext in exts.split()}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _target(p: dict) -> Path:
    return allowed(find_path(p.get("path") or "desktop", p.get("name") or ""))


def _existing(p: dict) -> Path:
    path = _target(p)
    if not path.exists():
        close = [c.name for c in path.parent.iterdir() if path.stem.lower() in c.name.lower()][:5] \
            if path.stem and path.parent.is_dir() else []
        hint = f" Similar names there: {', '.join(close)}." if close else " Use find to look for it elsewhere."
        raise ToolError(f"There is no {path.name} in {path.parent}.{hint}")
    return path


def _new_place(p: dict, source: Path) -> Path:
    if not p.get("destination"):
        raise ToolError("Nothing was done: the destination is missing.")
    goal = allowed(find_path(p["destination"]))
    if goal.is_dir():
        goal = goal / source.name
    if goal.exists():
        raise ToolError(f"Nothing was done: {goal} already exists. Ask the user whether to pick another name.")
    goal.parent.mkdir(parents=True, exist_ok=True)
    return goal


def _announce(path: Path, kind: str, summary: str) -> None:
    """Show the file card in the window."""
    try:
        from core.workspace_engine import FileActionEvent, emit_file_event
        emit_file_event(FileActionEvent(file_path=str(path), filename=path.name, action_kind=kind, summary=summary))
    except Exception:
        pass


def _put_back(now: Path, before: Path) -> Callable[[], str]:
    def undo() -> str:
        if not now.exists():
            return f"{now.name} is no longer in {now.parent}, so it could not be put back."
        if before.exists():
            return f"There is a new {before.name} in {before.parent}, so {now.name} stays in {now.parent}."
        before.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(now), str(before))
        return f"{before.name} is back in {before.parent}."
    return undo


def _restore(path: Path, content: Optional[bytes]) -> Callable[[], str]:
    def undo() -> str:
        if content is None:
            path.unlink(missing_ok=True)
            return f"{path.name} is gone again."
        path.write_bytes(content)
        return f"{path.name} has its earlier contents again."
    return undo


# ── Looking ──────────────────────────────────────────────────────────────────

def _list(p: dict) -> str:
    where = _existing(p)
    if not where.is_dir():
        raise ToolError(f"{where} is a file, not a folder.")
    rows = []
    for entry in sorted(where.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
        if entry.name.startswith("."):
            continue
        try:
            info = entry.stat()
        except OSError:
            continue
        rows.append(f"{entry.name}/" if entry.is_dir() else
                    f"{entry.name} ({readable_size(info.st_size)}, {datetime.fromtimestamp(info.st_mtime):%d %b %Y})")
    if not rows:
        return f"{where} is empty."
    more = f"\nand {len(rows) - 100} more" if len(rows) > 100 else ""
    return f"{where} holds {len(rows)} items:\n" + "\n".join(rows[:100]) + more


def _read(p: dict) -> str:
    path = _existing(p)
    if path.is_dir():
        raise ToolError(f"{path} is a folder. Use list to see what is in it.")
    limit = 4000
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read(limit + 1)
    if "\0" in text:
        raise ToolError(f"{path.name} is not a text file. Use read_document for documents.")
    if len(text) > limit:
        return f"{text[:limit]}\n\n[This is only the beginning; the file is {readable_size(path.stat().st_size)}.]"
    return text or f"{path.name} is empty."


def _info(p: dict) -> str:
    path = _existing(p)
    s = path.stat()
    return (f"{path.name}: {'folder' if path.is_dir() else 'file'}, {readable_size(s.st_size)}, in {path.parent}, "
            f"changed {datetime.fromtimestamp(s.st_mtime):%d %B %Y %H:%M}, "
            f"created {datetime.fromtimestamp(getattr(s, 'st_birthtime', s.st_ctime)):%d %B %Y %H:%M}.")


class _Walk:
    """Every file below a folder, stopping when time is up."""

    def __init__(self, top: Path) -> None:
        self.top, self.ran_out = top, False

    def __iter__(self) -> Iterator[tuple[Path, os.stat_result]]:
        stop = time.monotonic() + SEARCH_SECONDS
        for here, folders, files in os.walk(self.top):
            folders[:] = [f for f in folders if not f.startswith(".") and f not in _NOT_WORTH_SEARCHING]
            for file in files:
                if time.monotonic() > stop:
                    self.ran_out = True
                    return
                if not file.startswith("."):
                    path = Path(here, file)
                    try:
                        yield path, path.stat()
                    except OSError:
                        continue


READ_SECONDS = 12.0
_READABLE = {".pdf", ".docx", ".txt", ".md", ".csv", ".pptx", ".rtf"}


def _words_in(file: Path) -> str:
    """The beginning of what a document says, in small letters."""
    try:
        if file.suffix.lower() == ".pdf":
            import pypdf
            pages = pypdf.PdfReader(str(file)).pages
            return " ".join((pages[n].extract_text() or "") for n in range(min(4, len(pages)))).lower()
        if file.suffix.lower() in (".docx", ".pptx"):
            from core.workspace_engine import read_document
            return str(read_document(str(file), max_chars=12_000).get("content") or "").lower()
        with open(file, encoding="utf-8", errors="replace") as f:
            return f.read(40_000).lower()
    except Exception:                   # damaged, locked, or not what its name says
        return ""


def _about(wanted: str, files: list[tuple]) -> tuple[list[tuple], bool]:
    """Those whose name or contents have to do with it, the best first. The newest are read first, until time is up."""
    from core.everyday import closeness
    stop, scored = time.monotonic() + READ_SECONDS, []
    ran_out = False
    for entry in files:
        file = entry[2]
        score = 2 * closeness(wanted, re.sub(r"[_\-.]+", " ", file.stem))
        if score < 2 and file.suffix.lower() in _READABLE:
            if time.monotonic() < stop:
                score += closeness(wanted, _words_in(file))
            else:
                ran_out = True
        if score >= 0.5:
            scored.append((score, entry))
    return [entry for _, entry in sorted(scored, key=lambda s: -s[0])], ran_out


def _find(p: dict) -> str:
    top = allowed(find_path(p.get("path") or "home"))
    if not top.is_dir():
        raise ToolError(f"There is no folder {top}.")
    wanted, about = (str(p.get(k) or "").strip().lower() for k in ("name", "about"))
    endings = tuple(f".{e.strip().lstrip('.*')}" for e in re.split(r"[,\s]+", str(p.get("extension") or "").lower()) if e.strip(" .*"))
    days = float(p.get("days") or 0)
    if not (wanted or endings or about or days):
        raise ToolError("Say what to look for: a name, what it is about, an extension, or how old it is.")
    walk, oldest = _Walk(top), time.time() - days * 86400 if days else 0
    hits = sorted(((s.st_mtime, s.st_size, f) for f, s in walk
                   if (not endings or f.name.lower().endswith(endings)) and all(w in f.name.lower() for w in wanted.split())
                   and (not oldest or max(s.st_mtime, s.st_ctime) >= oldest)), key=lambda h: -h[0])
    unsure = " The search ran out of time before it saw every folder; try a smaller folder." if walk.ran_out else ""
    if about:
        hits, ran_out = _about(about, hits)
        unsure += " There were too many documents to look into all of them; a folder or a number of days helps." if ran_out else ""
    most = max(1, min(50, int(p.get("max_results") or p.get("count") or 20)))
    what = " ".join(x for x in (wanted, f"about {about}" if about else "", " ".join(endings), f"from the last {days:g} days" if days else "") if x)
    if not hits:
        return f"No file matching {what} in {top}.{unsure}"
    rows = [f"{f} ({readable_size(size)}, {datetime.fromtimestamp(when):%d %b %Y %H:%M})" for when, size, f in hits[:most]]
    return f"{len(hits)} match {what}, {'best' if about else 'newest'} first:\n" + "\n".join(rows) + unsure


def _largest(p: dict) -> str:
    top = allowed(find_path(p.get("path") or "downloads"))
    if not top.is_dir():
        raise ToolError(f"There is no folder {top}.")
    walk = _Walk(top)
    biggest = heapq.nlargest(max(1, min(50, int(p.get("count") or 10))), ((s.st_size, str(f)) for f, s in walk))
    if not biggest:
        return f"There are no files in {top}."
    note = "\nThe folder is large and was not searched completely." if walk.ran_out else ""
    return f"Largest files in {top}:\n" + "\n".join(f"{readable_size(size)}  {name}" for size, name in biggest) + note


def _disk_usage(p: dict) -> str:
    where = find_path(p.get("path") or "home")
    if not where.exists():
        where = Path.home()
    total, used, free = shutil.disk_usage(where)
    return (f"The disk with {where} has {readable_size(free)} free of {readable_size(total)}; "
            f"{used / total:.0%} is used.")


# ── Changing ─────────────────────────────────────────────────────────────────

def save_text(path: Path, text: str, add: bool = False) -> str:
    if path.is_dir():
        raise ToolError(f"{path} is a folder. Give the file a name.")
    is_new = not path.exists()
    before = None if is_new else path.read_bytes() if path.stat().st_size <= KEEP_FOR_UNDO else False
    path.parent.mkdir(parents=True, exist_ok=True)
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if add and before and not before.endswith(b"\n"):
        text = "\n" + text
    with open(path, "a" if add else "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    size = path.stat().st_size
    if text and not size:
        raise ToolError(f"{path} is still empty after writing. The disk may be full.")
    verb = "Created" if is_new else "Added to" if add else "Replaced the contents of"
    _announce(path, "created" if is_new else "edited", f"{len(text.splitlines())} lines, {readable_size(size)}")
    if before is False:
        return f"{verb} {path}. The old contents were too large to keep, so this cannot be undone."
    push_undo(f"{verb.lower()} {path.name}", _restore(path, before))
    return f"{verb} {path} ({readable_size(size)})."


def _create_file(p: dict) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(p.get("name") or "")).rstrip(". ")
    return save_text(_target({**p, "name": name}), p.get("content") or "")


def _write(p: dict) -> str:
    return save_text(_target(p), p.get("content") or "", add=str(p.get("append") or "").lower() in ("true", "1", "yes"))


def _create_folder(p: dict) -> str:
    path = _target(p)
    if path.is_dir():
        return f"The folder {path} is already there."
    if path.exists():
        raise ToolError(f"{path} is a file, so there cannot be a folder with that name.")
    path.mkdir(parents=True)

    def undo() -> str:
        if path.is_dir() and any(path.iterdir()):
            return f"{path.name} has files in it now, so it was left alone."
        if path.is_dir():
            path.rmdir()
        return f"The folder {path.name} is gone again."

    push_undo(f"made the folder {path.name}", undo)
    return f"Made the folder {path}."


def _keep_own_folders(path: Path) -> None:
    if path.resolve() in own_folders():
        raise ToolError(f"{path} is one of the user's main folders, so it stays as it is.")


def _delete(p: dict) -> str:
    path = _existing(p)
    _keep_own_folders(path)
    try:
        from send2trash import send2trash
    except ImportError:
        raise ToolError("Nothing was deleted: the send2trash package is missing, and Hexvert never deletes for good.")
    real = path.absolute()
    send2trash(str(real))
    push_undo(f"deleted {real.name}", lambda: _take_from_trash(real))
    return f"Moved {real} to the trash."


def _take_from_trash(path: Path) -> str:
    if path.exists():
        return f"There is a new {path.name} in {path.parent}. The deleted one is still in the trash."
    try:
        if sys.platform.startswith("linux") and _from_linux_trash(path):
            return f"{path.name} is back in {path.parent}."
        if sys.platform == "win32" and _from_recycle_bin(path):
            return f"{path.name} is back in {path.parent}."
    except Exception as exc:
        return f"{path.name} is still in the trash; taking it out did not work: {exc}"
    return f"{path.name} is in the trash. Open the trash and restore it from there."


def _from_linux_trash(path: Path) -> bool:
    """The freedesktop.org trash keeps a note with the old place beside each file."""
    from urllib.parse import unquote
    trash = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash"
    notes = sorted((trash / "info").glob("*.trashinfo"), key=lambda n: n.stat().st_mtime, reverse=True)
    for note in notes:
        was = re.search(r"^Path=(.+)$", note.read_text(encoding="utf-8", errors="replace"), re.M)
        if was and Path(unquote(was[1])) == path:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(trash / "files" / note.name.removesuffix(".trashinfo")), str(path))
            note.unlink()
            return True
    return False


def _from_recycle_bin(path: Path) -> bool:
    import win32com.client
    recycle = win32com.client.Dispatch("Shell.Application").NameSpace(10)
    for item in recycle.Items():
        came_from = str(recycle.GetDetailsOf(item, 1)).strip().lower()
        if came_from == str(path.parent).lower() and str(item.Name).lower() in (path.name.lower(), path.stem.lower()):
            item.InvokeVerb("undelete")
            return True
    return False


def _move(p: dict) -> str:
    source = _existing(p)
    _keep_own_folders(source)
    goal, before = _new_place(p, source), source.absolute()
    shutil.move(str(source), str(goal))
    push_undo(f"moved {goal.name} to {goal.parent.name}", _put_back(goal.absolute(), before))
    return f"Moved {before.name} to {goal}."


def _rename(p: dict) -> str:
    source, name = _existing(p), str(p.get("new_name") or "").strip()
    _keep_own_folders(source)
    if not name or "/" in name or "\\" in name:
        raise ToolError("Nothing was done: give a new name without folders in it.")
    goal, before = source.with_name(name), source.absolute()
    if goal.exists() and not goal.samefile(source):
        raise ToolError(f"Nothing was done: there is already a {name} in {source.parent}.")
    source.rename(goal)
    push_undo(f"renamed {before.name} to {name}", _put_back(goal.absolute(), before))
    return f"Renamed {before.name} to {name}."


def _copy(p: dict) -> str:
    source = _existing(p)
    goal = _new_place(p, source)
    if source.is_dir():
        if source.resolve() in goal.resolve().parents:
            raise ToolError("A folder cannot be copied into itself.")
        shutil.copytree(source, goal)
    else:
        shutil.copy2(source, goal)

    def undo() -> str:
        if goal.is_dir():
            shutil.rmtree(goal)
        else:
            goal.unlink(missing_ok=True)
        return f"The copy in {goal.parent} is gone again."

    push_undo(f"copied {source.name} to {goal.parent.name}", undo)
    return f"Copied {source.name} to {goal}."


def organize_desktop(p: Optional[dict] = None) -> str:
    """Sort the loose files on the desktop into folders: by kind, by month, or all into one archive folder."""
    mode = str((p or {}).get("mode") or "by_type")
    today = f"Desktop Archive {datetime.now():%Y-%m-%d}"

    def home_of(file: Path) -> str:
        if mode == "archive":
            return today
        if mode == "by_date":
            return f"{datetime.fromtimestamp(file.stat().st_mtime):%Y-%m}"
        return _FOLDER_FOR.get(file.suffix.lower(), "Others")

    desk = folder("desktop")
    if not desk.is_dir():
        raise ToolError(f"There is no desktop folder at {desk}.")
    moves: list[tuple[Path, Path]] = []
    stayed: list[str] = []
    for file in sorted(desk.iterdir()):
        if not file.is_file() or file.name.startswith(".") or file.suffix.lower() in (".desktop", ".lnk", ".url"):
            continue                    # launchers belong on the desktop
        goal = desk / home_of(file) / file.name
        if goal.exists():
            stayed.append(file.name)
            continue
        goal.parent.mkdir(exist_ok=True)
        shutil.move(str(file), str(goal))
        moves.append((file, goal))
    if moves:
        def undo() -> str:
            back = 0
            for before, now in moves:
                if now.exists() and not before.exists():
                    shutil.move(str(now), str(before))
                    back += 1
            for used in {now.parent for _, now in moves}:
                if used.is_dir() and not any(used.iterdir()):
                    used.rmdir()
            return f"{back} files are back on the desktop."
        push_undo(f"sorted {len(moves)} files on the desktop", undo)
    if not moves and not stayed:
        return "The desktop has no loose files to sort."
    lines = [f"Sorted {len(moves)} files on the desktop."] + [f"{a.name} to {b.parent.name}" for a, b in moves[:8]]
    if len(moves) > 8:
        lines.append(f"and {len(moves) - 8} more")
    if stayed:
        lines.append(f"Left alone because the folder already has one: {', '.join(stayed[:8])}")
    return "\n".join(lines)


_DO: dict[str, Callable[[dict], str]] = {
    "list": _list, "create_file": _create_file, "create_folder": _create_folder, "delete": _delete,
    "move": _move, "copy": _copy, "rename": _rename, "read": _read, "write": _write, "find": _find,
    "largest": _largest, "disk_usage": _disk_usage, "organize_desktop": organize_desktop, "info": _info,
}


def file_controller(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "").strip().lower().replace(" ", "_")
    if action not in _DO:
        raise ToolError(f"file_controller has no action '{action}'. It can {', '.join(_DO)}.")
    try:
        return _DO[action](parameters)
    except PermissionError as exc:
        raise ToolError(f"The system does not allow that: {exc.filename or exc}") from exc
    except OSError as exc:
        raise ToolError(f"That did not work: {exc}") from exc


TOOL = {
    "name": "file_controller",
    "description": "Works with the user's files and folders: list, find (by name, by what it is about, by age; the newest first, so also for 'my latest pdf'), read, create, write, "
                   "copy, move, rename, delete (to the trash), the largest files and free disk space.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_DO)},
            "path": {"type": "STRING", "description": "File or folder, such as downloads/a.pdf or ~/Work. "
                                                      "Starts with desktop, downloads, documents, pictures, music, videos or home"},
            "name": {"type": "STRING", "description": "File name inside path; for find, part of the name"},
            "destination": {"type": "STRING", "description": "Where to move or copy to"},
            "new_name": {"type": "STRING", "description": "For rename"},
            "content": {"type": "STRING", "description": "Text for create_file and write"},
            "append": {"type": "BOOLEAN", "description": "For write: add to the end instead of replacing"},
            "extension": {"type": "STRING", "description": "For find, such as pdf"},
            "about": {"type": "STRING", "description": "For find: what the file is about, such as physics waves; looks into documents too"},
            "days": {"type": "NUMBER", "description": "For find: only files of the last so many days; 'last week' is 14"},
            "count": {"type": "INTEGER", "description": "How many results for find and largest"},
        },
        "required": ["action"],
    },
    "handler": file_controller,
}
