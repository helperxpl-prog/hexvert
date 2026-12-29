"""
core/carry_over.py — Brings settings, keys, memory and history over from before
the app was renamed.

Up to version 1.1 the app was called BT-7274 and kept its files in folders of
that name. The first time Hexvert looks for its own folders, whatever the old
ones hold is copied across and adjusted to the new names. The old folders are
only ever read, so going back to the earlier version still works, and a file
that already exists in the new folder is never replaced.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("hexvert.carry_over")

OLD_NAME = {"hexvert": "bt-7274", "Hexvert": "BT-7274"}
MARKER = ".carried_over"

# Rebuilt on demand, or part of the old program rather than of the user's data.
_SKIP_TOP = {"cache", "logs", "_internal", "bt-7274", "bt-7274.exe", "install_linux.sh",
             "license", "readme.md", MARKER}
_SKIP_SUFFIX = ("-wal", "-shm", "-journal", ".tmp")
_THEIR_OWN = {"plugins", "skills", "captures", "voices", "vault"}      # copied as they are

_CONFIG_KEYS = {"active_titan": "active_unit", "bt_suite": "suite",
                "pilot_lock_enabled": "owner_lock_enabled"}
_SUITE_KEYS = {"auto_switch_titan": "auto_switch_unit", "titan_override_sec": "unit_override_sec",
               "titan_voice_identity": "unit_voice_identity", "titan_chime_enabled": "unit_chime_enabled"}

# Text the app itself wrote into the memory file, and what it writes today.
_SEEDED = {
    "BT-7274 Vanguard-Class Titan": ("identity", "persona"),
    "Protocol 1: Link to Pilot. Protocol 2: Uphold the Mission. Protocol 3: Protect the Pilot.":
        ("preferences", "directives"),
    "BT-7274 from Titanfall 2: calm, tactical, analytical, loyal, and concise.":
        ("preferences", "persona_preference"),
    "Direct, tactical, concise, respectful, executing computer actions immediately.":
        ("preferences", "chat_style_notes"),
    "User is the Pilot. Mutual trust and tactical synergy.": ("relationships", "user"),
}

# Names that were shown in the old app, for text the user can still read, such as saved chats.
_SPOKEN = (
    (re.compile(r"\bBT[- ]?7274\b(?!-)", re.I), "Hexvert"),
    (re.compile(r"(?<![\w/.\\-])BT(?![\w/.\\-])"), "Hexvert"),
    (re.compile(r"\bPilot\b"), "Operator"),
    (re.compile(r"\b(VANGUARD|SCORCH|NORTHSTAR|RONIN|LEGION|MONARCH|Vanguard|Scorch|Northstar|Ronin|Legion|Monarch)\b"),
     lambda m: _unit(m[1]).upper() if m[1].isupper() else _unit(m[1]).capitalize()),
)

_lock = threading.RLock()
_checked: set[str] = set()


def app_folder(base: Path) -> Path:
    """The app's own folder, `base`, filled from the old one on first use."""
    key = str(base)
    if key in _checked:
        return base
    with _lock:
        if key not in _checked:
            _checked.add(key)
            old = base.with_name(OLD_NAME.get(base.name, base.name))
            try:
                if old != base and old.is_dir() and not (base / MARKER).exists():
                    carry_over(old, base)
            except Exception as exc:
                log.warning("Could not bring over %s: %s", old, exc)
    return base


def carry_over(old: Path, new: Path) -> int:
    """Copy everything from `old` that `new` does not have yet; returns the file count."""
    new.mkdir(parents=True, exist_ok=True)
    copied = failed = 0
    for src in sorted(old.rglob("*")):
        rel = src.relative_to(old)
        if (rel.parts[0].lower() in _SKIP_TOP or src.name.endswith(_SKIP_SUFFIX)
                or src.is_symlink() or not src.is_file()):
            continue
        dst = new / _new_name(rel)
        if dst.exists():
            continue
        try:
            _bring(src, dst, rel, old, new)
            copied += 1
        except Exception as exc:
            failed += 1
            log.warning("Could not bring over %s: %s", rel, exc)
    if not failed:
        (new / MARKER).write_text("Settings and history copied from the earlier version.\n", encoding="utf-8")
    log.info("Brought over %d files from %s", copied, old)
    return copied


def bring_project_data(project_data: Path, data_dir: Path) -> None:
    """Run from its source folder, the old app kept a few files in `data/` there."""
    names = {"bt_memory.db": "adaptive_memory.db", "bt_triggers.json": "hexvert_triggers.json",
             "bt_calendar.ics": "hexvert_calendar.ics", "voiceprints.json": "voiceprints.json"}
    for old_name, new_name in names.items():
        src, dst = project_data / old_name, data_dir / new_name
        if src.is_file() and not dst.exists():
            try:
                _bring(src, dst, Path(old_name), project_data, data_dir)
            except Exception as exc:
                log.warning("Could not bring over %s: %s", src, exc)


# ── One file ─────────────────────────────────────────────────────────────────

def _new_name(rel: Path) -> Path:
    if rel.parts[0] in _THEIR_OWN:
        return rel
    return rel.with_name(re.sub(r"^bt(?=[_.])", "hexvert", rel.name))


def _bring(src: Path, dst: Path, rel: Path, old: Path, new: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    tmp.unlink(missing_ok=True)
    own = rel.parts[0] not in _THEIR_OWN
    try:
        if own and src.suffix == ".db":
            _copy_database(src, tmp)
        elif own and src.suffix == ".json":
            tmp.write_text(_json_text(src, rel, old, new), encoding="utf-8")
        elif rel.name == ".env":
            text = src.read_text(encoding="utf-8")
            tmp.write_text(re.sub(r"(?m)^(\s*(?:export\s+)?)BT_", r"\1HEXVERT_", text), encoding="utf-8")
        else:
            shutil.copyfile(src, tmp)
        shutil.copystat(src, tmp)          # private files stay private
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _json_text(src: Path, rel: Path, old: Path, new: Path) -> str:
    text = src.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        return text                        # damaged already; leave it for the app to report
    change: Callable[[Any], Any] | None = {
        "api_keys.json": _config, "long_term.json": _long_term, "routines.json": _routines}.get(rel.name)
    if change:
        data = change(data)
    return json.dumps(_moved_paths(data, str(old), str(new)), indent=2, ensure_ascii=False)


def _moved_paths(value: Any, old: str, new: str) -> Any:
    if isinstance(value, str):
        return new + value[len(old):] if value.startswith(old) else value
    if isinstance(value, list):
        return [_moved_paths(v, old, new) for v in value]
    if isinstance(value, dict):
        return {(_moved_paths(k, old, new)): _moved_paths(v, old, new) for k, v in value.items()}
    return value


def _unit(name: Any) -> str:
    from core.unit_modes import FORMER_IDS
    text = str(name or "").strip().lower()
    return FORMER_IDS.get(text, text)


def _spoken(text: Any) -> Any:
    if isinstance(text, str):
        for pattern, new in _SPOKEN:
            text = pattern.sub(new, text)
    return text


def _config(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    data = {_CONFIG_KEYS.get(k, k): v for k, v in data.items()}
    if "active_unit" in data:
        data["active_unit"] = _unit(data["active_unit"])
    if isinstance(data.get("suite"), dict):
        data["suite"] = {_SUITE_KEYS.get(k, k): v for k, v in data["suite"].items()}
    if str(data.get("assistant_name", "")).strip().lower() in ("bt-7274", "bt 7274", "bt7274", "bt"):
        data["assistant_name"] = "Hexvert"
    if data.get("user_name") == "Pilot":
        data["user_name"] = "Operator"
    # New documents go to a folder with the new name. The old folder stays where it is.
    folder = str(data.get("workspace_output_dir") or "")
    if Path(folder).name in ("BT-7274", "bt-7274"):
        data["workspace_output_dir"] = str(Path(folder).with_name("Hexvert"))
    return data


def _long_term(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    from memory.memory_manager import _default_base_memory
    fresh = _default_base_memory()
    for section in data.values():
        if not isinstance(section, dict):
            continue
        for key, entry in list(section.items()):
            value = entry.get("value") if isinstance(entry, dict) else None
            if value in _SEEDED:
                part, name = _SEEDED[value]
                del section[key]
                section[name] = {**entry, "value": fresh[part][name]["value"]}
            elif key == "callsign" and value == "Pilot":
                entry["value"] = "Operator"
            elif isinstance(entry, dict):
                entry["value"] = _spoken(value)
    return data


def _routines(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _routines(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_routines(v) for v in data]
    if isinstance(data, str):
        return re.sub(r"(?im)^(\s*)titan\s+(\S+)", lambda m: f"{m[1]}unit {_unit(m[2])}", data)
    return data


def _copy_database(src: Path, tmp: Path) -> None:
    """SQLite's own backup gives a whole copy even while the old app is open."""
    source = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
    target = sqlite3.connect(tmp)
    try:
        source.backup(target)
        with target:
            _rename_in_database(target)
        target.execute("PRAGMA journal_mode=DELETE")
    finally:
        source.close()
        target.close()


def _rename_in_database(db: sqlite3.Connection) -> None:
    from core.unit_modes import FORMER_IDS
    tables = [r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql NOT LIKE 'CREATE VIRTUAL%'")]
    for table in tables:
        columns = {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}
        for old, new in (("titan_scope", "unit_scope"), ("linked_titan", "linked_unit")):
            if old in columns and new not in columns:
                db.execute(f'ALTER TABLE "{table}" RENAME COLUMN {old} TO {new}')
                columns.add(new)
        for column in columns & {"unit_scope", "linked_unit", "scope_tag"}:
            for old, new in FORMER_IDS.items():
                db.execute(f'UPDATE "{table}" SET {column}=? WHERE lower({column})=?', (new, old))
                db.execute(f'UPDATE "{table}" SET {column}=? WHERE lower({column})=?', (f"unit:{new}", f"titan:{old}"))
    if "messages" in tables:               # saved chats
        columns = {r[1] for r in db.execute('PRAGMA table_info("messages")')}
        if {"id", "role", "name", "text"} <= columns:
            for ident, name, text in db.execute("SELECT id, name, text FROM messages WHERE role='ai'").fetchall():
                unit = _unit(name)
                name = unit.upper() if unit != str(name or "").strip().lower() else str(_spoken(name) or "").upper()
                db.execute("UPDATE messages SET name=?, text=? WHERE id=?",
                           (name, _spoken(text), ident))
    if "adaptive_memories" in tables:
        db.execute("UPDATE adaptive_memories SET content='Operator' "
                   "WHERE key='user.preferred_address' AND content='Pilot'")
        try:
            db.execute("INSERT INTO adaptive_memories_fts(adaptive_memories_fts) VALUES('rebuild')")
        except sqlite3.OperationalError:
            pass                           # no full-text index in this one
