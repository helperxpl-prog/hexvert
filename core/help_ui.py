"""
core/help_ui.py — The help screen (F1): what to say, and every shortcut.
"""
from __future__ import annotations

import html
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from core.chat_view import _set_style
from core.version import __version__

SAY = (
    ("Look and explain", "“What's on my screen?”  “Explain this error.”"),
    ("Remember things", "“Remind me at 6 to call mum.”  “What's on my list?”  “Remember that I use Arch.”"),
    ("Plan the day", "“What's on my calendar tomorrow?”  “Add gym on Friday at 7.”"),
    ("Control the computer", "“Open Spotify.”  “Turn the volume down.”  “Take a note: buy milk.”"),
    ("Work with files", "Drop a file on the window, or: “Find where my notes talk about entropy.”"),
    ("Several steps", "“Sort my downloads folder, then open it and set a timer for 10 minutes.” One yes is enough for the whole plan."),
    ("Every day", "“Good morning.”  “Remind me every day at 8 am to take my medicine.”  “I spent 200 on lunch.”  “The bill is due on the 12th.”"),
    ("Find things", "“My passport is in the blue drawer.”  “Where is my passport?”  “Find the PDF about physics from last week.”"),
    ("Marked text", "Mark text in any program: “Make this polite.”  “Translate this to Hindi.”  “Explain this.”"),
    ("Learn", "“Make flashcards from this PDF.”  “Quiz me.”  “Take notes of this class.”"),
    ("Slow computer", "“Why is my laptop slow?”"),
    ("Routines", "“Start study mode.”  “Make a routine called movie night.”"),
    ("Change unit", "“Switch to Quill.” It also changes by itself when a job needs another unit."),
)

_SHORTCUTS = (
    ("F1", "This help"),
    ("Ctrl+K", "Find any action, setting, skill or recent message"),
    ("Esc", "Stop Hexvert talking or working (or just talk, when that is on in Settings)"),
    ("F4  or  Alt+Shift+M", "Microphone on or off"),
    ("Ctrl+Space (hold)", "Push to talk, when it is on in Settings"),
    ("Ctrl+B", "Show or hide the side panels"),
    ("Ctrl+H", "Past conversations"),
    ("Ctrl+Shift+T", "Next unit"),
    ("Ctrl+Shift+B", "Show Hexvert something with the camera"),
    ("Ctrl+Shift+D", "Dictation on or off"),
    ("F8", "Hand gestures off, right away"),
    ("F11", "Full screen"),
)


def shortcuts(summon: str) -> tuple[tuple[str, str], ...]:
    return ((summon, "Show or hide Hexvert from anywhere"),) + _SHORTCUTS


class HelpOverlay(QWidget):
    WANT_W, WANT_H = 720, 610

    def __init__(self, parent=None, *, summon: str = "Alt+Shift+B", summon_note: str = "",
                 on_diagnostics: Optional[Callable[[], None]] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("HelpOverlay")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        _set_style(self, "QWidget#HelpOverlay { background: #020d18; border: 1px solid #00e5ff; border-radius: 8px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 14)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(self._text(f"HELP  ·  Hexvert {__version__}", "#ffffff", 12, True))
        top.addStretch()
        x = QPushButton("✕")
        x.setCursor(Qt.CursorShape.PointingHandCursor)
        x.setToolTip("Close")
        _set_style(x, "QPushButton { background: #031220; color: #e0f7fc; border: 1px solid #144460; "
                      "border-radius: 4px; padding: 5px 12px; } QPushButton:hover { border-color: #00e5ff; }")
        x.clicked.connect(self.hide)
        top.addWidget(x)
        lay.addLayout(top)

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(10)
        col.addWidget(self._text("Talk to Hexvert, or type. Things you can say:", "#00e5ff", 10, True))
        col.addWidget(self._table(SAY))
        col.addWidget(self._text(
            "Hexvert sends a message as soon as you ask for it. Code and other risky steps wait for your click.",
            "#ffaa00", 9))
        col.addWidget(self._text("Shortcuts", "#00e5ff", 10, True))
        col.addWidget(self._table(shortcuts(summon), keys=True))
        if summon_note:
            col.addWidget(self._text(summon_note, "#6ba3b8", 9))
        if on_diagnostics is not None:
            b = QPushButton("Something not working? Check Hexvert's systems")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(QFont("Segoe UI", 9))
            _set_style(b, "QPushButton { background: #031220; color: #e0f7fc; border: 1px solid #144460; "
                          "border-radius: 4px; padding: 6px 12px; } QPushButton:hover { border-color: #00e5ff; }")
            b.clicked.connect(lambda: (self.hide(), on_diagnostics()))
            col.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        col.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _set_style(scroll, "QScrollArea { background: transparent; border: none; }"
                           "QScrollBar:vertical { background: transparent; width: 8px; }"
                           "QScrollBar::handle:vertical { background: #144460; border-radius: 4px; min-height: 24px; }"
                           "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }")
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)

    @staticmethod
    def _text(text: str, color: str, size: int, bold: bool = False) -> QLabel:
        w = QLabel(text)
        w.setWordWrap(True)
        w.setFont(QFont("Segoe UI", size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
        _set_style(w, f"color: {color}; background: transparent;")
        return w

    @staticmethod
    def _table(rows, keys: bool = False) -> QLabel:
        def cell(a: str) -> str:
            t = html.escape(a)
            return f"<b>{t}</b>"
        body = "".join(
            f"<tr><td style='padding:3px 18px 3px 0; white-space:nowrap'>{cell(a)}</td>"
            f"<td style='padding:3px 0'>{html.escape(b)}</td></tr>" for a, b in rows)
        w = QLabel(f"<table>{body}</table>")
        w.setTextFormat(Qt.TextFormat.RichText)
        w.setWordWrap(True)
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        w.setFont(QFont("Segoe UI", 9))
        _set_style(w, "color: #e0f7fc; background: transparent;")
        return w

    def keyPressEvent(self, event) -> None:     # noqa: N802
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F1):
            self.hide()
            return
        super().keyPressEvent(event)


__all__ = ["HelpOverlay", "SAY", "shortcuts"]
