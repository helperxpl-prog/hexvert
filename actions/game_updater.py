"""
actions/game_updater.py — Steam and Epic games: list, install, update, download progress, a daily update time.

Steam is asked through its own links (steam://...), so it does the work and shows
what it does. What is installed comes from the files Steam and Epic keep on disk.
"""
from __future__ import annotations

import difflib
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core import confirm
from core.tool_host import ToolError
from core.undo import push_undo
from core.user_folders import readable_size

JOB = "HexvertGameUpdate"
_OLD_JOBS = ("Hexvert_GameUpdater", "game_updater.py")       # how earlier versions called it
_HIDDEN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}

# Bits of StateFlags in Steam's appmanifest files.
_OUTDATED, _INSTALLED, _PAUSED = 0x2, 0x4, 0x200
_BUSY = 0x100 | 0x400 | 0x10000 | 0x20000 | 0x40000 | 0x80000 | 0x100000 | 0x200000 | 0x400000
_NOT_GAMES = re.compile(r"^(Proton\b|Steam Linux Runtime|Steamworks Common|SteamVR$)")

# Short names that the search in the store does not understand.
_NICKNAMES = {"gta": "Grand Theft Auto V", "gta 5": "Grand Theft Auto V", "gta5": "Grand Theft Auto V", "gta v": "Grand Theft Auto V",
              "csgo": "Counter-Strike 2", "cs go": "Counter-Strike 2", "cs2": "Counter-Strike 2", "cs 2": "Counter-Strike 2",
              "tf2": "Team Fortress 2", "l4d2": "Left 4 Dead 2", "poe": "Path of Exile", "poe2": "Path of Exile 2",
              "rdr2": "Red Dead Redemption 2", "pubg": "PUBG: BATTLEGROUNDS", "bg3": "Baldur's Gate 3", "dota": "Dota 2"}


@dataclass
class Game:
    id: str
    name: str
    flags: int = _INSTALLED
    done: int = 0
    total: int = 0

    @property
    def busy(self) -> bool:
        return bool(self.flags & _BUSY) and not self.flags & _PAUSED

    @property
    def waiting(self) -> bool:
        return not self.busy and bool(self.flags & (_OUTDATED | _PAUSED))


# ── Steam ────────────────────────────────────────────────────────────────────

def _steam_folder() -> Optional[Path]:
    home = Path.home()
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                places = [Path(winreg.QueryValueEx(key, "SteamPath")[0])]
        except OSError:
            places = [Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"]
    elif sys.platform == "darwin":
        places = [home / "Library/Application Support/Steam"]
    else:
        places = [home / ".local/share/Steam", home / ".steam/steam", home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                  home / "snap/steam/common/.local/share/Steam"]
    return next((place for place in places if (place / "steamapps").is_dir()), None)


def _steam() -> Path:
    place = _steam_folder()
    if place is None:
        raise ToolError("Steam is not installed on this computer, or it has never been started.")
    return place


def _value(text: str, key: str) -> str:
    found = re.search(rf'"{key}"\s+"([^"]*)"', text, re.I)
    return found[1] if found else ""


def _steam_games(steam: Path) -> list[Game]:
    folders = [steam]
    try:
        listing = (steam / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        folders += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', listing)]
    except OSError:
        pass
    games: dict[str, Game] = {}
    for library in folders:
        for file in (library / "steamapps").glob("appmanifest_*.acf"):
            try:
                text = file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            number = lambda key: int(_value(text, key) or 0)
            game = Game(_value(text, "appid"), _value(text, "name"), number("StateFlags"), number("BytesDownloaded"),
                        number("BytesToDownload"))
            if game.id and game.name and not _NOT_GAMES.match(game.name):
                games[game.id] = game
    return sorted(games.values(), key=lambda g: g.name.lower())


def _steam_command(link: str) -> list[str]:
    """Steam starts by itself if it is not open yet."""
    if sys.platform == "win32":
        return [str(_steam() / "steam.exe"), link]
    if sys.platform == "darwin":
        return ["open", link]
    if shutil.which("steam"):
        return ["steam", link]
    if (Path.home() / ".var/app/com.valvesoftware.Steam").is_dir() and shutil.which("flatpak"):
        return ["flatpak", "run", "com.valvesoftware.Steam", link]
    return ["xdg-open", link]


def _tell_steam(link: str) -> None:
    try:
        subprocess.Popen(_steam_command(link), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        raise ToolError(f"Steam could not be reached: {exc}") from exc


# ── Which game is meant ──────────────────────────────────────────────────────

def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _best(wanted: str, games: list[Game]) -> Optional[Game]:
    """The game whose name fits `wanted`, or None rather than a wrong one."""
    wanted = _plain(_NICKNAMES.get(_plain(wanted), wanted))
    if not wanted:
        return None

    def fit(game: Game) -> float:
        name = _plain(game.name)
        if name == wanted:
            return 3
        if f" {wanted} " in f" {name} " or f" {name} " in f" {wanted} ":
            return 2 - abs(len(name) - len(wanted)) / 100
        return difflib.SequenceMatcher(None, name, wanted).ratio()
    best = max(games, key=fit, default=None)
    return best if best and fit(best) >= 0.75 else None


def _in_store(wanted: str) -> Game:
    words = urllib.parse.urlencode({"term": _NICKNAMES.get(_plain(wanted), wanted), "l": "english", "cc": "US"})
    try:
        with urllib.request.urlopen(f"https://store.steampowered.com/api/storesearch/?{words}", timeout=10) as answer:
            items = json.load(answer).get("items") or []
    except (OSError, ValueError) as exc:
        raise ToolError(f"The Steam store could not be searched: {exc}") from exc
    offers = [Game(str(item["id"]), str(item["name"])) for item in items if item.get("type", "app") == "app"]
    game = _best(wanted, offers)
    if game is None:
        near = f" The store has: {', '.join(o.name for o in offers[:4])}." if offers else ""
        raise ToolError(f"No game called '{wanted}' is in the Steam store.{near}")
    return game


# ── Epic ─────────────────────────────────────────────────────────────────────

def _epic_games() -> list[Game]:
    if sys.platform.startswith("linux"):                    # through Heroic
        for base in (Path.home() / ".config", Path.home() / ".var/app/com.heroicgameslauncher.hgl/config"):
            try:
                listing = json.loads((base / "heroic/legendaryConfig/legendary/installed.json").read_text(encoding="utf-8"))
                return sorted((Game(key, value.get("title") or key) for key, value in listing.items()), key=lambda g: g.name.lower())
            except (OSError, ValueError, AttributeError):
                continue
        return []
    base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) if sys.platform == "win32" else \
        Path.home() / "Library/Application Support"
    games = []
    for file in (base / "Epic/EpicGamesLauncher/Data/Manifests").glob("*.item"):
        try:
            about = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if about.get("DisplayName"):
            games.append(Game(about.get("AppName", ""), about["DisplayName"]))
    return sorted(games, key=lambda g: g.name.lower())


def _open_epic() -> bool:
    """Open the launcher, which updates its games by itself. False if there is none."""
    if sys.platform == "win32":
        import winreg
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "com.epicgames.launcher"))
        except OSError:
            return False
        os.startfile("com.epicgames.launcher://store/library")
        return True
    if sys.platform == "darwin":
        command = ["open", "-a", "Epic Games Launcher"] if Path("/Applications/Epic Games Launcher.app").is_dir() else None
    elif shutil.which("heroic"):
        command = ["heroic"]
    else:
        flatpak = Path.home() / ".var/app/com.heroicgameslauncher.hgl"
        command = ["flatpak", "run", "com.heroicgameslauncher.hgl"] if flatpak.is_dir() else None
    if command is None:
        return False
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


# ── The actions ──────────────────────────────────────────────────────────────

def _named(games: list[Game], most: int = 12) -> str:
    names = ", ".join(g.name for g in games[:most])
    return f"{names} and {len(games) - most} more" if len(games) > most else names


def _stores(p: dict) -> tuple[bool, bool]:
    wanted = str(p.get("platform") or "both").lower()
    return wanted != "epic", wanted != "steam"


def _list(p: dict) -> str:
    steam, epic = _stores(p)
    said = []
    if steam:
        place = _steam_folder()
        games = _steam_games(place) if place else []
        said.append(f"Steam: {_named(games, 30) or 'no games installed'}." if place else "Steam is not installed.")
    if epic:
        games = _epic_games()
        if games or not steam:
            said.append(f"Epic: {_named(games, 30) or 'no games installed'}.")
    return " ".join(said)


def _progress(p: dict) -> str:
    if not _stores(p)[0]:
        raise ToolError("The Epic launcher does not say how far its downloads are. Look at its window with screen_process.")
    games = _steam_games(_steam())
    said = []
    for game in games:
        if game.busy:
            part = f", {game.done / game.total:.0%} of {readable_size(game.total)}" if game.total else ""
            said.append(f"{game.name} is downloading{part}.")
    waiting = [g for g in games if g.waiting]
    if waiting:
        said.append(f"Waiting or paused: {_named(waiting)}.")
    return " ".join(said) or "Nothing is downloading in Steam, and no update is waiting."


def _install(p: dict) -> str:
    wanted, number = str(p.get("game_name") or "").strip(), str(p.get("app_id") or "").strip()
    if not wanted and not number.isdigit():
        raise ToolError("Say which game to install.")
    if not _stores(p)[0]:
        raise ToolError("Epic games can only be installed in the Epic launcher itself. open_app can open it.")
    here = _steam_games(_steam())
    game = next((g for g in here if g.id == number), None) if number else _best(wanted, here)
    if game:
        if game.waiting:
            _tell_steam(f"steam://update/{game.id}")
            return f"{game.name} is installed already and has an update waiting. Steam was told to load it."
        return f"{game.name} is installed already{' and is downloading right now' if game.busy else ''}."
    game = Game(number, wanted or f"game {number}") if number else _in_store(wanted)
    _tell_steam(f"steam://install/{game.id}")
    return (f"Steam is opening its install window for {game.name}. The download starts once Install is pressed there; "
            "the user can do that, or computer_control screen_click can. If the user does not own the game, Steam shows its "
            "store page instead.")


def _update(p: dict) -> str:
    steam, epic = _stores(p)
    wanted = str(p.get("game_name") or "").strip()
    said, place = [], _steam_folder() if steam else None
    if place:
        games = _steam_games(place)
        if wanted:
            game = _best(wanted, games)
            if game is None and not (epic and _best(wanted, _epic_games())):
                return _install(p)
            games = [game] if game else []
        waiting, busy = [g for g in games if g.waiting], [g for g in games if g.busy]
        for game in waiting:
            _tell_steam(f"steam://update/{game.id}")
        if waiting:
            _tell_steam("steam://open/downloads")
            said.append(f"Steam was told to update {_named(waiting)}.")
        if busy:
            said.append(f"Already downloading: {_named(busy)}.")
        if games and not waiting and not busy:
            if wanted:
                said.append(f"{games[0].name} is up to date.")
            else:
                _tell_steam("steam://open/downloads")
                said.append(f"No update is waiting for the {len(games)} Steam games. Steam is open and loads new ones when they appear.")
        elif not games and not wanted:
            said.append("Steam has no games installed.")
    if epic and (not wanted or _best(wanted, _epic_games())):
        if _open_epic():
            said.append("The Epic launcher is open and updates its games by itself.")
        elif not place:
            raise ToolError("Neither Steam nor the Epic launcher is installed.")
    if not said:
        raise ToolError("Steam is not installed." if steam and not place else f"No installed game is called '{wanted}'.")
    return " ".join(said)


# ── Shutting down afterwards ─────────────────────────────────────────────────

def _power_off(say: Callable[[str], object]) -> None:
    if sys.platform == "win32":
        go, stop = ["shutdown", "/s", "/t", "60"], ["shutdown", "/a"]
    elif sys.platform == "darwin":
        go, stop = ["osascript", "-e", "delay 60", "-e", 'tell application "System Events" to shut down'], []
    else:
        go, stop = ["shutdown", "-P", "+1"], ["shutdown", "-c"]
    going = subprocess.Popen(go, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_HIDDEN)

    def cancel() -> str:
        subprocess.run(stop, capture_output=True, timeout=10, **_HIDDEN) if stop else going.terminate()
        return "The computer stays on."
    push_undo("planned shutdown", cancel)
    say("The download is finished. The computer shuts down in one minute. Say undo to keep it on.")


def _shut_down_after(steam: Path, say: Callable[[str], object], pause: float = 20) -> None:
    """Wait for a download to start and to end. A paused one counts as not finished."""
    began, quiet, until = set(), 0, time.time() + 12 * 3600
    while time.time() < until:
        games = _steam_games(steam)
        busy = {g.id for g in games if g.busy}
        if busy:
            began, quiet = began | busy, 0
        elif began and not any(g.waiting for g in games if g.id in began):
            quiet += 1
            if quiet == 3:
                return _power_off(say)
        elif not began and time.time() > until - 11.75 * 3600:
            say("No download started, so the computer stays on.")
            return None
        time.sleep(pause)
    say("The download is still not finished after twelve hours, so the computer stays on.")


def _ask_to_shut_down(say: Callable[[str], object]) -> str:
    steam = _steam()

    def start() -> str:
        threading.Thread(target=_shut_down_after, args=(steam, say), name="shutdown-after-download", daemon=True).start()
        return "The computer will shut down when the Steam downloads are finished, one minute after saying so."
    return confirm.request("shutdown_after_download", "Shut the computer down after the download",
                           "Unsaved work in open programs can be lost.", start)


# ── The daily time ───────────────────────────────────────────────────────────

def _run(*command: str, text: Optional[str] = None) -> tuple[bool, str]:
    try:
        done = subprocess.run(command, input=text, capture_output=True, text=True, timeout=20, **_HIDDEN)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    return done.returncode == 0, (done.stdout or done.stderr).strip()


def _unit(kind: str) -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user" / f"{JOB}.{kind}"


def _agent() -> Path:
    return Path.home() / "Library/LaunchAgents/com.hexvert.gameupdate.plist"


def _forget_old_jobs() -> bool:
    """Earlier versions used cron on Linux and other names elsewhere."""
    if sys.platform == "win32":
        return any([_run("schtasks", "/Delete", "/TN", name, "/F")[0] for name in _OLD_JOBS[:1]])
    if sys.platform == "darwin":
        old = _agent().with_name("com.hexvert.gameupdater.plist")
        if not old.exists():
            return False
        _run("launchctl", "unload", str(old))
        old.unlink()
        return True
    if not shutil.which("crontab"):
        return False
    ok, table = _run("crontab", "-l")
    keep = [line for line in table.splitlines() if not any(name in line for name in _OLD_JOBS)]
    if not ok or len(keep) == len(table.splitlines()):
        return False
    return _run("crontab", "-", text="\n".join(keep) + "\n")[0]


def _schedule(p: dict) -> str:
    hour, minute = int(p.get("hour") if p.get("hour") not in (None, "") else 3), int(p.get("minute") or 0)
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ToolError(f"{hour}:{minute:02d} is not a time of day.")
    _steam()
    command, clock = _steam_command("steam://open/downloads"), f"{hour:02d}:{minute:02d}"
    if sys.platform == "win32":
        ok, said = _run("schtasks", "/Create", "/TN", JOB, "/TR", subprocess.list2cmdline(command), "/SC", "DAILY", "/ST", clock, "/F")
    elif sys.platform == "darwin":
        _agent().parent.mkdir(parents=True, exist_ok=True)
        _run("launchctl", "unload", str(_agent()))
        _agent().write_bytes(plistlib.dumps({"Label": _agent().stem, "ProgramArguments": command,
                                             "StartCalendarInterval": {"Hour": hour, "Minute": minute}}))
        ok, said = _run("launchctl", "load", str(_agent()))
    else:
        _unit("timer").parent.mkdir(parents=True, exist_ok=True)
        program = " ".join(shlex.quote(part) for part in [shutil.which(command[0]) or command[0], *command[1:]])
        _unit("service").write_text(f"[Unit]\nDescription=Let Steam update its games\n\n[Service]\nExecStart={program}\n")
        _unit("timer").write_text(f"[Unit]\nDescription=Daily game update\n\n[Timer]\nOnCalendar=*-*-* {clock}:00\nPersistent=true\n\n"
                                  "[Install]\nWantedBy=timers.target\n")
        _run("systemctl", "--user", "daemon-reload")
        ok, said = _run("systemctl", "--user", "enable", "--now", f"{JOB}.timer")
    if not ok:
        raise ToolError(f"The daily update could not be set up: {said[:300]}")
    _forget_old_jobs()
    return f"Every day at {clock} Steam opens and updates its games, if the computer is on."


def _unschedule(_p: dict) -> str:
    found = _forget_old_jobs()
    if sys.platform == "win32":
        found = _run("schtasks", "/Delete", "/TN", JOB, "/F")[0] or found
    elif sys.platform == "darwin":
        if _agent().exists():
            _run("launchctl", "unload", str(_agent()))
            _agent().unlink()
            found = True
    elif _unit("timer").exists():
        _run("systemctl", "--user", "disable", "--now", f"{JOB}.timer")
        _unit("timer").unlink()
        _unit("service").unlink(missing_ok=True)
        _run("systemctl", "--user", "daemon-reload")
        found = True
    return "The daily game update is off." if found else "No daily game update was set up."


def _schedule_status(_p: dict) -> str:
    clock = ""
    if sys.platform == "win32":
        ok, said = _run("schtasks", "/Query", "/TN", JOB, "/XML")
        clock = (re.search(r"T(\d\d:\d\d)", said) or ["", "a set time"])[1] if ok else ""
    elif sys.platform == "darwin":
        if _agent().exists():
            at = plistlib.loads(_agent().read_bytes())["StartCalendarInterval"]
            clock = f"{at['Hour']:02d}:{at['Minute']:02d}"
    elif _unit("timer").exists():
        clock = re.search(r"(\d\d:\d\d):00", _unit("timer").read_text())[1]
    return f"The games are updated every day at {clock}." if clock else "No daily game update is set up."


_DO = {"update": _update, "install": _install, "list": _list, "download_status": _progress, "schedule": _schedule,
       "cancel_schedule": _unschedule, "schedule_status": _schedule_status}


def game_updater(parameters: dict, player=None, speak=None) -> str:
    action = str(parameters.get("action") or "update").strip().lower()
    if action not in _DO:
        raise ToolError(f"game_updater has no action '{action}'. It can {', '.join(_DO)}.")
    said = _DO[action](parameters)
    if player:
        player.write_log(f"[games] {said[:100]}")
    if action in ("update", "install") and str(parameters.get("shutdown_when_done")).lower() in ("true", "1", "yes"):
        said += " " + _ask_to_shut_down(speak or (lambda _text: None))
    return said


TOOL = {
    "name": "game_updater",
    "description": "Everything about Steam and Epic games: install, update, list the installed ones, download progress, a daily "
                   "update time, and shutting down after a download. To play a game use open_app.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_DO)},
            "platform": {"type": "STRING", "enum": ["steam", "epic", "both"]},
            "game_name": {"type": "STRING", "description": "Leave out to update all games"},
            "app_id": {"type": "STRING", "description": "Steam number of the game, if known"},
            "hour": {"type": "INTEGER", "description": "For schedule, 0 to 23"},
            "minute": {"type": "INTEGER", "description": "For schedule"},
            "shutdown_when_done": {"type": "BOOLEAN"},
        },
        "required": ["action"],
    },
    "handler": game_updater,
}
