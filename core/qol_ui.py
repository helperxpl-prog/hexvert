"""
core/qol_ui.py — Command Palette (`Ctrl+K`) & Compact Floating Mini-HUD Orb (PyQt6).
"""
from __future__ import annotations

from typing import Callable, Optional

from core.titan_modes import TITAN_ORDER, get_titan, get_titan_manager
from core.titan_optics import TitanOpticWidget

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import (
        QHBoxLayout,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    _QT_OK = True
except Exception:
    _QT_OK = False
    QWidget = object  # type: ignore[assignment,misc]

if _QT_OK:
    class CommandPaletteDialog(QWidget):  # type: ignore[misc]
        """Spotlight-style `Ctrl+K` quick launcher."""

        def __init__(self, *, on_execute: Optional[Callable[[str], None]] = None, parent=None) -> None:
            super().__init__(parent)
            self._on_execute = on_execute
            self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
            self.setFixedSize(440, 290)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(10, 10, 10, 10)
            lay.setSpacing(6)
            self._search = QLineEdit()
            self._search.setPlaceholderText("Switch Titan, add task, /skill, or run command…")
            self._search.textChanged.connect(self._filter)
            self._search.returnPressed.connect(self._run_selected)
            lay.addWidget(self._search)

            self._list = QListWidget()
            self._list.itemActivated.connect(lambda _it: self._run_selected())
            lay.addWidget(self._list, 1)

            self._entries: list[tuple[str, str]] = [
                (f"Titan: {get_titan(tid).name} — {get_titan(tid).role}", f"/titan {tid}")
                for tid in TITAN_ORDER
            ] + [
                ("Task: Add quick reminder", "add task "),
                ("Action: Lock screen", "lock screen"),
                ("Action: Volume up", "volume up"),
                ("Action: Volume down", "volume down"),
                ("Action: Mute audio", "mute"),
                ("Action: Toggle Mini-HUD orb", "/minihud"),
            ]
            self._filter("")
            self.apply_theme()

        def apply_theme(self) -> None:
            pal = get_titan_manager().active.palette
            self.setStyleSheet(
                f"QWidget {{ background: {pal.bg}; color: {pal.text}; border: 1px solid {pal.border}; border-radius: 8px; }}"
                f"QLineEdit {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.primary}; padding: 6px; border-radius: 4px; }}"
                f"QListWidget {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; }}"
            )

        def _filter(self, query: str) -> None:
            q = (query or "").strip().lower()
            self._list.clear()
            for label, cmd in self._entries:
                if not q or q in label.lower() or q in cmd.lower():
                    it = QListWidgetItem(label)
                    it.setData(Qt.ItemDataRole.UserRole, cmd)
                    self._list.addItem(it)
            if self._list.count() > 0:
                self._list.setCurrentRow(0)

        def _run_selected(self) -> None:
            it = self._list.currentItem()
            cmd = str(it.data(Qt.ItemDataRole.UserRole)) if it else self._search.text().strip()
            self.hide()
            if cmd and self._on_execute is not None:
                self._on_execute(cmd)

    class MiniHudOrb(QWidget):  # type: ignore[misc]
        """Compact always-on-top corner orb with animated Titan eye, drag-drop file analysis & expand button."""

        def __init__(
            self,
            *,
            on_expand: Optional[Callable[[], None]] = None,
            on_cycle_titan: Optional[Callable[[], None]] = None,
            on_file_drop: Optional[Callable[[list[str]], None]] = None,
            parent=None,
        ) -> None:
            super().__init__(parent)
            self._on_file_drop = on_file_drop
            self._dragging = False
            self._drag_pos = None
            self.setAcceptDrops(True)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setFixedSize(98, 102)
            self.setToolTip("Drag orb to move • Drop files/screenshots to analyze")
            lay = QVBoxLayout(self)
            lay.setContentsMargins(6, 6, 6, 6)
            lay.setSpacing(3)
            self.optic = TitanOpticWidget(get_titan_manager().active_id, size=62)
            # Let mouse drags on the orb pass straight through to MiniHudOrb
            self.optic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lay.addWidget(self.optic, alignment=Qt.AlignmentFlag.AlignCenter)

            row = QHBoxLayout()
            row.setSpacing(4)
            cyc = QPushButton("◈")
            cyc.setFixedSize(24, 20)
            cyc.setCursor(Qt.CursorShape.PointingHandCursor)
            cyc.setToolTip("Cycle Titan")
            cyc.clicked.connect(lambda: on_cycle_titan() if on_cycle_titan else None)
            exp = QPushButton("⤢")
            exp.setFixedSize(24, 20)
            exp.setCursor(Qt.CursorShape.PointingHandCursor)
            exp.setToolTip("Expand BT-7274")
            exp.clicked.connect(lambda: on_expand() if on_expand else None)
            row.addWidget(cyc)
            row.addWidget(exp)
            lay.addLayout(row)

        def mousePressEvent(self, event) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                # Native compositor move first (required on KDE Plasma Wayland / Windows / macOS)
                wh = self.windowHandle()
                if wh is not None and hasattr(wh, "startSystemMove"):
                    try:
                        if wh.startSystemMove():
                            event.accept()
                            return
                    except Exception:
                        pass
                import sys as _sys
                if _sys.platform == "win32":
                    try:
                        import ctypes
                        hwnd = int(self.winId())
                        ctypes.windll.user32.ReleaseCapture()
                        ctypes.windll.user32.SendMessageW(hwnd, 0x00A1, 2, 0)
                        event.accept()
                        return
                    except Exception:
                        pass
                self._dragging = True
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event) -> None:
            if self._dragging and self._drag_pos is not None:
                self.move(event.globalPosition().toPoint() - self._drag_pos)
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event) -> None:
            self._dragging = False
            self._drag_pos = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()

        def mouseDoubleClickEvent(self, event) -> None:
            if event.button() == Qt.MouseButton.LeftButton:
                self.hide()
                win = self.parent()
                if win is not None:
                    win.showNormal()
                    win.raise_()
                event.accept()

        def dragEnterEvent(self, event) -> None:
            if event.mimeData() and event.mimeData().hasUrls():
                event.acceptProposedAction()
                return
            event.ignore()

        def dropEvent(self, event) -> None:
            if event.mimeData() and event.mimeData().hasUrls():
                paths = [u.toLocalFile() for u in event.mimeData().urls() if u.toLocalFile()]
                if paths and self._on_file_drop is not None:
                    self._on_file_drop(paths)
                event.acceptProposedAction()
                return
            event.ignore()
else:
    class CommandPaletteDialog:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass

    class MiniHudOrb:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass


__all__ = ["CommandPaletteDialog", "MiniHudOrb"]
