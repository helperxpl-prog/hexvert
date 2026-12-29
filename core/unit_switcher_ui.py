"""
core/unit_switcher_ui.py — One-Click unit Header Switcher Button & 2×4 Mode Popover.

- Left-click: sleek 2×4 visual mode popover with all 8 units (mini optic,
  accent swatch, name, 3-word role tag).
- Right-click / middle-click (or `Ctrl+Shift+T`): cycle immediately to next unit.
- Tooltip: active unit role, voice rate, and hotkey hint.
"""
from __future__ import annotations

from typing import Callable, Optional

from core.unit_modes import UNITS, UNIT_ORDER, get_unit, get_unit_manager
from core.unit_optics import UnitOpticWidget

SHORT_ROLES: dict[str, str] = {
    "hexvert": "Everyday",
    "prism": "Research & Proof",
    "kiln": "Debug & Review",
    "quill": "Study & Explain",
    "dart": "Fast Actions",
    "tempo": "Plan & Track",
    "anvil": "Big Builds",
    "loom": "Memory & Habits",
}


def next_unit_id(current_id: str) -> str:
    """Return the next unit ID in canonical order (wraps around)."""
    cur = (current_id or "hexvert").strip().lower()
    if cur not in UNIT_ORDER:
        return UNIT_ORDER[0]
    return UNIT_ORDER[(UNIT_ORDER.index(cur) + 1) % len(UNIT_ORDER)]


try:
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import (
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    _QT_OK = True
except Exception:
    _QT_OK = False
    QWidget = object  # type: ignore[assignment,misc]
    QPushButton = object  # type: ignore[assignment,misc]

if _QT_OK:
    class UnitPopover(QWidget):  # type: ignore[misc]
        """Compact 2×4 visual unit mode chooser."""

        unit_selected = pyqtSignal(str)

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
            grid = QGridLayout(self)
            grid.setContentsMargins(8, 8, 8, 8)
            grid.setSpacing(6)
            for idx, tid in enumerate(UNIT_ORDER):
                ch = UNITS[tid]
                card = QPushButton()
                card.setFixedSize(166, 62)
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.setStyleSheet(
                    f"QPushButton {{ background: {ch.palette.surface}; color: {ch.palette.text}; "
                    f"border: 1px solid {ch.palette.border}; border-radius: 6px; text-align: left; padding: 4px; }}"
                    f"QPushButton:hover {{ border-color: {ch.palette.primary}; }}"
                )
                cl = QHBoxLayout(card)
                cl.setContentsMargins(6, 4, 6, 4)
                cl.setSpacing(6)
                cl.addWidget(UnitOpticWidget(tid, size=34))
                txt = QVBoxLayout()
                txt.setSpacing(1)
                nm = QLabel(ch.name.upper())
                nm.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                nm.setStyleSheet(f"color: {ch.palette.primary}; border: none; background: transparent;")
                rl = QLabel(SHORT_ROLES.get(tid, ch.role))
                rl.setFont(QFont("Segoe UI", 8))
                rl.setStyleSheet(f"color: {ch.palette.text_muted}; border: none; background: transparent;")
                txt.addWidget(nm)
                txt.addWidget(rl)
                cl.addLayout(txt, 1)
                card.clicked.connect(lambda _c, t=tid: (self.unit_selected.emit(t), self.hide()))
                grid.addWidget(card, idx // 4, idx % 4)
            self._apply_bg()

        def _apply_bg(self) -> None:
            pal = get_unit_manager().active.palette
            self.setStyleSheet(f"UnitPopover {{ background: {pal.bg}; border: 1px solid {pal.border}; border-radius: 8px; }}")

    class UnitSwitcherButton(QPushButton):  # type: ignore[misc]
        """Dedicated header pill: mini SVG optic + short callsign, left-click popover, right/middle cycle."""

        def __init__(self, *, on_switch: Optional[Callable[[str], None]] = None, parent=None) -> None:
            super().__init__(parent)
            self._on_switch = on_switch
            self._popover = UnitPopover(None)
            self._popover.unit_selected.connect(self._select_unit)
            self.setFixedHeight(22)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.sync_active()

        def sync_active(self) -> None:
            ch = get_unit_manager().active
            self.setText(f"◈ {ch.name.upper()}")
            self.setToolTip(
                f"{ch.badge_text} — {ch.role}\n"
                f"Voice rate: {ch.voice_rate:.2f}x  •  Right-click / Ctrl+Shift+T to cycle"
            )
            self.setStyleSheet(
                f"QPushButton {{ background: {ch.palette.surface}; color: {ch.palette.primary}; "
                f"border: 1px solid {ch.palette.border}; border-radius: 4px; padding: 0 8px; "
                f"font-size: 11px; font-weight: bold; }}"
                f"QPushButton:hover {{ border-color: {ch.palette.primary}; }}"
            )

        def cycle_next(self) -> str:
            nxt = next_unit_id(get_unit_manager().active_id)
            self._select_unit(nxt)
            return nxt

        def _select_unit(self, unit_id: str) -> None:
            get_unit_manager().switch(unit_id, persist=True)
            self.sync_active()
            if self._on_switch is not None:
                self._on_switch(unit_id)

        def mousePressEvent(self, event) -> None:
            if event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
                self.cycle_next()
                event.accept()
                return
            self._popover._apply_bg()
            pos = self.mapToGlobal(self.rect().bottomLeft())
            self._popover.move(pos.x() - 180, pos.y() + 4)
            self._popover.show()
            event.accept()
else:
    class UnitPopover:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass

    class UnitSwitcherButton:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass


__all__ = [
    "SHORT_ROLES",
    "UnitPopover",
    "UnitSwitcherButton",
    "next_unit_id",
]
