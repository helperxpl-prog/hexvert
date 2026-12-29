"""
core/splash.py — App identity (icon, desktop id) and the startup animation.

main.py shows the splash before its slow imports. `preload()` runs those
imports on a worker thread while the animation plays on the main thread, so the
regular import lines that follow find everything already loaded. By the time
`preload()` returns the logo is fully assembled and at rest, so the short block
while the main window is built is not visible as a stutter.

Nothing here may stop the app from starting: every failure means "no splash".
Set HEXVERT_NO_SPLASH=1 to skip it.
"""
from __future__ import annotations

import importlib
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEventLoop, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPen, QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from core.paths import resource_path

_ANIM_S = 1.45        # the logo is assembled and at rest after this long
_FADE_S = 0.22
_MAX_PRELOAD_S = 20.0

# Slow imports that create no Qt objects, so a worker thread can run them.
_PRELOAD = ("numpy", "core.gesture_tracker", "core.avatar", "core.ai_router")


# ── App identity ─────────────────────────────────────────────────────────────

def _desktop_id() -> str:
    """Name of the installed .desktop file; Wayland takes the window icon from it."""
    data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for base in [data_home, *data_dirs.split(":")]:
        for name in ("Hexvert", "hexvert"):
            if base and (Path(base) / "applications" / f"{name}.desktop").exists():
                return name
    return "hexvert"


def apply_app_identity(app: QApplication) -> None:
    """Give every window, the taskbar and the task switcher the Hexvert logo."""
    try:
        if sys.platform == "win32":
            # Without its own id the taskbar groups us under python.exe's icon.
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("helperxpl.Hexvert")
        elif sys.platform.startswith("linux"):
            app.setDesktopFileName(_desktop_id())
        ext = "ico" if sys.platform == "win32" else "png"
        icon = resource_path(f"config/hexvert.{ext}")
        if icon.exists():
            app.setWindowIcon(QIcon(str(icon)))
    except Exception as e:
        print(f"[INFO] App icon not applied: {e}")


# ── Animation ────────────────────────────────────────────────────────────────

def _phase(t: float, start: float, end: float) -> float:
    """Ease-out progress (0..1) of the part of the timeline from start to end."""
    x = max(0.0, min(1.0, (t - start) / (end - start)))
    return 1.0 - (1.0 - x) ** 3


# Same 512-unit geometry as config/hexvert.svg
_LEFT = [(242, 92), (114, 166), (114, 346), (176, 382), (176, 338), (152, 324), (152, 188), (242, 136)]
_RIGHT = [(270, 420), (398, 346), (398, 166), (336, 130), (336, 174), (360, 188), (360, 324), (270, 376)]
_MARK_TOP = [(270, 92), (308, 114), (308, 158), (270, 136)]
_MARK_BOTTOM = [(242, 420), (204, 398), (204, 354), (242, 376)]


def _poly(points) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in points])


class SplashScreen(QWidget):
    _W, _H = 460, 340

    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen
                         | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("Hexvert")
        self.setFixedSize(self._W, self._H)
        screen = QApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())
        self._t0 = time.perf_counter()
        self._t = 0.0
        self._opacity = 1.0
        self._loaded = 0.0     # share of the preload that is done
        self._bar = 0.0        # what the progress line shows; eases to _loaded

    def _run_until(self, done) -> None:
        """Animate at ~60 fps until done() is true."""
        loop = QEventLoop()
        timer = QTimer()
        timer.setTimerType(Qt.TimerType.PreciseTimer)

        def tick():
            self._t = time.perf_counter() - self._t0
            self._bar += (self._loaded - self._bar) * 0.16
            if done():
                loop.quit()
            self.update()

        timer.timeout.connect(tick)
        timer.start(16)
        loop.exec()
        timer.stop()

    def preload(self, modules=_PRELOAD) -> None:
        """Import `modules` in the background while the logo assembles."""
        def work():
            for i, name in enumerate(modules, 1):
                try:
                    importlib.import_module(name)
                    if name == "core.ai_router":
                        sys.modules[name].import_google_genai()
                except Exception:
                    pass       # the app's own import reports it, or copes with it
                self._loaded = i / len(modules)

        # Shorter GIL slices keep the animation smooth next to the imports.
        interval = sys.getswitchinterval()
        sys.setswitchinterval(0.001)
        worker = threading.Thread(target=work, daemon=True, name="splash-preload")
        worker.start()
        try:
            self._run_until(lambda: self._t > _MAX_PRELOAD_S or (
                self._t >= _ANIM_S and not worker.is_alive() and self._bar > 0.985))
        finally:
            sys.setswitchinterval(interval)
        self._bar = 1.0
        self.repaint()

    def finish(self) -> None:
        """Fade out and close; the caller shows the main window next."""
        try:
            if self.isVisible():
                start = time.perf_counter()

                def done() -> bool:
                    k = (time.perf_counter() - start) / _FADE_S
                    self._opacity = max(0.0, 1.0 - k)
                    return k >= 1.0

                self._run_until(done)
        finally:
            self.close()
            self.deleteLater()

    # ── painting ─────────────────────────────────────────────────────────────

    def paintEvent(self, _):
        p = QPainter(self)
        try:
            self._paint(p)
        except Exception:
            pass               # an exception escaping a paint event aborts Qt
        finally:
            p.end()

    def _paint(self, p: QPainter) -> None:
        t = self._t
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setOpacity(self._opacity * _phase(t, 0.0, 0.25))

        # Card
        card = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        bg = QLinearGradient(card.topLeft(), card.bottomLeft())
        bg.setColorAt(0.0, QColor("#0a2233"))
        bg.setColorAt(1.0, QColor("#020a12"))
        p.setPen(QPen(QColor("#1d4a60"), 1.5))
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(card, 22, 22)

        self._paint_mark(p, t)

        # Wordmark
        k = _phase(t, 0.70, 1.25)
        base = p.opacity()
        p.setOpacity(base * k)
        font = QFont(self.font())
        font.setPixelSize(26)
        font.setWeight(QFont.Weight.DemiBold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 7.0)
        p.setFont(font)
        p.setPen(QColor("#e0f7fc"))
        # Letter spacing also trails the last glyph; shift by half to stay centred.
        p.drawText(QRectF(3.5, 238 + 8 * (1 - k), self._W, 36),
                   Qt.AlignmentFlag.AlignCenter, "Hexvert")
        p.setOpacity(base)

        # Progress line
        track = QRectF(self._W / 2 - 70, 300, 140, 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#12344a"))
        p.drawRoundedRect(track, 1.5, 1.5)
        if self._bar > 0.02:
            p.setBrush(QColor("#00e5ff"))
            p.drawRoundedRect(QRectF(track.x(), track.y(), track.width() * self._bar, 3), 1.5, 1.5)

    def _paint_mark(self, p: QPainter, t: float) -> None:
        p.save()
        base = p.opacity()
        p.translate(self._W / 2, 132)
        p.scale(0.52, 0.52)
        p.translate(-256, -256)
        p.setPen(Qt.PenStyle.NoPen)

        # Glow behind the optic, brightest just as it opens
        iris = _phase(t, 0.45, 0.95)
        glow = QRadialGradient(QPointF(256, 256), 190)
        glow.setColorAt(0.0, QColor(0, 229, 255, int(iris * (175 - 75 * _phase(t, 0.8, 1.4)))))
        glow.setColorAt(1.0, QColor(0, 229, 255, 0))
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(256, 256), 190, 190)

        # Armour plates slide in along the slanted seam
        armour = QLinearGradient(120, 90, 392, 422)
        armour.setColorAt(0.0, QColor("#d9fbff"))
        armour.setColorAt(0.4, QColor("#00e5ff"))
        armour.setColorAt(1.0, QColor("#0089a6"))
        k = _phase(t, 0.05, 0.75)
        away = 1.0 - k
        for plate, side in ((_LEFT, -1), (_RIGHT, 1)):
            p.save()
            p.setOpacity(base * k)
            p.translate(side * 130 * away, side * 75 * away)
            p.setBrush(QBrush(armour))
            p.drawPolygon(_poly(plate))
            p.restore()

        # Amber marks lock into the openings
        k = _phase(t, 0.70, 1.05)
        p.setBrush(QColor("#ff9900"))
        for mark, side in ((_MARK_TOP, -1), (_MARK_BOTTOM, 1)):
            p.save()
            p.setOpacity(base * k)
            p.translate(0, side * 46 * (1 - k))
            p.drawPolygon(_poly(mark))
            p.restore()

        # Optic: the ring grows, then the lens opens like an eyelid
        ring = _phase(t, 0.25, 0.75)
        if ring > 0:
            p.setOpacity(base * ring)
            p.setBrush(QColor("#03121d"))
            p.setPen(QPen(QColor("#00e5ff"), 12))
            r = 80 * (0.6 + 0.4 * ring)
            p.drawEllipse(QPointF(256, 256), r, r)
        if iris > 0:
            p.setOpacity(base)
            p.setPen(Qt.PenStyle.NoPen)
            lens = QRadialGradient(QPointF(256, 256), 58)
            lens.setColorAt(0.0, QColor("#ffffff"))
            lens.setColorAt(0.45, QColor("#b8f7ff"))
            lens.setColorAt(1.0, QColor("#00e5ff"))
            p.setBrush(QBrush(lens))
            p.drawEllipse(QPointF(256, 256), 46, 46 * iris)
        p.restore()


def start_splash() -> SplashScreen | None:
    """Show the splash and preload the slow imports. None when there is no splash."""
    if os.environ.get("HEXVERT_NO_SPLASH"):
        return None
    try:
        app = QApplication.instance() or QApplication(sys.argv)
        apply_app_identity(app)
        splash = SplashScreen()
        splash.app = app       # PyQt destroys the app, and every window, with its last reference
        splash.show()
        splash.preload()
        return splash
    except Exception as e:
        print(f"[INFO] Startup animation skipped: {e}")
        return None
