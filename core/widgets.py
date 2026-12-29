"""Small things the window is made of: the file drop area, the colour wheel, the footer line."""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.theme import C, DEFAULT_UI_COLOR, qcol

LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
CENTRE = Qt.AlignmentFlag.AlignCenter


def mono(size: int = 8, bold: bool = False) -> QFont:
    return QFont("Courier New", size, QFont.Weight.Bold if bold else QFont.Weight.Normal)


def _plain(size: int, bold: bool = False) -> QFont:
    return QFont("Segoe UI", size, QFont.Weight.Bold if bold else QFont.Weight.Normal)


class Drawn:
    """For a widget that draws itself in `draw(painter)`. Qt also asks while there is no surface yet."""

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if painter.isActive():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.draw(painter)
            painter.end()


class Hovered:
    """For a widget that looks different under the mouse: `_hovered` says whether it is there."""

    _hovered = False

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hovered = True
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hovered = False
        self.update()


class Painted(QWidget):
    """A widget that draws itself in `draw(painter, width, height)`, smoothly."""

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if painter.isActive():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.draw(painter, self.width(), self.height())
            painter.end()

    def draw(self, painter: QPainter, width: int, height: int) -> None:
        raise NotImplementedError


def _write(painter: QPainter, box: QRectF, words: str, font: QFont, colour: QColor, where=LEFT) -> None:
    painter.setFont(font)
    painter.setPen(colour)
    painter.drawText(box, where, words)


def _block(painter: QPainter, box: QRectF, fill: QColor, corner: float, edge=Qt.PenStyle.NoPen) -> None:
    painter.setPen(edge)
    painter.setBrush(fill)
    painter.drawRoundedRect(box, corner, corner)


class FooterBracket(Painted):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(160, 16)
        self.setStyleSheet("background: transparent;")

    def draw(self, painter, width, height):
        low, middle = height - 4, width / 2
        painter.setPen(QPen(qcol("#144460"), 1.5))
        corners = [QPointF(4, 2), QPointF(20, low), QPointF(width - 20, low), QPointF(width - 4, 2)]
        for start, end in zip(corners, corners[1:]):
            painter.drawLine(start, end)
        painter.setPen(QPen(qcol("#00e5ff"), 2.2))
        painter.drawLine(QPointF(middle - 26, low), QPointF(middle + 26, low))


# What a file is, by its ending: (picture, colour, endings). The first group is also what the file dialog offers.
_KINDS = (
    ("🖼", "#00d4ff", "jpg jpeg png gif webp bmp tiff svg ico"),
    ("🎬", "#ff6b00", "mp4 avi mov mkv wmv flv webm m4v"),
    ("🎵", "#cc44ff", "mp3 wav ogg m4a aac flac wma opus"),
    ("📄", "#ff4444", "pdf"),
    ("📝", "#4488ff", "doc docx"),
    ("📊", "#44bb44", "xls xlsx ods"),
    ("📊", "#ff6622", "ppt pptx"),
    ("💻", "#ffcc00", "py js ts jsx tsx html css java c cpp cs go rs rb php swift kt sh sql lua"),
    ("📦", "#ff8844", "zip rar tar gz 7z bz2 xz"),
    ("📃", "#aaaaaa", "txt md rst log"),
    ("🔧", "#88ddff", "csv tsv json xml"),
)
_LOOK = {ending: (picture, colour) for picture, colour, endings in _KINDS for ending in endings.split()}
_OFFERED = (
    ("All Files", "*"), ("Images", "jpg jpeg png gif webp bmp svg"), ("Documents", "pdf docx txt md pptx"),
    ("Data", "csv xlsx json xml"), ("Code", "py js ts html css java cpp go"), ("Audio", "mp3 wav ogg m4a aac flac"),
    ("Video", "mp4 avi mov mkv wmv webm"), ("Archives", "zip rar tar gz 7z"),
)


def look_of(path: Path) -> tuple[str, str]:
    """The picture and the colour for a kind of file."""
    return _LOOK.get(path.suffix.lower().lstrip("."), ("📎", "#888888"))


def size_in_words(size: float) -> str:
    if size < 1024:
        return f"{size:.0f} B"
    for unit in ("KB", "MB", "GB"):
        size /= 1024
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"


def _shorten(text: str, most: int, from_start: bool = False) -> str:
    if len(text) <= most:
        return text
    return "…" + text[1 - most:] if from_start else text[:most - 3] + "..."


class FileDropZone(Painted):
    """Drop a file here, or click to choose one. The cross on the right takes it away again."""

    file_selected = Signal(str)
    _CROSS = 34         # how much of the right side belongs to the cross

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(70)
        self._current_file: str | None = None
        self._hovering = self._drag_over = False
        self._dash_offset = 0.0
        # The dashes only move while the pointer is here; the rest of the time nothing is drawn.
        self._dashes = QTimer(self, interval=40)
        self._dashes.timeout.connect(self._move_dashes)

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self) -> None:
        self._current_file = None
        self.update()

    def _set_file(self, path: str) -> None:
        self._current_file = path
        self.update()
        self.file_selected.emit(path)

    def _browse(self) -> None:
        offered = ";;".join(f"{name} ({' '.join('*.' + e for e in endings.split())})" for name, endings in _OFFERED)
        path, _ = QFileDialog.getOpenFileName(self, "Select a file for Hexvert", str(Path.home()), offered.replace("*.*)", "*)", 1))
        if path:
            self._set_file(path)

    # ── pointer ──
    def _look(self, *, hovering: bool | None = None, dragging: bool | None = None) -> None:
        self._hovering = self._hovering if hovering is None else hovering
        self._drag_over = self._drag_over if dragging is None else dragging
        (self._dashes.start if self._hovering or self._drag_over else self._dashes.stop)()
        self.update()

    def _move_dashes(self) -> None:
        self._dash_offset = (self._dash_offset + 0.8) % 20
        self.update()

    def enterEvent(self, _event) -> None:
        self._look(hovering=True)

    def leaveEvent(self, _event) -> None:
        self._look(hovering=False)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._look(dragging=True)

    def dragLeaveEvent(self, _event) -> None:
        self._look(dragging=False)

    def dropEvent(self, event) -> None:
        self._look(dragging=False)
        dropped = [url.toLocalFile() for url in event.mimeData().urls()][:1]
        if dropped and Path(dropped[0]).is_file():
            self._set_file(dropped[0])

    def mousePressEvent(self, event) -> None:
        if self._current_file and event.position().x() > self.width() - self._CROSS:
            self.clear_file()
        elif event.button() == Qt.MouseButton.LeftButton:
            self._browse()

    # ── picture ──
    def draw(self, painter, width, height):
        box = QRectF(6, 6, width - 12, height - 12)
        if self._drag_over:
            fill, edge = "#001a24", qcol(C.PRI, 230)
        elif self._hovering:
            fill, edge = "#001218", qcol(C.BORDER_B, 200)
        else:
            fill, edge = C.PANEL, qcol(C.BORDER, 160)
        if self._current_file:
            edge = qcol(C.GREEN, 200)
        _block(painter, box, qcol(fill), 6)
        dashes = QPen(edge, 1.5, Qt.PenStyle.DashLine)
        dashes.setDashOffset(self._dash_offset)
        painter.setPen(dashes)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 6, 6)
        middle = height / 2
        if self._current_file:
            self._draw_file(painter, width, height, Path(self._current_file))
        elif self._drag_over:
            _write(painter, QRectF(0, middle - 22, width, 24), "⬇", self._emoji("Segoe UI"), qcol(C.PRI), CENTRE)
            _write(painter, QRectF(0, middle + 4, width, 14), "Release to load", _plain(8, True), qcol(C.PRI), CENTRE)
        else:
            self._draw_cloud(painter, width / 2, middle - 12)
            _write(painter, QRectF(0, middle + 1, width, 14), "Drop file here or click to browse", _plain(8, True),
                   qcol(C.WHITE if self._hovering else "#e0f7fc"), CENTRE)
            _write(painter, QRectF(0, middle + 15, width, 12), "Images • Audio • Video • Docs • Code", _plain(8), qcol(C.TEXT_MED), CENTRE)

    @staticmethod
    def _emoji(otherwise: str) -> QFont:
        return QFont("Segoe UI Emoji" if sys.platform == "win32" else otherwise, 16)

    def _draw_cloud(self, painter, x: float, y: float) -> None:
        """A cloud with an arrow going up into it."""
        painter.setPen(QPen(qcol(C.PRI if self._hovering else C.PRI_DIM), 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        left = QPointF(x - 9, y + 5)
        cloud = QPainterPath(left)
        for dx, dy, size, start, turn in ((-14, -2, 9, 210, -180), (-9, -8, 12, 160, -170), (1, -4, 10, 130, -170)):
            cloud.arcTo(QRectF(x + dx, y + dy, size, size), start, turn)
        cloud.lineTo(left)
        painter.drawPath(cloud)
        tip = QPointF(x, y - 2)
        for dx, dy in ((0, 5), (-3.5, 1.5), (3.5, 1.5)):
            painter.drawLine(QPointF(x + dx, y + dy), tip)

    def _draw_file(self, painter, width: int, height: int, path: Path) -> None:
        picture, colour = look_of(path)
        try:
            size = size_in_words(path.stat().st_size)
        except OSError:
            size = "no longer there"
        _write(painter, QRectF(10, 0, 50, height), picture, self._emoji("Arial"), qcol(colour), CENTRE)
        top, room = height * 0.12, width - 66 - 38
        for y, tall, words, font, tint in (
            (top, 16, _shorten(path.name, 34), mono(8, True), C.WHITE),
            (top + 16, 14, f"{path.suffix.upper().lstrip('.') or 'FILE'}  ·  {size}", mono(8), C.TEXT_DIM),
            (height * 0.18 + 34, 12, _shorten(str(path.parent), 42, from_start=True), mono(8), "#1e5c6a"),
        ):
            _write(painter, QRectF(66, y, room, tall), words, font, qcol(tint))
        _write(painter, QRectF(width - self._CROSS, 0, 28, height), "✕", mono(9, True), qcol(C.RED, 180), CENTRE)


class HueWheel(Painted):
    """Every hue in a ring. Turn the white knob; the disc in the middle shows the colour."""

    hue_picked = Signal(str)            # at every step of a drag
    hue_committed = Signal(str)         # when the knob is let go
    _BAND = 16

    def __init__(self, initial_hex: str = DEFAULT_UI_COLOR, parent=None):
        super().__init__(parent)
        self.setFixedSize(148, 148)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hue, self._drag = 0.53, False
        self.set_color(initial_hex)

    def color(self) -> str:
        return QColor.fromHsvF(self._hue, 1.0, 1.0).name()

    def set_color(self, hex_str: str) -> None:
        hue = QColor((hex_str or "").strip()).hsvHueF()
        if hue >= 0:                    # grey, black and white have none
            self._hue = hue
            self.update()

    def draw(self, painter, width, height):
        middle, radius = QPointF(width / 2, height / 2), width / 2 - self._BAND / 2 - 3
        colours = QConicalGradient(middle, 0)
        for step in range(19):
            colours.setColorAt(step / 18, QColor.fromHsvF(step % 18 / 18, 1.0, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(colours), self._BAND))
        painter.drawEllipse(middle, radius, radius)
        painter.setPen(qcol(C.BORDER_B))
        painter.setBrush(QColor(self.color()))
        painter.drawEllipse(middle, radius - 30, radius - 30)
        painter.setPen(QPen(QColor("#00060a"), 2))
        painter.setBrush(QColor("#ffffff"))
        angle = self._hue * math.tau
        painter.drawEllipse(middle + QPointF(math.cos(angle), -math.sin(angle)) * radius, 7.5, 7.5)

    def _turn_to(self, event) -> None:
        away = event.position() - QPointF(self.width() / 2, self.height() / 2)
        self._hue = math.atan2(-away.y(), away.x()) / math.tau % 1.0
        self.update()
        self.hue_picked.emit(self.color())

    def mousePressEvent(self, event) -> None:
        self._drag = True
        self._turn_to(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag:
            self._turn_to(event)

    def mouseReleaseEvent(self, _event) -> None:
        if self._drag:
            self._drag = False
            self.hue_committed.emit(self.color())


class CameraPage(QWidget):
    """What the camera sees, as large as it fits, with a line above to close it."""

    def __init__(self, close):
        super().__init__()
        self.setStyleSheet("background: #000308;")
        title = QLabel("◈  CAMERA FEED")
        title.setFont(mono(8, True))
        title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        leave = QPushButton("✕  CLOSE")
        leave.setFont(mono(8, True))
        leave.setCursor(Qt.CursorShape.PointingHandCursor)
        leave.setStyleSheet(f"QPushButton {{ color: {C.TEXT_DIM}; background: transparent; border: none; padding: 2px 6px; }}"
                            f"QPushButton:hover {{ color: {C.PRI}; }}")
        leave.clicked.connect(lambda: close())
        top = QHBoxLayout()
        top.setContentsMargins(8, 5, 8, 5)
        top.addWidget(title)
        top.addStretch()
        top.addWidget(leave)
        self._picture = QPixmap()
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        rows.addLayout(top)
        rows.addStretch(1)

    def show_picture(self, data: bytes) -> None:
        picture = QPixmap()
        if picture.loadFromData(data):
            self._picture = picture
            self.update()

    def clear(self) -> None:
        self._picture = QPixmap()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000308"))
        if not self._picture.isNull():
            room = self.rect().adjusted(0, self.layout().itemAt(0).geometry().bottom() + 6, 0, 0)
            size = self._picture.size().scaled(room.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(room.x() + (room.width() - size.width()) // 2, room.y() + (room.height() - size.height()) // 2,
                               size.width(), size.height(), self._picture)
        painter.end()
