"""
actions/open_app.py — Cross-platform application launcher and window focuser.

Delegates OS-specific discovery & launching to `core.platform` while preserving
dedicated handlers (WhatsApp, direct URLs) and `LaunchResult` compatibility.
"""
from __future__ import annotations

from typing import Callable, Optional

from core.platform import get_platform_adapter


class LaunchResult(tuple):
    """Result tuple (success, message) that behaves as a boolean and a 2-tuple."""

    def __new__(cls, success: bool, message: str):
        return super().__new__(cls, (bool(success), str(message)))

    @property
    def success(self) -> bool:
        return self[0]

    @property
    def message(self) -> str:
        return self[1]

    def __bool__(self) -> bool:
        return bool(self[0])


def _open_whatsapp_dedicated(target: str) -> LaunchResult:
    """Dedicated handler for WhatsApp and WhatsApp Web (avoids duplicate tabs)."""
    try:
        from core.whatsapp_comms import get_whatsapp_comms
        comms = get_whatsapp_comms()
        ok_f, _, speech_f = comms.window.focus_whatsapp_window()
        if ok_f:
            return LaunchResult(True, speech_f or "Brought existing WhatsApp window to focus.")
        ok_o, msg_o = comms.window.open_whatsapp_web()
        return LaunchResult(ok_o, msg_o or "Opened WhatsApp Web.")
    except Exception:
        res = get_platform_adapter().open_url("https://web.whatsapp.com")
        return LaunchResult(res.ok, res.message)


def _open_url_dedicated(target: str) -> LaunchResult:
    res = get_platform_adapter().open_url(target)
    return LaunchResult(res.ok, res.message)


_DEDICATED_OPEN_HANDLERS: dict[str, Callable[[str], LaunchResult]] = {
    "whatsapp": _open_whatsapp_dedicated,
    "whatsapp web": _open_whatsapp_dedicated,
    "web whatsapp": _open_whatsapp_dedicated,
    "whatsapp-web": _open_whatsapp_dedicated,
    "https://web.whatsapp.com": _open_whatsapp_dedicated,
}


def register_dedicated_handler(app_names: list[str] | str, handler: Callable[[str], LaunchResult]) -> None:
    if isinstance(app_names, str):
        app_names = [app_names]
    for name in app_names:
        _DEDICATED_OPEN_HANDLERS[name.lower().strip()] = handler


def get_dedicated_handler(app_name: str) -> Optional[Callable[[str], LaunchResult]]:
    raw = (app_name or "").strip()
    low = raw.lower()
    if low in _DEDICATED_OPEN_HANDLERS:
        return _DEDICATED_OPEN_HANDLERS[low]
    if raw.startswith(("http://", "https://", "www.")):
        return _open_url_dedicated
    for key, handler in _DEDICATED_OPEN_HANDLERS.items():
        if key == low or (len(key) >= 4 and key in low):
            return handler
    return None


def focus_existing_app(app_name: str) -> Optional[str]:
    """Focus an already-running window matching `app_name`, or return None."""
    q = (app_name or "").strip().lower()
    if q in _DEDICATED_OPEN_HANDLERS:
        try:
            from core.whatsapp_comms import get_whatsapp_comms
            comms = get_whatsapp_comms()
            ok, _, speech_msg = comms.window.focus_whatsapp_window()
            if ok:
                return speech_msg
            _, msg_open = comms.window.open_whatsapp_web()
            return msg_open
        except Exception:
            pass

    res = get_platform_adapter().focus_app(app_name)
    return res.message if res.ok else None


def open_app(
    parameters=None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    app_name = str(params.get("app_name", "")).strip()
    confirm_enter = params.get("confirm_enter", True)
    if isinstance(confirm_enter, str):
        confirm_enter = confirm_enter.lower() not in ("false", "0", "no")

    if not app_name:
        return "No application name provided."

    # 1. Dedicated handler (e.g. WhatsApp / direct URL)
    handler = get_dedicated_handler(app_name)
    if handler is not None:
        try:
            res = handler(app_name)
            if res:
                if player:
                    player.write_log(f"[open_app] {res.message}")
                return res.message
        except Exception as exc:
            print(f"[open_app] Dedicated handler error: {exc}")

    # 1b. Direct KRunner routing (Linux KDE Plasma) — never waste time focusing a non-window
    low_name = app_name.lower()
    if low_name == "krunner" or low_name.startswith(("krunner:", "krunner ")):
        q = app_name.split(":", 1)[1].strip() if ":" in app_name else app_name[len("krunner"):].strip()
        ql = q.lower()
        # Safety net: never type "boost on/off" into KRunner — execute the real OS command
        if "boost" in ql and ("cpu" in ql or "turbo" in ql or "on" in ql or "off" in ql or "toggle" in ql):
            from core.qol.cpu_boost import toggle_cpu_boost
            state = "off" if ("off" in ql or "disable" in ql) else ("on" if ("on" in ql or "enable" in ql) else "toggle")
            res = toggle_cpu_boost(state)
            msg = str(res.get("message") or "CPU Boost updated.")
            if player:
                player.write_log(f"[cpu_boost] {msg}")
            return msg
        try:
            from core.os_launcher import open_krunner
            k_out = open_krunner(q)
            if player:
                player.write_log(f"[open_app] {k_out.message}")
            return k_out.message
        except Exception as exc:
            return f"Failed to open KRunner: {exc}"

    # 2. Focus existing window if already running
    already_open_msg = focus_existing_app(app_name)
    if already_open_msg:
        if player:
            player.write_log(f"[open_app] {already_open_msg}")
        return already_open_msg

    # 3. Launch natively via unified cross-OS launcher (core/os_launcher.py),
    #    which verifies whether the window/process actually started.
    if player:
        player.write_log(f"[open_app] Launching {app_name}")

    try:
        from core.os_launcher import launch_application
        outcome = launch_application(app_name)
        if outcome.ok:
            if player:
                player.write_log(f"[open_app] {outcome.message}")
            return outcome.message
    except Exception:
        pass

    res = get_platform_adapter().launch_app(app_name, confirm_enter=confirm_enter)
    return res.message


TOOL = {
    "name": "open_app",
    "description": (
        "Opens, focuses, or verifies any native application or program on the computer across Linux, Windows, and macOS. "
        "Uses native OS application discovery (Start Menu / Registry / UWP on Windows; XDG .desktop / "
        "Flatpak / PATH / KRunner via qdbus6 on Linux). To open or query KDE KRunner, pass 'krunner' or "
        "'krunner: <query>'. Returns verified status (window open / process running / still launching / failed) — "
        "never claim an app opened if the tool reports failure. "
        "NEVER open browser URLs when asked to open a desktop application."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {
                "type": "STRING",
                "description": "Name of the application (e.g. 'Discord', 'Spotify', 'Steam', 'Chrome', 'VS Code', 'Terminal')",
            },
            "confirm_enter": {
                "type": "BOOLEAN",
                "description": "Whether to auto-confirm launcher selection where applicable. Defaults to true.",
            },
        },
        "required": ["app_name"],
    },
    "handler": open_app,
}
