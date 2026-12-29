"""
core/audio_devices.py — The microphones and speakers of this computer, by name.

The settings keep a device's name, because its number changes whenever something
is plugged in or out. The same device is usually offered by several sound
systems of the operating system (Windows alone has four), and not every offer
works. So a device is only listed when it really opens at the rate Hexvert
needs, and a sound system is only used when sound really moves through it.

Trying them out takes a second or two. That happens in the background, and the
result is kept for a minute.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Callable, Iterator, NamedTuple, Optional

from core.sound_out import DOOR

log = logging.getLogger("hexvert.audio")

DEFAULT_LABEL = "System default"
_FRESH = 60.0

# Sound systems, the most dependable first.
_SYSTEMS = {"win32": ("directsound", "mme", "wasapi"), "darwin": ("core audio",)}.get(sys.platform, ("pulse", "pipewire", "jack", "alsa"))
# Entries that are not a device but another name for one, or a converter.
_NOT_A_DEVICE = ("default", "sound mapper", "primary sound", "dmix", "dsnoop", "surround", "samplerate", "speexrate", "upmix",
                 "vdownmix", "null")

_rates = {"input": 16000, "output": 24000}
_lock = threading.RLock()
_searching = threading.Lock()
_found: Optional[dict[str, list["Device"]]] = None
_found_at = 0.0
_systems_that_work: dict[tuple[str, str], bool] = {}


class Device(NamedTuple):
    number: int
    name: str           # as the sound system says it; Windows cuts it off after 31 letters
    label: str          # the full name, for the user
    system: str


def configure(input_rate: int, output_rate: int) -> None:
    """The rates the app will use. Decides which devices can be offered."""
    global _found
    with _lock:
        _rates.update(input=int(input_rate), output=int(output_rate))
        _found = None
        _systems_that_work.clear()


# ── Trying a device ──────────────────────────────────────────────────────────

def _try(number: int, kind: str, seconds: float = 0.0) -> float:
    """Open the device for `seconds`. How much sound moved, as a part of what should have; -1 if it does not open.

    Asking the library whether a device would work is not enough: it says yes to some that then fail."""
    import sounddevice as sd
    rate, moved = _rates[kind], 0

    def arrived(_block, frames, _time, _status) -> None:
        nonlocal moved
        moved += frames
    try:
        with DOOR:
            if kind == "input":
                stream = sd.InputStream(samplerate=rate, channels=1, dtype="int16", blocksize=1024, device=number, callback=arrived)
            else:
                stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", blocksize=1024, device=number)
        try:
            stream.start()
            if not seconds:
                return 1.0
            started = time.monotonic()
            if kind == "input":
                time.sleep(seconds)
                return moved / (rate * seconds)
            stream.write(b"\0\0" * int(rate * seconds))             # silence; a real device needs time to play it
            return (time.monotonic() - started) / seconds
        finally:
            with DOOR:
                stream.close()
    except Exception as exc:                    # each sound system has its own errors
        log.debug("Device %s (%s) does not open: %s", number, kind, exc)
        return -1.0


def _system_works(system: str, kind: str, number: int) -> bool:
    if (system, kind) not in _systems_that_work:
        moved = _try(number, kind, 0.35 if kind == "input" else 0.6)
        _systems_that_work[system, kind] = moved > (0.3 if kind == "input" else 0.5)
        if not _systems_that_work[system, kind]:
            log.info("No %s sound moves through %s; not using it", kind, system)
    return _systems_that_work[system, kind]


# ── Finding them ─────────────────────────────────────────────────────────────

def _offers(kind: str) -> Iterator[Device]:
    """Everything the sound systems offer, best system first."""
    import sounddevice as sd
    systems = [str(api["name"]).lower() for api in sd.query_hostapis()]
    everything = list(sd.query_devices())
    names = [str(d["name"]).strip() for d in everything]
    offers = []
    for number, (entry, name) in enumerate(zip(everything, names)):
        if entry[f"max_{kind}_channels"] < 1 or not name:
            continue
        system = systems[entry["hostapi"]] if entry["hostapi"] < len(systems) else ""
        label = max((n for n in names if n.startswith(name)), key=len) if len(name) >= 30 else name
        offers.append(Device(number, name, label, system))
    rank = {id(o): next((n for n, wanted in enumerate(_SYSTEMS) if wanted in o.system), len(_SYSTEMS)) for o in offers}
    yield from sorted(offers, key=lambda o: rank[id(o)])


def _search(kind: str) -> list[Device]:
    """The devices of the first sound system that works."""
    by_system: dict[str, dict[str, Device]] = {}
    for offer in _offers(kind):
        if not any(word in offer.name.lower() for word in _NOT_A_DEVICE):
            by_system.setdefault(offer.system, {}).setdefault(offer.name, offer)
    for system, offers in by_system.items():
        usable = [offer for offer in offers.values() if _try(offer.number, kind) >= 0]
        if usable and _system_works(system, kind, usable[0].number):
            return usable
    return []


def _devices(kind: str, again: bool = False) -> list[Device]:
    global _found, _found_at
    with _searching:                            # two searches at once would block each other's devices
        with _lock:
            if _found is not None and not again and time.monotonic() - _found_at < _FRESH:
                return _found[kind]
        found: dict[str, list[Device]] = {}
        for side in ("input", "output"):
            try:
                found[side] = _search(side)
            except Exception as exc:            # no sound library, no sound server
                log.warning("The %s devices cannot be listed: %s", side, exc)
                found[side] = []
        with _lock:
            _found, _found_at = found, time.monotonic()
        return found[kind]


# ── For the rest of the app ──────────────────────────────────────────────────

def _labels(found: dict[str, list[Device]]) -> dict[str, list[str]]:
    return {side: [device.label for device in devices] for side, devices in found.items()}


def list_devices(kind: str, refresh: bool = False) -> list[str]:
    return [device.label for device in _devices(kind, refresh)]


def get_cached_devices(kind: str) -> Optional[list[str]]:
    """Never waits; None while nothing is known yet."""
    with _lock:
        return None if _found is None else _labels(_found)[kind]


def prefetch(on_done: Optional[Callable[[dict[str, list[str]]], None]] = None, force_refresh: bool = False) -> None:
    """Find the devices in the background and hand {'input': names, 'output': names} to `on_done`."""
    def work() -> None:
        _devices("input", force_refresh)
        with _lock:
            names = _labels(_found or {"input": [], "output": []})
        log.info("%d microphones, %d speakers", len(names["input"]), len(names["output"]))
        if on_done:
            on_done(names)
    threading.Thread(target=work, daemon=True, name="hexvert-audio-devices").start()


def resolve(name: str, kind: str) -> Optional[int]:
    """The number of a chosen device now. None, the system's own choice, if none was chosen or it is gone."""
    wanted = (name or "").strip()
    if wanted in ("", DEFAULT_LABEL):
        return None
    with _lock:
        known = (_found or {}).get(kind)
    for devices in filter(None, (known, _devices(kind))):       # what was found earlier, if it still opens
        for device in devices:
            if wanted in (device.label, device.name) and _try(device.number, kind) >= 0:
                return device.number
    try:                                        # chosen under another sound system, or with its name cut off
        for alike in (lambda n: n == wanted, lambda n: n.startswith(wanted[:24]) or wanted.startswith(n[:24])):
            for offer in _offers(kind):
                if len(offer.name) > 3 and alike(offer.name) and _try(offer.number, kind) >= 0:
                    return offer.number
    except Exception as exc:
        log.warning("Looking for '%s' failed: %s", wanted, exc)
    log.warning("'%s' is not there or cannot be used; using the default %s device", wanted, kind)
    return None
