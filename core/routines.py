"""
core/routines.py — One phrase that does several things, such as "study mode".

A routine is a name and a list of steps, each a short line of text that a
person can read and edit:

    open spotify          silence on        timer 25
    web https://…         volume 30         titan northstar
    lights turn on lamp   say Good luck.

Only these steps exist. A routine cannot run commands, send messages or press
keys, so running one never needs a confirmation.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("bt7274.routines")

MAX_STEPS = 20

STARTERS: dict[str, list[str]] = {
    "Study mode": ["silence on", "timer 25", "volume 30", "say Study mode is on. 25 minutes, then a break."],
    "Break time": ["silence off", "timer 5", "say Take five minutes away from the screen."],
    "Finish up": ["silence off", "timer off", "say All done. Normal mode is back."],
}

STEP_HELP = ("open <app>", "web <address>", "timer <minutes> or timer off", "silence on or off",
             "volume <0-100>", "titan <name>", "lights <what to do>", "say <words>")

_lock = threading.RLock()


def _path() -> Path:
    from core.paths import get_user_data_dir
    return Path(get_user_data_dir()) / "data" / "routines.json"


def _key(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(name or "").lower()).split())


def check_step(line: str) -> tuple[str, str]:
    """(verb, argument) of a step, or ValueError that says what is wrong."""
    verb, _, arg = " ".join(str(line or "").split()).partition(" ")
    verb, arg = verb.lower(), arg.strip()
    if verb == "open" and arg:
        if re.search(r"[/\\;|&$`<>]", arg) or arg.startswith("-"):
            raise ValueError(f"'{arg}' is not an app name")
    elif verb == "web":
        if not re.match(r"(?i)^https?://", arg):
            arg = "https://" + arg if re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", arg) else ""
        if not re.match(r"(?i)^https?://[^\s\"'<>]+$", arg):
            raise ValueError("web needs an address such as https://example.com")
    elif verb == "timer":
        if arg.lower() not in ("off", "stop"):
            m = re.match(r"^(\d{1,3})\b", arg)
            if not m or not 1 <= int(m.group(1)) <= 600:
                raise ValueError("timer needs 1 to 600 minutes, or off")
            arg = m.group(1)
    elif verb == "silence":
        if arg.lower() not in ("on", "off"):
            raise ValueError("silence is on or off")
        arg = arg.lower()
    elif verb == "volume":
        if not re.match(r"^\d{1,3}%?$", arg) or int(arg.rstrip("%")) > 100:
            raise ValueError("volume goes from 0 to 100")
        arg = arg.rstrip("%")
    elif verb == "titan":
        from core.titan_modes import TITAN_ORDER
        arg = {"bt": "vanguard", "bt-7274": "vanguard"}.get(arg.lower(), arg.lower())
        if arg not in TITAN_ORDER:
            raise ValueError(f"there is no Titan called '{arg}'")
    elif verb in ("lights", "say"):
        if not arg:
            raise ValueError(f"{verb} needs some text after it")
    else:
        raise ValueError(f"'{line}' is not a step. Steps are: " + ", ".join(STEP_HELP))
    return verb, arg


def load() -> dict[str, list[str]]:
    """All routines by name. The starters are there until the user changes them."""
    with _lock:
        try:
            raw = json.loads(_path().read_text(encoding="utf-8"))
            return {str(n): [str(s) for s in steps] for n, steps in raw.items() if isinstance(steps, list)}
        except FileNotFoundError:
            pass
        except Exception as exc:
            log.warning("Could not read routines: %s", exc)
        return {n: list(s) for n, s in STARTERS.items()}


def _store(items: dict[str, list[str]]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def find(name: str) -> Optional[str]:
    want = _key(name)
    for n in load():
        if want and want in (_key(n), _key(n).removesuffix(" mode"), _key(n) + " routine"):
            return n
    return None


def save(name: str, steps: list[str], *, replaces: str = "") -> str:
    """Create or change a routine. Returns its name; ValueError if a step is wrong."""
    name = " ".join(str(name or "").split())[:40]
    if not _key(name):
        raise ValueError("The routine needs a name")
    clean = [" ".join(check_step(s)).strip() for s in steps if str(s).strip()]
    if not clean:
        raise ValueError("The routine needs at least one step")
    if len(clean) > MAX_STEPS:
        raise ValueError(f"A routine can have {MAX_STEPS} steps")
    with _lock:
        items = load()
        drop = {_key(name), _key(replaces)} - {""}
        kept = {n: s for n, s in items.items() if _key(n) not in drop}
        kept[name] = clean
        _store(kept)
    return name


def delete(name: str) -> bool:
    with _lock:
        items = load()
        hit = find(name)
        if hit is None:
            return False
        del items[hit]
        _store(items)
        return True


def match_phrase(text: str) -> Optional[str]:
    """The routine a typed phrase asks for: "study mode", "start study mode"."""
    low = _key(text)
    bare = re.sub(r"^(?:please )?(?:start|run|begin|activate|do|turn on|launch) (?:the |my )?", "", low)
    for n in load():
        if _key(n) in (low, bare) or _key(n) + " routine" == bare:
            return n
    return None


def _timer(minutes: str) -> str:
    from core.protocols import get_protocol_manager
    pm = get_protocol_manager()
    if minutes in ("off", "stop"):
        pm.stop_pomodoro()
        return "Timer off"
    pm.stop_pomodoro()
    pm.start_pomodoro(minutes=int(minutes))
    return f"Timer set to {minutes} minutes"


def run(name: str, *, player=None, say: Optional[Callable[[str], None]] = None) -> str:
    """Do every step, carrying on past one that fails. Returns what happened."""
    hit = find(name)
    if hit is None:
        return f"There is no routine called '{name}'. Routines: {', '.join(load()) or 'none'}."
    from core.platform import get_platform_adapter
    done, failed = [], []
    for line in load()[hit]:
        try:
            verb, arg = check_step(line)
            if verb == "open":
                from actions.open_app import open_app
                done.append(open_app({"app_name": arg}, player=player))
            elif verb == "web":
                import webbrowser
                webbrowser.open(arg)
                done.append(f"Opened {arg}")
            elif verb == "timer":
                done.append(_timer(arg.lower()))
            elif verb == "silence":
                res = get_platform_adapter().set_dnd(arg == "on")
                (done if res.ok else failed).append(res.message)
            elif verb == "volume":
                res = get_platform_adapter().volume_control("set", arg)
                (done if res.ok else failed).append(res.message)
            elif verb == "titan":
                if player is not None and hasattr(player, "switch_titan"):
                    player.switch_titan(arg)
                done.append(f"Switched to {arg.title()}")
            elif verb == "lights":
                from core.habitat_iot import get_habitat_bridge
                r = get_habitat_bridge().run_text_command(arg)
                (done if r and r.ok else failed).append(r.message if r else f"Did not understand '{arg}'")
            elif verb == "say":
                if say is not None:
                    say(arg)
                else:
                    done.append(arg)
        except Exception as exc:
            failed.append(f"{line}: {exc}")
    out = f"{hit}: " + ("; ".join(done) if done else "started") + "."
    if failed:
        out += " Did not work: " + "; ".join(failed) + "."
    return out


__all__ = ["STARTERS", "STEP_HELP", "check_step", "delete", "find", "load", "match_phrase", "run", "save"]
