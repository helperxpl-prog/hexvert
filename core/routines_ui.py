"""
core/routines_ui.py — The Routines page in Settings: pick, edit, run, delete.
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from core import routines
from core.chat_view import _set_style

_NEW = "＋ New routine"
_BTN = ("QPushButton { background: #010e1a; color: %s; border: 1px solid %s; border-radius: 4px; padding: 0 14px; } "
        "QPushButton:hover { border-color: #00e5ff; } QPushButton:disabled { color: #4a788c; border-color: #10344c; }")


class RoutinesPage(QWidget):
    def __init__(self, *, input_style: str, on_run: Optional[Callable[[str], None]] = None, parent=None) -> None:
        super().__init__(parent)
        self._on_run = on_run
        self._delete_armed = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(8)
        lay.addWidget(self._label("ROUTINES", "#00e5ff", 9, True))
        lay.addWidget(self._label("Say or type a routine's name and Hexvert does every step in order.", "#e0f7fc", 9))

        self._pick = QComboBox()
        self._pick.setFixedHeight(28)
        self._pick.setStyleSheet(input_style)
        self._pick.currentIndexChanged.connect(lambda _i: self._show_current())
        lay.addWidget(self._pick)

        self._name = QLineEdit()
        self._name.setPlaceholderText("Name, for example: Movie night")
        self._name.setFixedHeight(30)
        self._name.setMaxLength(40)
        self._name.setStyleSheet(input_style)
        lay.addWidget(self._name)

        self._steps = QPlainTextEdit()
        self._steps.setFont(QFont("Segoe UI", 10))
        self._steps.setMinimumHeight(130)
        self._steps.setPlaceholderText("One step on each line:\nopen spotify\nsilence on\ntimer 25")
        _set_style(self._steps, "QPlainTextEdit { background: #01070e; color: #e0f7fc; border: 1px solid #144460; "
                                "border-radius: 4px; padding: 6px; } QPlainTextEdit:focus { border-color: #00e5ff; }")
        lay.addWidget(self._steps, 1)
        lay.addWidget(self._label("Steps you can use:  " + "  ·  ".join(routines.STEP_HELP), "#6ba3b8", 9))

        row = QHBoxLayout()
        self._save = self._button("SAVE", "#00ff88", "#00ff88", self._do_save)
        self._run = self._button("RUN NOW", "#00e5ff", "#144460", self._do_run)
        self._del = self._button("DELETE", "#ff6688", "#144460", self._do_delete)
        for b in (self._save, self._run, self._del):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self._note = self._label("", "#6ba3b8", 9)
        lay.addWidget(self._note)
        self.reload()

    @staticmethod
    def _label(text: str, colour: str, size: int, bold: bool = False) -> QLabel:
        w = QLabel(text)
        w.setWordWrap(True)
        w.setFont(QFont("Segoe UI", size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
        _set_style(w, f"color: {colour}; background: transparent;")
        return w

    @staticmethod
    def _button(text: str, colour: str, edge: str, slot) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(30)
        b.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        _set_style(b, _BTN % (colour, edge))
        b.clicked.connect(lambda _=False: slot())
        return b

    def reload(self, select: str = "") -> None:
        names = list(routines.load())
        self._pick.blockSignals(True)
        self._pick.clear()
        self._pick.addItems(names + [_NEW])
        self._pick.setCurrentIndex(names.index(select) if select in names else 0)
        self._pick.blockSignals(False)
        self._show_current()

    def _current(self) -> str:
        text = self._pick.currentText()
        return "" if text == _NEW else text

    def _show_current(self) -> None:
        name = self._current()
        self._name.setText(name)
        self._steps.setPlainText("\n".join(routines.load().get(name, [])))
        self._run.setEnabled(bool(name))
        self._del.setEnabled(bool(name))
        self._disarm()
        self._note.setText("")

    def _disarm(self) -> None:
        self._delete_armed = False
        self._del.setText("DELETE")

    def _do_save(self) -> bool:
        self._disarm()
        try:
            name = routines.save(self._name.text(), self._steps.toPlainText().splitlines(), replaces=self._current())
        except ValueError as exc:
            self._note.setText(f"{exc}.")
            return False
        except OSError as exc:
            self._note.setText(f"Could not save: {exc}")
            return False
        self.reload(name)
        self._note.setText(f"Saved. Say “{name}” to start it.")
        return True

    def _do_run(self) -> None:
        if self._do_save() and self._on_run is not None:
            self._on_run(self._current())
            self._note.setText("Started. The result is in the chat.")

    def _do_delete(self) -> None:
        if not self._delete_armed:
            self._delete_armed = True
            self._del.setText("REALLY DELETE?")
            return
        name = self._current()
        routines.delete(name)
        self.reload()
        self._note.setText(f"Deleted “{name}”.")


__all__ = ["RoutinesPage"]
