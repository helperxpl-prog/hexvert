"""
core/settings_index.py — Where each setting lives, in everyday words.

Used by the search box in Settings and by the Ctrl+K menu. `page` is the page
index in the settings window; `find` is text shown there, used to point at it.
"""
from __future__ import annotations

from typing import NamedTuple

# (group title, ((page title, page index), ...))
GROUPS: tuple[tuple[str, tuple[tuple[str, int], ...]], ...] = (
    ("LOOK && VOICE", (("Name and colours", 0), ("Voice and sound", 2))),
    ("AI", (("Provider and key", 1),)),
    ("CONTROLS", (("Focus, hotkey, typing", 3), ("Camera, wake word", 4), ("Routines", 9))),
    ("MEMORY && SKILLS", (("What Hexvert remembers", 6), ("Skills", 7))),
    ("SYSTEM", (("App and plugins", 5), ("units, notes, smart home", 8))),
)


class Setting(NamedTuple):
    label: str
    page: int
    find: str
    words: str = ""


SETTINGS: tuple[Setting, ...] = (
    Setting("Assistant's name", 0, "ASSISTANT NAME", "identity call sign"),
    Setting("Your name", 0, "YOUR NAME", "user user"),
    Setting("Colours", 0, "COLOUR PRESETS", "theme accent hud"),
    Setting("AI provider", 1, "AI PROVIDER", "gemini ollama openai groq openrouter lm studio backend"),
    Setting("AI model", 1, "MODEL", "gemini"),
    Setting("API key", 1, "API KEY", "token password gemini"),
    Setting("Local AI on this computer", 1, "LOCAL AI", "ollama lm studio offline"),
    Setting("Spoken replies on or off", 2, "VOICE OUTPUT", "tts speech mute quiet"),
    Setting("Sound effects", 2, "SOUND CUES", "tactile clicks"),
    Setting("Voice engine", 2, "VOICE ENGINE", "piper elevenlabs fish tts"),
    Setting("Gemini voice", 2, "GEMINI VOICE", "charon puck kore fenrir aoede"),
    Setting("Microphone and speaker", 2, "AUDIO DEVICES", "input output headset"),
    Setting("Normal or Focus mode", 3, "OPERATING MODE", "pomodoro do not disturb"),
    Setting("Focus timer length", 3, "Focus Timer", "pomodoro minutes"),
    Setting("Warnings for CPU, memory, heat", 3, "WARN ME", "guard threshold break"),
    Setting("Hotkey that shows Hexvert", 3, "HOTKEY", "shortcut summon global"),
    Setting("Terminal and typing", 3, "TERMINAL", "enter policy delay live typing"),
    Setting("Folder for new documents", 3, "FOLDER FOR", "workspace output"),
    Setting("Camera", 4, "CAMERA", "webcam device"),
    Setting("Hand gestures", 4, "HAND GESTURES", "camera"),
    Setting("Wake word", 4, "WAKE WORD", "hey hexvert wake phrase"),
    Setting("Interrupt Hexvert by talking", 4, "INTERRUPT BY TALKING", "barge in headphones stop speaking"),
    Setting("Push to talk", 4, "PUSH TO TALK", "ptt ctrl space"),
    Setting("Morning briefing", 4, "MORNING BRIEFING", "news weather"),
    Setting("Plugins", 5, "PLUGINS", "extensions add-ons"),
    Setting("New version notice", 5, "VERSION", "update upgrade release check"),
    Setting("Start with the computer", 5, "AUTO-START", "autostart login boot"),
    Setting("Desktop shortcut", 5, "DESKTOP SHORTCUT", "icon launcher"),
    Setting("What Hexvert remembers", 6, "WHAT Hexvert REMEMBERS", "memory facts forget export"),
    Setting("Skills", 7, "", "skill.md packages"),
    Setting("units switch by themselves", 8, "Auto-Switch", "unit automatic"),
    Setting("Routines", 9, "ROUTINES", "study mode automation steps"),
    Setting("Notes folder", 8, "NOTES FOLDER", "obsidian vault markdown"),
    Setting("Folders Hexvert may search", 8, "FOLDERS Hexvert MAY SEARCH", "documents files pdf"),
    Setting("Collect missed notifications", 8, "MISSED NOTIFICATIONS", "digest alerts"),
    Setting("Smart home", 8, "SMART HOME", "home assistant lights url token"),
)


def search(query: str) -> list[Setting]:
    """Settings whose name or keywords contain every word typed."""
    parts = query.lower().split()
    if not parts:
        return []
    hits = [s for s in SETTINGS if all(p in f"{s.label} {s.words} {s.find}".lower() for p in parts)]
    return sorted(hits, key=lambda s: not s.label.lower().startswith(parts[0]))


__all__ = ["GROUPS", "SETTINGS", "Setting", "search"]
