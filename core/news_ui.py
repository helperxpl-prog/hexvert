"""Results that are read rather than heard: the panel under the eye, the cards beside it, and one item in full size."""
from __future__ import annotations

import re
import sys
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QTextEdit, QVBoxLayout, QWidget

from core.panels import button, words
from core.sound_cues import play_cue
from core.theme import C

_BULLET = re.compile(r"\n\s*(?:\d+[.)]|[-*•]|##+)\s+")
_TALL = QSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)


def split_items(text: str) -> list[str]:
    """One entry per list item; without a list, one per paragraph."""
    text = (text or "").strip()
    parts = [part.strip() for part in _BULLET.split(text)]
    if len(parts) == 1:
        parts = [part.strip() for part in text.split("\n\n")]
    return [part for part in parts if part]


def headline(item: str, number: int) -> str:
    lines = (line.strip(" #*-•") for line in item.splitlines())
    return next((line for line in lines if line), f"News #{number}")


def _css(back: str, text: str, edge: str, corner: int, hover: str, more: str = "") -> str:
    return (f"QPushButton {{ background: {back}; color: {text}; border: 1px solid {edge}; border-radius: {corner}px; {more} }}"
            f" QPushButton:hover {{ {hover} }}")


def _spaced(label: QLabel, more: str) -> QLabel:
    label.setStyleSheet(label.styleSheet() + more)
    return label


def _reader(font: QFont, css: str, handle: tuple[int, int, int]) -> QTextEdit:
    """Text to read. `handle` is how wide the scroll bar is, how round, and how short it may get."""
    wide, corner, short = handle
    box = QTextEdit()
    box.setReadOnly(True)
    box.setFont(font)
    box.setStyleSheet(f"QTextEdit {{ color: {C.TEXT}; border: 1px solid {C.BORDER}; {css} }}"
                      f"QScrollBar:vertical {{ background: {C.BG}; width: {wide}px; border: none; }}"
                      f"QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: {corner}px; min-height: {short}px; }}")
    return box


class NewsPanel(QWidget):
    """Under the eye: a title, one item at a time, and arrows to the others."""

    def __init__(self, turn, close, discard):
        super().__init__(objectName="ContentPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#ContentPanel {{ background: {C.PANEL}; border-top: 2px solid {C.PRI_DIM}; "
                           f"border-bottom: 1px solid {C.BORDER_B}; }}")
        self.title = _spaced(words("NEWS & BRIEFINGS", colour=C.PRI, bold=True), "letter-spacing: 1px;")
        self.page = words("[ 1 / 1 ]", colour=C.PRI, bold=True)
        self.shown_at = words("", colour=C.TEXT_DIM)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(words("◈", 10, C.PRI, bold=True))
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(self.page)
        top.addWidget(self.shown_at)

        def small(sign: str, red: str, pressed, tip: str, font: QFont | None = None) -> QPushButton:
            css = _css("transparent", C.TEXT_DIM, C.BORDER, 3, f"color: {C.RED}; border-color: {C.RED}; background: rgba({red}, 0.15);")
            made = button(sign, css, pressed, size=10, bold=True, height=22, width=22, tip=tip)
            if font:
                made.setFont(font)
            return made
        top.addWidget(small("🗑", "255, 23, 68", discard, "Discard & Clear Info (or Swipe Down)",
                            QFont("Segoe UI Emoji" if sys.platform == "win32" else "Segoe UI", 9)))
        top.addWidget(small("✕", "255, 51, 85", close, "Close News Panel (or Swipe Down)"))

        self.text = _reader(QFont("Courier New", 9), f"background: {C.DARK}; border-radius: 4px; padding: 6px 10px; "
                                                     f"selection-background-color: {C.PRI_GHO};", (6, 3, 16))
        self.text.setStyleSheet(self.text.styleSheet() + "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; border: none; }")
        self.text.setMinimumHeight(70)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        arrow = _css("rgba(0, 13, 20, 0.80)", C.PRI, C.BORDER, 4, f"color: {C.WHITE}; border-color: {C.PRI}; background: {C.PRI_GHO};")
        middle = QHBoxLayout()
        middle.setSpacing(6)
        middle.addWidget(_side("◀", 28, 12, arrow, lambda: turn(-1), "Previous News (or Swipe Right)"))
        middle.addWidget(self.text)
        middle.addWidget(_side("▶", 28, 12, arrow, lambda: turn(1), "Next News (or Swipe Left)"))

        rows = QVBoxLayout(self)
        rows.setContentsMargins(10, 6, 10, 8)
        rows.setSpacing(4)
        rows.addLayout(top)
        rows.addLayout(middle)
        self.hide()

    def show_item(self, item: str, number: int, count: int) -> None:
        self.page.setText(f"[ {number} / {count} ]")
        self.text.setPlainText(item)            # this also goes back to the top


def _side(sign: str, wide: int, size: int, css: str, pressed, tip: str = "") -> QPushButton:
    """A button as tall as the text beside it."""
    made = button(sign, css, pressed, size=size, bold=True, tip=tip)
    made.setMinimumHeight(0)
    made.setMaximumHeight(16777215)
    made.setFixedWidth(wide)
    made.setSizePolicy(_TALL)
    return made


class FullscreenNewsModal(QWidget):
    """One item over the whole window."""

    closed = Signal()
    prev_requested = Signal()
    next_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"FullscreenNewsModal {{ background: rgba(0, 8, 14, 0.96); border: 2px solid {C.PRI}; border-radius: 8px; }}")
        self._page = words("[ 1 / 1 ]", 9, C.ACC2, bold=True)
        close = _css("rgba(255, 51, 85, 0.15)", C.RED, C.RED, 4, f"background: {C.RED}; color: #ffffff;", "padding: 4px 10px;")
        leave = QPushButton("✕  CLOSE (ESC)")
        leave.setFont(QFont("Courier New", 9, QFont.Weight.Bold))
        leave.setCursor(Qt.CursorShape.PointingHandCursor)
        leave.setStyleSheet(close)
        leave.clicked.connect(self.hide_modal)
        top = QHBoxLayout()
        top.addWidget(words("◈", 12, C.PRI, bold=True))
        top.addWidget(_spaced(words("Hexvert INTELLIGENCE ARCHIVE — FULLSCREEN INTEL", 9, C.PRI, bold=True), "letter-spacing: 2px;"))
        top.addStretch()
        top.addWidget(self._page)
        top.addSpacing(10)
        top.addWidget(leave)

        self._title = _spaced(words("", colour=C.WHITE, wrap=True), "padding: 4px 0;")
        self._title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        self._text = _reader(QFont("Segoe UI", 11), "background: rgba(0, 10, 18, 0.80); border-radius: 6px; padding: 14px 18px;", (8, 4, 24))
        arrow = _css("rgba(0, 19, 30, 0.85)", C.PRI, C.BORDER_B, 5, f"background: {C.PRI_GHO}; color: {C.WHITE}; border-color: {C.PRI};")
        middle = QHBoxLayout()
        middle.setSpacing(10)
        middle.addWidget(_side("◀\n\nP\nR\nE\nV", 38, 9, arrow, self.prev_requested.emit))
        middle.addWidget(self._text)
        middle.addWidget(_side("▶\n\nN\nE\nX\nT", 38, 9, arrow, self.next_requested.emit))

        rows = QVBoxLayout(self)
        rows.setContentsMargins(18, 14, 18, 14)
        rows.setSpacing(10)
        rows.addLayout(top)
        rows.addWidget(self._title)
        rows.addLayout(middle)
        self.hide()

    def show_article(self, title: str, body: str, index: int = 1, total: int = 1) -> None:
        self._page.setText(f"[ {index} / {total} ]")
        self._title.setText(title)
        self._text.setPlainText(body)
        self.show()
        self.raise_()

    def hide_modal(self) -> None:
        self.hide()
        self.closed.emit()


class NewsDeck:
    """Mixed into the main window: the items, which one is shown, and the three places that show them."""

    _items: list[str] = []
    _item = 0

    def _build_news(self) -> NewsPanel:
        self._content_panel = NewsPanel(self._turn_news, self._close_content_panel, self._trash_content_panel)
        return self._content_panel

    def _build_full_news(self) -> None:
        self._fullscreen_news_modal = FullscreenNewsModal(self.centralWidget())
        self._fullscreen_news_modal.prev_requested.connect(lambda: self._turn_full_news(-1))
        self._fullscreen_news_modal.next_requested.connect(lambda: self._turn_full_news(1))
        self.hud.on_card_open_fullscreen = self._open_fullscreen_news
        self._news_cmd_sig.connect(lambda what, index: self.close_all_news() if what == "close" else self.open_news_fullscreen(index))

    # ── new results ──
    def _show_content(self, title: str, text: str, from_card: bool = False) -> None:
        """Show something new. In the chat it leaves a card, and a click on that card brings it back."""
        play_cue("hud_open")
        items = split_items(text)
        self._items, self._item = items or ["No news items received."], 0
        self._content_panel.shown_at.setText(time.strftime("%H:%M:%S"))
        self._reveal(title)
        self._show_item()
        self.hud.set_floating_news([{"title": headline(item, number), "body": item} for number, item in enumerate(self._items[:6], 1)])
        if items and not from_card:
            self._log.add_card(title.title() if title.isupper() else title, items[0],
                               lambda: self._show_content(title, text, from_card=True))

    def _reveal(self, title: str) -> None:
        panel, first = self._content_panel, not self._content_panel.isVisible()
        panel.title.setText(title.upper()[:48])
        panel.show()
        panel.raise_()
        if first:                       # leave the eye most of the room
            self._center_split.setSizes([max(120, self._center_split.height() - 230), 230])

    def _show_item(self) -> None:
        if self._items:
            self._content_panel.show_item(self._items[self._item], self._item + 1, len(self._items))
        else:
            self._content_panel.show_item("", 0, 0)

    def _turn_news(self, step: int) -> bool:
        if len(self._items) < 2:
            return False
        self._item = (self._item + step) % len(self._items)
        self._show_item()
        play_cue("hud_open")
        self.hud.show_gesture_feedback(f"◈ NEWS [{self._item + 1}/{len(self._items)}] {'▶' if step > 0 else '◀'}")
        return True

    def _on_floating_card_clicked(self, card: dict) -> None:
        title = card.get("title", "NEWS")
        self._reveal(title)
        self._content_panel.text.setPlainText(card.get("body", ""))
        self.hud.show_gesture_feedback(f"◈ OPENED: {title[:18]} ↗")

    # ── in full size ──
    def _show_full(self, title: str, body: str, index: int) -> None:
        self._fullscreen_news_modal.setGeometry(self.centralWidget().rect().adjusted(12, 12, -12, -12))
        self._fullscreen_news_modal.show_article(title, body, index + 1, max(1, len(self._items)))

    def _open_fullscreen_news(self, card: dict) -> None:
        title, body = card.get("title", "INTELLIGENCE BRIEFING"), card.get("body", "")
        self._item = next((number for number, item in enumerate(self._items) if title.lower() in item.lower()), 0)
        self._show_full(title, body, self._item)

    def open_news_fullscreen(self, index: int = 0) -> bool:
        if not self._items:
            return False
        self._item = max(0, min(len(self._items) - 1, index))
        title = headline(self._items[self._item], self._item + 1)
        self._show_full(title, self._items[self._item], self._item)
        play_cue("protocol_switch")
        self.hud.show_gesture_feedback(f"◈ FULLSCREEN: {title[:16]} 📂")
        return True

    def _turn_full_news(self, step: int) -> None:
        if len(self._items) > 1:
            self._item = (self._item + step) % len(self._items)
            self._show_item()
            self._show_full(headline(self._items[self._item], self._item + 1), self._items[self._item], self._item)
            play_cue("protocol_switch")

    # ── away again ──
    def _close_content_panel(self) -> None:
        self._content_panel.hide()
        self.hud.show_gesture_feedback("◈ NEWS CLOSED ✕")

    def _trash_content_panel(self) -> None:
        self._content_panel.hide()
        self._items, self._item = [], 0
        self._show_item()
        self._clear_cards("◈ INFO DISCARDED 🗑️")

    def close_all_news(self) -> None:
        self._content_panel.hide()
        self._fullscreen_news_modal.hide_modal()
        self._clear_cards("◈ ALL NEWS CLOSED ✕")

    def _clear_cards(self, said: str) -> None:
        self.hud.floating_news = []
        play_cue("hud_open")
        self.hud.show_gesture_feedback(said)
