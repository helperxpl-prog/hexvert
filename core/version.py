"""
core/version.py — The app's version, and a quiet look for a newer one.

Keep `__version__` in step with installer.iss, buildozer.spec, the macOS spec
and PKGBUILD; tests/test_release.py checks that they agree.
"""
from __future__ import annotations

import json
import re
import urllib.request
from typing import Optional

__version__ = "1.1.0"

REPO_URL = "https://github.com/helperxpl-prog/bt-7274"
_LATEST = "https://api.github.com/repos/helperxpl-prog/bt-7274/releases/latest"


def parse(tag: str) -> tuple[int, ...]:
    """"V1.0" -> (1, 0, 0). Empty when it is not a version."""
    m = re.fullmatch(r"[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(tag or "").strip())
    return tuple(int(p or 0) for p in m.groups()) if m else ()


def newer_release(timeout: float = 8.0) -> Optional[tuple[str, str]]:
    """(version, page) of a newer published release, else None. Sends nothing
    about the user; any failure just means there is no news."""
    try:
        req = urllib.request.Request(_LATEST, headers={"User-Agent": "bt-7274-app",
                                                       "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read(1_000_000).decode("utf-8"))
        found = parse(data.get("tag_name"))
        page = str(data.get("html_url") or "")
        if not found or found <= parse(__version__) or not page.startswith(REPO_URL + "/"):
            return None
        return ".".join(map(str, found)), page
    except Exception:
        return None


__all__ = ["REPO_URL", "__version__", "newer_release", "parse"]
