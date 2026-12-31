"""
actions/reminder.py — A notification at a set time, even when Hexvert is closed.

The operating system keeps the appointment: a user timer on Linux, the Task
Scheduler on Windows, launchd on macOS. Nothing of Hexvert has to run then.
"""
from __future__ import annotations

import json
import logging
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Sequence
from uuid import uuid4
from xml.sax.saxutils import escape

from core.paths import get_reminders_dir
from core.tool_host import ToolError

log = logging.getLogger("hexvert.reminder")

TITLE = "Hexvert Reminder"


def _command(args: Sequence[str], text: str = "") -> str:
    """Run a system tool; '' when it worked, else what it said."""
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(args, input=text or None, capture_output=True, text=True, timeout=20, **hidden)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return "" if done.returncode == 0 else (done.stderr or done.stdout).strip() or f"{args[0]} did not work"


# ── Linux ────────────────────────────────────────────────────────────────────

def _on_linux(when: datetime, text: str, job: str) -> str:
    if shutil.which("notify-send"):
        show = ["notify-send", "--app-name=Hexvert", "--icon=alarm-symbolic", "--expire-time=15000", TITLE, text]
    else:
        show = ["gdbus", "call", "--session", "--dest=org.freedesktop.Notifications",
                "--object-path=/org/freedesktop/Notifications", "--method=org.freedesktop.Notifications.Notify",
                "Hexvert", "0", "", TITLE, text, "[]", "{}", "15000"]
    problems = []
    if shutil.which("systemd-run"):
        # systemd expands $ and % in the command, so they are doubled.
        safe = [part.replace("%", "%%").replace("$", "$$") for part in show]
        problem = _command(["systemd-run", "--user", "--collect", f"--unit={job}", "--timer-property=AccuracySec=1s",
                            f"--on-calendar={when:%Y-%m-%d %H:%M:%S}", *safe])
        if not problem:
            return ""
        problems.append(problem)
    if shutil.which("at"):
        problem = _command(["at", when.strftime("%H:%M"), when.strftime("%Y-%m-%d")], shlex.join(show) + "\n")
        if not problem:
            return ""
        problems.append(problem)
    return "; ".join(problems) or "neither systemd nor the at command is available"


# ── Windows ──────────────────────────────────────────────────────────────────

_TOAST = r"""
$ErrorActionPreference = 'Stop'
try {
  [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
  [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime]
  $toast = New-Object Windows.Data.Xml.Dom.XmlDocument
  $toast.LoadXml('@TOAST@')
  $app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($toast))
  Start-Sleep -Seconds 2
} catch {
  [void](New-Object -ComObject WScript.Shell).Popup('@TEXT@', 60, '@TITLE@', 64)
}
Remove-Item -LiteralPath $PSCommandPath
"""


def _toast_script(text: str) -> str:
    def quoted(s: str) -> str:
        return s.replace("'", "''")
    toast = ('<toast duration="long"><visual><binding template="ToastGeneric">'
             f"<text>{escape(TITLE)}</text><text>{escape(text)}</text></binding></visual>"
             '<audio src="ms-winsoundevent:Notification.Reminder"/></toast>')
    return _TOAST.replace("@TOAST@", quoted(toast)).replace("@TEXT@", quoted(text)).replace("@TITLE@", TITLE)


def _task_xml(when: datetime, script: Path) -> str:
    arguments = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script}"'
    end = when + timedelta(days=1)
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<Triggers><TimeTrigger><StartBoundary>{when:%Y-%m-%dT%H:%M:%S}</StartBoundary><EndBoundary>{end:%Y-%m-%dT%H:%M:%S}</EndBoundary></TimeTrigger></Triggers>
<Settings><StartWhenAvailable>true</StartWhenAvailable><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><DeleteExpiredTaskAfter>P1D</DeleteExpiredTaskAfter></Settings>
<Actions><Exec><Command>powershell.exe</Command><Arguments>{escape(arguments)}</Arguments></Exec></Actions>
</Task>"""


def _on_windows(when: datetime, text: str, job: str) -> str:
    folder = get_reminders_dir()
    script, task = folder / f"{job}.ps1", folder / f"{job}.xml"
    script.write_text(_toast_script(text), encoding="utf-8-sig")
    task.write_text(_task_xml(when, script), encoding="utf-16")
    problem = _command(["schtasks", "/Create", "/TN", job, "/XML", str(task)])
    task.unlink(missing_ok=True)
    if problem:
        script.unlink(missing_ok=True)
    return problem


# ── macOS ────────────────────────────────────────────────────────────────────

def _on_mac(when: datetime, text: str, job: str) -> str:
    label = f"com.hexvert.{job}"
    file = Path.home() / "Library/LaunchAgents" / f"{label}.plist"
    file.parent.mkdir(parents=True, exist_ok=True)
    show = shlex.join(["osascript", "-e", "on run argv", "-e",
                       'display notification (item 1 of argv) with title (item 2 of argv) sound name "Glass"',
                       "-e", "end run", text, TITLE])
    # launchd repeats a date every year, so the job removes itself after the first time.
    once = f"{show}; rm -f {shlex.quote(str(file))}; launchctl remove {shlex.quote(label)}"
    file.write_bytes(plistlib.dumps({
        "Label": label, "ProgramArguments": ["/bin/sh", "-c", once],
        "StartCalendarInterval": {"Month": when.month, "Day": when.day, "Hour": when.hour, "Minute": when.minute},
    }))
    problem = _command(["launchctl", "load", str(file)])
    if problem:
        file.unlink(missing_ok=True)
    return problem


# ── Which are set ────────────────────────────────────────────────────────────
# The systems keep the appointment but cannot tell what it was about, so that is written down here.

_writing = threading.Lock()


def _ledger() -> Path:
    return get_reminders_dir() / "reminders.json"


def _waiting(now: datetime) -> list[dict]:
    """The reminders that are still to come, the next one first."""
    try:
        kept = json.loads(_ledger().read_text(encoding="utf-8"))
        return sorted((r for r in kept if datetime.fromisoformat(r["when"]) > now), key=lambda r: r["when"])
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("The list of reminders cannot be read")
        return []


def _write(reminders: list[dict]) -> None:
    file = _ledger()
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(reminders, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:              # the reminder itself is set all the same
        log.warning("The list of reminders was not saved: %s", exc)


def _said(r: dict) -> str:
    return f"{r['text']} ({datetime.fromisoformat(r['when']):%A %d %B at %H:%M})"


def _take_back(job: str) -> str:
    """Remove it from the system; '' when that worked."""
    if sys.platform == "win32":
        (get_reminders_dir() / f"{job}.ps1").unlink(missing_ok=True)
        return _command(["schtasks", "/Delete", "/TN", job, "/F"])
    if sys.platform == "darwin":
        label = f"com.hexvert.{job}"
        (Path.home() / "Library/LaunchAgents" / f"{label}.plist").unlink(missing_ok=True)
        return _command(["launchctl", "remove", label])
    return _command(["systemctl", "--user", "stop", f"{job}.timer"])


def _list(now: datetime) -> str:
    waiting = _waiting(now)
    return "Reminders set: " + "; ".join(map(_said, waiting)) + "." if waiting else "No reminders are set."


def _cancel(which: str, now: datetime) -> str:
    """The one that fits the words; without words the one that was set last; all with "all"."""
    with _writing:
        waiting = _waiting(now)
        if not waiting:
            raise ToolError("There is no reminder that is still to come.")
        words = {w for w in re.findall(r"\w+", which.lower()) if len(w) > 2}
        if which.strip().lower() in ("all", "everything", "all reminders"):
            chosen = waiting
        elif words:
            fits = {r["job"]: len(words & set(re.findall(r"\w+", r["text"].lower()))) for r in waiting}
            best = max(fits.values())
            chosen = [r for r in waiting if best and fits[r["job"]] == best]
            if len(chosen) != 1:
                raise ToolError(("Several fit. " if chosen else f"None is about '{which}'. ") + "Set are: "
                                + "; ".join(map(_said, waiting)) + ". Ask which one, or give its words as message.")
        else:
            chosen = [max(waiting, key=lambda r: r.get("made", ""))]
        failed = {r["job"]: problem for r in chosen if (problem := _take_back(r["job"]))}
        _write([r for r in waiting if r not in chosen or r["job"] in failed])
    if failed:
        raise ToolError(f"The system did not remove it: {next(iter(failed.values()))[:200]}")
    return "Removed: " + "; ".join(map(_said, chosen)) + "."


# ── The tool ─────────────────────────────────────────────────────────────────

def _moment(day: str, clock: str) -> datetime:
    for shape in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %I:%M %p"):
        try:
            return datetime.strptime(f"{day} {clock}", shape)
        except ValueError:
            continue
    raise ToolError(f"'{day} {clock}' is not a date and time. Use a date like 2026-12-31 and a time like 18:30.")


def _when(parameters: dict, now: datetime) -> datetime:
    minutes, clock = parameters.get("in_minutes"), str(parameters.get("time") or "").strip()
    if minutes not in (None, "") and not clock:
        try:
            return now + timedelta(minutes=float(minutes))
        except (ValueError, OverflowError) as exc:
            raise ToolError(f"'{minutes}' is not a number of minutes.") from exc
    if not clock:
        raise ToolError("Say when: in_minutes, or a time with its date.")
    day = str(parameters.get("date") or "").strip()
    when = _moment(day or f"{now:%Y-%m-%d}", clock)
    return when if day or when > now else when + timedelta(days=1)      # a time alone is the next one


def reminder(parameters: dict, player=None) -> str:
    now, action = datetime.now(), str(parameters.get("action") or "set").strip().lower()
    if action == "list":
        return _list(now)
    if action == "cancel":
        return _cancel(str(parameters.get("message") or ""), now)
    text = " ".join(str(parameters.get("message") or "Reminder").split())[:200]
    when = _when(parameters, now)
    if when <= now:
        raise ToolError(f"{when:%d %B %Y %H:%M} is in the past; it is {now:%d %B %Y %H:%M} now. No reminder was set.")
    job = f"HexvertReminder-{when:%Y%m%d-%H%M}-{uuid4().hex[:6]}"
    schedule = {"win32": _on_windows, "darwin": _on_mac}.get(sys.platform, _on_linux)
    problem = schedule(when, text, job)
    if problem:
        raise ToolError(f"The system did not accept the reminder: {problem[:200]}. "
                        "add_task with a due time works too, as long as Hexvert is open then.")
    with _writing:
        _write([*_waiting(now), {"job": job, "when": f"{when:%Y-%m-%dT%H:%M:%S}", "text": text, "made": now.isoformat()}])
    if player:
        player.write_log(f"SYS: Reminder set for {when:%d %b %H:%M}: {text}")
    return f"Reminder set for {when:%A %d %B at %H:%M}: {text}"


TOOL = {
    "name": "reminder",
    "description": "Reminders, alarms and timers: a notification at a time or after some minutes, even if Hexvert is closed then. "
                   "Also lists the ones that are set and cancels one.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["set", "list", "cancel"], "description": "set if left out"},
            "message": {"type": "STRING", "description": "What to remind the user of. To cancel: words of that reminder, "
                                                         "all, or nothing for the one set last"},
            "in_minutes": {"type": "NUMBER", "description": "For 'in 20 minutes' or a timer; then no date and time"},
            "date": {"type": "STRING", "description": "Such as 2026-12-31; today if left out"},
            "time": {"type": "STRING", "description": "24 hours, such as 18:30"},
        },
    },
    "handler": reminder,
}
