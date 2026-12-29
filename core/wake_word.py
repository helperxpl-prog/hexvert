"""
core/wake_word.py — Waking Hexvert by saying its phrase.

The microphone's sound stays on this computer: a small model listens for one
phrase and knows nothing else. It runs in its own thread and is only loaded
when the user switches the feature on.

The phrase is the one the installed model knows, "Hey Marvin". Someone with a
model for another phrase puts its .onnx file into the `wakeword` folder next to
the settings; the file name tells the phrase (hey_hexvert.onnx).
"""
from __future__ import annotations

import importlib.util
import logging
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

import numpy as np

log = logging.getLogger("hexvert.wake")

_PACKAGE = "openwakeword"
_PHRASE = "hey_marvin"
_NEEDED = ("melspectrogram", "embedding_model")     # turn sound into what the phrase model reads
_SURE = 0.5
_WAITING = 50           # blocks (three seconds) that may pile up while the computer is busy


# ── Which model ──────────────────────────────────────────────────────────────

def _own_model() -> Optional[Path]:
    from core.paths import get_user_config_dir
    return min((get_user_config_dir() / "wakeword").glob("*.onnx"), default=None)


def _supplied(name: str) -> Optional[Path]:
    """A model file that came with the package, found without loading the package."""
    package = importlib.util.find_spec(_PACKAGE)
    if package is None or not package.origin:
        return None
    files = (Path(package.origin).parent / "resources" / "models").glob(f"{name}*")
    return min((f for f in files if f.suffix in (".onnx", ".tflite")), default=None)     # .onnx sorts first


def wake_phrase() -> str:
    """The phrase, as shown on the screen."""
    own = _own_model()
    words = re.sub(r"[-_]v?\d+(\.\d+)*$", "", own.stem) if own else _PHRASE
    return re.sub(r"[-_]+", " ", words).title()


def is_installed() -> bool:
    return importlib.util.find_spec(_PACKAGE) is not None


def is_ready() -> bool:
    """Whether everything is on the disk. Asked by the settings window, so nothing is loaded for it."""
    return bool((_own_model() or _supplied(_PHRASE)) and all(map(_supplied, _NEEDED)))


def install_and_download(logger: Callable[[str], None] = print, notify: Optional[Callable[[str], None]] = None) -> tuple[bool, str]:
    """For the button in the settings: get what is missing. (worked, what to tell the user)."""
    def tell(text: str) -> None:
        logger(text)
        if notify:
            notify(text)
    if not is_installed():
        if getattr(sys, "frozen", False):
            return False, "this download does not include the wake word. Run the app from its source code to use it."
        tell("Wake word: installing the listener. This happens once.")
        done = subprocess.run([sys.executable, "-m", "pip", "install", _PACKAGE], capture_output=True, text=True)
        importlib.invalidate_caches()
        if done.returncode:
            reason = (done.stderr or done.stdout).strip().splitlines()
            return False, f"it could not be installed: {reason[-1][:160] if reason else 'no reason given'}"
    if not is_ready():
        tell("Wake word: downloading its model.")
        try:
            from openwakeword.utils import download_models
            download_models([_PHRASE])
        except Exception as exc:                # network, disk, or a broken package
            return False, f"the model could not be downloaded: {exc}"
    if not is_ready():
        return False, "the model is still missing after the download."
    tell("Wake word: ready.")
    return True, f"Say '{wake_phrase()}' to wake Hexvert."


# ── Listening ────────────────────────────────────────────────────────────────

def _load() -> Callable[[np.ndarray], float]:
    """A function that takes a block of sound and says how sure it is, from 0 to 1, that the phrase just ended."""
    from openwakeword.model import Model
    file = str(_own_model() or _supplied(_PHRASE) or _PHRASE)
    try:
        model = Model(wakeword_models=[file], inference_framework="onnx")
    except TypeError:                           # the older package has another name for it
        model = Model(wakeword_model_paths=[file])
    return lambda block: max(map(float, model.predict(block).values()), default=0.0)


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
            sureness = _load()
        except Exception as exc:                # missing files, or a package that does not fit this computer
            self._log(f"Wake word: the model does not load: {exc}")
            self._notify("Wake word unavailable. Use the WAKE NOW button.")
            return False
        self._blocks = queue.Queue(_WAITING)
        self._thread = threading.Thread(target=self._listen, args=(self._blocks, sureness), daemon=True, name="hexvert-wake-word")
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

    def _listen(self, blocks: queue.Queue, sureness: Callable[[np.ndarray], float]) -> None:
        while (block := blocks.get()) is not None:
            try:
                if sureness(block) >= _SURE:
                    self._empty(blocks)         # the rest of the same words must not wake it twice
                    self._on_detect()
            except Exception:
                log.exception("Wake word")
