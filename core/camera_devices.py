"""
core/camera_devices.py — Which cameras there are, and which one Hexvert uses.

A camera is remembered by its identity, not by its number: numbers change when a
camera is plugged in or a virtual one is installed. The list has the same order
as OpenCV's numbers, because both come from the same place:

    Linux    the video devices themselves are asked what they can do
    Windows  DirectShow's own list, which OpenCV counts through as well
    macOS    each number is tried

As long as nobody has chosen, a real camera comes before a virtual one. A chosen
camera is never replaced by another behind the user's back.
"""

from __future__ import annotations

import glob
import logging
import os
import re
import struct
import sys
import threading
import time
from typing import Any, Callable, Optional

log = logging.getLogger("hexvert.camera_devices")

_cache: list[dict[str, Any]] | None = None
_cache_time: float = 0.0
_cache_lock = threading.Lock()
_CACHE_TTL = 60.0  # seconds
_active_cam_provider: Callable[[], set[int]] | None = None


def set_active_camera_provider(fn: Callable[[], set[int]] | None) -> None:
    """Register a callback returning currently-open camera indices so probing never disrupts them."""
    global _active_cam_provider
    _active_cam_provider = fn


def _get_active_camera_indices() -> set[int]:
    indices: set[int] = set()
    try:
        from core.camera_manager import get_camera_manager
        indices.update(get_camera_manager().get_active_indices())
    except Exception:
        pass
    fn = _active_cam_provider
    if fn is not None:
        try:
            indices.update(int(i) for i in (fn() or ()))
        except Exception:
            pass
    return indices


def get_cached_cameras() -> list[dict[str, Any]] | None:
    """Return cached camera list without blocking, or None if cache is cold."""
    with _cache_lock:
        return list(_cache) if _cache is not None else None


def prefetch_cameras(force_refresh: bool = False) -> None:
    """Warm camera cache on a background daemon thread without blocking the UI."""
    threading.Thread(
        target=lambda: list_cameras(force_refresh=force_refresh),
        daemon=True,
        name="hexvert-camera-prefetch",
    ).start()


_VIRTUAL_NAME = re.compile(r"virtual|\bobs\b|loopback|broadcast|droidcam|iriun|epoccam|\bcamo\b|manycam|snap camera|xsplit|"
                           r"splitcam|youcam|\bvcam\b|\bndi\b|dummy|screen.?cap", re.I)


def is_virtual(name: str, address: str = "") -> bool:
    """A camera made by a program, such as OBS."""
    return bool(_VIRTUAL_NAME.search(name) or re.search(r"loopback|[?\\\\](root|swd)#", address, re.I))


# ── Linux ────────────────────────────────────────────────────────────────────

_QUERYCAP, _CAPABILITY = 0x80685600, struct.Struct("16s32s32sIII12x")
_CAPTURES = 0x00000001 | 0x00001000          # one plane or several


def _linux_cameras() -> list[dict[str, Any]]:
    import fcntl
    found = []
    for path in sorted(glob.glob("/dev/video*"), key=lambda p: int(re.sub(r"\D", "", p) or 0)):
        number = re.fullmatch(r"/dev/video(\d+)", path)
        if not number:
            continue
        try:
            device = os.open(path, os.O_RDWR | os.O_NONBLOCK)       # asking does not switch the camera on
        except OSError as exc:
            log.debug("%s cannot be opened: %s", path, exc)
            continue
        try:
            answer = fcntl.ioctl(device, _QUERYCAP, bytes(_CAPABILITY.size))
        except OSError:
            continue
        finally:
            os.close(device)
        _driver, card, bus, _version, everything, here = _CAPABILITY.unpack(answer)
        if not (here or everything) & _CAPTURES:        # this device carries no pictures, only data about them
            continue
        card, bus = (text.split(b"\0")[0].decode("utf-8", "replace").strip() for text in (card, bus))
        name = card.split(":")[0].strip() or f"Camera {number[1]}"
        found.append({"index": int(number[1]), "name": name, "path": path, "id": f"{bus}|{card}",
                      "virtual": is_virtual(card, bus)})
    return found


# ── Windows ──────────────────────────────────────────────────────────────────

def _windows_devices() -> list[tuple[str, str]]:
    """(name, address) of every camera, in the order in which OpenCV's DirectShow part counts them."""
    import ctypes
    import uuid
    from ctypes import POINTER, byref, c_long, c_ulong, c_void_p, c_wchar_p

    def guid(text: str):
        return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    def method(thing: c_void_p, number: int, *types):
        table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
        call = ctypes.WINFUNCTYPE(c_long, c_void_p, *types)(table[number])
        return lambda *values: call(thing, *values)

    class Variant(ctypes.Structure):
        _fields_ = [("kind", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("text", c_void_p), ("rest", c_void_p)]

    ole, oleaut = ctypes.WinDLL("ole32"), ctypes.WinDLL("oleaut32")
    ole.CoInitializeEx.argtypes, ole.CoInitializeEx.restype = [c_void_p, c_ulong], c_long
    ole.CoCreateInstance.argtypes = [c_void_p, c_void_p, c_ulong, c_void_p, c_void_p]
    ole.CoCreateInstance.restype = c_long
    oleaut.VariantClear.argtypes = [c_void_p]

    def read(bag: c_void_p, what: str) -> str:
        value = Variant()
        if method(bag, 3, c_wchar_p, c_void_p, c_void_p)(what, byref(value), None) != 0:
            return ""
        try:
            return ctypes.wstring_at(value.text) if value.kind == 8 and value.text else ""
        finally:
            oleaut.VariantClear(byref(value))

    def let_go(thing: c_void_p) -> None:
        if thing:
            method(thing, 2)()

    found: list[tuple[str, str]] = []
    started = ole.CoInitializeEx(None, 0) in (0, 1)
    maker, cameras = c_void_p(), c_void_p()
    try:
        result = ole.CoCreateInstance(guid("62BE5D10-60EB-11D0-BD3B-00A0C911CE86"), None, 1,
                                      guid("29840822-5B84-11D0-BD3B-00A0C911CE86"), byref(maker))
        if result != 0:
            raise OSError(f"DirectShow does not answer ({result & 0xFFFFFFFF:#x})")
        category = guid("860BB310-5D01-11D0-BD3B-00A0C911CE86")
        if method(maker, 3, c_void_p, c_void_p, c_ulong)(category, byref(cameras), 0) != 0:
            return found                                     # there is no camera
        while True:
            one, bag = c_void_p(), c_void_p()
            if method(cameras, 3, c_ulong, c_void_p, c_void_p)(1, byref(one), None) != 0:
                return found
            name = address = ""
            try:
                bag_id = guid("55272A00-42CB-11CE-8135-00AA004BB851")
                if method(one, 9, c_void_p, c_void_p, c_void_p, c_void_p)(None, None, bag_id, byref(bag)) == 0:
                    name, address = read(bag, "FriendlyName"), read(bag, "DevicePath")
            finally:
                let_go(bag)
                let_go(one)
            found.append((name, address))                    # also without a name, or the numbers would be off
    finally:
        let_go(cameras)
        let_go(maker)
        if started:
            ole.CoUninitialize()


def _windows_cameras() -> list[dict[str, Any]]:
    return [{"index": number, "name": name or f"Camera {number}", "path": address, "id": address or f"name:{name}",
             "virtual": not address or is_virtual(name, address)}
            for number, (name, address) in enumerate(_windows_devices())]


# ── The list ─────────────────────────────────────────────────────────────────

def _tried_cameras() -> list[dict[str, Any]]:
    from core.camera_manager import get_camera_manager
    found = get_camera_manager().probe_indices(max_indices=6 if sys.platform == "win32" else 4)
    return [{**camera, "id": f"number:{camera['index']}", "virtual": is_virtual(camera["name"])} for camera in found]


def list_cameras(force_refresh: bool = False) -> list[dict[str, Any]]:
    """Every camera as {"index", "name", "path", "id", "virtual"}. Names are unique."""
    global _cache, _cache_time
    with _cache_lock:
        if not force_refresh and _cache is not None and time.monotonic() - _cache_time < _CACHE_TTL:
            return list(_cache)
    ask = {"linux": _linux_cameras, "win32": _windows_cameras}.get(sys.platform, _tried_cameras)
    try:
        cameras = ask()
    except Exception as exc:
        log.warning("The cameras could not be listed (%s); trying the numbers instead", exc)
        try:
            cameras = _tried_cameras()
        except Exception:
            log.exception("The cameras could not be tried either")
            cameras = []
    for key in ("name", "id"):                  # two of the same kind
        seen: dict[str, int] = {}
        for camera in cameras:
            text = camera[key]
            seen[text] = seen.get(text, 0) + 1
            if seen[text] > 1:
                camera[key] = f"{text} ({seen[text]})"
    with _cache_lock:
        _cache, _cache_time = list(cameras), time.monotonic()
    return list(cameras)


def label(camera: dict[str, Any]) -> str:
    return camera["name"] + (" (virtual)" if camera.get("virtual") and "virtual" not in camera["name"].lower() else "")


def get_camera_name(index: int) -> str:
    return next((label(c) for c in list_cameras() if c["index"] == index), f"Camera {index}")


# ── The choice ───────────────────────────────────────────────────────────────

NOT_CONNECTED = -1


def _saved() -> tuple[str, str, Optional[int]]:
    """(identity, name, number). Before version 1.2 only the number was kept."""
    from memory.config_manager import load_api_keys
    settings = load_api_keys()
    number = settings.get("camera_index")
    return (str(settings.get("camera_id") or ""), str(settings.get("camera_name") or ""),
            number if isinstance(number, int) and not isinstance(number, bool) else None)


def _best(cameras: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(cameras, key=lambda c: (bool(c.get("virtual")), c["index"]))


def current_index() -> int:
    """The camera to use now, or NOT_CONNECTED if the chosen one is missing."""
    identity, name, number = _saved()
    quick = sys.platform in ("linux", "win32")          # elsewhere listing means switching cameras on
    cameras = list_cameras() if quick else get_cached_cameras() or []
    if identity:
        for again in (False, True):                     # the second time it may have been plugged in since
            if again and quick:
                cameras = list_cameras(force_refresh=True)
            # Plugged in elsewhere, a camera has a new address but the same name
            same = [c for c in cameras if c["id"] == identity] or [c for c in cameras if name and c["name"] == name]
            if same:
                return same[0]["index"]
        return NOT_CONNECTED if quick else number or 0
    if not cameras:
        return number or 0
    # A bare number from an earlier version may mean another camera today. It counts only for a real one.
    kept = [c for c in cameras if c["index"] == number and not c.get("virtual")]
    return (kept or _best(cameras))[0]["index"]


def missing_message() -> str:
    return f"The chosen camera ({_saved()[1] or 'unknown'}) is not connected. Choose another one in Settings."


def others(index: int) -> list[int]:
    """What may be tried when `index` does not open: nothing after a choice, otherwise real cameras first."""
    if _saved()[0]:
        return []
    cameras = get_cached_cameras() or []
    return [c["index"] for c in _best(cameras) if c["index"] != index]


def number_is_exact() -> bool:
    """With several cameras on Windows, only DirectShow counts them in the order of our list."""
    return sys.platform == "win32" and len(get_cached_cameras() or []) > 1


def choose(index: int) -> None:
    """Remember the user's choice."""
    from memory.config_manager import change_settings
    camera = next((c for c in list_cameras() if c["index"] == index), None)
    change_settings(camera_index=int(index), camera_id=camera["id"] if camera else "",
                    camera_name=camera["name"] if camera else "")


def switch_camera(target_index: int | None = None) -> int:
    """Choose this camera, or the next one in the list, and go on with it at once if a camera is running."""
    cameras = list_cameras(force_refresh=True)
    if not cameras:
        raise RuntimeError("No camera was found.")
    if target_index is None:
        numbers, now = [c["index"] for c in cameras], current_index()
        target_index = numbers[(numbers.index(now) + 1) % len(numbers)] if now in numbers else numbers[0]
    choose(target_index)
    from core.camera_manager import get_camera_manager
    get_camera_manager().set_camera_index(target_index)
    return target_index


def validate_cv2(cv2_mod=None) -> tuple[bool, Any, str]:
    """Validate that OpenCV exposes ``VideoCapture`` and return diagnostic info."""
    from core.camera_manager import validate_cv2 as _validate
    return _validate(cv2_mod)
