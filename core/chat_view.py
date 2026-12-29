"""
core/chat_view.py — The conversation: bubbles, code blocks, result cards.

Takes the same calls as the old activity log (`append_log("SYS: …")`,
`start_stream`/`append_stream_chunk`/`end_stream`), so the rest of the app does
not need to know how a line is drawn. All of those are safe from any thread.
"""
from __future__ import annotations

import re
import time
from typing import Callable, Optional

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont, QTextDocument, QTextOption
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QTextBrowser, QVBoxLayout, QWidget,
)

MAX_ITEMS = 200          # older bubbles leave the screen; history keeps them
_NOTE_LINES = 5          # status lines gathered into one block

# Names an answer can be signed with; the second half is from before version 1.2.
_UNIT_NAMES = ("hexvert", "prism", "kiln", "quill", "dart", "tempo", "anvil", "loom",
               "bt", "bt-7274", "vanguard", "ion", "scorch", "northstar", "ronin", "tone", "legion", "monarch")
_STATUS = {"sys": "note", "err": "error", "error": "error", "wrn": "warn",
           "warn": "warn", "net": "warn", "sys alert": "warn", "file": "file"}

# Turns a stylesheet written in the default colours into the active theme.
# ui.py replaces it; on its own the module shows the default cyan.
tint: Callable[[str], str] = lambda css: css

SUGGESTIONS = ("What can you do?", "What's on my screen?", "Remind me in 10 minutes to stretch")


def classify(line: str, ai_name: str = "hexvert") -> tuple[str, str, str]:
    """(kind, speaker, text) for one log line. Kind is you/ai/file/error/warn/note."""
    head, sep, rest = line.partition(":")
    key = head.strip().lower()
    if sep and len(key) <= 40:
        if key == "you":
            return "you", "You", rest.strip()
        if key in _STATUS:
            return _STATUS[key], "", rest.strip()
        if key == ai_name.lower() or key in _UNIT_NAMES:
            return "ai", head.strip(), rest.strip()
    return "note", "", line.strip()


def split_code(text: str) -> list[tuple[bool, str]]:
    """Split Markdown into (is_code, text) parts at ``` fences."""
    parts: list[tuple[bool, str]] = []
    pos = 0
    for m in re.finditer(r"^[ \t]*```[^\n`]*\n(.*?)(?:\n[ \t]*```[ \t]*$|\Z)", text, re.S | re.M):
        before = text[pos:m.start()].strip("\n")
        if before.strip():
            parts.append((False, before))
        parts.append((True, m.group(1)))
        pos = m.end()
    tail = text[pos:].strip("\n")
    if tail.strip() or not parts:
        parts.append((False, tail))
    return parts


def _set_style(w: QWidget, css: str) -> None:
    """Style a widget now, and leave the default-colour version for theme changes."""
    w.setProperty("_hexvert_orig_ss", css)
    themed = tint(css)
    w.setProperty("_hexvert_last_ss", themed)
    w.setStyleSheet(themed)


def _later(ms: int, fn: Callable[[], None]) -> None:
    """Run soon, unless the widget it concerns is gone by then."""
    def run() -> None:
        try:
            fn()
        except RuntimeError:
            pass
    QTimer.singleShot(ms, run)


class _Body(QTextBrowser):
    """Selectable text exactly as tall as it needs to be."""

    def __init__(self, text: str, *, mono: bool = False, markdown: bool = False,
                 color: str = "#e0f7fc", size: int = 9) -> None:
        super().__init__()
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if mono else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        font = QFont("Courier New" if mono else "Segoe UI", size)
        if mono:
            font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.document().setDefaultFont(font)
        self.document().setDocumentMargin(2)
        self.setWordWrapMode(QTextOption.WrapMode.NoWrap if mono
                             else QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        _set_style(self, f"QTextBrowser {{ background: transparent; border: none; color: {color}; "
                         "selection-background-color: #144460; }"
                         "QScrollBar:horizontal { background: #01070e; height: 7px; border: none; }"
                         "QScrollBar::handle:horizontal { background: #144460; border-radius: 3px; min-width: 24px; }"
                         "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }")
        self.set_text(text, markdown)

    def loadResource(self, kind, url):      # noqa: N802 — never fetch what a reply links to
        return None

    def _open_link(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)

    def set_text(self, text: str, markdown: bool = False) -> None:
        if markdown:
            self.document().setMarkdown(
                text, QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                | QTextDocument.MarkdownFeature.MarkdownNoHTML)
        else:
            self.setPlainText(text)
        self.fit()

    def add_text(self, chunk: str) -> None:
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        cur.insertText(chunk)
        self.fit()

    def fit(self) -> None:
        doc = self.document()
        if self.wordWrapMode() != QTextOption.WrapMode.NoWrap:
            doc.setTextWidth(max(40, self.viewport().width()))
        h = int(doc.size().height()) + 2
        if self.wordWrapMode() == QTextOption.WrapMode.NoWrap and doc.idealWidth() > self.viewport().width():
            h += 9
        if h != self.height():
            self.setFixedHeight(h)

    def resizeEvent(self, event) -> None:   # noqa: N802
        super().resizeEvent(event)
        self.fit()

    def wheelEvent(self, event) -> None:    # noqa: N802 — let the conversation scroll
        event.ignore()


class _CopyButton(QPushButton):
    def __init__(self, get_text: Callable[[], str], label: str = "Copy") -> None:
        super().__init__(label)
        self._label = label
        self._get = get_text
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(QFont("Segoe UI", 8))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName("Copy this text")
        _set_style(self, "QPushButton { background: transparent; color: #6ba3b8; border: none; padding: 0 3px; }"
                         "QPushButton:hover, QPushButton:focus { color: #00e5ff; }")
        self.clicked.connect(self._copy)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self._get())
        self.setText("Copied")
        _later(1200, lambda: self.setText(self._label))


class _Bubble(QFrame):
    def __init__(self, kind: str, name: str, text: str, when: str, *, streaming: bool = False) -> None:
        super().__init__()
        self.kind, self.name, self.raw = kind, name, text
        self.setObjectName("Bubble")
        bg, line, head = {
            "you": ("#031220", "#144460", "#6ba3b8"),
            "error": ("rgba(255, 23, 68, 0.10)", "rgba(255, 23, 68, 0.55)", "#ff6b81"),
            "warn": ("rgba(255, 170, 0, 0.08)", "rgba(255, 170, 0, 0.45)", "#ffaa00"),
        }.get(kind, ("#041522", "#10344c", "#00e5ff"))
        edge = "border-left: 2px solid #00e5ff; " if kind == "ai" else ""
        _set_style(self, f"QFrame#Bubble {{ background: {bg}; border: 1px solid {line}; {edge}"
                         "border-radius: 7px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 5, 7, 6)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        who = QLabel(name)
        who.setTextFormat(Qt.TextFormat.PlainText)
        who.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        _set_style(who, f"color: {head}; background: transparent; border: none;")
        top.addWidget(who)
        at = QLabel(when)
        at.setFont(QFont("Segoe UI", 8))
        _set_style(at, "color: #6ba3b8; background: transparent; border: none;")
        top.addWidget(at)
        top.addStretch()
        top.addWidget(_CopyButton(lambda: self.raw))
        lay.addLayout(top)
        self._parts = QVBoxLayout()
        self._parts.setSpacing(5)
        lay.addLayout(self._parts)
        self._live: Optional[_Body] = None
        if streaming:
            self._live = _Body(text)
            self._parts.addWidget(self._live)
        else:
            self._render()

    def add_chunk(self, chunk: str) -> None:
        self.raw += chunk
        if self._live is not None:
            self._live.add_text(chunk)

    def finish(self) -> None:
        if self._live is not None:
            self._parts.removeWidget(self._live)
            self._live.hide()
            self._live.deleteLater()
            self._live = None
            self.raw = self.raw.strip()
            self._render()

    def _render(self) -> None:
        if self.kind != "ai":
            self._parts.addWidget(_Body(self.raw))
            return
        for is_code, part in split_code(self.raw):
            if not is_code:
                self._parts.addWidget(_Body(part, markdown=True))
                continue
            box = QFrame()
            box.setObjectName("Code")
            _set_style(box, "QFrame#Code { background: #01070e; border: 1px solid #10344c; border-radius: 5px; }")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(7, 3, 5, 5)
            bl.setSpacing(0)
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(_CopyButton(lambda t=part: t, "Copy code"))
            bl.addLayout(row)
            bl.addWidget(_Body(part, mono=True))
            self._parts.addWidget(box)


class _Notes(QFrame):
    """A few quiet status lines."""

    def __init__(self) -> None:
        super().__init__()
        self.kind, self.lines = "note", []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        self._body = _Body("", color="#6ba3b8", size=8)
        lay.addWidget(self._body)

    @property
    def raw(self) -> str:
        return "\n".join(self.lines)

    def add(self, text: str) -> None:
        self.lines.append(text)
        self._body.set_text(self.raw)


class _Card(QFrame):
    """A result: title, first lines, and buttons."""

    def __init__(self, title: str, text: str, on_open: Optional[Callable[[], None]],
                 open_label: str) -> None:
        super().__init__()
        self.kind, self.raw = "card", (f"{title}\n\n{text}" if text else title)
        self.setObjectName("Card")
        _set_style(self, "QFrame#Card { background: #031220; border: 1px solid #009bb3; border-radius: 7px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 8, 7)
        lay.setSpacing(3)
        t = _Body(title)
        f = t.font()
        f.setBold(True)
        t.setFont(f)
        t.document().setDefaultFont(f)
        lay.addWidget(t)
        if text:
            short = " ".join(text.split())
            lay.addWidget(_Body(short[:220] + ("…" if len(short) > 220 else ""), color="#6ba3b8", size=8))
        row = QHBoxLayout()
        if on_open is not None:
            b = QPushButton(open_label)
            b.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            _set_style(b, "QPushButton { background: rgba(0, 229, 255, 0.12); color: #00e5ff; "
                          "border: 1px solid #144460; border-radius: 4px; padding: 2px 10px; }"
                          "QPushButton:hover { border-color: #00e5ff; }")
            b.clicked.connect(lambda: on_open())
            row.addWidget(b)
        row.addStretch()
        if text:
            row.addWidget(_CopyButton(lambda: self.raw))
        lay.addLayout(row)


class ChatView(QScrollArea):
    """The conversation column."""

    message_added = pyqtSignal(str, str, str)    # role ("you"/"ai"), name, text
    suggestion = pyqtSignal(str)
    _sig = pyqtSignal(str)
    _clear_sig = pyqtSignal()
    _card_sig = pyqtSignal(str, str, object, str)
    _stream_start_sig = pyqtSignal(str, int)
    _stream_chunk_sig = pyqtSignal(str, int)
    _stream_end_sig = pyqtSignal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._ai_name_lc = "hexvert"
        self._stream_seq = 0
        self._active_stream_id = 0
        self._stream: Optional[_Bubble] = None
        self._show_notes = True
        self._items: list[QWidget] = []
        self._stick = True               # follow new messages unless scrolled up

        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _set_style(self, "QScrollArea { background: #01070e; border: 1px solid #10344c; border-radius: 4px; }"
                         "QScrollBar:vertical { background: #01070e; width: 8px; border: none; }"
                         "QScrollBar::handle:vertical { background: #144460; border-radius: 4px; min-height: 24px; }"
                         "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }")
        host = QWidget()
        host.setObjectName("ChatHost")
        _set_style(host, "QWidget#ChatHost { background: #01070e; }")
        self._lay = QVBoxLayout(host)
        self._lay.setContentsMargins(7, 7, 7, 7)
        self._lay.setSpacing(7)
        self._empty = self._build_empty()
        self._lay.addWidget(self._empty)
        self._lay.addStretch()
        self.setWidget(host)

        self._sig.connect(self._on_line)
        self._clear_sig.connect(self._on_clear)
        self._card_sig.connect(self._on_card)
        self._stream_start_sig.connect(self._on_stream_start)
        self._stream_chunk_sig.connect(self._on_stream_chunk)
        self._stream_end_sig.connect(self._on_stream_end)
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(lambda _lo, hi: bar.setValue(hi) if self._stick else None)
        bar.valueChanged.connect(self._on_scrolled)
        bar.setSingleStep(24)

    # ── called from anywhere ─────────────────────────────────────────────────

    def append_log(self, text: str) -> None:
        self._sig.emit(str(text))

    def add_card(self, title: str, text: str = "", on_open: Optional[Callable[[], None]] = None,
                 open_label: str = "Open") -> None:
        self._card_sig.emit(str(title), str(text or ""), on_open, open_label)

    def clear(self) -> None:
        self._clear_sig.emit()

    clear_log = clear

    def start_stream(self, prefix: str = "Hexvert: ", stream_id: Optional[int] = None) -> int:
        if stream_id is None:
            self._stream_seq += 1
            sid = self._stream_seq
        else:
            sid = int(stream_id)
            self._stream_seq = max(self._stream_seq, sid)
        self._stream_start_sig.emit(prefix, sid)
        return sid

    def append_stream_chunk(self, chunk: str, stream_id: Optional[int] = None) -> None:
        if chunk:
            self._stream_chunk_sig.emit(chunk, self._stream_seq if stream_id is None else int(stream_id))

    def end_stream(self, stream_id: Optional[int] = None) -> None:
        self._stream_end_sig.emit(self._stream_seq if stream_id is None else int(stream_id))

    # ── GUI thread ───────────────────────────────────────────────────────────

    def set_notes_visible(self, on: bool) -> None:
        """Routine status lines; warnings and errors always stay."""
        self._show_notes = bool(on)
        for w in self._items:
            if w.kind == "note":
                w.setVisible(self._show_notes)

    def toPlainText(self) -> str:           # noqa: N802 — same name as the old log
        return "\n".join(w.raw for w in self._items)

    def _build_empty(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 10, 4, 4)
        lay.setSpacing(7)
        t = QLabel("Talk, or type below. You could try:")
        t.setWordWrap(True)
        t.setFont(QFont("Segoe UI", 9))
        _set_style(t, "color: #6ba3b8; background: transparent;")
        lay.addWidget(t)
        for s in SUGGESTIONS:
            b = QPushButton(s)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(QFont("Segoe UI", 9))
            _set_style(b, "QPushButton { background: #031220; color: #e0f7fc; border: 1px solid #144460; "
                          "border-radius: 6px; padding: 6px 9px; text-align: left; }"
                          "QPushButton:hover { border-color: #00e5ff; color: #00e5ff; }")
            b.clicked.connect(lambda _=False, x=s: self.suggestion.emit(x))
            lay.addWidget(b)
        return w

    def _on_scrolled(self, value: int) -> None:
        self._stick = value >= self.verticalScrollBar().maximum() - 30

    def _add(self, w: QWidget) -> None:
        if w.kind in ("you", "ai", "card"):
            self._empty.hide()
        if w.kind == "you":
            self._stick = True           # your own message always comes into view
        self._items.append(w)
        self._lay.insertWidget(self._lay.count() - 1, w)
        while len(self._items) > MAX_ITEMS:
            old = self._items.pop(0)
            if old is self._stream:
                self._stream = None
            self._lay.removeWidget(old)
            old.hide()
            old.deleteLater()

    def _on_line(self, line: str) -> None:
        kind, name, text = classify(line, self._ai_name_lc)
        if not text:
            return
        if kind == "note":
            last = self._items[-1] if self._items else None
            if not isinstance(last, _Notes) or len(last.lines) >= _NOTE_LINES:
                last = _Notes()
                last.setVisible(self._show_notes)
                self._add(last)
                last.setVisible(self._show_notes)
            last.add(text)
            return
        if kind == "file":
            self._add(_Card(text, "", None, ""))
            return
        name = name or ("Problem" if kind == "error" else "Notice")
        self._add(_Bubble(kind, name, text, time.strftime("%H:%M")))
        if kind in ("you", "ai"):
            self.message_added.emit(kind, name, text)

    def show_messages(self, messages, find: str = "") -> None:
        """Replace the contents with a saved conversation (history window)."""
        self._on_clear()
        self._empty.hide()
        first = None
        for m in messages[-MAX_ITEMS:]:
            b = _Bubble(m.role, m.name, m.text, m.at.strftime("%H:%M"))
            self._stick = False
            self._items.append(b)
            self._lay.insertWidget(self._lay.count() - 1, b)
            if first is None and find and find.lower() in m.text.lower():
                first = b
        if first is not None:
            _later(60, lambda: self.ensureWidgetVisible(first, 0, 60))

    def _on_card(self, title: str, text: str, on_open, open_label: str) -> None:
        self._add(_Card(title, text, on_open, open_label))

    def _on_clear(self) -> None:
        self._stream = None
        for w in self._items:
            self._lay.removeWidget(w)
            w.hide()
            w.deleteLater()
        self._items.clear()
        self._empty.show()

    def _finish_stream(self) -> None:
        b, self._stream = self._stream, None
        if b is None:
            return
        b.finish()
        if b.raw:
            self.message_added.emit("ai", b.name, b.raw)
        else:                            # nothing was said: leave no empty bubble
            self._items.remove(b)
            self._lay.removeWidget(b)
            b.hide()
            b.deleteLater()

    def _on_stream_start(self, prefix: str, stream_id: int) -> None:
        if stream_id < self._active_stream_id:
            return                       # superseded by a newer reply
        self._finish_stream()
        self._active_stream_id = stream_id
        name = prefix.strip().rstrip(":").strip() or "Hexvert"
        self._stream = _Bubble("ai", name, "", time.strftime("%H:%M"), streaming=True)
        self._add(self._stream)

    def _on_stream_chunk(self, chunk: str, stream_id: int) -> None:
        if self._stream is not None and stream_id == self._active_stream_id:
            self._stream.add_chunk(chunk)

    def _on_stream_end(self, stream_id: int) -> None:
        if stream_id == self._active_stream_id:
            self._finish_stream()


__all__ = ["ChatView", "classify", "split_code"]
