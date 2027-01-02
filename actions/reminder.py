"""
actions/reminder.py — A notification at a set time, even when Hexvert is closed.

The operating system keeps the appointment: a user timer on Linux, the Task
Scheduler on Windows, launchd on macOS. Nothing of Hexvert has to run then.
One that repeats (every day, on some weekdays, every month or year) is one
appointment that the system keeps until it is cancelled.
"""
from __future__ import annotations

import calendar
import json
import logging
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple, Optional, Sequence
from uuid import uuid4
from xml.sax.saxutils import escape

from core.paths import get_reminders_dir
from core.tool_host import ToolError

log = logging.getLogger("hexvert.reminder")

TITLE = "Hexvert Reminder"


_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


class Repeat(NamedTuple):
    every: str                      # day, week, month or year
    days: tuple[int, ...] = ()      # of the week, Monday is 0
    day: int = 0                    # of the month; in a shorter month it is the last one

    def said(self, when: datetime) -> str:
        clock = f"at {when:%H:%M}"
        if self.every == "day":
            return f"every day {clock}"
        if self.every == "week":
            return f"every {'weekday' if self.days == (0, 1, 2, 3, 4) else ' and '.join(_DAYS[d] for d in self.days)} {clock}"
        if self.every == "year":
            return f"every year on {when.day} {when:%B} {clock}"
        return f"on {'the last day' if self.day == 31 else f'day {self.day}'} of every month {clock}"

    def next(self, first: datetime, now: datetime) -> datetime:
        """The first time after `now`."""
        def fits(day: date) -> bool:
            if self.every == "week":
                return day.weekday() in self.days
            if self.every == "month":
                return day.day == min(self.day, calendar.monthrange(day.year, day.month)[1])
            return self.every == "day" or (day.month, day.day) == (first.month, first.day)
        day = now.date() if datetime.combine(now.date(), first.time()) > now else now.date() + timedelta(days=1)
        for ahead in range(366 * 8 + 3):            # 29 February comes every four years, once in a century every eight
            if fits(day + timedelta(days=ahead)):
                return datetime.combine(day + timedelta(days=ahead), first.time())
        raise ToolError("There is no such day.")


def _command(args: Sequence[str], text: str = "") -> str:
    """Run a system tool; '' when it worked, else what it said."""
    hidden = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(args, input=text or None, capture_output=True, text=True, timeout=20, **hidden)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    return "" if done.returncode == 0 else (done.stderr or done.stdout).strip() or f"{args[0]} did not work"


# ── Linux ────────────────────────────────────────────────────────────────────

def _calendar_linux(when: datetime, repeat: Optional[Repeat]) -> list[str]:
    clock = f"{when:%H:%M:%S}"
    if repeat is None:
        return [f"{when:%Y-%m-%d} {clock}"]
    if repeat.every == "week":
        return [f"{','.join(_DAYS[d][:3] for d in repeat.days)} *-*-* {clock}"]
    if repeat.every == "day":
        return [f"*-*-* {clock}"]
    if repeat.every == "year":
        return [f"*-{when:%m-%d} {clock}"]
    if repeat.day == 31:
        return [f"*-*~01 {clock}"]                      # the last day of every month
    return [f"*-*-{repeat.day:02d} {clock}"] + ([f"*-02~01 {clock}"] if repeat.day > 28 else [])


def _units_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def _unit_text(text: str) -> str:
    """One argument in a systemd file."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _with_systemd(when: datetime, show: list[str], job: str, repeat: Optional[Repeat]) -> str:
    """As files, because what systemd-run sets is forgotten when the computer restarts."""
    folder = _units_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # Just after the login nothing can show a notification yet, so it is tried again for a while.
        (folder / f"{job}.service").write_text(
            f"[Unit]\nDescription=Hexvert reminder\nStartLimitIntervalSec=3600\nStartLimitBurst=30\n\n[Service]\nType=oneshot\n"
            f"ExecStart={' '.join(map(_unit_text, [shutil.which(show[0]) or show[0], *show[1:]]))}\nRestart=on-failure\nRestartSec=20\n",
            encoding="utf-8")
        (folder / f"{job}.timer").write_text(
            "[Unit]\nDescription=Hexvert reminder\n\n[Timer]\n" + "".join(f"OnCalendar={c}\n" for c in _calendar_linux(when, repeat))
            + "AccuracySec=1s\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n", encoding="utf-8")
    except OSError as exc:
        _drop_units(job)
        return str(exc)
    problem = _command(["systemctl", "--user", "daemon-reload"]) or _command(["systemctl", "--user", "enable", "--now", f"{job}.timer"])
    if problem:
        _drop_units(job)
    return problem


def _drop_units(job: str) -> None:
    for ending in ("service", "timer"):
        (_units_dir() / f"{job}.{ending}").unlink(missing_ok=True)
    (_units_dir() / "timers.target.wants" / f"{job}.timer").unlink(missing_ok=True)


def _on_linux(when: datetime, text: str, job: str, repeat: Optional[Repeat] = None) -> str:
    if shutil.which("notify-send"):
        show = ["notify-send", "--app-name=Hexvert", "--icon=alarm-symbolic", "--expire-time=15000", "--", TITLE, text]
    else:
        show = ["gdbus", "call", "--session", "--dest=org.freedesktop.Notifications",
                "--object-path=/org/freedesktop/Notifications", "--method=org.freedesktop.Notifications.Notify",
                "Hexvert", "0", "", TITLE, text, "[]", "{}", "15000"]
    problems = []
    if shutil.which("systemctl"):
        problem = _with_systemd(when, show, job, repeat)
        if not problem:
            return ""
        problems.append(problem)
    if shutil.which("at") and repeat is None:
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
@ONCE@
"""


def _toast_script(text: str, once: bool = True) -> str:
    def quoted(s: str) -> str:
        return s.replace("'", "''")
    toast = ('<toast duration="long"><visual><binding template="ToastGeneric">'
             f"<text>{escape(TITLE)}</text><text>{escape(text)}</text></binding></visual>"
             '<audio src="ms-winsoundevent:Notification.Reminder"/></toast>')
    return _TOAST.replace("@TOAST@", quoted(toast)).replace("@TEXT@", quoted(text)).replace("@TITLE@", TITLE) \
        .replace("@ONCE@", "Remove-Item -LiteralPath $PSCommandPath" if once else "")


def _triggers(when: datetime, repeat: Optional[Repeat]) -> str:
    start = f"<StartBoundary>{when:%Y-%m-%dT%H:%M:%S}</StartBoundary>"
    if repeat is None:
        return f"<TimeTrigger>{start}<EndBoundary>{when + timedelta(days=1):%Y-%m-%dT%H:%M:%S}</EndBoundary></TimeTrigger>"

    def on(inner: str) -> str:
        return f"<CalendarTrigger>{start}{inner}</CalendarTrigger>"

    def monthly(day: object, months: Sequence[int]) -> str:
        return on(f"<ScheduleByMonth><DaysOfMonth><Day>{day}</Day></DaysOfMonth>"
                  f"<Months>{''.join(f'<{_MONTHS[m - 1]}/>' for m in months)}</Months></ScheduleByMonth>")
    if repeat.every == "day":
        return on("<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>")
    if repeat.every == "week":
        return on(f"<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek>{''.join(f'<{_DAYS[d]}/>' for d in repeat.days)}</DaysOfWeek></ScheduleByWeek>")
    if repeat.every == "year":
        return monthly(when.day, [when.month])
    if repeat.day == 31:
        return monthly("Last", range(1, 13))
    if repeat.day > 28:
        return monthly(repeat.day, [m for m in range(1, 13) if m != 2]) + monthly("Last", [2])
    return monthly(repeat.day, range(1, 13))


def _task_xml(when: datetime, script: Path, repeat: Optional[Repeat] = None) -> str:
    arguments = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script}"'
    remove = "" if repeat else "<DeleteExpiredTaskAfter>P1D</DeleteExpiredTaskAfter>"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<Triggers>{_triggers(when, repeat)}</Triggers>
<Settings><StartWhenAvailable>true</StartWhenAvailable><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>{remove}</Settings>
<Actions><Exec><Command>powershell.exe</Command><Arguments>{escape(arguments)}</Arguments></Exec></Actions>
</Task>"""


def _on_windows(when: datetime, text: str, job: str, repeat: Optional[Repeat] = None) -> str:
    folder = get_reminders_dir()
    script, task = folder / f"{job}.ps1", folder / f"{job}.xml"
    script.write_text(_toast_script(text, once=repeat is None), encoding="utf-8-sig")
    task.write_text(_task_xml(when, script, repeat), encoding="utf-16")
    problem = _command(["schtasks", "/Create", "/TN", job, "/XML", str(task)])
    task.unlink(missing_ok=True)
    if problem:
        script.unlink(missing_ok=True)
    return problem


# ── macOS ────────────────────────────────────────────────────────────────────

def _calendar_mac(when: datetime, repeat: Optional[Repeat]) -> dict | list[dict]:
    clock = {"Hour": when.hour, "Minute": when.minute}
    if repeat is None or repeat.every == "year":
        return {"Month": when.month, "Day": when.day, **clock}
    if repeat.every == "day":
        return clock
    if repeat.every == "week":
        return [{"Weekday": (d + 1) % 7, **clock} for d in repeat.days]         # Sunday is 0 there
    if repeat.day <= 28:
        return {"Day": repeat.day, **clock}
    return [{"Month": m, "Day": min(repeat.day, 28 if m == 2 else calendar.monthrange(2027, m)[1]), **clock} for m in range(1, 13)]


def _on_mac(when: datetime, text: str, job: str, repeat: Optional[Repeat] = None) -> str:
    label = f"com.hexvert.{job}"
    file = Path.home() / "Library/LaunchAgents" / f"{label}.plist"
    file.parent.mkdir(parents=True, exist_ok=True)
    show = shlex.join(["osascript", "-e", "on run argv", "-e",
                       'display notification (item 1 of argv) with title (item 2 of argv) sound name "Glass"',
                       "-e", "end run", text, TITLE])
    # launchd repeats a date every year, so the job removes itself after the first time.
    once = f"{show}; rm -f {shlex.quote(str(file))}; launchctl remove {shlex.quote(label)}"
    file.write_bytes(plistlib.dumps({
        "Label": label, "ProgramArguments": ["/bin/sh", "-c", show if repeat else once],
        "StartCalendarInterval": _calendar_mac(when, repeat),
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


def _repeat_of(r: dict) -> Optional[Repeat]:
    kept = r.get("repeat")
    return Repeat(kept["every"], tuple(kept["days"]), kept["day"]) if kept else None


def _waiting(now: datetime) -> list[dict]:
    """The reminders that are still to come, the next one first."""
    try:
        coming = []
        for r in json.loads(_ledger().read_text(encoding="utf-8")):
            repeat, when = _repeat_of(r), datetime.fromisoformat(r["when"])
            if repeat and when <= now:
                when = repeat.next(when, now)
            if when > now:
                coming.append({**r, "when": f"{when:%Y-%m-%dT%H:%M:%S}"})
        return sorted(coming, key=lambda r: r["when"])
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
    when, repeat = datetime.fromisoformat(r["when"]), _repeat_of(r)
    return f"{r['text']} ({repeat.said(when)}, next on {when:%A %d %B})" if repeat else f"{r['text']} ({when:%A %d %B at %H:%M})"


def _clear_old_units(waiting: list[dict]) -> None:
    """The files of reminders that are over. Each keeps its name, so one that is not on the list and long past is done."""
    if not sys.platform.startswith("linux"):
        return
    keep, yesterday = {r["job"] for r in waiting}, f"{datetime.now() - timedelta(days=2):%Y%m%d}"
    for timer in _units_dir().glob("HexvertReminder-*.timer"):
        if timer.stem not in keep and timer.stem.split("-")[1] < yesterday and "Repeat" not in timer.stem:
            _drop_units(timer.stem)


def _take_back(job: str) -> str:
    """Remove it from the system; '' when that worked."""
    if sys.platform == "win32":
        (get_reminders_dir() / f"{job}.ps1").unlink(missing_ok=True)
        return _command(["schtasks", "/Delete", "/TN", job, "/F"])
    if sys.platform == "darwin":
        label = f"com.hexvert.{job}"
        (Path.home() / "Library/LaunchAgents" / f"{label}.plist").unlink(missing_ok=True)
        return _command(["launchctl", "remove", label])
    if not (_units_dir() / f"{job}.timer").exists():           # set by an older Hexvert
        return _command(["systemctl", "--user", "stop", f"{job}.timer"])
    problem = _command(["systemctl", "--user", "disable", "--now", f"{job}.timer"])
    _drop_units(job)
    _command(["systemctl", "--user", "daemon-reload"])
    return problem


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


def _repeating(parameters: dict, when: datetime) -> Optional[Repeat]:
    wish = str(parameters.get("repeat") or "").strip().lower()
    days = [str(d).strip().lower()[:3] for d in parameters.get("days") or []]
    if wish in ("", "none", "no", "once") and not days:
        return None
    if wish in ("monthly", "month"):
        return Repeat("month", day=when.day)
    if wish in ("yearly", "year"):
        return Repeat("year")
    if wish in ("weekdays", "workdays"):
        return Repeat("week", (0, 1, 2, 3, 4))
    short = [d.lower()[:3] for d in _DAYS]
    if wish in ("weekly", "week") or days:
        strange = [d for d in days if d not in short]
        if strange:
            raise ToolError("Give the days as monday, tuesday and so on. No reminder was set.")
        chosen = tuple(sorted({short.index(d) for d in days})) or (when.weekday(),)
        return Repeat("day") if len(chosen) == 7 else Repeat("week", chosen)
    if wish in ("daily", "day"):
        return Repeat("day")
    raise ToolError(f"'{wish}' is no way to repeat. Use daily, weekdays, weekly, monthly or yearly. No reminder was set.")


def set_reminder(text: str, when: datetime, repeat: Optional[Repeat] = None) -> tuple[str, datetime]:
    """Give it to the system and write it down. The name it has there, and when it comes first."""
    now = datetime.now()
    if repeat and (when <= now or repeat.next(when, when - timedelta(seconds=1)) != when):
        when = repeat.next(when, max(now, when))
    if when <= now:
        raise ToolError(f"{when:%d %B %Y %H:%M} is in the past; it is {now:%d %B %Y %H:%M} now. No reminder was set.")
    job = f"HexvertReminder-{when:%Y%m%d-%H%M}-{'Repeat-' if repeat else ''}{uuid4().hex[:6]}"
    problem = {"win32": _on_windows, "darwin": _on_mac}.get(sys.platform, _on_linux)(when, text, job, repeat)
    if problem:
        raise ToolError(f"The system did not accept the reminder: {problem[:200]}. "
                        "add_task with a due time works too, as long as Hexvert is open then.")
    entry = {"job": job, "when": f"{when:%Y-%m-%dT%H:%M:%S}", "text": text, "made": now.isoformat()}
    if repeat:
        entry["repeat"] = repeat._asdict()
    with _writing:
        waiting = [*_waiting(now), entry]
        _write(waiting)
    _clear_old_units(waiting)
    return job, when


def drop_reminder(job: str) -> None:
    """For a part of the app that set one itself."""
    with _writing:
        waiting = _waiting(datetime.now())
        if any(r["job"] == job for r in waiting):
            _take_back(job)
            _write([r for r in waiting if r["job"] != job])


def reminder(parameters: dict, player=None) -> str:
    now, action = datetime.now(), str(parameters.get("action") or "set").strip().lower()
    if action == "list":
        return _list(now)
    if action == "cancel":
        return _cancel(str(parameters.get("message") or ""), now)
    text = " ".join(str(parameters.get("message") or "Reminder").split())[:200]
    when = _when(parameters, now)
    repeat = _repeating(parameters, when)
    _job, when = set_reminder(text, when, repeat)
    told = f"{repeat.said(when)}, first on {when:%A %d %B}" if repeat else f"for {when:%A %d %B at %H:%M}"
    if player:
        player.write_log(f"SYS: Reminder set {told}: {text}")
    return f"Reminder set {told}: {text}"


TOOL = {
    "name": "reminder",
    "description": "Reminders, alarms and timers: a notification at a time or after some minutes, once or again and again (every day, every "
                   "Monday, on the 5th of each month), even if Hexvert is closed then. Also lists the ones that are set and cancels one.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["set", "list", "cancel"], "description": "set if left out"},
            "message": {"type": "STRING", "description": "What to remind the user of. To cancel: words of that reminder, "
                                                         "all, or nothing for the one set last"},
            "in_minutes": {"type": "NUMBER", "description": "For 'in 20 minutes' or a timer; then no date and time"},
            "date": {"type": "STRING", "description": "Such as 2026-12-31; today if left out. With monthly or yearly its day is the one that repeats"},
            "time": {"type": "STRING", "description": "24 hours, such as 18:30"},
            "repeat": {"type": "STRING", "enum": ["none", "daily", "weekdays", "weekly", "monthly", "yearly"], "description": "none if left out"},
            "days": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "For weekly: monday, thursday and so on"},
        },
    },
    "handler": reminder,
}
