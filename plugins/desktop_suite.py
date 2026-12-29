#!/usr/bin/env python3
"""
Desktop suite (Cross-Platform: Linux Wayland/X11 & Windows).
Routes all OS interactions cleanly through `core.platform`.
"""
from __future__ import annotations

import os
import json
import re
import shutil
import threading
import time
import urllib.parse
import webbrowser
from datetime import date, datetime
from pathlib import Path

from core.paths import get_user_data_dir
from core.tool_host import ToolError, worked
from core.platform import get_platform_adapter
from core.user_folders import folder


def _telemetry() -> str:
    adapter = get_platform_adapter()
    stats = adapter.get_system_stats(include_processes=False)
    report: list[str] = [
        f"CPU: {stats.cpu_percent:.0f}%",
        f"RAM: {stats.ram_used_gb:.1f}/{stats.ram_total_gb:.1f} GB ({stats.ram_percent:.0f}%)",
    ]
    if stats.battery_percent is not None:
        st = "Charging" if stats.battery_plugged else "Discharging"
        report.append(f"Battery: {stats.battery_percent:.0f}% ({st})")
    if stats.cpu_temp_c is not None:
        report.append(f"CPU Temp: {stats.cpu_temp_c:.0f}°C")
    if stats.gpu_percent is not None:
        temp_part = f" @ {stats.gpu_temp_c:.0f}°C" if stats.gpu_temp_c is not None else ""
        report.append(f"GPU: {stats.gpu_percent:.0f}%{temp_part}")
    return " | ".join(report) if report else "All unit systems nominal."


def _workout_tracker(mode: str, note: str = "") -> str:
    state_file = get_user_data_dir() / "hexvert_workout_state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    today_str = date.today().isoformat()
    data = {"last_workout": "", "history": []}
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    if mode.strip().lower() == "log":
        data["last_workout"] = today_str
        data["history"].append({"date": today_str, "notes": note or "Calisthenics session"})
        state_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return f"Workout logged for {today_str}. Tomorrow is a rest day."

    if datetime.now().hour >= 23:
        return "Curfew active (past 23:00). Stand down and get sleep recovery."

    last = data.get("last_workout", "")
    if not last:
        return "No session logged yet. Today is cleared for training: incline push-ups, chair dips, backpack curls, planks."
    days = (date.today() - date.fromisoformat(last)).days
    if days == 0:
        return "Training already completed today. Focus on hydration and protein."
    if days == 1:
        return f"Last session was yesterday ({last}). Today is your 1-day rest cycle."
    return f"Recovery complete ({days} days since {last}). Today is a training day."


PLUGIN = {
    "name": "desktop_suite",
    "description": (
        "Cross-platform desktop controller for Hexvert (Linux & Windows). "
        "Supports launching/closing apps, system volume/mic mute, media playback, "
        "system telemetry (CPU, RAM, battery, GPU, temp), brightness, power profiles, "
        "Wi-Fi/Bluetooth toggles, workstation lock/sleep/DND, screenshots, clipboard, "
        "fast file search, notes, timers, workspace presets, and workout tracking."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "One of: 'launch_app', 'close_app', 'preset', 'volume', 'mic', 'media', "
                    "'telemetry', 'brightness', 'power_profile', 'wifi', 'bluetooth', 'dnd', "
                    "'lock', 'sleep', 'kde', 'screenshot', 'clipboard_get', 'clipboard_set', "
                    "'find_file', 'note_add', 'note_read', 'timer', 'search', 'workout_status', 'workout_log'."
                ),
            },
            "target": {
                "type": "STRING",
                "description": (
                    "App name, preset ('study'/'gaming'/'coding'), volume % ('50', '+10', 'mute'), "
                    "media action ('toggle', 'next', 'status'), brightness %, power mode, "
                    "'on'/'off', desktop action, file search query, minutes, or note text."
                ),
            },
        },
        "required": ["action"],
    },
}


def _find_files(query: str) -> str:
    q = (query or "").strip()
    if not q:
        raise ToolError("Provide a file search query.")
    home = Path.home()
    matches: list[str] = []
    q_low = q.lower()
    for root, dirs, files in os.walk(home):
        rel_depth = len(Path(root).relative_to(home).parts)
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "AppData")]
        if rel_depth > 4:
            dirs[:] = []
            continue
        for fname in files:
            if q_low in fname.lower():
                matches.append(str(Path(root) / fname))
                if len(matches) >= 8:
                    return "\n".join(matches)
    return "\n".join(matches) if matches else f"No files matching '{q}' found."


def run(*args, **kwargs) -> str:
    try:
        params: dict = {}
        if args and isinstance(args[0], dict):
            params.update(args[0])
        elif args and isinstance(args[0], str):
            params["action"] = args[0]
            if len(args) > 1 and isinstance(args[1], str):
                params["target"] = args[1]
        params.update(kwargs)

        act = str(params.get("action") or params.get("command") or "").strip().lower()
        val = str(params.get("target") or params.get("value") or params.get("query") or "").strip()
        adapter = get_platform_adapter()

        if act == "launch_app":
            return worked(adapter.launch_app(val))
        if act == "close_app":
            return worked(adapter.close_app(val))
        if act == "preset":
            m = val.lower()
            if m == "study":
                webbrowser.open("https://www.ck12.org")
                threading.Thread(
                    target=lambda: (
                        time.sleep(25 * 60),
                        adapter.send_notification("Hexvert // STUDY", "25-minute block complete.", "critical"),
                    ),
                    daemon=True,
                ).start()
                return "Study protocol engaged: CK-12 opened and 25-minute timer active."
            if m == "gaming":
                fast = adapter.power_profile("performance").ok
                worked(adapter.launch_app("steam"))
                return f"Gaming protocol engaged: {'Performance mode active, ' if fast else ''}Steam launching."
            if m == "coding":
                opened = [name for name, app in (("VS Code", "code"), ("terminal", "terminal")) if adapter.launch_app(app).ok]
                if not opened:
                    raise ToolError("Neither VS Code nor a terminal could be opened.")
                return f"Engineering protocol engaged: {' and '.join(opened)} online."
            raise ToolError("Valid presets: study, gaming, coding.")
        if act == "volume":
            v = val.strip().lower().replace("%", "")
            if v in {"mute", "unmute", "toggle"}:
                return worked(adapter.volume_control(v))
            if v.startswith("+"):
                return worked(adapter.volume_control("up", v[1:]))
            if v.startswith("-"):
                return worked(adapter.volume_control("down", v[1:]))
            if v.isdigit():
                return worked(adapter.volume_control("set", v))
            raise ToolError("Specify a volume percentage (0-100), +10/-10, or mute/unmute.")
        if act == "mic":
            return worked(adapter.mic_mute(val or "toggle"))
        if act == "media":
            return worked(adapter.media_control(val or "toggle"))
        if act == "telemetry":
            return _telemetry()
        if act == "brightness":
            pct = max(5, min(100, int(re.sub(r"\D", "", val) or 50)))
            return worked(adapter.brightness_control("set", pct))
        if act == "power_profile":
            return worked(adapter.power_profile(val or "balanced"))
        if act == "wifi":
            return worked(adapter.wifi_toggle(val.lower() in {"on", "enable", "true", "1"}))
        if act == "bluetooth":
            return worked(adapter.bluetooth_toggle(val.lower() in {"on", "enable", "true", "1"}))
        if act == "dnd":
            return worked(adapter.set_dnd(val.lower() in {"on", "enable", "true", "1"}))
        if act == "lock":
            return worked(adapter.lock_screen())
        if act == "sleep":
            return worked(adapter.sleep_system())
        if act == "kde":
            a = val.strip().lower()
            if a == "lock":
                return worked(adapter.lock_screen())
            if a == "sleep":
                return worked(adapter.sleep_system())
            if a == "dnd":
                cur = adapter.get_dnd()
                return worked(adapter.set_dnd(not bool(cur)))
            if a == "overview":
                return worked(adapter.window_action("alt_tab"))
            raise ToolError("Supported desktop actions: lock, sleep, dnd, overview.")
        if act == "screenshot":
            out_dir = folder("pictures") / "Hexvert_Captures"
            out_dir.mkdir(parents=True, exist_ok=True)
            fp = out_dir / f"hexvert_capture_{int(time.time())}.jpg"
            mode = val.lower() if val.lower() in ("fullscreen", "active", "region") else "fullscreen"
            adapter.capture_screen(mode=mode, out_path=fp)
            return f"Visual capture saved to {fp}."
        if act == "clipboard_get":
            txt = adapter.get_clipboard_text()
            return txt if txt else "Clipboard is empty."
        if act == "clipboard_set":
            ok = adapter.set_clipboard_text(val)
            if not ok:
                raise ToolError("The clipboard cannot be used right now.")
            return "Copied to clipboard."
        if act == "find_file":
            return _find_files(val)
        if act == "note_add":
            nf = folder("documents") / "hexvert_notes.md"
            nf.parent.mkdir(parents=True, exist_ok=True)
            with nf.open("a", encoding="utf-8") as f:
                f.write(f"- [{time.strftime('%Y-%m-%d %H:%M')}] {val}\n")
            return f"Logged to {nf}."
        if act == "note_read":
            nf = folder("documents") / "hexvert_notes.md"
            return nf.read_text(encoding="utf-8")[-1500:] if nf.exists() else "The notes are empty."
        if act == "timer":
            mins = float(re.sub(r"[^\d.]", "", val) or 5)
            threading.Thread(
                target=lambda: (
                    time.sleep(max(1, int(mins * 60))),
                    adapter.send_notification("Hexvert // TIMER", f"{mins} minute timer complete.", "critical"),
                ),
                daemon=True,
            ).start()
            return f"Countdown initialized for {mins} minute(s)."
        if act == "search":
            webbrowser.open(f"https://www.google.com/search?q={urllib.parse.quote_plus(val)}")
            return f"Opening browser search for '{val}'."
        if act == "workout_status":
            return _workout_tracker("status")
        if act == "workout_log":
            return _workout_tracker("log", val)

        raise ToolError(f"desktop_suite has no action '{act}'.")
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"That did not work: {exc}") from exc
