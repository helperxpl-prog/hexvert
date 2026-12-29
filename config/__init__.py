"""The settings folder that comes with Hexvert. Which system this is, for the parts that only ask that."""
import sys


def get_os() -> str:
    return {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
