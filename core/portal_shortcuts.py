"""
Global shortcuts on Wayland, through the desktop's own shortcuts portal.

Wayland does not let an app grab keys, so the X11 method only works while an
XWayland window has focus. The supported way is the XDG GlobalShortcuts portal
(KDE Plasma, GNOME 48+, Hyprland): the desktop asks the user once, remembers the
answer, and tells us when a chord is pressed.

All chords share one portal session. `want()` collects them, and they are bound
together shortly after, so the user sees a single question rather than three.
Nothing contacts the desktop until `allow()` is called: the app does that once
setup is finished, and tests never do.

The D-Bus client below is deliberately tiny. PyQt's QtDBus cannot build the
`a(sa{sv})` argument the portal needs, and this keeps the feature working
without another package.
"""
from __future__ import annotations

import itertools
import logging
import os
import re
import socket
import struct
import threading
import time
from typing import Any, Callable, Optional

log = logging.getLogger("hexvert.portal")

_PORTAL = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"
_IFACE = "org.freedesktop.portal.GlobalShortcuts"
_REQUEST = "org.freedesktop.portal.Request"
_SESSION = "org.freedesktop.portal.Session"
_BUS = "org.freedesktop.DBus"

# How long the user may take to answer the desktop's question.
_ANSWER_TIMEOUT = 300.0
_MAX_MESSAGE = 16 * 1024 * 1024


# ── D-Bus wire format ─────────────────────────────────────────────────────────

_FIXED = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d"}
_ALIGN = {"y": 1, "g": 1, "v": 1, "n": 2, "q": 2, "b": 4, "i": 4, "u": 4, "s": 4, "o": 4,
          "a": 4, "h": 4, "x": 8, "t": 8, "d": 8, "(": 8, "{": 8}


def _next_type(sig: str, i: int) -> int:
    """Index just past the complete type that starts at i."""
    c = sig[i]
    if c == "a":
        return _next_type(sig, i + 1)
    if c in "({":
        close = ")" if c == "(" else "}"
        i += 1
        while sig[i] != close:
            i = _next_type(sig, i)
        return i + 1
    return i + 1


def _split(sig: str) -> list[str]:
    out, i = [], 0
    while i < len(sig):
        j = _next_type(sig, i)
        out.append(sig[i:j])
        i = j
    return out


def _pad(buf: bytearray, n: int) -> None:
    buf.extend(b"\0" * (-len(buf) % n))


def _write(buf: bytearray, sig: str, val: Any) -> None:
    c = sig[0]
    _pad(buf, _ALIGN[c])
    if c in _FIXED:
        buf += struct.pack("<" + _FIXED[c], val)
    elif c in "so":
        raw = val.encode("utf-8")
        buf += struct.pack("<I", len(raw)) + raw + b"\0"
    elif c == "g":
        raw = val.encode("ascii")
        buf += bytes([len(raw)]) + raw + b"\0"
    elif c == "v":                      # a variant is written as (signature, value)
        vsig, inner = val
        _write(buf, "g", vsig)
        _write(buf, vsig, inner)
    elif c == "a":
        at = len(buf)
        buf += b"\0\0\0\0"
        _pad(buf, _ALIGN[sig[1]])
        start = len(buf)
        for item in (val.items() if isinstance(val, dict) else val):
            _write(buf, sig[1:], item)
        struct.pack_into("<I", buf, at, len(buf) - start)
    else:                               # struct or dict entry
        for part, item in zip(_split(sig[1:-1]), val):
            _write(buf, part, item)


class _Reader:
    def __init__(self, data: bytes, little: bool) -> None:
        self.d, self.i, self.e = data, 0, "<" if little else ">"

    def read(self, sig: str) -> Any:
        c = sig[0]
        self.i += -self.i % _ALIGN[c]
        if c in _FIXED or c == "h":
            fmt = self.e + _FIXED.get(c, "I")
            v = struct.unpack_from(fmt, self.d, self.i)[0]
            self.i += struct.calcsize(fmt)
            return bool(v) if c == "b" else v
        if c in "sog":
            n = self.read("y" if c == "g" else "u")
            v = self.d[self.i:self.i + n].decode("utf-8", "replace")
            self.i += n + 1
            return v
        if c == "v":
            return self.read(self.read("g"))
        if c == "a":
            n = self.read("u")
            self.i += -self.i % _ALIGN[sig[1]]
            end, out = self.i + n, []
            while self.i < end:
                out.append(self.read(sig[1:]))
            return dict(out) if sig[1] == "{" else out
        return tuple(self.read(p) for p in _split(sig[1:-1]))


class _Message:
    __slots__ = ("kind", "path", "interface", "member", "error", "reply_to", "body")

    def __init__(self, kind: int, fields: dict, body: tuple) -> None:
        self.kind, self.body = kind, body
        self.path = fields.get(1, "")
        self.interface = fields.get(2, "")
        self.member = fields.get(3, "")
        self.error = fields.get(4, "")
        self.reply_to = fields.get(5, 0)


class PortalError(RuntimeError):
    pass


class PortalDeclined(PortalError):
    pass


class _Bus:
    """Just enough of a session-bus connection to call methods and hear signals."""

    def __init__(self) -> None:
        self.sock = self._connect(os.environ.get("DBUS_SESSION_BUS_ADDRESS", ""))
        self.sock.settimeout(5.0)
        uid = str(os.getuid()).encode().hex()
        self.sock.sendall(b"\0AUTH EXTERNAL " + uid.encode() + b"\r\n")
        line = b""
        while not line.endswith(b"\r\n"):
            c = self.sock.recv(1)
            if not c or len(line) > 4096:
                raise PortalError("the session bus closed the connection")
            line += c
        if not line.startswith(b"OK"):
            raise PortalError("the session bus refused the connection")
        self.sock.sendall(b"BEGIN\r\n")
        self._serial = itertools.count(1)
        self._buf = b""
        self.pending: list[_Message] = []       # signals seen while waiting for a reply
        self.name = self.call(_BUS, "/org/freedesktop/DBus", _BUS, "Hello")[0]

    @staticmethod
    def _connect(address: str) -> socket.socket:
        for addr in address.split(";"):
            kind, _, rest = addr.partition(":")
            if kind != "unix":
                continue
            opts = dict(kv.split("=", 1) for kv in rest.split(",") if "=" in kv)
            target = opts.get("path") or ("\0" + opts["abstract"] if "abstract" in opts else "")
            if not target:
                continue
            target = re.sub(r"%([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), target)
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.settimeout(5.0)
                s.connect(target)
                return s
            except OSError:
                s.close()
        raise PortalError("no session bus")

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def call(self, dest: str, path: str, iface: str, member: str,
             sig: str = "", args: tuple = (), timeout: float = 10.0) -> tuple:
        serial = next(self._serial)
        body = bytearray()
        for part, val in zip(_split(sig), args):
            _write(body, part, val)
        fields = [(1, ("o", path)), (2, ("s", iface)), (3, ("s", member)), (6, ("s", dest))]
        if sig:
            fields.append((8, ("g", sig)))
        head = bytearray(struct.pack("<cBBBII", b"l", 1, 0, 1, len(body), serial))
        _write(head, "a(yv)", fields)
        _pad(head, 8)
        self.sock.settimeout(5.0)
        self.sock.sendall(bytes(head + body))
        end = time.monotonic() + timeout
        while True:
            msg = self.receive(end - time.monotonic())
            if msg is None:
                raise PortalError(f"{member}: no answer")
            if msg.kind in (2, 3) and msg.reply_to == serial:
                if msg.kind == 3:
                    raise PortalError(f"{member}: {msg.body[0] if msg.body else msg.error}")
                return msg.body
            if msg.kind == 4:
                self.pending.append(msg)

    def receive(self, timeout: float) -> Optional[_Message]:
        """The next message, or None when the time is up."""
        end = time.monotonic() + max(0.0, timeout)
        while True:
            msg = self._parse()
            if msg is not None:
                return msg
            left = end - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(65536)
            except (socket.timeout, TimeoutError):
                return None
            if not chunk:
                raise PortalError("the session bus closed the connection")
            self._buf += chunk

    def _parse(self) -> Optional[_Message]:
        b = self._buf
        if len(b) < 16:
            return None
        little = b[:1] == b"l"
        e = "<" if little else ">"
        body_len, _serial, fields_len = struct.unpack_from(e + "III", b, 4)
        head = 16 + fields_len
        head += -head % 8
        total = head + body_len
        if total > _MAX_MESSAGE:
            raise PortalError("oversized message")
        if len(b) < total:
            return None
        self._buf = b[total:]
        r = _Reader(b[:head], little)
        r.i = 12
        fields = dict(r.read("a(yv)"))
        body: tuple = ()
        if fields.get(8):
            br = _Reader(b[head:total], little)
            body = tuple(br.read(p) for p in _split(fields[8]))
        return _Message(b[1], fields, body)


# ── The portal session ────────────────────────────────────────────────────────

class _Wanted:
    __slots__ = ("description", "chord", "fire", "status")

    def __init__(self, description, chord, fire, status) -> None:
        self.description, self.chord = description, chord
        self.fire, self.status = fire, status


def portal_trigger(chord: str) -> str:
    """'Alt+Shift+B' in the portal's own spelling, 'ALT+SHIFT+b'."""
    from core.hotkey import parse_hotkey_chord
    mods, key = parse_hotkey_chord(chord)
    names = {"alt": "ALT", "ctrl": "CTRL", "shift": "SHIFT", "meta": "LOGO"}
    keys = {"esc": "Escape", "escape": "Escape", "enter": "Return", "return": "Return", "tab": "Tab"}
    key = keys.get(key, key.upper() if re.fullmatch(r"f\d+", key) else key)
    return "+".join([names[m] for m in mods] + [key])


class PortalShortcuts:
    SETTLE_S = 0.6

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._wanted: dict[str, _Wanted] = {}
        self._allowed = False
        self._timer: Optional[threading.Timer] = None
        self._bus: Optional[_Bus] = None
        self._generation = 0

    # ── what the app asks for ────────────────────────────────────────────────

    @staticmethod
    def supported() -> bool:
        return bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")) and hasattr(socket, "AF_UNIX")

    @staticmethod
    def shortcut_id(name: str, chord: str) -> str:
        # The desktop only reads our suggested keys the first time it sees an id,
        # so a changed chord needs a new one.
        return f"{name}-{re.sub(r'[^a-z0-9]+', '-', chord.lower())}"

    def want(self, name: str, description: str, chord: str,
             fire: Callable[[], None], status: Callable[[bool, str], None]) -> None:
        with self._lock:
            self._wanted[name] = _Wanted(description, chord, fire, status)
        self._schedule()

    def forget(self, name: str) -> None:
        with self._lock:
            if self._wanted.pop(name, None) is None:
                return
        self._schedule()

    def allow(self) -> None:
        """The user is ready to be asked: setup is done and the window is up."""
        with self._lock:
            self._allowed = True
        self._schedule()

    def close(self) -> None:
        with self._lock:
            self._generation += 1
            self._allowed = False
            self._wanted.clear()
            if self._timer:
                self._timer.cancel()
                self._timer = None
            bus, self._bus = self._bus, None
        if bus:
            bus.close()

    # ── binding ──────────────────────────────────────────────────────────────

    def _schedule(self) -> None:
        with self._lock:
            if not self._allowed or not self.supported():
                return
            self._generation += 1
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self.SETTLE_S, self._launch, (self._generation,))
            self._timer.daemon = True
            self._timer.start()

    def _launch(self, generation: int) -> None:
        with self._lock:
            if generation != self._generation:
                return
            wanted = dict(self._wanted)
            old, self._bus = self._bus, None
        if old:
            old.close()                 # ends the old session, and its thread
        if wanted and self._declined() == self._ids(wanted):
            for w in wanted.values():   # they said no; do not ask at every start
                self._tell(w, False, "declined earlier, pick another hotkey in Settings to be asked again")
        elif wanted:
            threading.Thread(target=self._run, args=(generation, wanted),
                             name="hexvert-portal-shortcuts", daemon=True).start()

    def _ids(self, wanted: dict[str, _Wanted]) -> str:
        return " ".join(sorted(self.shortcut_id(n, w.chord) for n, w in wanted.items()))

    @staticmethod
    def _declined() -> str:
        try:
            from memory.config_manager import load_api_keys
            return str(load_api_keys().get("portal_shortcuts_declined") or "")
        except Exception:
            return ""

    @staticmethod
    def _save_declined(ids: str) -> None:
        try:
            from memory.config_manager import change_settings
            change_settings(portal_shortcuts_declined=ids)
        except Exception:
            pass

    def _run(self, generation: int, wanted: dict[str, _Wanted]) -> None:
        bus = None
        try:
            bus = _Bus()
            with self._lock:
                if generation != self._generation:
                    bus.close()
                    return
                self._bus = bus
            session, by_id = self._bind(bus, wanted)
            while True:
                msg = bus.pending.pop(0) if bus.pending else bus.receive(3600.0)
                if msg is None or msg.kind != 4:
                    continue
                if msg.interface == _IFACE and msg.member == "Activated" and msg.body[0] == session:
                    w = by_id.get(msg.body[1])
                    if w is not None:
                        w.fire()
                elif msg.interface == _SESSION and msg.member == "Closed" and msg.path == session:
                    raise PortalError("the desktop ended the shortcut session")
        except Exception as exc:
            with self._lock:
                stale = generation != self._generation
            if not stale:
                log.info("Portal shortcuts unavailable: %s", exc)
                if isinstance(exc, PortalDeclined):
                    self._save_declined(self._ids(wanted))
                for w in wanted.values():
                    self._tell(w, False, str(exc))
        finally:
            if bus is not None:
                bus.close()

    @staticmethod
    def _tell(w: _Wanted, ok: bool, detail: str) -> None:
        try:
            w.status(ok, detail)
        except Exception:
            pass

    def _bind(self, bus: _Bus, wanted: dict[str, _Wanted]) -> tuple[str, dict[str, _Wanted]]:
        for iface in (_REQUEST, _SESSION, _IFACE):
            bus.call(_BUS, "/org/freedesktop/DBus", _BUS, "AddMatch", "s",
                     (f"type='signal',sender='{_PORTAL}',interface='{iface}'",))
        try:                            # lets the desktop show our name; optional
            from core.splash import _desktop_id
            bus.call(_PORTAL, _PORTAL_PATH, "org.freedesktop.host.portal.Registry",
                     "Register", "sa{sv}", (_desktop_id(), {}))
        except Exception as exc:
            log.debug("Portal app registration skipped: %s", exc)

        res = self._request(bus, "CreateSession", "a{sv}", lambda tok: (
            {"handle_token": ("s", tok), "session_handle_token": ("s", tok + "s")},), 30.0)
        session = str(res.get("session_handle") or "")
        if not session:
            raise PortalError("the desktop did not open a shortcut session")

        by_id = {self.shortcut_id(n, w.chord): w for n, w in wanted.items()}
        shortcuts = [(sid, {"description": ("s", w.description),
                            "preferred_trigger": ("s", portal_trigger(w.chord))})
                     for sid, w in by_id.items()]
        res = self._request(bus, "BindShortcuts", "oa(sa{sv})sa{sv}", lambda tok: (
            session, shortcuts, "", {"handle_token": ("s", tok)}), _ANSWER_TIMEOUT)

        bound = {sid: props for sid, props in (res.get("shortcuts") or [])}
        if not bound:
            raise PortalError("the desktop bound no shortcuts")
        for sid, w in by_id.items():
            if sid in bound:
                keys = str(bound[sid].get("trigger_description") or "").strip()
                self._tell(w, True, keys)
            else:
                self._tell(w, False, "not enabled in the desktop's shortcut settings")
        return session, by_id

    @staticmethod
    def _request(bus: _Bus, member: str, sig: str, args: Callable[[str], tuple],
                 timeout: float) -> dict:
        token = f"hexvert_{os.getpid()}_{time.monotonic_ns()}"
        path = bus.call(_PORTAL, _PORTAL_PATH, _IFACE, member, sig, args(token))[0]
        end = time.monotonic() + timeout
        seen, bus.pending = bus.pending, []
        while True:
            msg = seen.pop(0) if seen else bus.receive(end - time.monotonic())
            if msg is None:
                raise PortalError("the desktop's question was not answered")
            if msg.kind != 4:
                continue
            if msg.interface == _REQUEST and msg.member == "Response" and msg.path == path:
                bus.pending = seen + bus.pending
                code, results = msg.body
                if code == 1:
                    raise PortalDeclined("declined in the desktop's shortcut question")
                if code:
                    raise PortalError("the desktop could not set the shortcut")
                return results
            if msg.interface != _REQUEST:
                bus.pending.append(msg)


_portal: Optional[PortalShortcuts] = None


def get_portal() -> PortalShortcuts:
    global _portal
    if _portal is None:
        _portal = PortalShortcuts()
    return _portal
