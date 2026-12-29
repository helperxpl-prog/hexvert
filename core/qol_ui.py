"""
core/qol_ui.py — Command Palette (`Ctrl+K`) & Compact Floating Mini-HUD Orb (PySide6).
"""
from __future__ import annotations

from typing import Callable, Optional

from core.unit_modes import get_unit_manager
from core.unit_optics import UnitOpticWidget

try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import (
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
        """`Ctrl+K`: type a few letters, press Enter."""

        def __init__(self, *, on_execute: Optional[Callable[[object], None]] = None,
                     provider: Optional[Callable[[], list]] = None, parent=None) -> None:
            super().__init__(parent)
            self._on_execute = on_execute
            self._provider = provider
            self._entries: list[tuple] = []
            self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
            self.setFixedSize(520, 380)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(10, 10, 10, 10)
            lay.setSpacing(6)
            self._search = QLineEdit()
            self._search.setFont(QFont("Segoe UI", 11))
            self._search.setPlaceholderText("Find an action, setting, unit or skill, or ask Hexvert")
            self._search.textChanged.connect(self._filter)
            self._search.returnPressed.connect(self._run_selected)
            self._search.installEventFilter(self)
            lay.addWidget(self._search)

            self._list = QListWidget()
            self._list.setFont(QFont("Segoe UI", 10))
            self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._list.itemClicked.connect(lambda _it: self._run_selected())
            lay.addWidget(self._list, 1)
            self.apply_theme()

        def open_at(self, centre) -> None:
            """Show with fresh entries, centred on a screen position."""
            if self._provider is not None:
                self._entries = list(self._provider())
            self.apply_theme()
            self._search.clear()
            self._filter("")
            self.move(centre.x() - self.width() // 2, centre.y() - self.height() // 2)
            self.show()
            self._search.setFocus()

        def eventFilter(self, obj, event) -> bool:      # noqa: N802
            # Up and down move through the list while typing goes on.
            if obj is self._search and event.type() == QEvent.Type.KeyPress:
                step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1,
                        Qt.Key.Key_PageDown: 8, Qt.Key.Key_PageUp: -8}.get(event.key())
                if step and self._list.count():
                    row = self._list.currentRow() + step
                    self._list.setCurrentRow(max(0, min(self._list.count() - 1, row)))
                    return True
            return super().eventFilter(obj, event)

        def apply_theme(self) -> None:
            pal = get_unit_manager().active.palette
            self.setStyleSheet(
                f"QWidget {{ background: {pal.bg}; color: {pal.text}; border: 1px solid {pal.border}; border-radius: 8px; }}"
                f"QLineEdit {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.primary}; padding: 6px; border-radius: 4px; }}"
                f"QListWidget {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; }}"
                f"QListWidget::item {{ padding: 5px 8px; }}"
                f"QScrollBar:vertical {{ background: {pal.surface}; width: 8px; border: none; }}"
                f"QScrollBar::handle:vertical {{ background: {pal.border}; border: none; border-radius: 4px; min-height: 24px; }}"
                f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; border: none; }}"
                f"QListWidget::item:selected {{ background: {pal.border}; color: {pal.text}; }}"
            )

        def _filter(self, query: str) -> None:
            parts = (query or "").lower().split()
            scored = []
            for n, (label, action, *extra) in enumerate(self._entries):
                low = label.lower()
                hay = " ".join([low, *(str(x).lower() for x in extra),
                                action.lower() if isinstance(action, str) else ""])
                if all(p in hay for p in parts):
                    # words in the visible name beat words in the description
                    scored.append((sum(p not in low for p in parts), n, label, action))
            self._list.clear()
            for _score, _n, label, action in sorted(scored, key=lambda x: x[:2]):
                self._add_item(label, action)
            if (query or "").strip():
                self._add_item(f"Ask Hexvert: {query.strip()}", query.strip())
            if self._list.count() > 0:
                self._list.setCurrentRow(0)

        def _add_item(self, label: str, action) -> None:
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, (action,))
            self._list.addItem(it)

        def _run_selected(self) -> None:
            it = self._list.currentItem()
            self.hide()
            if it is not None and self._on_execute is not None:
                self._on_execute(it.data(Qt.ItemDataRole.UserRole)[0])

    class MiniHudOrb(QWidget):  # type: ignore[misc]
        """Compact always-on-top corner orb with animated unit eye, drag-drop file analysis & expand button."""

        def __init__(
            self,
            *,
            on_expand: Optional[Callable[[], None]] = None,
            on_cycle_unit: Optional[Callable[[], None]] = None,
            on_file_drop: Optional[Callable[[list[str]], None]] = None,
            parent=None,
        ) -> None:
            super().__init__(parent)
            self._on_file_drop = on_file_drop
            self._on_expand = on_expand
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
            self.optic = UnitOpticWidget(get_unit_manager().active_id, size=62)
            # Let mouse drags on the orb pass straight through to MiniHudOrb
            self.optic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            lay.addWidget(self.optic, alignment=Qt.AlignmentFlag.AlignCenter)

            row = QHBoxLayout()
            row.setSpacing(4)
            cyc = QPushButton("◈")
            cyc.setFixedSize(24, 20)
            cyc.setCursor(Qt.CursorShape.PointingHandCursor)
            cyc.setToolTip("Cycle unit")
            cyc.clicked.connect(lambda: on_cycle_unit() if on_cycle_unit else None)
            exp = QPushButton("⤢")
            exp.setFixedSize(24, 20)
            exp.setCursor(Qt.CursorShape.PointingHandCursor)
            exp.setToolTip("Expand Hexvert")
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
                if self._on_expand is not None:
                    self._on_expand()       # hides the orb and brings the window back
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
