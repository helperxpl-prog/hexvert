"""actions/pc_doctor.py — Why is the computer slow? Measures first, then names the cause and what helps."""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import psutil

from core.platform import get_platform_adapter
from core.user_folders import readable_size

_SYSTEM = {"system", "system idle process", "registry", "memory compression", "kthreadd", "init", "systemd", "launchd", "kernel_task",
           "windowserver", "dwm.exe", "csrss.exe", "svchost.exe", "plasmashell", "kwin_wayland", "kwin_x11", "xorg", "explorer.exe", "finder"}
WATCH_SECONDS = 1.5


def _programs() -> list[dict]:
    """Every program with its processes added up: {name, cpu, memory}. The processor share is of the whole computer."""
    found = []
    for process in psutil.process_iter(["name"]):
        try:
            process.cpu_percent(None)
            found.append(process)
        except psutil.Error:
            continue
    time.sleep(WATCH_SECONDS)
    cores, sums = psutil.cpu_count() or 1, {}
    for process in found:
        try:
            name = process.info["name"] or "?"
            one = sums.setdefault(name.lower(), {"name": name, "cpu": 0.0, "memory": 0})
            one["cpu"] += process.cpu_percent(None) / cores
            one["memory"] += process.memory_info().rss
        except psutil.Error:
            continue
    return list(sums.values())


def findings(programs: list[dict], stats, memory, swap, disk, up_days: float) -> tuple[list[str], list[str]]:
    """(what is wrong, the worst first; what was looked at and is fine)"""
    wrong, fine = [], []
    usual = [p for p in programs if p["name"].lower() not in _SYSTEM]
    by_memory = sorted(usual, key=lambda p: -p["memory"])[:3]
    by_cpu = [p for p in sorted(programs, key=lambda p: -p["cpu"])[:3] if p["cpu"] >= 5]
    heavy = ", ".join(f"{p['name']} {readable_size(p['memory'])}" for p in by_memory)
    busy = ", ".join(f"{p['name']} {p['cpu']:.0f}%" for p in by_cpu)
    if memory.percent >= 85 or (swap.total and swap.percent >= 60 and memory.percent >= 70):
        wrong.append(f"The memory is {memory.percent:.0f}% full, so the computer moves things to the disk, which is slow. Largest: {heavy}. "
                     "Closing the one that is not needed helps at once.")
    else:
        fine.append(f"memory {memory.percent:.0f}% used, largest {heavy}")
    if stats.cpu_percent >= 80:
        wrong.append(f"The processor is at {stats.cpu_percent:.0f}%. Busiest: {busy or 'many small ones'}. Closing or restarting the busiest helps.")
    else:
        fine.append(f"processor {stats.cpu_percent:.0f}%" + (f", busiest {busy}" if busy else ""))
    if stats.cpu_temp_c is not None and stats.cpu_temp_c >= 88:
        wrong.append(f"The processor is {stats.cpu_temp_c:.0f}°C hot and slows itself down to cool off. Free the air openings, put it on a hard "
                     "surface, close heavy programs.")
    elif stats.cpu_temp_c is not None:
        fine.append(f"processor {stats.cpu_temp_c:.0f}°C")
    if disk.free < 5e9 or disk.free / disk.total < 0.05:
        wrong.append(f"The system disk is nearly full: {readable_size(disk.free)} free of {readable_size(disk.total)}. Empty the trash and look at "
                     "the largest files (file_controller, largest).")
    else:
        fine.append(f"{readable_size(disk.free)} free on the disk")
    if stats.battery_percent is not None and not stats.battery_plugged:
        wrong.append(f"It runs on battery ({stats.battery_percent:.0f}%), and many laptops are slower then. Plugging it in or the performance "
                     "power profile (desktop_suite, power_profile) helps.")
    if up_days >= 7:
        wrong.append(f"It has been running for {up_days:.0f} days. A restart often helps.")
    return wrong, fine


def pc_doctor(parameters: dict, player=None) -> str:
    stats = get_platform_adapter().get_system_stats(include_processes=False)
    programs = _programs()
    disk = shutil.disk_usage(Path.home().anchor if sys.platform == "win32" else Path.home())
    wrong, fine = findings(programs, stats, psutil.virtual_memory(), psutil.swap_memory(), disk, (time.time() - psutil.boot_time()) / 86400)
    if not wrong:
        return ("Nothing slows the computer down right now. Checked: " + "; ".join(fine) + ". If one program or website alone is slow, ask which; "
                "if it is slow only sometimes, check again at that moment.")
    return ("Found, the most important first:\n" + "\n".join(f"{n}. {text}" for n, text in enumerate(wrong, 1)) + f"\nFine: {'; '.join(fine)}.\n"
            "Tell the user the main cause in a sentence and offer the one step that helps most. Close a program only when they say so, because "
            "unsaved work in it can be lost.")


TOOL = {
    "name": "pc_doctor",
    "description": "Finds out why the computer is slow, hot or full: programs, memory, processor, heat, disk, battery. Changes nothing.",
    "parameters": {"type": "OBJECT", "properties": {}},
    "handler": pc_doctor,
}
