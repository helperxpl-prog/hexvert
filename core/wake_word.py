"""
core/wake_word.py — Waking Hexvert by saying "Hey Hexvert".

The sound stays on this computer. A small speech model (Vosk, 40 MB) follows it
in its own thread, and is only loaded when the user switches the feature on.

The model does not know the word "Hexvert", but it hears "hex vert". It may
only choose between that and the phrases in _NOT_IT: without them everything
would have to be "hey hex vert", because there would be nothing else to choose.
Measured with 38 computer voices: it hears 98 of 100 in a quiet room and 89 of
100 in loud noise. In 45 minutes of talk only phrases that sound almost the
same woke it, such as "Hey Hex, what is up?".
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

import numpy as np

log = logging.getLogger("hexvert.wake")

_PACKAGE = "vosk"
_MODEL = "vosk-model-small-en-us-0.15"              # Apache 2.0
_FROM = f"https://alphacephei.com/vosk/models/{_MODEL}.zip"
_SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
_RATE = 16000
_NOT_IT = ("hey expert", "expert", "hey", "hey robert", "hey convert", "convert", "hex", "hey herbert", "hey hector", "hey everyone",
           "hey exit", "he expects", "hey next", "hey google", "the", "a", "and", "to", "of", "in", "it", "is", "you", "that", "work", "[unk]")
_HEARD = re.compile(r"\bhey? hex vert\b")
_STAYS = 0.24           # seconds; the first guess of the model often changes with the next sound
_WAITING = 50           # blocks (three seconds) that may pile up while the computer is busy


# ── The model on the disk ────────────────────────────────────────────────────

def _folder() -> Path:
    from core.paths import get_user_data_dir
    return get_user_data_dir() / "wakeword" / _MODEL


def wake_phrase() -> str:
    """The phrase, as shown on the screen."""
    return "Hey Hexvert"


def is_installed() -> bool:
    return importlib.util.find_spec(_PACKAGE) is not None


def is_ready() -> bool:
    """Whether everything is on the disk. Asked by the settings window, so nothing is loaded for it."""
    return is_installed() and (_folder() / "am" / "final.mdl").is_file()


def unpack(archive: Path) -> None:
    """Put the model in its place. Raises ValueError when the file is not exactly the one that was tested."""
    with archive.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != _SHA256:
            raise ValueError("the file is damaged or not the expected one")
    place = _folder()
    place.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=place.parent) as beside:       # half a model must never look like a whole one
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(beside)
        shutil.rmtree(place, ignore_errors=True)
        (Path(beside) / _MODEL).rename(place)


def _download() -> None:
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "model.zip"
        with urllib.request.urlopen(_FROM, timeout=30) as answer, archive.open("wb") as file:
            shutil.copyfileobj(answer, file)
        unpack(archive)


def install_and_download(logger: Callable[[str], None] = print, notify: Optional[Callable[[str], None]] = None) -> tuple[bool, str]:
    """For the button in the settings: get what is missing. (worked, what to tell the user)."""
    def tell(text: str) -> None:
        logger(text)
        if notify:
            notify(text)
    if not is_installed():
        if getattr(sys, "frozen", False):
            return False, "this download does not include the listener."
        tell("Wake word: installing the listener. This happens once.")
        done = subprocess.run([sys.executable, "-m", "pip", "install", _PACKAGE], capture_output=True, text=True)
        importlib.invalidate_caches()
        if done.returncode:
            reason = (done.stderr or done.stdout).strip().splitlines()
            return False, f"it could not be installed: {reason[-1][:160] if reason else 'no reason given'}"
    if not is_ready():
        tell("Wake word: downloading its model (40 MB).")
        try:
            _download()
        except Exception as exc:                # network, disk, or a damaged file
            return False, f"the model could not be downloaded: {exc}"
    if not is_ready():
        return False, "the model is still missing after the download."
    tell("Wake word: ready.")
    return True, f"Say '{wake_phrase()}' to wake Hexvert."


# ── Listening ────────────────────────────────────────────────────────────────

class _Listener:
    """Call it with each block of sound: True once the phrase was said."""

    def __init__(self) -> None:
        import vosk
        vosk.SetLogLevel(-1)
        if not is_ready():
            raise FileNotFoundError(f"{_folder()} is missing")
        self._ears = vosk.KaldiRecognizer(vosk.Model(str(_folder())), _RATE, json.dumps(["hey hex vert", *_NOT_IT]))
        self._heard_for = 0

    def __call__(self, block: np.ndarray) -> bool:
        if self._ears.AcceptWaveform(block.tobytes()):          # a pause: what it says now is final
            said = bool(_HEARD.search(json.loads(self._ears.Result()).get("text", "")))
        else:
            so_far = bool(_HEARD.search(json.loads(self._ears.PartialResult()).get("partial", "")))
            self._heard_for = self._heard_for + len(block) if so_far else 0
            said = self._heard_for >= _STAYS * _RATE
        if said:
            self._heard_for = 0
            self._ears.Reset()
        return said


class WakeWordDetector:
    """`feed` takes sound from the microphone thread; `on_detect` is called from this one's own thread."""

    def __init__(self, on_detect: Callable[[], None], logger: Callable[[str], None] = print,
                 notify: Optional[Callable[[str], None]] = None) -> None:
        self._on_detect, self._log = on_detect, logger
        self._notify = notify or (lambda _text: None)
        self._blocks: queue.Queue = queue.Queue(_WAITING)
        self._thread: Optional[threading.Thread] = None

    @property
    def ready(self) -> bool:
        return self._thread is not None

    def start(self) -> bool:
        if self.ready:
            return True
        try:
            said = _Listener()
        except Exception as exc:                # missing files, or a package that does not fit this computer
            self._log(f"Wake word: the model does not load: {exc}")
            self._notify("Wake word unavailable. Use the WAKE NOW button.")
            return False
        self._blocks = queue.Queue(_WAITING)
        self._thread = threading.Thread(target=self._listen, args=(self._blocks, said), daemon=True, name="hexvert-wake-word")
        self._thread.start()
        self._log(f"Wake word: listening for '{wake_phrase()}'.")
        return True

    def stop(self) -> None:
        if self.ready:
            self._thread = None
            self._empty(self._blocks)
            self._blocks.put(None)

    def feed(self, block: np.ndarray) -> None:
        """Never waits. When the computer cannot keep up, sound is dropped rather than heard late."""
        if self.ready:
            try:
                self._blocks.put_nowait(np.array(block, dtype=np.int16).reshape(-1))
            except queue.Full:
                pass

    @staticmethod
    def _empty(blocks: queue.Queue) -> None:
        while True:
            try:
                blocks.get_nowait()
            except queue.Empty:
                return

    def _listen(self, blocks: queue.Queue, said: Callable[[np.ndarray], bool]) -> None:
        while (block := blocks.get()) is not None:
            try:
                if said(block):
                    self._empty(blocks)         # the rest of the same words must not wake it twice
                    self._on_detect()
            except Exception:
                log.exception("Wake word")
