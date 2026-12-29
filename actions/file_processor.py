"""
actions/file_processor.py — Doing something with one file: a picture, a document, a table, a recording, an archive.

What a computer can do by itself (resize, cut, convert, sort, unpack) is done
here. Everything that needs understanding goes to the language model together
with the contents of the file. The original is never changed: results are new
files next to it.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Optional

from core import gemini
from core.tool_host import ToolError
from core.user_folders import find_path, readable_size

_KINDS = {
    "image": "jpg jpeg png gif webp bmp tiff tif ico heic", "pdf": "pdf", "word": "docx", "slides": "pptx",
    "table": "csv tsv xlsx xlsm", "json": "json", "audio": "mp3 wav ogg m4a aac flac wma opus",
    "video": "mp4 avi mov mkv wmv flv webm m4v 3gp", "archive": "zip tar gz tgz bz2 xz 7z rar", "office": "doc xls ppt odt ods odp rtf",
    "code": "py js ts jsx tsx html css java c h cpp cs go rs rb php swift kt sh bash ps1 lua r sql yaml yml toml",
}
MOST_TEXT = 200_000             # characters handed to the model
MOST_BYTES = 18 * 1024 * 1024   # largest file the model takes in one question


def _kind(path: Path) -> str:
    ending = path.suffix.lower().lstrip(".")
    return next((kind for kind, endings in _KINDS.items() if ending in endings.split()), "text")


def _beside(path: Path, label: str, suffix: str = "") -> Path:
    """A new file next to the original; never one that exists."""
    suffix = suffix or path.suffix
    new, n = path.with_name(f"{path.stem} - {label}{suffix}"), 2
    while new.exists():
        new, n = path.with_name(f"{path.stem} - {label} {n}{suffix}"), n + 1
    return new


def _saved(new: Path) -> str:
    if not new.is_file() or not new.stat().st_size:
        raise ToolError(f"{new.name} could not be written.")
    return f"Saved as {new} ({readable_size(new.stat().st_size)})."


def _number(p: dict, key: str, default: float = 0) -> float:
    try:
        return float(p.get(key) or default)
    except (TypeError, ValueError):
        raise ToolError(f"{key} has to be a number, not '{p.get(key)}'.") from None


def _package(name: str, what: str) -> Any:
    try:
        return __import__(name)
    except ImportError as exc:
        raise ToolError(f"{what} needs the Python package {name}, which is missing.") from exc


# ── Asking the model about a file ────────────────────────────────────────────

_ASK = {
    "summarize": "Summarize this briefly, with the most important points first.",
    "analyze": "Say what this is, what stands out, and what can be concluded from it.",
    "describe": "Describe this picture.",
    "ocr": "Give all the text in this, in reading order and with its line breaks. Nothing else.",
    "reformat": "Bring this into clean shape with headings and paragraphs. Keep every statement.",
    "fix": "Correct mistakes in this and change nothing else. Give the complete corrected version.",
    "translate_hint": "Say which language this is in and what it says.",
    "to_bullet": "Give the contents as short bullet points.",
    "explain": "Explain what this does and how, in plain words.",
    "review": "Look for bugs, risks and things to improve, the most serious first.",
    "optimize": "Make this faster and easier to read without changing what it does. Give the complete new version.",
    "document": "Add helpful comments and descriptions to this. Give the complete new version.",
    "test": "Write tests for this.",
    "transcribe": "Write down everything that is said, word for word. Start a new line when the speaker changes.",
}
_ASK["read"] = _ASK["extract_text"] = _ASK["ocr"]


def _ask(path: Path, action: str, p: dict, *contents: Any) -> str:
    """The model's answer. A long one is also saved, unless the user does not want that."""
    wish = str(p.get("instruction") or "").strip()
    task = f"{_ASK.get(action, '' if wish else action.replace('_', ' '))} {wish}".strip()
    answer = gemini.text([f"The file is called {path.name}. {task}", *contents], tier=gemini.SMART, timeout_ms=120_000)
    if not answer:
        raise ToolError("The language model gave no answer; its limit may be used up for a minute. Try again then.")
    if action in ("fix", "optimize", "document") and _kind(path) == "code":
        framed = re.search(r"```[^\n]*\n(.*?)```", answer, re.S)
        new = _beside(path, action)
        new.write_text(framed[1] if framed else answer, encoding="utf-8")
        return f"{_saved(new)}\n{answer[:600]}"
    keep = str(p.get("save", True)).lower() not in ("false", "0", "no")
    if keep and (len(answer) > 1200 or action == "transcribe"):
        new = _beside(path, action if action in _ASK else "result", ".txt")
        new.write_text(answer, encoding="utf-8")
        return f"{_saved(new)} It begins:\n{answer[:1000]}"
    return answer


def _part(data: bytes, mime: str) -> Any:
    from google.genai import types
    if len(data) > MOST_BYTES:
        raise ToolError(f"This is too large to look at in one go ({readable_size(len(data))}).")
    return types.Part.from_bytes(data=data, mime_type=mime)


# ── Pictures ─────────────────────────────────────────────────────────────────

_FORMATS = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP", "bmp": "BMP", "tiff": "TIFF", "gif": "GIF", "ico": "ICO",
            "pdf": "PDF"}


def _flat(picture: Any) -> Any:
    """JPEG and PDF have no transparency: put the picture on white."""
    from PIL import Image
    if picture.mode in ("RGBA", "LA", "P"):
        picture = picture.convert("RGBA")
        white = Image.new("RGBA", picture.size, "white")
        return Image.alpha_composite(white, picture).convert("RGB")
    return picture.convert("RGB")


def _image(path: Path, action: str, p: dict) -> str:
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(path) as opened:
            kind = opened.format
            picture = ImageOps.exif_transpose(opened)
            picture.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise ToolError(f"{path.name} cannot be opened as a picture: {exc}") from exc
    width, height = picture.size

    if action == "info":
        return f"{path.name} is a {kind} picture of {width} by {height} pixels, {readable_size(path.stat().st_size)}."
    if action == "resize":
        wide, high, scale = _number(p, "width"), _number(p, "height"), _number(p, "scale")
        if scale:
            wide, high = width * scale, height * scale
        elif not wide and not high:
            raise ToolError("Say how large it should be: width, height or scale.")
        size = (max(1, round(wide or width * high / height)), max(1, round(high or height * wide / width)))
        new = _beside(path, f"{size[0]}x{size[1]}")
        picture.resize(size, Image.Resampling.LANCZOS).save(new)
        return f"It was {width} by {height} and is now {size[0]} by {size[1]}. {_saved(new)}"
    if action == "convert":
        ending = str(p.get("format") or "png").lower().strip(". ")
        if ending not in _FORMATS:
            raise ToolError(f"Pictures can become {', '.join(_FORMATS)}, not {ending}.")
        new = path.with_suffix(f".{ending}")
        new = _beside(path, "converted", f".{ending}") if new.exists() else new
        (_flat(picture) if _FORMATS[ending] in ("JPEG", "PDF", "BMP") else picture).save(new, _FORMATS[ending])
        return _saved(new)
    if action == "compress":
        new = _beside(path, "smaller", ".jpg")
        _flat(picture).save(new, "JPEG", quality=int(min(95, max(5, _number(p, "quality", 70)))), optimize=True)
        return f"It was {readable_size(path.stat().st_size)}. {_saved(new)}"
    small = _flat(picture)
    small.thumbnail((3000, 3000))
    data = io.BytesIO()
    small.save(data, "JPEG", quality=90)
    return _ask(path, action or "describe", p, _part(data.getvalue(), "image/jpeg"))


# ── Documents ────────────────────────────────────────────────────────────────

def _office(path: Path, ending: str, folder: Path) -> Path:
    """Convert with LibreOffice, if it is there."""
    program = shutil.which("soffice") or shutil.which("libreoffice") or next(
        (p for p in ("/Applications/LibreOffice.app/Contents/MacOS/soffice", r"C:\Program Files\LibreOffice\program\soffice.exe")
         if Path(p).is_file()), None)
    if not program:
        raise ToolError(f"LibreOffice is needed to turn {path.suffix} into .{ending}, and it is not installed.")
    _command([program, "--headless", "--convert-to", ending, "--outdir", str(folder), str(path)], 180)
    made = folder / f"{path.stem}.{ending}"
    if not made.is_file():
        raise ToolError(f"LibreOffice could not convert {path.name}.")
    return made


def _pdf_text(path: Path) -> tuple[str, int]:
    pdfplumber = _package("pdfplumber", "Reading a PDF")
    try:
        with pdfplumber.open(path) as pdf:
            return "\n\n".join(page.extract_text() or "" for page in pdf.pages).strip(), len(pdf.pages)
    except Exception as exc:
        raise ToolError(f"{path.name} cannot be read; it may be damaged or locked with a password. {exc}") from exc


def _word_text(path: Path) -> str:
    _package("docx", "Reading a Word document")
    from docx import Document
    from docx.table import Table
    lines = []
    for block in Document(str(path)).iter_inner_content():
        lines += [" | ".join(cell.text for cell in row.cells) for row in block.rows] if isinstance(block, Table) else [block.text]
    return "\n".join(lines)


def _slides_text(path: Path) -> str:
    _package("pptx", "Reading a presentation")
    from pptx import Presentation
    said = []
    for number, slide in enumerate(Presentation(str(path)).slides, 1):
        lines = [shape.text_frame.text.strip() for shape in slide.shapes if shape.has_text_frame and shape.text_frame.text.strip()]
        for shape in slide.shapes:
            if shape.has_table:
                lines += [" | ".join(cell.text for cell in row.cells) for row in shape.table.rows]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            lines.append(f"Notes: {slide.notes_slide.notes_text_frame.text.strip()}")
        said.append(f"Slide {number}\n" + "\n".join(lines))
    return "\n\n".join(said)


def _document(path: Path, action: str, p: dict) -> str:
    kind, pages = _kind(path), 0
    if kind == "pdf":
        text, pages = _pdf_text(path)
    elif kind in ("word", "slides"):
        text = _word_text(path) if kind == "word" else _slides_text(path)
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
    words = len(text.split())
    if action in ("info", "word_count"):
        return f"{path.name}: {f'{pages} pages, ' if pages else ''}{words} words, {len(text)} characters, " \
               f"{len(text.splitlines())} lines, {readable_size(path.stat().st_size)}."
    wanted = str(p.get("format") or "").lower().strip(". ") if action == "convert" else ""
    if action == "to_pdf" or wanted == "pdf" or (action == "convert" and not wanted and kind != "pdf"):
        with tempfile.TemporaryDirectory() as folder:
            new = _beside(path, "converted", ".pdf")
            shutil.move(_office(path, "pdf", Path(folder)), new)
        return _saved(new)
    if kind == "pdf" and not text and action not in ("to_word",):        # a scan: let the model look at the pages
        return _ask(path, action or "summarize", p, _part(path.read_bytes(), "application/pdf"))
    if not text.strip():
        raise ToolError(f"{path.name} has no text in it.")
    if action == "extract_text":
        if kind in ("text", "code"):
            return text[:4000]
        new = _beside(path, "text", ".txt")
        new.write_text(text, encoding="utf-8")
        return f"{_saved(new)} It has {words} words and begins:\n{text[:600]}"
    if action in ("to_word", "convert"):
        _package("docx", "Writing a Word document")
        from docx import Document
        document = Document()
        document.add_heading(path.stem, 0)
        for paragraph in re.split(r"\n\s*\n", text):
            document.add_paragraph(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", paragraph.strip()))
        new = _beside(path, "converted", ".docx")
        document.save(str(new))
        return _saved(new)
    if kind == "code" and action == "run":
        from actions.code_helper import code_helper
        return code_helper({"action": "run", "file_path": str(path)})
    return _ask(path, action or ("explain" if kind == "code" else "summarize"), p, text[:MOST_TEXT])


def _json(path: Path, action: str, p: dict) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        if action == "validate":
            return f"{path.name} is not valid JSON: {exc}"
        raise ToolError(f"{path.name} is not valid JSON: {exc}") from exc
    if action in ("validate", "info"):
        size = f" with {len(data)} entries" if isinstance(data, (list, dict)) else ""
        return f"{path.name} is valid JSON: a {'list' if isinstance(data, list) else type(data).__name__}{size}."
    if action == "format":
        new = _beside(path, "formatted")
        new.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return _saved(new)
    if action in ("to_csv", "to_excel", "convert"):
        if not isinstance(data, list) or not data or not all(isinstance(row, dict) for row in data):
            raise ToolError("Only a list of records can become a table.")
        head = list(dict.fromkeys(key for row in data for key in row))
        rows = [[json.dumps(v, ensure_ascii=False) if isinstance(v := row.get(key), (dict, list)) else v for key in head] for row in data]
        ending = "xlsx" if action == "to_excel" or "xls" in str(p.get("format") or "") else "csv"
        return _write_table(_beside(path, "converted", f".{ending}"), head, rows)
    return _ask(path, action or "analyze", p, json.dumps(data, indent=1, ensure_ascii=False)[:MOST_TEXT])


# ── Tables ───────────────────────────────────────────────────────────────────

def _read_table(path: Path) -> tuple[list[str], list[list]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        _package("openpyxl", "Reading an Excel file")
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        rows = [list(row) for row in book.active.iter_rows(values_only=True)]
        book.close()
    else:
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        try:
            style: Any = csv.Sniffer().sniff(text[:8000], delimiters=",;\t|")
        except csv.Error:
            style = "excel-tab" if path.suffix.lower() == ".tsv" else "excel"
        rows = [list(row) for row in csv.reader(io.StringIO(text), style)]
    rows = [row for row in rows if any(cell not in (None, "") for cell in row)]
    if not rows:
        raise ToolError(f"{path.name} is empty.")
    head = [str(cell) if cell not in (None, "") else f"Column {n}" for n, cell in enumerate(rows[0], 1)]
    return head, [(row + [None] * len(head))[:len(head)] for row in rows[1:]]


def _write_table(new: Path, head: list[str], rows: list[list]) -> str:
    if new.suffix == ".xlsx":
        from openpyxl import Workbook
        book = Workbook()
        for row in (head, *rows):
            book.active.append(row)
        book.save(new)
    elif new.suffix == ".json":
        new.write_text(json.dumps([dict(zip(head, row)) for row in rows], indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    else:
        with open(new, "w", encoding="utf-8", newline="") as file:
            csv.writer(file, "excel-tab" if new.suffix == ".tsv" else "excel").writerows([head, *rows])
    return f"{len(rows)} rows. {_saved(new)}"


def _as_number(cell: Any) -> Optional[float]:
    if isinstance(cell, (int, float)):
        return float(cell)
    try:
        return float(str(cell).replace(" ", "").replace(",", "") if re.fullmatch(r"-?[\d, ]+(\.\d+)?", str(cell)) else cell)
    except (TypeError, ValueError):
        return None


def _column(head: list[str], wanted: Any) -> int:
    names = [name.strip().lower() for name in head]
    wanted = str(wanted or "").strip().lower()
    if wanted in names:
        return names.index(wanted)
    raise ToolError(f"There is no column '{wanted}'. The columns are: {', '.join(head)}.")


def _describe_column(name: str, cells: list) -> str:
    filled = [cell for cell in cells if cell not in (None, "")]
    numbers = [n for n in map(_as_number, filled) if n is not None]
    if filled and len(numbers) == len(filled):
        return (f"{name}: {len(filled)} numbers from {min(numbers):g} to {max(numbers):g}, average {sum(numbers) / len(numbers):.4g}, "
                f"total {sum(numbers):.10g}")
    common = ", ".join(f"{value} ({count})" for value, count in Counter(map(str, filled)).most_common(3))
    return f"{name}: {len(filled)} filled in, {len(set(map(str, filled)))} different; most often {common}"


def _table(path: Path, action: str, p: dict) -> str:
    head, rows = _read_table(path)
    keep = path.suffix.lower() if path.suffix.lower() in (".csv", ".tsv", ".xlsx") else ".xlsx"
    if action == "info":
        return f"{path.name} has {len(rows)} rows and {len(head)} columns: {', '.join(head)}."
    if action == "stats":
        return f"{len(rows)} rows.\n" + "\n".join(_describe_column(name, [row[n] for row in rows]) for n, name in enumerate(head[:40]))
    if action in ("convert", "to_csv", "to_excel", "to_json"):
        ending = {"to_csv": "csv", "to_excel": "xlsx", "to_json": "json"}.get(action) or str(p.get("format") or "csv").lower().strip(". ")
        ending = {"excel": "xlsx", "xls": "xlsx"}.get(ending, ending)
        if ending not in ("csv", "tsv", "xlsx", "json"):
            raise ToolError(f"Tables can become csv, tsv, xlsx or json, not {ending}.")
        return _write_table(_beside(path, "converted", f".{ending}"), head, rows)
    if action == "sort":
        n = _column(head, p.get("column") or head[0])
        down = str(p.get("ascending", True)).lower() in ("false", "0", "no")
        filled = [row for row in rows if row[n] not in (None, "")]
        numeric = all(_as_number(row[n]) is not None for row in filled)
        filled.sort(key=lambda row: _as_number(row[n]) if numeric else str(row[n]).lower(), reverse=down)
        empty = [row for row in rows if row[n] in (None, "")]
        return f"Sorted by {head[n]}: " + _write_table(_beside(path, "sorted", keep), head, filled + empty)
    if action == "filter":
        n, wanted = _column(head, p.get("column")), str(p.get("value") if p.get("value") is not None else "").strip()
        how = str(p.get("condition") or "equals").lower()
        limit = _as_number(wanted)
        if how in ("gt", "lt") and limit is None:
            raise ToolError(f"'{wanted}' is not a number to compare with.")

        def fits(cell: Any) -> bool:
            number = _as_number(cell)
            if how in ("gt", "lt"):
                return number is not None and (number > limit if how == "gt" else number < limit)
            if how == "contains":
                return wanted.lower() in str(cell if cell is not None else "").lower()
            return (number == limit) if number is not None and limit is not None else str(cell or "").strip().lower() == wanted.lower()
        found = [row for row in rows if fits(row[n])]
        if not found:
            raise ToolError(f"No row fits {head[n]} {how} {wanted}. Nothing was saved.")
        return "These fit: " + _write_table(_beside(path, "filtered", keep), head, found)
    text = io.StringIO()
    csv.writer(text).writerows([head, *rows])
    note = f"The table has {len(rows)} rows. About its columns:\n" + "\n".join(
        _describe_column(name, [row[n] for row in rows]) for n, name in enumerate(head[:40]))
    return _ask(path, action or "analyze", p, note, text.getvalue()[:MOST_TEXT])


# ── Sound and film ───────────────────────────────────────────────────────────

def _command(command: list[str], seconds: float) -> str:
    hidden = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=seconds, **hidden)
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"That took longer than {seconds / 60:.0f} minutes and was stopped.") from exc
    except OSError as exc:
        raise ToolError(f"{Path(command[0]).name} could not be started: {exc}") from exc
    if done.returncode:
        reason = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ToolError(f"{Path(command[0]).name} could not do that: {reason[-1][:300] if reason else 'no reason given'}")
    return done.stdout.decode("utf-8", "replace")


def _ffmpeg(new: Path, *arguments: str, seconds: float = 1800) -> str:
    program = shutil.which("ffmpeg")
    if not program:
        raise ToolError("Working with sound and video needs ffmpeg, which is not installed.")
    try:
        _command([program, "-hide_banner", "-loglevel", "error", "-n", *arguments, str(new)], seconds)
    except ToolError:
        new.unlink(missing_ok=True)             # no half-finished files
        raise
    return _saved(new)


def _clock(value: Any, name: str) -> float:
    """'90', '1:30' and '00:01:30' are all ninety seconds."""
    parts = str(value).strip().split(":")
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        raise ToolError(f"{name} has to be a time such as 90 or 1:30, not '{value}'.") from None
    return sum(n * 60 ** power for power, n in enumerate(reversed(numbers)))


def _about_media(path: Path) -> dict:
    program = shutil.which("ffprobe")
    if not program:
        raise ToolError("Looking into sound and video needs ffmpeg, which is not installed.")
    return json.loads(_command([program, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], 30))


def _media(path: Path, action: str, p: dict) -> str:
    film, source = _kind(path) == "video", ("-i", str(path))
    action = action or ("info" if film else "transcribe")
    if action == "info":
        about = _about_media(path)
        total = float(about.get("format", {}).get("duration") or 0)
        said = [f"{int(total // 60)} minutes {int(total % 60)} seconds"]
        for stream in about.get("streams", []):
            if stream.get("codec_type") == "video" and stream.get("width"):
                top, _, bottom = str(stream.get("avg_frame_rate") or "0").partition("/")
                rate = float(top) / float(bottom or 1) if float(bottom or 1) else 0
                said.append(f"{stream['width']} by {stream['height']} pixels, {rate:g} pictures a second")
            elif stream.get("codec_type") == "audio":
                said.append(f"sound: {stream.get('codec_name')}, {stream.get('channels')} channels, {stream.get('sample_rate')} Hz")
        return f"{path.name}: {', '.join(said)}, {readable_size(path.stat().st_size)}."
    if action == "trim":
        start = _clock(p.get("start") or 0, "start")
        end = _clock(p["end"], "end") if p.get("end") else 0
        if end and end <= start:
            raise ToolError("The end has to come after the start.")
        cut = ("-ss", f"{start:g}", *(("-t", f"{end - start:g}") if end else ()))
        return _ffmpeg(_beside(path, "cut"), *cut, *source, *(("-c", "copy") if film else ()))
    if action == "convert":
        ending = str(p.get("format") or ("mp4" if film else "mp3")).lower().strip(". ")
        if ending not in f"{_KINDS['audio']} {_KINDS['video']} gif".split():
            raise ToolError(f"Hexvert does not know the format {ending}.")
        return _ffmpeg(_beside(path, "converted", f".{ending}"), *source)
    if action == "extract_audio":
        return _ffmpeg(_beside(path, "sound", ".mp3"), *source, "-vn", "-q:a", "2")
    if action == "extract_frame" and film:
        moment = _clock(p.get("timestamp") or p.get("start") or 1, "timestamp")
        return _ffmpeg(_beside(path, f"at {moment:g}s", ".jpg"), "-ss", f"{moment:g}", *source, "-frames:v", "1", "-q:v", "2")
    if action == "compress":
        if not film:
            return _ffmpeg(_beside(path, "smaller", ".mp3"), *source, "-b:a", "96k")
        worse = min(40, max(18, _number(p, "quality", 28)))
        said = _ffmpeg(_beside(path, "smaller", ".mp4"), *source, "-c:v", "libx264", "-crf", f"{worse:g}", "-preset", "medium",
                       "-pix_fmt", "yuv420p", "-c:a", "aac")
        return f"It was {readable_size(path.stat().st_size)}. {said}"
    with tempfile.TemporaryDirectory() as folder:           # understanding it: small, one channel, sound only
        small = Path(folder) / "sound.mp3"
        _ffmpeg(small, *source, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k")
        return _ask(path, action, p, _part(small.read_bytes(), "audio/mp3"))


# ── Archives ─────────────────────────────────────────────────────────────────

def _archive(path: Path, action: str, p: dict) -> str:
    unpacker = shutil.which("bsdtar") or (shutil.which("tar") if sys.platform in ("win32", "darwin") else None)
    is_zip = path.suffix.lower() == ".zip"
    single = {".gz": "gzip", ".bz2": "bz2", ".xz": "lzma"}.get(path.suffix.lower())
    if single and not path.stem.lower().endswith(".tar"):       # one compressed file, not an archive of several
        import importlib
        if action != "extract":
            return f"{path.name} holds one file, {path.stem}."
        new = path.with_name(path.stem) if not path.with_name(path.stem).exists() else _beside(path.with_name(path.stem), "unpacked")
        try:
            with importlib.import_module(single).open(path) as packed, open(new, "wb") as plain:
                shutil.copyfileobj(packed, plain)
        except (OSError, EOFError, ValueError) as exc:
            new.unlink(missing_ok=True)
            raise ToolError(f"{path.name} could not be unpacked: {exc}") from exc
        return _saved(new)
    known = is_zip or any(path.name.lower().endswith(e) for _, ends, _ in shutil.get_unpack_formats() for e in ends)
    if not known and not unpacker:
        raise ToolError(f"{path.suffix} archives need the program bsdtar, which is not installed.")
    if action in ("", "list", "info", "custom"):
        if is_zip:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
        elif known:
            import tarfile
            with tarfile.open(path) as archive:
                names = archive.getnames()
        else:
            names = _command([unpacker, "-tf", str(path)], 60).splitlines()
        more = f"\nand {len(names) - 30} more" if len(names) > 30 else ""
        return f"{path.name} holds {len(names)} entries:\n" + "\n".join(names[:30]) + more
    if action == "extract":
        goal = find_path(p["destination"]) if p.get("destination") else path.with_name(path.name.split(".")[0])
        n, first = 2, goal
        while not p.get("destination") and goal.exists():
            goal, n = first.with_name(f"{first.name} {n}"), n + 1
        goal.mkdir(parents=True, exist_ok=True)
        try:
            if known:
                shutil.unpack_archive(path, goal, **({} if is_zip else {"filter": "data"}))
            else:
                _command([unpacker, "-xf", str(path), "-C", str(goal)], 900)
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, ToolError) as exc:
            if not any(goal.iterdir()):
                goal.rmdir()
            raise ToolError(f"{path.name} could not be unpacked: {exc}") from exc
        return f"Unpacked into {goal}: {sum(1 for f in goal.rglob('*') if f.is_file())} files."
    raise ToolError("An archive can be listed or extracted. Extract it first to work with a file in it.")


# ── The tool ─────────────────────────────────────────────────────────────────

_DO: dict[str, Callable[[Path, str, dict], str]] = {
    "image": _image, "pdf": _document, "word": _document, "slides": _document, "text": _document, "code": _document,
    "table": _table, "json": _json, "audio": _media, "video": _media, "archive": _archive,
}
_MODERN = {"doc": "docx", "odt": "docx", "rtf": "docx", "xls": "xlsx", "ods": "xlsx", "ppt": "pptx", "odp": "pptx"}


def file_processor(parameters: dict, player=None) -> str:
    given = str(parameters.get("file_path") or "").strip()
    if not given:
        raise ToolError("Which file? Give its path, or ask the user to drop it on the window.")
    path = Path(given).expanduser()
    path = path if path.is_absolute() else find_path(given)
    if not path.is_file():
        raise ToolError(f"There is no file {path}.")
    action = str(parameters.get("action") or "").strip().lower().replace(" ", "_")
    if not action and parameters.get("instruction"):
        action = "custom"
    if player:
        player.write_log(f"[file] {path.name}: {action.replace('_', ' ') or 'have a look'}")
    kind = _kind(path)
    if kind == "text" and b"\0" in path.read_bytes()[:4000]:
        raise ToolError(f"Hexvert cannot work with {path.suffix or 'this kind of'} files.")
    with tempfile.TemporaryDirectory() as folder:
        if kind == "office":                    # an older format: work on a modern copy, keep the name and place
            modern = _office(path, _MODERN[path.suffix.lower().lstrip(".")], Path(folder))
            said = _DO[_kind(modern)](modern, action, parameters)
            for new in Path(folder).iterdir():
                if new != modern:
                    goal = _beside(path, new.stem.removeprefix(f"{path.stem} - "), new.suffix)
                    shutil.move(new, goal)
                    said = said.replace(str(new), str(goal))
            return said
        return _DO[kind](path, action, parameters)


TOOL = {
    "name": "file_processor",
    "description": "Works on the file the user dropped on the window, or any file by path: understand it (summarize, describe, "
                   "transcribe, explain, or anything in instruction) or change a copy of it (resize, convert, trim, sort, extract).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "file_path": {"type": "STRING", "description": "Leave out for the file that was dropped"},
            "action": {"type": "STRING", "description":
                       "Pictures: describe, ocr, resize, compress, convert, info. PDF, Word, slides, text: summarize, extract_text, "
                       "fix, reformat, to_bullet, word_count, to_word, to_pdf. Tables: analyze, stats, filter, sort, convert. JSON: "
                       "validate, format, to_csv. Code: explain, review, fix, optimize, document, test, run. Sound and video: "
                       "transcribe, trim, convert, compress, extract_audio, extract_frame, info. Archives: list, extract"},
            "instruction": {"type": "STRING", "description": "A wish in words, such as 'translate to Hindi'"},
            "format": {"type": "STRING", "description": "For convert, such as mp3 or png"},
            "width": {"type": "INTEGER"}, "height": {"type": "INTEGER"},
            "scale": {"type": "NUMBER", "description": "0.5 is half the size"},
            "quality": {"type": "INTEGER"},
            "start": {"type": "STRING", "description": "For trim: seconds or 1:30"},
            "end": {"type": "STRING", "description": "For trim"},
            "timestamp": {"type": "STRING", "description": "For extract_frame"},
            "column": {"type": "STRING", "description": "For filter and sort"},
            "value": {"type": "STRING", "description": "For filter"},
            "condition": {"type": "STRING", "enum": ["equals", "contains", "gt", "lt"]},
            "ascending": {"type": "BOOLEAN"},
            "save": {"type": "BOOLEAN", "description": "False to only hear the answer"},
            "destination": {"type": "STRING", "description": "Folder for extract"},
        },
    },
    "handler": file_processor,
}
