"""How busy the computer is: processor, memory, network, graphics card and temperature, read every two seconds."""
from __future__ import annotations

import logging
import os
import threading
import time

import psutil

log = logging.getLogger("hexvert.readings")
EVERY = 2.0
UNKNOWN = -1.0


class Readings:
    """`snapshot()` never waits: the window calls it while it draws."""

    def __init__(self) -> None:
        self._latest = {"cpu": 0.0, "mem": 0.0, "net": 0.0, "gpu": UNKNOWN, "tmp": UNKNOWN}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def snapshot(self) -> dict:
        return dict(self._latest)

    def ensure_started(self) -> None:
        if os.environ.get("HEXVERT_DISABLE_BG_METRICS") == "1" or (self._thread and self._thread.is_alive()):
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._keep_reading, args=(self._stop,), daemon=True, name="hexvert-readings")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _keep_reading(self, stop: threading.Event) -> None:
        moved, at = _network_total(), time.monotonic()
        turn = 0
        while not stop.is_set():
            try:
                total, now = _network_total(), time.monotonic()
                speed = (total - moved) / (now - at) / 1024 ** 2 if now > at else 0.0
                moved, at = total, now
                fresh = {"cpu": psutil.cpu_percent(interval=None), "mem": psutil.virtual_memory().percent, "net": max(0.0, speed)}
                if turn % 3 == 0:               # asking the graphics card and the sensors takes longer
                    fresh.update(_card_and_temperature())
                self._latest = {**self._latest, **fresh}
            except Exception as error:
                log.debug("No reading this time: %s", error)
            turn += 1
            stop.wait(EVERY)


def _network_total() -> int:
    counters = psutil.net_io_counters()             # None on a computer without a network card
    return counters.bytes_sent + counters.bytes_recv if counters else 0


def _card_and_temperature() -> dict:
    from core.platform import get_platform_adapter
    try:
        stats = get_platform_adapter().get_system_stats()
    except Exception as error:
        log.debug("No reading from the graphics card or sensors: %s", error)
        return {"gpu": UNKNOWN, "tmp": UNKNOWN}
    return {name: UNKNOWN if value is None else float(value)
            for name, value in (("gpu", stats.gpu_percent), ("tmp", stats.cpu_temp_c))}


METRICS = Readings()
