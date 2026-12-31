"""
core/live_audio.py — The microphone and the speakers during a voice conversation.

The devices call from their own thread or make it wait. Here they become things
the conversation can await.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from typing import Any, AsyncIterator, Callable, Iterable

from core import audio_devices
from core.sound_out import DOOR, sd

log = logging.getLogger("hexvert.audio")

MIC_RATE = 16000            # what Gemini Live listens to
VOICE_RATE = 24000          # what it speaks in
BLOCK = 1024                # samples; 64 ms of microphone, 43 ms of voice
WRITE = VOICE_RATE * 2 // 5     # bytes; a fifth of a second, which is also how long an interruption can take


def _open(kind: str, chosen: str, make: Callable[[Any], Any], tell: Callable[[str], None]) -> Any:
    """The chosen device, or the system's own if that one is gone or busy."""
    device = audio_devices.resolve(chosen, "output" if kind == "Speaker" else "input")
    if device is not None:
        try:
            with DOOR:
                return make(device)
        except Exception as exc:                # PortAudio and its drivers fail in many ways
            log.warning("%s %r cannot be used: %s", kind, chosen, exc)
            tell(f"SYS: {kind} '{chosen}' cannot be used now. The system default is used instead.")
    with DOOR:
        return make(None)


async def microphone(chosen: str, hear: Callable[[Any], Iterable[bytes]], tell: Callable[[str], None]) -> AsyncIterator[bytes]:
    """What `hear` lets through, block by block. It is called in the device's thread and must be quick.

    Without a microphone this waits forever, because typing still works.
    """
    loop, arrived = asyncio.get_running_loop(), asyncio.Event()
    waiting: deque[bytes] = deque(maxlen=200)       # a stuck connection loses the oldest sound, not the newest

    def pass_on(blocks: list[bytes]) -> None:
        waiting.extend(blocks)
        arrived.set()

    def heard(block: Any, _frames: int, _time: Any, _status: Any) -> None:
        try:
            blocks = list(hear(block))
        except Exception:                       # an error here would end the recording for good
            log.exception("A block of sound was lost")
            return
        if blocks:
            loop.call_soon_threadsafe(pass_on, blocks)

    stream = None
    if sd is not None:
        try:
            stream = await asyncio.to_thread(_open, "Microphone", chosen, lambda device: sd.InputStream(
                samplerate=MIC_RATE, channels=1, dtype="int16", blocksize=BLOCK, device=device, callback=heard), tell)
            stream.start()
        except Exception as exc:
            log.warning("No microphone: %s", exc)
            tell("SYS: There is no working microphone. You can type.")
            stream = None
    try:
        while True:
            await arrived.wait()
            arrived.clear()
            while waiting:
                yield waiting.popleft()
    finally:
        if stream is not None:
            with DOOR:
                stream.close()


class Ear:
    """The microphone, open for as long as Hexvert runs rather than for one connection.

    Connecting anew takes a second or two, and Google ends every connection at some point. What is said
    meanwhile is kept here and goes to the next one, or the first words of a sentence would be missing.
    """

    KEPT = 5 * MIC_RATE // BLOCK        # blocks: the last five seconds

    def __init__(self, hear: Callable[[Any], Iterable[bytes]], tell: Callable[[str], None]) -> None:
        self._hear, self._tell = hear, tell
        self._sound: deque[bytes] = deque()
        self._there = asyncio.Event()
        self._task: Any = None
        self._device = ""
        self._last_block = 0.0
        self.connected = False

    def _heard(self, block: Any) -> Iterable[bytes]:
        self._last_block = time.monotonic()
        return self._hear(block)

    async def _collect(self, device: str) -> None:
        async for sound in microphone(device, self._heard, self._tell):
            self._sound.append(sound)
            while len(self._sound) > (200 if self.connected else self.KEPT):
                self._sound.popleft()
            self._there.set()

    async def open(self, device: str) -> None:
        """Nothing happens when this device is open and delivers sound."""
        works = self._task and not self._task.done() and time.monotonic() - self._last_block < 2
        if works and device == self._device:
            return
        await self.close()
        self._device, self._task = device, asyncio.create_task(self._collect(device))

    async def close(self) -> None:
        task, self._task = self._task, None
        if task:
            task.cancel()
            await asyncio.wait([task])
        self._sound.clear()

    async def next(self, seconds: float) -> bytes:
        """The next piece of sound, or b"" when there is none for so long."""
        if not self._sound:
            self._there.clear()
            # Not asyncio.wait_for: before Python 3.12 that could miss being cancelled when sound arrived at the
            # same moment, and then the old connection never ended.
            enough = asyncio.get_running_loop().call_later(seconds, self._there.set)
            try:
                await self._there.wait()
            finally:
                enough.cancel()
        return self._sound.popleft() if self._sound else b""


class Speaker:
    """Plays what is added. `on_talking(bool)` hears when it starts and ends, `on_sound(samples)` each piece before it is played."""

    def __init__(self, on_talking: Callable[[bool], None], on_sound: Callable[[Any], None]) -> None:
        self._on_talking, self._on_sound = on_talking, on_sound
        self._lock = threading.Lock()           # `drop` comes from any thread
        self._sound = bytearray()
        self._complete = False
        self._news = asyncio.Event()
        self.latency = 0.2                      # seconds between writing and hearing; the device corrects this

    @property
    def empty(self) -> bool:
        return not self._sound

    def add(self, sound: bytes) -> None:
        with self._lock:
            self._sound += sound
            self._complete = False
        self._news.set()

    def complete(self) -> None:
        """Nothing more follows for this answer."""
        self._complete = True
        self._news.set()

    def drop(self) -> None:
        with self._lock:
            self._sound.clear()
            self._complete = False

    def _take(self) -> bytes:
        with self._lock:
            piece = bytes(self._sound[:WRITE])
            del self._sound[:WRITE]
            return piece

    async def run(self, chosen: str, tell: Callable[[str], None]) -> None:
        import numpy as np
        stream, in_use = None, threading.Lock()

        def write(piece: bytes) -> None:
            with in_use:                        # closing a stream that is being written to can crash PortAudio
                if not stream.closed:
                    stream.write(piece)
        if sd is not None:
            try:
                stream = await asyncio.to_thread(_open, "Speaker", chosen, lambda device: sd.RawOutputStream(
                    samplerate=VOICE_RATE, channels=1, dtype="int16", blocksize=BLOCK, device=device), tell)
                stream.start()
                if 0 < stream.latency < 1:
                    self.latency = stream.latency
            except Exception as exc:
                log.warning("No speakers: %s", exc)
                tell("SYS: There is no working speaker. The answers are written here.")
                stream = None
        try:
            while True:
                self._news.clear()
                piece = self._take()
                if piece and stream is not None:
                    self._on_talking(True)
                    self._on_sound(np.frombuffer(piece, dtype=np.int16))
                    await asyncio.to_thread(write, piece)
                elif not piece:
                    if self._complete:
                        self._complete = False
                        self._on_talking(False)
                    await self._news.wait()
        finally:
            self._on_talking(False)
            if stream is not None:
                with in_use, DOOR:
                    stream.close()
