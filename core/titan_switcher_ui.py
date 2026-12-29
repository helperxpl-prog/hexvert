"""
core/titan_switcher_ui.py — One-Click Titan Header Switcher Button & 2×4 Loadout Popover.

- Left-click: sleek 2×4 visual loadout popover with all 8 Titans (mini optic,
  accent swatch, name, 3-word role tag).
- Right-click / middle-click (or `Ctrl+Shift+T`): cycle immediately to next Titan.
- Tooltip: active Titan role, voice rate, and hotkey hint.
"""
from __future__ import annotations

from typing import Callable, Optional

from core.titan_modes import TITAN_LOADOUTS, TITAN_ORDER, get_titan, get_titan_manager
from core.titan_optics import TitanOpticWidget

SHORT_ROLES: dict[str, str] = {
    "vanguard": "Balanced Co-Pilot",
    "ion": "Precision & Cite",
    "scorch": "Debug & Critique",
    "northstar": "Research & Tutor",
    "ronin": "Speed & Exec",
    "tone": "Track & Schedule",
    "legion": "Heavy Sustained",
    "monarch": "Adaptive Upgrade",
}


def next_titan_id(current_id: str) -> str:
    """Return the next Titan chassis ID in canonical order (wraps around)."""
    cur = (current_id or "vanguard").strip().lower()
    if cur not in TITAN_ORDER:
        return TITAN_ORDER[0]
    return TITAN_ORDER[(TITAN_ORDER.index(cur) + 1) % len(TITAN_ORDER)]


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
    class TitanLoadoutPopover(QWidget):  # type: ignore[misc]
        """Compact 2×4 visual Titan loadout chooser."""

        titan_selected = pyqtSignal(str)

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
            grid = QGridLayout(self)
            grid.setContentsMargins(8, 8, 8, 8)
            grid.setSpacing(6)
            for idx, tid in enumerate(TITAN_ORDER):
                ch = TITAN_LOADOUTS[tid]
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
                cl.addWidget(TitanOpticWidget(tid, size=34))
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
                card.clicked.connect(lambda _c, t=tid: (self.titan_selected.emit(t), self.hide()))
                grid.addWidget(card, idx // 4, idx % 4)
            self._apply_bg()

        def _apply_bg(self) -> None:
            pal = get_titan_manager().active.palette
            self.setStyleSheet(f"TitanLoadoutPopover {{ background: {pal.bg}; border: 1px solid {pal.border}; border-radius: 8px; }}")

    class TitanSwitcherButton(QPushButton):  # type: ignore[misc]
        """Dedicated header pill: mini SVG optic + short callsign, left-click popover, right/middle cycle."""

        def __init__(self, *, on_switch: Optional[Callable[[str], None]] = None, parent=None) -> None:
            super().__init__(parent)
            self._on_switch = on_switch
            self._popover = TitanLoadoutPopover(None)
            self._popover.titan_selected.connect(self._select_titan)
            self.setFixedHeight(22)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.sync_active()

        def sync_active(self) -> None:
            ch = get_titan_manager().active
            self.setText(f"◈ {ch.name.upper()}")
            self.setToolTip(
                f"{ch.callsign} — {ch.role}\n"
                f"Voice rate: {ch.voice_rate:.2f}x  •  Right-click / Ctrl+Shift+T to cycle"
            )
            self.setStyleSheet(
                f"QPushButton {{ background: {ch.palette.surface}; color: {ch.palette.primary}; "
                f"border: 1px solid {ch.palette.border}; border-radius: 4px; padding: 0 8px; "
                f"font-size: 11px; font-weight: bold; }}"
                f"QPushButton:hover {{ border-color: {ch.palette.primary}; }}"
            )

        def cycle_next(self) -> str:
            nxt = next_titan_id(get_titan_manager().active_id)
            self._select_titan(nxt)
            return nxt

        def _select_titan(self, titan_id: str) -> None:
            get_titan_manager().switch(titan_id, persist=True)
            self.sync_active()
            if self._on_switch is not None:
                self._on_switch(titan_id)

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
    class TitanLoadoutPopover:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass

    class TitanSwitcherButton:  # type: ignore[no-redef]
        def __init__(self, **_kw) -> None:
            pass


__all__ = [
    "SHORT_ROLES",
    "TitanLoadoutPopover",
    "TitanSwitcherButton",
    "next_titan_id",
]
