"""
Installs what Hexvert needs to run from its source code: python setup.py

The packages are listed in requirements.txt, which leaves out what belongs to
other systems. Two browsers for web tasks follow.
"""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

OLDEST, NEWEST_TRIED = (3, 11), (3, 14)
HERE = Path(__file__).resolve().parent
BROWSERS = [sys.executable, "-m", "playwright", "install", "chromium", "firefox"]

# program -> what it is for, and the package it is usually in
LINUX_PROGRAMS = {"pactl": "volume (pulseaudio-utils or libpulse)", "brightnessctl": "brightness (brightnessctl)",
                  "xdg-open": "opening links and files (xdg-utils)", "systemd-run": "reminders while Hexvert is closed (systemd)",
                  "ffmpeg": "sound and video files (ffmpeg)"}


def install() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")            # an old Windows console cannot show every sign
    here = sys.version_info[:2]
    if here < OLDEST:
        print(f"Hexvert needs Python {OLDEST[0]}.{OLDEST[1]} or newer, and this is {here[0]}.{here[1]}. Get one from python.org and start setup.py with it.")
        return 1
    if here > NEWEST_TRIED:
        print(f"Python {here[0]}.{here[1]} is newer than any version Hexvert was tried with. If a package cannot be installed, "
              f"use Python {NEWEST_TRIED[0]}.{NEWEST_TRIED[1]}.")

    print("\nInstalling the packages...")
    if subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(HERE / "requirements.txt")]).returncode:
        print("\nThe packages could not be installed. pip says why above.")
        return 1

    print("\nInstalling the browsers for web tasks...")
    if subprocess.run(BROWSERS).returncode:                 # large downloads, and the rest of the app works without them
        print("The browsers could not be installed, so web tasks will not work yet. To try again:\n  " + subprocess.list2cmdline(BROWSERS))

    if sys.platform.startswith("linux"):
        missing = [use for program, use in LINUX_PROGRAMS.items() if not shutil.which(program)]
        if missing:
            print("\nThese are not installed, and Hexvert can do more with them:\n  " + "\n  ".join(missing))
    elif sys.platform == "win32" and importlib.util.find_spec("win32com") is None:
        print("\npywin32 is not set up, so Office and some window features are missing. To repair it:\n"
              f'  "{sys.executable}" -m pip install --force-reinstall pywin32')

    print("\nHexvert is installed. Start it with: python main.py\nIt asks for your Gemini key the first time.")
    return 0


if __name__ == "__main__":
    sys.exit(install())
