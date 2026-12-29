"""
core/tts.py — The voices Hexvert can speak with besides Gemini Live.

Offline: Piper, Kokoro, and the voice of the operating system. Online: Edge,
ElevenLabs and Fish Audio. An engine has `speak(text)`, which returns when the
last word has been heard, and `stop()`, which may come from another thread.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import numpy as np

from core.paths import get_user_config_dir, get_user_data_dir, get_voices_dir, resource_path

try:
    import sounddevice as sd
except (ImportError, OSError) as _missing:      # OSError: the library is there, PortAudio is not
    sd = None
    logging.getLogger("hexvert.tts").warning("No sound output: %s", _missing)

log = logging.getLogger("hexvert.tts")
_NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


class Engine:
    available = True

    def __init__(self) -> None:
        self._stopped = threading.Event()
        self._program: Optional[subprocess.Popen] = None

    def speak(self, text: str) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        self._stopped.set()
        if sd is not None:
            sd.stop()
        program = self._program
        if program is not None and program.poll() is None:
            program.terminate()

    # ── Ways to make sound ───────────────────────────────────────────────────

    def _play(self, samples: Any, rate: int) -> None:
        if sd is None or self._stopped.is_set():
            return
        from core import audio_devices
        from memory.config_manager import get_output_device
        chosen = audio_devices.resolve(get_output_device(), "output")
        try:
            sd.play(samples, rate, device=chosen)
        except sd.PortAudioError:               # that device does not take this rate
            if chosen is None:
                raise
            sd.play(samples, rate)
        sd.wait()

    def _play_file(self, data: bytes) -> None:
        """An MP3, WAV or OGG that is already in memory."""
        import miniaudio
        sound = miniaudio.decode(data, output_format=miniaudio.SampleFormat.FLOAT32, nchannels=1)
        self._play(np.asarray(sound.samples, dtype=np.float32), sound.sample_rate)

    def _run(self, command: list[str], text: Optional[str] = None, seconds: float = 120) -> bytes:
        """Run a speaking program to its end, or until `stop`. Gives what it printed."""
        self._program = subprocess.Popen(command, stdin=subprocess.PIPE if text is not None else subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_NO_WINDOW)
        try:
            printed, complaint = self._program.communicate(text.encode() if text is not None else None, timeout=seconds)
        except subprocess.TimeoutExpired:
            self._program.kill()
            self._program.communicate()
            raise RuntimeError(f"{Path(command[0]).name} did not finish speaking") from None
        if self._program.returncode and not self._stopped.is_set():
            raise RuntimeError(f"{Path(command[0]).name}: {complaint.decode(errors='replace').strip()[-200:]}")
        return printed


# ── Online voices ────────────────────────────────────────────────────────────

class EdgeTTSEngine(Engine):
    def __init__(self, voice: str = "en-US-GuyNeural") -> None:
        super().__init__()
        self.voice = voice

    def speak(self, text: str) -> None:
        import edge_tts

        async def fetch() -> bytes:
            return b"".join([part["data"] async for part in edge_tts.Communicate(text, self.voice).stream() if part["type"] == "audio"])
        self._play_file(asyncio.run(fetch()))


class _WebVoice(Engine):
    """A paid service: text goes out, a sound file comes back."""

    name = ""

    def __init__(self, api_key: str = "", voice_id: str = "") -> None:
        super().__init__()
        self.api_key, self.voice_id = api_key, voice_id

    def _request(self, text: str) -> dict:
        raise NotImplementedError

    def speak(self, text: str) -> None:
        import requests
        if not self.api_key:
            raise RuntimeError(f"{self.name} needs its key in the settings")
        answer = requests.post(timeout=30, **self._request(text))
        if answer.status_code in (401, 403):
            raise RuntimeError(f"{self.name} does not accept the key")
        answer.raise_for_status()
        self._play_file(answer.content)


class ElevenLabsTTSEngine(_WebVoice):
    name = "ElevenLabs"

    def _request(self, text: str) -> dict:
        return {"url": f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}", "headers": {"xi-api-key": self.api_key},
                "json": {"text": text, "model_id": "eleven_multilingual_v2",
                         "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}}


class FishAudioTTSEngine(_WebVoice):
    name = "Fish Audio"

    def _request(self, text: str) -> dict:
        return {"url": "https://api.fish.audio/v1/tts", "headers": {"Authorization": f"Bearer {self.api_key}"},
                "json": {"text": text, "format": "mp3", "latency": "normal",
                         **({"reference_id": self.voice_id} if self.voice_id else {})}}


# ── Kokoro ───────────────────────────────────────────────────────────────────

def shorten_pauses(sound: np.ndarray, rate: int, longest: float = 0.5) -> np.ndarray:
    """Kokoro rests up to two seconds at a full stop. Half a second sounds natural."""
    step = rate // 100
    pieces = [sound[at:at + step] for at in range(0, len(sound), step)]
    kept, quiet_for = [], 0
    for piece in pieces:
        quiet_for = quiet_for + 1 if float(np.square(piece).mean()) < 0.003 ** 2 else 0
        if quiet_for <= longest * 100:
            kept.append(piece)
    return np.concatenate(kept) if kept else sound


class KokoroTTSEngine(Engine):
    """A neural voice on this computer. Its model, about 330 MB, comes from Hugging Face on first use."""

    RATE = 24000
    LANGUAGES = "abefhijpz"         # the first letter of a voice names its language

    def __init__(self, voice: str = "af_heart", speed: float = 1.0) -> None:
        super().__init__()
        self.voice, self.speed = voice or "af_heart", speed
        self._make = self._load()

    def _load(self) -> Any:
        os.environ.setdefault("USE_TF", "0")                    # without it transformers may load TensorFlow for nothing
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        try:
            from kokoro import KPipeline
        except ImportError as exc:
            raise RuntimeError(f"Kokoro is missing or out of date ({exc}). Run: pip install --upgrade 'kokoro>=0.9'") from exc
        import torch
        where = "cuda" if torch.cuda.is_available() else "cpu"
        if where == "cpu":
            torch.set_num_threads(min(4, max(1, (os.cpu_count() or 2) // 2)))       # leave the rest of the computer usable
        language = self.voice[0].lower() if self.voice[0].lower() in self.LANGUAGES else "a"
        try:
            pipeline = KPipeline(lang_code=language, device=where)
        except Exception as exc:
            offline = [name for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE") if os.environ.pop(name, None)]
            if not offline:
                raise RuntimeError(f"The Kokoro voice could not be loaded; the first time it needs the internet. {exc}") from exc
            pipeline = KPipeline(lang_code=language, device=where)
        for _ in pipeline("Hello.", voice=self.voice, speed=self.speed):    # the first run is slow; have it now, not mid-answer
            pass
        log.info("Kokoro is ready (%s)", where)
        return pipeline

    def _sounds(self, text: str) -> Iterable[np.ndarray]:
        for part in self._make(text, voice=self.voice, speed=self.speed):
            sound = part[2]
            if sound is not None:
                sound = sound.detach().cpu().numpy() if hasattr(sound, "detach") else sound
                yield shorten_pauses(np.asarray(sound, dtype=np.float32), self.RATE)

    def speak(self, text: str) -> None:
        """The next sentence is made while the one before it is heard."""
        ready: queue.Queue = queue.Queue(maxsize=4)

        def make() -> None:
            end: Any = None
            try:
                for sound in self._sounds(text):
                    ready.put(sound)
                    if self._stopped.is_set():
                        break
            except Exception as exc:
                end = exc
            ready.put(end)
        threading.Thread(target=make, daemon=True, name="hexvert-kokoro").start()
        while isinstance(item := ready.get(), np.ndarray):
            self._play(item, self.RATE)
        if item is not None:
            raise item


# ── Piper ────────────────────────────────────────────────────────────────────

def _piper_program() -> Optional[str]:
    name = "piper.exe" if sys.platform == "win32" else "piper"
    places = (get_user_data_dir() / "piper", get_user_config_dir() / "piper", resource_path("config/piper"))
    return shutil.which("piper") or next((str(place / name) for place in places if (place / name).is_file()), None)


def _piper_voice(chosen: str) -> Optional[Path]:
    if chosen and Path(chosen).expanduser().is_file():
        return Path(chosen).expanduser()
    places = (get_voices_dir(), get_user_config_dir() / "voices", resource_path("config/voices"))
    return next((voice for place in places for voice in sorted(place.glob("*.onnx"))), None)


class PiperTTSEngine(Engine):
    """A small neural voice on this computer: the program piper and one .onnx voice."""

    def __init__(self, model_path: str = "") -> None:
        super().__init__()
        self.binary, self.model = _piper_program(), _piper_voice(model_path)

    @property
    def available(self) -> bool:
        return bool(self.binary and self.model)

    def _rate(self) -> int:
        try:
            about = json.loads(Path(f"{self.model}.json").read_text(encoding="utf-8"))
            return int(about["audio"]["sample_rate"])
        except (OSError, ValueError, KeyError, TypeError):
            return 22050                        # what almost every Piper voice uses

    def speak(self, text: str) -> None:
        sound = self._run([self.binary, "--model", str(self.model), "--output-raw"], text)
        self._play(np.frombuffer(sound[:len(sound) // 2 * 2], dtype=np.int16), self._rate())


# ── The voice of the operating system ────────────────────────────────────────

# espeak voice, pitch and words a minute; macOS voice
_UNIT_ESPEAK_SPECS = {
    "hexvert": ("en-us", 44, 165), "prism": ("en-gb+f2", 58, 168), "kiln": ("en-us+m1", 24, 145), "quill": ("en-us+f3", 62, 158),
    "dart": ("en-us+m3", 54, 198), "tempo": ("en-gb", 46, 172), "anvil": ("en-us+m2", 18, 138), "loom": ("en-us+f4", 54, 168),
}
_UNIT_MAC_VOICES = {"hexvert": "Daniel", "prism": "Samantha", "kiln": "Ralph", "quill": "Tessa", "dart": "Alex", "tempo": "Oliver",
                    "anvil": "Fred", "loom": "Karen"}
_SAPI = ("Add-Type -AssemblyName System.Speech; $v = New-Object System.Speech.Synthesis.SpeechSynthesizer; $v.Rate = {rate}; "
         "[Console]::InputEncoding = [Text.Encoding]::UTF8; $v.Speak([Console]::In.ReadToEnd())")


class NativeOSTTSEngine(Engine):
    def __init__(self, *, unit_id: str = "hexvert", rate: float = 1.0, pitch_hz: int = 0) -> None:
        super().__init__()
        self._unit, self._faster, self._pitch = str(unit_id or "").lower(), float(rate or 1.0) - 1.0, int(pitch_hz or 0)
        names = {"win32": ("powershell",), "darwin": ("say",)}.get(sys.platform, ("spd-say", "espeak-ng", "espeak"))
        self._voice_program = next(filter(None, map(shutil.which, names)), None)

    @property
    def available(self) -> bool:
        return bool(self._voice_program)

    def speak(self, text: str) -> None:
        text = text.strip()
        program = self._voice_program
        if not text or not program:
            return
        name = Path(program).stem.lower()
        if name == "powershell":
            rate = max(-5, min(5, round(self._faster * 18)))
            self._run([program, "-NoProfile", "-NonInteractive", "-Command", _SAPI.replace("{rate}", str(rate))], text)
        elif name == "say":
            words = max(120, min(260, round(175 * (1 + self._faster))))
            self._run([program, "-v", _UNIT_MAC_VOICES.get(self._unit, "Daniel"), "-r", str(words)], text)
        elif name == "spd-say":
            rate, pitch = (max(-50, min(50, round(n))) for n in (self._faster * 100, self._pitch * 1.5))
            self._run([program, "--wait", f"--rate={rate}", f"--pitch={pitch}", "--", text])
        else:
            voice, pitch, words = _UNIT_ESPEAK_SPECS.get(self._unit, _UNIT_ESPEAK_SPECS["hexvert"])
            self._run([program, "-v", voice, "-p", str(pitch), "-s", str(words), "--stdin"], text)

    def stop(self) -> None:
        super().stop()
        if Path(self._voice_program or "").stem == "spd-say":       # the speech service speaks on after spd-say has ended
            subprocess.run([self._voice_program, "--cancel"], capture_output=True, timeout=5)


class SilentTextOnlyTTSEngine(Engine):
    """There is no voice on this computer; the answer is only written."""

    available = False

    def speak(self, text: str) -> None:
        return


class AutoLocalTTSEngine(Engine):
    """The best voice that is on this computer already."""

    def __init__(self, piper_model_path: str = "", *, unit_id: str = "hexvert", rate: float = 1.0, pitch_hz: int = 0) -> None:
        super().__init__()
        piper, system = PiperTTSEngine(piper_model_path), NativeOSTTSEngine(unit_id=unit_id, rate=rate, pitch_hz=pitch_hz)
        self.backend_name, self._voice = next(((name, engine) for name, engine in (("piper", piper), ("os_tts", system)) if engine.available),
                                              ("text_only", SilentTextOnlyTTSEngine()))

    def speak(self, text: str) -> None:
        self._voice.speak(text)

    def stop(self) -> None:
        self._voice.stop()


# ── Choosing and using one ───────────────────────────────────────────────────

class TTSPlayer:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._speaking = threading.Event()

    @property
    def is_playing(self) -> bool:
        return self._speaking.is_set()

    def speak(self, text: str, on_start: Optional[Callable[[], None]] = None, on_done: Optional[Callable[[], None]] = None) -> None:
        """Returns when it has been said. A voice that fails is logged, and the text is still on the screen."""
        self._engine._stopped.clear()
        self._speaking.set()
        try:
            if on_start:
                on_start()
            self._engine.speak(text)
        except Exception as exc:                # each engine and service fails in its own way
            log.warning("The voice failed: %s", exc)
            print(f"[TTS] {exc}")
        finally:
            self._speaking.clear()
            if on_done:
                on_done()

    def stop(self) -> None:
        self._engine.stop()
        self._speaking.clear()


def _engine_name(config: dict, otherwise: str = "local_auto") -> str:
    name = str(config.get("tts_engine") or otherwise).strip().lower()
    return {"auto": "local_auto", "edge": "edgetts", "edge_tts": "edgetts", "fish": "fish_audio", "say": "os_tts", "mac_say": "os_tts"}.get(name, name)


def probe_tts_status(config: Optional[dict] = None) -> tuple[str, str, str]:
    """(engine, state, sentence for the health panel), without making a sound."""
    config = config or {}
    name = _engine_name(config, "gemini_live")
    piper_voice = str(config.get("piper_model_path") or "")
    if not config.get("voice_output_enabled", False):
        return name, "disabled", "Voice muted (text-only mode)"
    if name == "gemini_live":
        return name, "online", "Gemini Live audio stream"
    if name == "piper":
        piper = PiperTTSEngine(piper_voice)
        return (name, "online", f"Piper offline ({piper.model.name})") if piper.available else (
            name, "degraded", "Piper binary/model missing — falling back to OS/text")
    if name in ("local_auto", "os_tts"):
        found = AutoLocalTTSEngine(piper_voice).backend_name if name == "local_auto" else (
            "os_tts" if NativeOSTTSEngine().available else "text_only")
        return (found if name == "local_auto" else name, *{
            "piper": ("online", "Piper neural TTS ready"), "os_tts": ("online", "Native OS speech synthesis ready"),
            "text_only": ("degraded", "No voice found on this computer — text-only mode")}[found])
    return name, "online", f"{name} TTS configured"


def apply_unit_voice_to_config(config: dict, unit_id: Optional[str] = None) -> dict:
    """A copy of the settings with the voice, speed and pitch of the active unit, unless that is switched off."""
    config = dict(config or {})
    if not config.get("use_unit_voice", True):
        return config
    from core.unit_modes import get_unit_manager
    from core.unit_voices import get_unit_voice
    unit = get_unit_voice(str(unit_id or config.get("unit_id") or get_unit_manager().active_id))
    name = _engine_name(config)
    config.update(unit_id=unit.unit_id, unit_voice_profile=unit.unit_id, tts_speed=unit.rate)
    if name == "kokoro":
        config["tts_voice"] = unit.kokoro_voice
    elif name == "edgetts":
        config["tts_voice"] = unit.edge_voice
    elif name != "piper":
        config["tts_pitch_hz"] = unit.pitch_hz
    return config


def create_tts_player(config: dict) -> TTSPlayer:
    """A player for the chosen voice; one that needs nothing if the choice cannot be used here."""
    from memory.config_manager import get_elevenlabs_config, get_fish_audio_config
    config = apply_unit_voice_to_config(config)
    name, voice = _engine_name(config), str(config.get("tts_voice") or "")
    speed = float(config.get("tts_speed") or 1.0)
    unit = {"unit_id": str(config.get("unit_id") or "hexvert"), "rate": speed, "pitch_hz": int(config.get("tts_pitch_hz") or 0)}
    if name == "edgetts":
        return TTSPlayer(EdgeTTSEngine(voice or "en-US-GuyNeural"))
    if name == "kokoro":
        return TTSPlayer(KokoroTTSEngine(voice, speed))
    if name in ("elevenlabs", "fish_audio"):    # their keys are in the secrets store, not in the settings
        service, stored = (ElevenLabsTTSEngine, get_elevenlabs_config()) if name == "elevenlabs" else (FishAudioTTSEngine, get_fish_audio_config())
        return TTSPlayer(service(**stored))
    if name == "os_tts":
        system = NativeOSTTSEngine(**unit)
        return TTSPlayer(system if system.available else SilentTextOnlyTTSEngine())
    return TTSPlayer(AutoLocalTTSEngine(str(config.get("piper_model_path") or ""), **unit))
