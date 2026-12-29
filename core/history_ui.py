"""
core/history_ui.py — Search, read, export and delete past conversations.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core import chat_store
from core.chat_store import ChatStore, get_chat_store
from core.chat_view import ChatView, _set_style

_BTN = ("QPushButton { background: #031220; color: #e0f7fc; border: 1px solid #144460; "
        "border-radius: 4px; padding: 5px 12px; }"
        "QPushButton:hover, QPushButton:focus { border-color: #00e5ff; color: #00e5ff; }"
        "QPushButton:disabled { color: #4a788c; border-color: #10344c; }")


class HistoryOverlay(QWidget):
    WANT_W, WANT_H = 820, 580

    def __init__(self, parent=None, store: Optional[ChatStore] = None) -> None:
        super().__init__(parent)
        self._store = store or get_chat_store()
        self._current = ""
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("HistoryOverlay")
        _set_style(self, "QWidget#HistoryOverlay { background: #020d18; border: 1px solid #00e5ff; border-radius: 8px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        title = QLabel("PAST CONVERSATIONS")
        title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        _set_style(title, "color: #ffffff; background: transparent;")
        top.addWidget(title)
        top.addStretch()
        top.addWidget(self._button("✕", self.hide, "Close"))
        lay.addLayout(top)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Search everything you and Hexvert have said")
        self._search.setClearButtonEnabled(True)
        self._search.setFont(QFont("Segoe UI", 10))
        _set_style(self._search, "QLineEdit { background: #01070e; color: #e0f7fc; border: 1px solid #144460; "
                                 "border-radius: 4px; padding: 6px 9px; } QLineEdit:focus { border-color: #00e5ff; }")
        lay.addWidget(self._search)

        mid = QHBoxLayout()
        mid.setSpacing(8)
        self._list = QListWidget()
        self._list.setFixedWidth(250)
        self._list.setWordWrap(True)
        self._list.setFont(QFont("Segoe UI", 9))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _set_style(self._list, "QListWidget { background: #01070e; color: #e0f7fc; border: 1px solid #10344c; border-radius: 4px; }"
                               "QListWidget::item { padding: 6px; border-bottom: 1px solid #10344c; }"
                               "QListWidget::item:selected { background: #041522; color: #00e5ff; }")
        mid.addWidget(self._list)
        self._view = ChatView()
        self._view._empty.setParent(None)
        self._view._empty = QLabel()        # nothing to suggest in here
        mid.addWidget(self._view, 1)
        lay.addLayout(mid, 1)

        self._empty = QLabel("")
        self._empty.setFont(QFont("Segoe UI", 9))
        self._empty.setWordWrap(True)
        _set_style(self._empty, "color: #6ba3b8; background: transparent;")
        lay.addWidget(self._empty)

        foot = QHBoxLayout()
        self._save = QCheckBox("Save my conversations on this computer")
        self._save.setFont(QFont("Segoe UI", 9))
        _set_style(self._save, "QCheckBox { color: #e0f7fc; background: transparent; }")
        self._save.toggled.connect(self._on_save_toggled)
        foot.addWidget(self._save)
        foot.addStretch()
        self._export = self._button("Export…", self._on_export)
        self._delete = self._button("Delete", self._on_delete)
        self._wipe = self._button("Delete all", self._on_delete_all)
        for b in (self._export, self._delete, self._wipe):
            foot.addWidget(b)
        lay.addLayout(foot)

        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(180)
        self._wait.timeout.connect(self.refresh)
        self._search.textChanged.connect(lambda _t: self._wait.start())
        self._list.currentItemChanged.connect(lambda it, _old: self._open(it))

    def _button(self, text: str, slot, tip: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setFont(QFont("Segoe UI", 9))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        _set_style(b, _BTN)
        b.clicked.connect(lambda: slot())
        return b

    def showEvent(self, event) -> None:     # noqa: N802
        super().showEvent(event)
        self._save.blockSignals(True)
        self._save.setChecked(chat_store.saving_enabled())
        self._save.blockSignals(False)
        self.refresh()
        self._search.setFocus()

    def keyPressEvent(self, event) -> None:     # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def refresh(self) -> None:
        q = self._search.text().strip()
        self._list.blockSignals(True)
        self._list.clear()
        try:
            found = self._store.sessions(q)
        except Exception as exc:
            found = []
            self._empty.setText(f"The saved conversations could not be read: {exc}")
        else:
            self._empty.setText("" if found else (
                f"Nothing found for “{q}”." if q else "Your conversations will be listed here."))
        self._empty.setVisible(not found)
        row = 0
        for i, s in enumerate(found):
            it = QListWidgetItem(f"{s.title if len(s.title) <= 56 else s.title[:55] + '…'}\n{s.started:%d %b %Y, %H:%M} · {s.count} messages")
            it.setData(Qt.ItemDataRole.UserRole, s.id)
            it.setToolTip(s.title)
            self._list.addItem(it)
            if s.id == self._current:
                row = i
        self._list.blockSignals(False)
        self._wipe.setEnabled(bool(found))
        if found:
            self._list.setCurrentRow(row)
        self._open(self._list.currentItem())

    def _open(self, item: Optional[QListWidgetItem]) -> None:
        self._current = str(item.data(Qt.ItemDataRole.UserRole)) if item else ""
        self._export.setEnabled(bool(self._current))
        self._delete.setEnabled(bool(self._current))
        self._view.show_messages(self._store.messages(self._current) if self._current else [],
                                 self._search.text().strip())

    def _on_save_toggled(self, on: bool) -> None:
        chat_store.set_saving_enabled(on)

    def _on_export(self) -> None:
        if not self._current:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export conversation", str(Path.home() / f"hexvert-conversation-{self._current[:8]}.md"),
            "Markdown (*.md)")
        if path:
            try:
                self._store.export(self._current, path)
                self._say(f"Saved to {path}")
            except OSError as exc:
                self._say(f"Could not save the file: {exc}")

    def _say(self, text: str) -> None:
        self._empty.setText(text)
        self._empty.show()

    def _sure(self, question: str) -> bool:
        return QMessageBox.question(self, "Delete", question) == QMessageBox.StandardButton.Yes

    def _on_delete(self) -> None:
        if self._current and self._sure("Delete this conversation? This cannot be undone."):
            self._store.delete(self._current)
            self.refresh()

    def _on_delete_all(self) -> None:
        if self._sure("Delete every saved conversation? This cannot be undone."):
            self._store.delete_all()
            self.refresh()


__all__ = ["HistoryOverlay"]
