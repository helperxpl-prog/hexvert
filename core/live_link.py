"""
core/live_link.py — What Hexvert asks of Gemini Live, and what it makes of the words that come back.

The Live service is a preview. A field it accepts today it may refuse tomorrow,
and then the whole connection fails. `Extras` keeps the fields Hexvert can do
without apart, so that one of them can be left out and the user still has a voice.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional

log = logging.getLogger("hexvert.live")

# The best first. The free limits count for each model alone, so when one is used up the next can go on.
MODELS = ("models/gemini-4-live", "models/gemini-3.1-flash-live-preview", "models/gemini-live-1")
_OLDER = ("gemini-2", "gemini-3")               # these think by a budget and always wait for a tool
_USED_UP = ("exceeded your current quota", "resource_exhausted", "429")
_NO_SUCH_MODEL = ("is not found", "not_found", "not supported for bidigeneratecontent")

LANGUAGES = ["en-IN", "en-US"]
# Names and commands that speech recognition gets wrong when it has never heard of them.
VOCABULARY = [
    "Hexvert", "Prism", "Kiln", "Quill", "Dart", "Tempo", "Anvil", "Loom", "switch to Prism", "switch to Kiln", "switch to Quill",
    "switch to Dart", "switch to Tempo", "switch to Anvil", "switch to Loom", "switch to Hexvert", "switch mode",
    "Vesktop", "Discord", "WhatsApp", "EndeavourOS", "Firefox", "Chrome", "Spotify", "YouTube", "Steam", "Roblox", "Kate", "Konsole",
    "Dolphin", "VS Code", "Arduino", "ESP32", "Python", "code something", "write code", "do coding", "type code", "new file",
    "minimize", "maximize", "switch tab", "close window", "volume up", "volume down", "mute", "unmute", "pause", "play",
    "CPU boost", "remind me", "remove the reminder", "send it",
]

_REFUSED = ("invalid_argument", "unknown name", "unexpected keyword")


class Extras:
    """What is asked beyond the plain conversation. What the service refuses is not asked again."""

    def __init__(self) -> None:
        self.tuning = True              # pauses, picture size, thinking
        self.transcript = 2             # 2: languages and vocabulary; 1: languages; 0: only on
        self.proactive = True           # staying silent when somebody else is spoken to

    def give_up_one(self, error: str) -> str:
        """Leave out what the error is about. Gives its name, or "" when no extra can be to blame."""
        error = error.lower()

        def about(*words: str) -> bool:
            return any(word in error for word in words)
        refused = about(*_REFUSED)
        if self.tuning and about("realtime_input", "media_resolution", "thinking"):
            guilty = "tuning"
        elif self.transcript and about("transcription", "vocabulary", "language_code"):
            guilty = "transcript"
        elif self.proactive and about("proactiv"):
            guilty = "proactive"
        elif self.tuning and refused:
            guilty = "tuning"
        elif self.transcript and (refused or about("1007")):
            guilty = "transcript"
        elif self.proactive and refused:
            guilty = "proactive"
        else:
            return ""
        setattr(self, guilty, self.transcript - 1 if guilty == "transcript" else False)
        log.info("The Live service refused %s; connecting without it", guilty)
        return guilty


class ModelChoice:
    """Which model talks now. One that cannot is left alone for a while."""

    MINUTE, HOUR = 65.0, 3600.0

    def __init__(self) -> None:
        self._rests: dict[str, float] = {}
        self._minutes_used: dict[str, int] = {}
        self.current = MODELS[0]

    def pick(self, stay: bool = False) -> tuple[str, float]:
        """The model for the next connection, and the seconds to wait before it can be used.
        With `stay` it is the same as before: only that one can continue its conversation."""
        now = time.monotonic()
        if stay:
            return self.current, max(0.0, self._rests.get(self.current, 0.0) - now)
        from memory.config_manager import get_thinking_enabled
        thinks = get_thinking_enabled()             # then an older one is the better choice
        self.current = min(MODELS, key=lambda m: (max(0.0, self._rests.get(m, 0.0) - now), thinks and not _is_older(m), MODELS.index(m)))
        return self.current, max(0.0, self._rests.get(self.current, 0.0) - now)

    def worked(self) -> None:
        self._minutes_used.pop(self.current, None)

    def blame(self, error: str) -> str:
        """"limit" or "missing" when the error is about the model itself, and it rests then; else ""."""
        low = error.lower()
        if any(words in low for words in _USED_UP):
            # The limit of a minute is over in a minute. When it is there again at once, it is the one of the day.
            times = self._minutes_used[self.current] = self._minutes_used.get(self.current, 0) + 1
            self._rests[self.current] = time.monotonic() + (self.MINUTE if times < 3 else self.HOUR)
            return "limit"
        if "model" in low and any(words in low for words in _NO_SUCH_MODEL):
            self._rests[self.current] = time.monotonic() + 24 * self.HOUR
            return "missing"
        return ""


def _is_older(model: str) -> bool:
    return model.removeprefix("models/").startswith(_OLDER)


def _transcript_fields(types: Any, level: int) -> dict:
    known = types.AudioTranscriptionConfig.model_fields         # an older package has fewer of them
    wanted = {"language_codes": LANGUAGES, "custom_vocabulary": VOCABULARY}
    return {name: value for name, value in list(wanted.items())[:(0, 1, 2)[level]] if name in known}


def _tuning_fields(model: str) -> dict:
    from memory.config_manager import get_media_resolution, get_thinking_enabled, get_turn_tuning
    fields: dict[str, Any] = {}
    turn = get_turn_tuning()
    if turn.get("enabled", True):
        # How long a pause ends the user's turn is most of the wait before an answer.
        hearing = {"silence_duration_ms": turn["silence_ms"], "prefix_padding_ms": turn["prefix_ms"]}
        for edge in ("start", "end"):
            if turn[f"{edge}_sensitivity"] in ("high", "low"):
                hearing[f"{edge}_of_speech_sensitivity"] = f"{edge}_SENSITIVITY_{turn[f'{edge}_sensitivity']}".upper()
        fields["realtime_input_config"] = {"automatic_activity_detection": hearing}
    size = get_media_resolution()
    if size != "default":               # pictures stay in the conversation, so their size counts for every later turn
        fields["media_resolution"] = f"MEDIA_RESOLUTION_{size.upper()}"
    if get_thinking_enabled():
        # Told to think, the newer ones announced what they would do and then called no tool
        if _is_older(model):
            fields["thinking_config"] = {"thinking_budget": -1}
    return fields


def _tools_for(model: str, tools: list) -> list:
    """The newer models go on talking while a tool runs, and would report things that have not happened.
    So they are told to wait, except where a plugin wants it otherwise."""
    if _is_older(model):
        return tools
    return [{**t, "behavior": t.get("behavior") or "BLOCKING"} for t in tools]


def build_config(types: Any, *, instructions: str, tools: list, voice: str, handle: Optional[str], extras: Extras,
                 model: str = MODELS[0]) -> Any:
    """Everything for one connection. With the `handle` of an earlier one, that conversation goes on."""
    from memory.config_manager import get_proactive_audio_enabled
    tuning = _tuning_fields(model) if extras.tuning else {}
    fields: dict[str, Any] = {
        "system_instruction": instructions,
        "tools": [{"function_declarations": _tools_for(model, tools)}],
        "response_modalities": ["AUDIO"],
        "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": voice}}},
        "input_audio_transcription": _transcript_fields(types, extras.transcript),
        "output_audio_transcription": {},
        "session_resumption": {"handle": handle},
        "context_window_compression": {"sliding_window": {}},       # so a long talk does not end when the window is full
    }
    if extras.proactive and get_proactive_audio_enabled():
        fields["proactivity"] = {"proactive_audio": True}
    fields.update(tuning)
    return types.LiveConnectConfig(**fields)


# ── Words ────────────────────────────────────────────────────────────────────

_NOT_WORDS = re.compile(r"<ctrl\d+>|[\x00-\x08\x0b-\x1f]", re.I)
LONG = 12           # characters; a longer piece that comes twice was sent twice, a shorter one may have been said twice


def _plain(text: str) -> str:
    return " ".join(text.split())


class Transcript:
    """The words of one side in one turn, which arrive in pieces.

    After a tool call the service sends the end of the answer once more.
    """

    def __init__(self) -> None:
        self._text = ""
        self._last = ""

    def add(self, piece: Optional[str]) -> bool:
        """False when there was nothing new in it."""
        piece = _NOT_WORDS.sub("", piece or "")
        words = _plain(piece)
        if not words:
            self._text += " " if piece else ""
            return False
        if words in _plain(self._text) if len(words) >= LONG else words == self._last and words[-1] in ".!?":
            return False
        if self._text[-1:] in tuple(".!?") and piece[0].isupper():
            self._text += " "
        self._text += piece
        self._last = words
        return True

    @property
    def text(self) -> str:
        return _plain(self._text)

    def take(self) -> str:
        """The text, and start anew."""
        text = self.text
        self._text = self._last = ""
        return text
