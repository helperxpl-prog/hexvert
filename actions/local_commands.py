"""
actions/local_commands.py — High-Speed Zero-Token Local Command Router for Hexvert.

Handles fast, repetitive commands directly in Python without calling an LLM:
- Volume: mute, unmute, volume up/down, set volume to N%
- Media: play, pause, toggle, next song/track, previous song/track
- Desktop: show desktop, minimize all
- Protocol Modes: protocol 1/2/3, focus mode, system guard, start/stop pomodoro, dnd on/off
- Gestures: gestures on/off, gesture profile <precision|balanced|snap|flick>
- System: system stats, battery, gpu stats, subsystem health, clear log
- Screen Glance: look at my screen, explain this error on screen
"""
from __future__ import annotations

import logging
import re
from typing import Optional, Tuple

from core.platform import get_platform_adapter

log = logging.getLogger("hexvert.local_commands")


_POLITE = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:hexvert\b[, ]*)?(?:(?:can|could|would) you\s+)?(?:please\s+)?|[, ]*(?:\bplease)?[ .!?]*$", re.I)


_MORE = re.compile(
    r"(?:,|;|\.|\band|\bthen|\bafter that)\s+(?:also |then |please |after that )*(?:add|answer|ask|book|build|call|change|check|close|copy|create|"
    r"delete|dim|download|email|explain|find|fix|go|install|launch|look|make|message|minimi[sz]e|move|mute|open|pause|play|press|put|read|"
    r"remind|remove|rename|run|save|scroll|search|send|set|show|start|stop|switch|take|tell|translate|turn|type|update|wait|write)\b", re.I)


def asks_for_more(text: str) -> bool:
    """Two requests in one sentence, such as "remember I am in Delhi and set a reminder". The model does those, step by step."""
    return bool(_MORE.search(_POLITE.sub("", (text or "").strip())))


def _model_can_see() -> bool:
    """Then it answers from a picture, which is far better than the text that can be read off one here."""
    from core.intent_router import model_supports_vision
    from memory.config_manager import get_ai_config
    chosen = get_ai_config()
    return model_supports_vision(str(chosen.get("provider") or "gemini"), str(chosen.get("model") or ""))


def _get_system_stats() -> Tuple[str, str]:
    """Gather cross-platform CPU, RAM, Battery, Thermal, and GPU metrics."""
    stats = get_platform_adapter().get_system_stats(include_processes=False)
    lines = [
        f"CPU Usage: {stats.cpu_percent:.0f}%",
        f"RAM Usage: {stats.ram_percent:.0f}% ({stats.ram_used_gb:.1f} GB / {stats.ram_total_gb:.1f} GB)",
    ]
    speech_parts = [
        f"CPU is at {stats.cpu_percent:.0f}%",
        f"RAM is at {stats.ram_percent:.0f}%",
    ]
    if stats.battery_percent is not None:
        state = "Charging" if stats.battery_plugged else "Discharging"
        lines.append(f"Battery: {stats.battery_percent:.0f}% ({state})")
        speech_parts.append(f"Battery is at {stats.battery_percent:.0f}% ({state})")
    if stats.cpu_temp_c is not None:
        lines.append(f"CPU Temp: {stats.cpu_temp_c:.0f}°C")
        speech_parts.append(f"CPU temp {stats.cpu_temp_c:.0f} degrees Celsius")
    if stats.gpu_percent is not None:
        t_str = f" @ {stats.gpu_temp_c:.0f}°C" if stats.gpu_temp_c is not None else ""
        lines.append(f"GPU: {stats.gpu_percent:.0f}% util{t_str}")
        speech_parts.append(f"GPU at {stats.gpu_percent:.0f}%")

    detail = "SYSTEM TELEMETRY REPORT:\n" + "\n".join(lines)
    speech = f"System telemetry: {', '.join(speech_parts)}."
    return speech, detail


def handle_local_command(text: str, ui=None, app=None) -> Optional[Tuple[str, str]]:
    """Inspect text for local zero-token patterns."""
    raw = (text or "").strip()
    # The whole sentence has to be the command. "Open Spotify and set the volume to 30"
    # is more than a volume command, and answering only half of it would lose the rest.
    low = _POLITE.sub("", raw.lower()).strip(" .!?,")
    if not low:
        return None

    adapter = get_platform_adapter()

    # ── 1. Normal / Focus Modes, Pomodoro & DND ───────────────────────────────
    mode_map = {
        "normal mode": 1, "standard mode": 1, "exit focus mode": 1, "disable focus mode": 1,
        "focus off": 1, "turn off focus mode": 1, "protocol 1": 1,
        "focus mode": 2, "focus on": 2, "turn on focus mode": 2, "enter focus mode": 2,
        "protocol 2": 2,
    }
    for phrase, mode_num in mode_map.items():
        if low == phrase or low in (f"switch to {phrase}", f"enable {phrase}", f"activate {phrase}", f"engage {phrase}"):
            try:
                from core.protocols import get_protocol_manager
                res_msg = get_protocol_manager().set_mode(mode_num)
                if ui and hasattr(ui, "set_protocol_mode"):
                    ui.set_protocol_mode(mode_num)
                return res_msg, f"SYS: {res_msg}"
            except Exception as exc:
                return f"Mode switch failed: {exc}", f"ERR: Mode switch failed: {exc}"

    from core import routines
    routine = routines.match_phrase(raw)
    if routine is not None:
        said: list[str] = []
        msg = routines.run(routine, player=ui, say=said.append)
        return " ".join(said) or msg, f"SYS: {msg}"

    if low in ("start pomodoro", "pomodoro start", "resume pomodoro"):
        try:
            from core.protocols import get_protocol_manager
            msg = get_protocol_manager().start_pomodoro()
            return msg, f"SYS: {msg}"
        except Exception:
            pass
    if low in ("pause pomodoro", "stop pomodoro", "reset pomodoro"):
        try:
            from core.protocols import get_protocol_manager
            pm = get_protocol_manager()
            msg = pm.stop_pomodoro() if "stop" in low or "reset" in low else pm.pause_pomodoro()
            return msg, f"SYS: {msg}"
        except Exception:
            pass

    if low in ("dnd on", "enable dnd", "do not disturb on", "enable do not disturb"):
        res = adapter.set_dnd(True)
        return res.message, f"SYS: {res.message}"
    if low in ("dnd off", "disable dnd", "do not disturb off", "disable do not disturb"):
        res = adapter.set_dnd(False)
        return res.message, f"SYS: {res.message}"

    # ── 2. Screen Glance / Error Diagnosis ───────────────────────────────────
    if low in (
        "look at my screen", "read my screen", "what's on my screen", "whats on my screen",
        "glance at screen", "screen glance", "explain this error", "diagnose error",
        "diagnose this error", "check screen for error", "read the error on screen",
        "explain error on screen", "explain this error on screen", "what is on my screen",
    ) and not _model_can_see():
        try:
            from core.screen_glance import execute_screen_glance
            return execute_screen_glance(user_query=raw)
        except Exception as e:
            log.error("Screen glance failed: %s", e)
            return "Optic glance encountered an internal error.", f"ERR: Glance failed: {e}"

    # ── 3. Volume & Audio Muting ──────────────────────────────────────────────
    if low in ("mute", "silence", "mute audio", "mute sound", "mute volume"):
        res = adapter.volume_control("mute")
        return res.message, f"SYS: {res.message}"
    if low in ("unmute", "unmute audio", "unmute sound", "unmute volume"):
        res = adapter.volume_control("unmute")
        return res.message, f"SYS: {res.message}"
    if low in ("volume up", "increase volume", "louder", "turn it up", "sound up"):
        res = adapter.volume_control("up", "5")
        return res.message, f"SYS: {res.message}"
    if low in ("volume down", "decrease volume", "softer", "turn it down", "sound down", "lower volume"):
        res = adapter.volume_control("down", "5")
        return res.message, f"SYS: {res.message}"

    vol_m = re.fullmatch(r"(?:set |turn |put )?(?:the )?volume (?:to |at )?(\d{1,3}) ?(?:%|percent)?", low)
    if vol_m:
        val = max(0, min(100, int(vol_m.group(1))))
        res = adapter.volume_control("set", str(val))
        return res.message, f"SYS: {res.message}"

    # ── 4. Mood-Aware YouTube Mix ─────────────────────────────────────────────
    if re.sub(r" (?:on|from) youtube$", "", low) in (
        "play my mix", "play my mixes", "my mix", "my mixes", "open my mix",
        "open my mixes", "play mix", "play a mix", "play me a mix", "mood mix",
        "play mood mix", "play something based on my mood", "play music based on my mood",
        "music based on my mood", "play based on my mood", "match my mood",
        "vibe mix", "youtube mix", "play youtube mix", "play playlist",
        "play a playlist", "play something chill", "play something hype",
        "play something upbeat", "play something to focus",
    ):
        try:
            from core.mood_detector import detect_mood
            from actions.youtube_video import play_mood_mix
            mood_res = detect_mood(text=raw)
            log_res = play_mood_mix({"query": raw}, player=ui, speak=None)
            return mood_res.spoken_announcement, f"SYS: {log_res}"
        except Exception as e:
            log.error("Local mood mix launch failed: %s", e)
            return "Failed to launch mood mix.", f"ERR: Mood mix failed: {e}"

    # ── 5. Media Controls ─────────────────────────────────────────────────────
    if low in ("media play", "media pause", "toggle media", "play music", "pause music", "pause song", "resume music", "toggle song"):
        res = adapter.media_control("play-pause")
        return "Media playback toggled.", f"SYS: {res.message}"
    if low in ("next song", "next track", "skip song", "skip track", "next video"):
        res = adapter.media_control("next")
        return "Skipped to next track.", f"SYS: {res.message}"
    if low in ("previous song", "prev song", "previous track", "prev track"):
        res = adapter.media_control("previous")
        return "Returned to previous track.", f"SYS: {res.message}"

    # ── 6. Desktop Navigation ─────────────────────────────────────────────────
    if low in ("show desktop", "minimize all", "minimize all windows", "desktop view", "go to desktop"):
        res = adapter.window_action("show_desktop")
        return "Desktop workspace displayed.", f"SYS: {res.message}"

    # ── 7. Gesture Profiles ───────────────────────────────────────────────────
    prof_m = re.fullmatch(r"(?:set )?(?:the )?gesture profile (?:to )?([a-z/]+)", low)
    if prof_m or low in ("precision gestures", "balanced gestures", "snap gestures", "flick gestures"):
        prof_name = prof_m.group(1).strip() if prof_m else low.split()[0]
        if prof_name in ("flick", "flicks"):
            prof_name = "snap"
        if ui and hasattr(ui, "set_gesture_profile"):
            ui.set_gesture_profile(prof_name)
        return f"Gesture sensitivity profile updated to {prof_name.upper()}.", f"SYS: Gesture profile set to {prof_name.upper()}."

    if low in ("cycle gesture profile", "switch gesture profile", "next gesture profile", "toggle gesture profile"):
        applied = "BALANCED"
        if ui and hasattr(ui, "cycle_gesture_profile"):
            applied = ui.cycle_gesture_profile()
        return f"Gesture profile cycled to {str(applied).upper()}.", f"SYS: Gesture profile cycled to {str(applied).upper()}."

    # ── 8. System Telemetry, Health & Log Management ──────────────────────────
    if low in ("system stats", "system status", "telemetry report", "hardware stats", "hardware status", "stats", "battery status", "battery level", "gpu stats", "gpu status"):
        return _get_system_stats()

    if low in ("health", "subsystem health", "diagnostics", "system health"):
        try:
            from core.subsystem_health import get_health_tracker
            rep = get_health_tracker().format_report()
            return "Subsystem health report logged.", f"SUBSYSTEM HEALTH:\n{rep}"
        except Exception:
            pass

    if low in ("clear log", "clear logs", "clear activity log", "wipe log", "wipe activity log"):
        if ui and hasattr(ui, "clear_activity_log"):
            ui.clear_activity_log()
        elif ui and hasattr(ui, "_log") and hasattr(ui._log, "clear_log"):
            ui._log.clear_log()
        return "Activity log cleared.", "SYS: Activity log cleared."

    # ── 9. Terminal Emergency Stop & Ctrl+C ───────────────────────────────────
    if low in ("abort terminal", "stop typing", "abort typing", "abort command", "emergency stop", "kill switch"):
        try:
            from core.terminal_agent import get_terminal_agent
            msg = get_terminal_agent().abort("Voice/text abort command")
            return msg, f"SYS: {msg}"
        except Exception:
            pass

    if low in ("send ctrl+c", "ctrl+c", "send ctrl c", "interrupt terminal"):
        try:
            from core.terminal_agent import get_terminal_agent
            msg = get_terminal_agent().send_ctrl_c()
            return msg, f"SYS: {msg}"
        except Exception:
            pass

    if low in ("approve enter", "press enter in terminal", "confirm terminal enter"):
        try:
            from core.terminal_agent import get_terminal_agent
            msg = get_terminal_agent().approve_enter()
            return msg, f"SYS: {msg}"
        except Exception:
            pass

    # ── 10. CPU Boost / Turbo Toggle (Linux sysfs & Windows powercfg) ─────────
    if low in (
        "cpu boost on", "enable cpu boost", "turn on cpu boost", "turbo boost on", "enable turbo boost", "turn on turbo boost",
    ):
        from core.qol.cpu_boost import toggle_cpu_boost
        res = toggle_cpu_boost("on")
        return res["message"], ("SYS: " if res["ok"] else "ERR: ") + res["message"]

    if low in (
        "cpu boost off", "disable cpu boost", "turn off cpu boost", "turbo boost off", "disable turbo boost", "turn off turbo boost",
    ):
        from core.qol.cpu_boost import toggle_cpu_boost
        res = toggle_cpu_boost("off")
        return res["message"], ("SYS: " if res["ok"] else "ERR: ") + res["message"]

    if low in (
        "toggle cpu boost", "cpu boost toggle", "switch cpu boost", "cpu boost", "toggle turbo boost", "turbo boost",
    ):
        from core.qol.cpu_boost import toggle_cpu_boost
        res = toggle_cpu_boost("toggle")
        return res["message"], ("SYS: " if res["ok"] else "ERR: ") + res["message"]

    if low in (
        "cpu boost status", "is cpu boost on", "check cpu boost", "turbo boost status",
    ):
        from core.qol.cpu_boost import toggle_cpu_boost
        res = toggle_cpu_boost("status")
        return res["message"], ("SYS: " if res["ok"] else "ERR: ") + res["message"]

    # ── 11. Timers, reminders and programs, which need no AI ─────────────────
    from core import plain_requests
    said = plain_requests.answer(_POLITE.sub("", raw).strip(" .!?,"), ui)
    if said is not None:
        return said, f"SYS: {said}"

    return None
