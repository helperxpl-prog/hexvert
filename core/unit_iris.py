"""What makes the round eyes different from each other up close: the iris, the collar around it, the pupil and the way it shuts.

Drawn by `core/unit_optics.py`. Lines of one kind go out in one call, so an eye stays cheap to draw.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QPainterPath, QPen, QPolygonF, QRadialGradient

NONE = Qt.PenStyle.NoPen
ROUND = Qt.PenCapStyle.RoundCap


def see_through(color: str, alpha: float) -> QColor:
    c = QColor(color)
    c.setAlpha(int(max(0, min(255, alpha))))
    return c


def _at(cx: float, cy: float, radius: float, degrees: float) -> QPointF:
    a = math.radians(degrees)
    return QPointF(cx + math.cos(a) * radius, cy + math.sin(a) * radius)


def _spokes(cx: float, cy: float, inner: float, outer: float, angles) -> list[QLineF]:
    return [QLineF(_at(cx, cy, inner, a), _at(cx, cy, outer, a)) for a in angles]


def _regular(cx: float, cy: float, radius: float, corners: int, turn: float) -> QPolygonF:
    return QPolygonF([_at(cx, cy, radius, turn + i * 360.0 / corners) for i in range(corners)])


def _strand(cx: float, cy: float, middle: float, swing: float, waves: int, shift: float) -> QPolygonF:
    """A closed thread that swings in and out around a circle."""
    return QPolygonF([_at(cx, cy, middle + swing * math.cos(math.radians(waves * a + shift)), a) for a in range(0, 364, 4)])


def opening(style: str, cx: float, cy: float, r: float, is_open: float) -> QPainterPath:
    """The part of the lens that is not covered while the eye shuts."""
    whole, gap = QPainterPath(), QPainterPath()
    whole.addEllipse(QPointF(cx, cy), r, r)
    if is_open > 0.99:
        return whole
    if style == "hexagon":                                  # a hexagon that turns as it closes
        gap.addPolygon(_regular(cx, cy, r * 1.2 * is_open, 6, (1.0 - is_open) * 60.0))
        gap.closeSubpath()
    elif style == "ember":                                  # furnace doors, from the sides
        gap.addRect(QRectF(cx - r * is_open, cy - r, r * 2 * is_open, r * 2))
    elif style == "bastion":                                # heavy shields, from above and below
        gap.addRect(QRectF(cx - r, cy - r * is_open, r * 2, r * 2 * is_open))
    elif style == "compass":                                # an eyelid
        gap.addEllipse(QPointF(cx, cy), r * 1.15, r * 1.15 * is_open)
    else:
        gap.addEllipse(QPointF(cx, cy), r * is_open, r * is_open)
    return whole.intersected(gap)


def paint_collar(p, style: str, cx: float, cy: float, r: float, *, main: str, second: str, dim: float, amp: float, now: float,
                 thinking: bool) -> None:
    """The ring between the lens (radius r) and its bezel (1.56 r)."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    box = QRectF(cx - r * 1.28, cy - r * 1.28, r * 2.56, r * 2.56)
    if style == "hexagon":              # six cells, lit one after the other while it thinks
        lit = int(now * 7) % 6 if thinking else -1
        for i in range(6):
            strong = 210 if i == lit else 52 + 130 * amp
            p.setPen(QPen(see_through(main, strong * dim), r * 0.17, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(box, int((i * 60 + 5) * 16), 50 * 16)
        p.setPen(QPen(see_through("#FFFFFF", 90 * dim), 1.0))
        p.drawLines(_spokes(cx, cy, r * 1.19, r * 1.37, range(0, 360, 60)))
    elif style == "ember":              # vents, the heat runs around them
        for i in range(20):
            heat = 0.5 + 0.5 * math.sin(now * (4.0 if thinking else 1.6) + i * 0.628)
            p.setPen(QPen(see_through(second if heat > 0.6 else main, (45 + 135 * heat + 75 * amp) * dim), r * 0.07, Qt.PenStyle.SolidLine, ROUND))
            p.drawLine(_spokes(cx, cy, r * 1.19, r * (1.33 + 0.07 * heat), (i * 18 + 9,))[0])
    elif style == "compass":            # an engraved scale with four nibs that point inwards
        p.setPen(QPen(see_through(second, 80 * dim), 0.9))
        p.drawLines(_spokes(cx, cy, r * 1.37, r * 1.45, range(0, 360, 6)))
        p.setPen(NONE)
        reach = 1.13 + 0.05 * math.sin(now * 1.3) - 0.05 * amp
        for i in range(4):
            a = 45 + i * 90
            left, right = _at(cx, cy, r * 1.31, a - 7), _at(cx, cy, r * 1.31, a + 7)
            tip, back = _at(cx, cy, r * reach, a), _at(cx, cy, r * 1.37, a)
            p.setBrush(QBrush(see_through(second, 215 * dim)))
            p.drawPolygon(QPolygonF([tip, left, back]))
            p.setBrush(QBrush(see_through(main, 215 * dim)))
            p.drawPolygon(QPolygonF([tip, right, back]))
    elif style == "bastion":            # four plates held by bolts
        for i in range(4):
            p.setPen(QPen(see_through(second if i % 2 else main, (70 + 110 * amp) * dim), r * 0.22, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(box, int((i * 90 + 9) * 16), 72 * 16)
        p.setPen(QPen(see_through("#000000", 200), 1.0))
        p.setBrush(QBrush(see_through(second, 235 * dim)))
        for a in range(0, 360, 90):
            p.drawEllipse(_at(cx, cy, r * 1.28, a), r * 0.055, r * 0.055)
    elif style == "orbit":              # two threads woven around the lens
        for color, shift in ((main, 0.0), (second, 180.0)):
            p.setPen(QPen(see_through(color, (165 + 80 * amp) * dim), 1.6))
            p.drawPolyline(_strand(cx, cy, r * 1.28, r * (0.09 + 0.04 * amp), 12, shift + now * (90 if thinking else 24)))


def paint_iris(p, style: str, cx: float, cy: float, r: float, *, main: str, second: str, light: str, is_open: float, amp: float,
               now: float, turn: float) -> None:
    """The pattern in the glass, between the pupil and the edge."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    if style == "hexagon":              # cut facets
        p.setPen(NONE)
        inner, outer = r * 0.40, r * 0.98
        for i in range(6):
            a = i * 60 + turn * 0.25
            corners = _at(cx, cy, inner, a), _at(cx, cy, inner, a + 60), _at(cx, cy, outer, a + 30), _at(cx, cy, outer, a - 30)
            p.setBrush(QBrush(see_through(light, (58 if i % 2 else 26) * is_open)))
            p.drawPolygon(QPolygonF([corners[0], corners[1], corners[2]]))
            p.setBrush(QBrush(see_through("#000000", (70 if i % 2 else 36) * is_open)))
            p.drawPolygon(QPolygonF([corners[0], corners[2], corners[3]]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(see_through(light, 170 * is_open), 1.1))
        p.drawPolygon(_regular(cx, cy, inner, 6, turn * 0.25))
    elif style == "ember":              # flames that lick outwards
        for color, first, strong in ((main, 0, 165), (second, 1, 190)):
            p.setPen(QPen(see_through(color, strong * is_open), r * 0.022, Qt.PenStyle.SolidLine, ROUND))
            p.drawLines([_spokes(cx, cy, r * 0.42, r * (0.68 + 0.14 * math.sin(now * 2.7 + i * 2.4) + 0.12 * amp), (i * 9 + turn * 0.1,))[0]
                         for i in range(first, 40, 2)])
    elif style == "compass":            # fine engraved lines
        p.setPen(QPen(see_through(light, 105 * is_open), 0.9))
        p.drawLines(_spokes(cx, cy, r * 0.42, r * 0.90, [i * 10 + turn * 0.2 for i in range(36)]))
        p.setPen(QPen(see_through(light, 70 * is_open), 0.8))
        p.drawLines(_spokes(cx, cy, r * 0.62, r * 0.90, [i * 10 + 5 + turn * 0.2 for i in range(36)]))
    elif style == "bastion":            # overlapping steel blades
        for i in range(8):
            a = i * 45 + turn * 0.2
            blade = QPolygonF([_at(cx, cy, r * 0.42, a), _at(cx, cy, r * 0.42, a + 45), _at(cx, cy, r, a + 88), _at(cx, cy, r, a + 43)])
            p.setPen(QPen(see_through("#000000", 150 * is_open), 1.2))
            p.setBrush(QBrush(see_through(light if i % 2 else "#000000", (34 if i % 2 else 62) * is_open)))
            p.drawPolygon(blade)
    elif style == "orbit":              # a woven rosette
        for color, shift in ((second, 0.0), (light, 120.0), (second, 240.0)):
            p.setPen(QPen(see_through(color, 150 * is_open), 1.1))
            p.drawPolyline(_strand(cx, cy, r * 0.66, r * (0.20 + 0.05 * amp), 8, shift + turn * 0.6))


def pupil(style: str, cx: float, cy: float, r: float, turn: float) -> QPainterPath:
    path = QPainterPath()
    if style == "hexagon":
        path.addPolygon(_regular(cx, cy, r * 1.12, 6, turn * 0.25))
        path.closeSubpath()
    elif style == "ember":              # upright and pointed, like a cat's
        path.moveTo(cx, cy - r * 2.5)
        path.quadTo(cx + r * 1.7, cy, cx, cy + r * 2.5)
        path.quadTo(cx - r * 1.7, cy, cx, cy - r * 2.5)
    elif style == "bastion":
        path.addPolygon(_regular(cx, cy, r * 1.12, 8, 22.5))
        path.closeSubpath()
    else:
        path.addEllipse(QPointF(cx, cy), r, r)
    return path


def _dots() -> list[tuple[float, float, float, float]]:
    """The field the scanner sweeps over: x, y, distance and direction of every point, for a radius of 1."""
    found, gap = [], 0.115
    for row in range(-8, 9):
        for column in range(-9, 10):
            x, y = (column + (row % 2) * 0.5) * gap, row * gap * 0.866
            far = math.hypot(x, y)
            if 0.44 < far < 0.90:
                found.append((x, y, far, math.degrees(math.atan2(y, x)) % 360.0))
    return found


_FIELD = _dots()
_ECHOES = ((318.0, 0.70), (62.0, 0.62), (197.0, 0.76))         # direction and distance of what it finds


def paint_scanner(p, cx: float, cy: float, r: float, *, main: str, second: str, ground: str, is_open: float, dim: float, amp: float,
                  gx: float, gy: float, now: float, thinking: bool) -> None:
    """Tempo's whole eye. The beam turns clockwise; while it thinks there are two, and in standby none."""
    beams = 2 if thinking else 1
    lead = (now * 100.0) % 360.0
    apart = 360.0 / beams

    def swept(angle: float) -> float:
        """1 where the beam is, down to 0 just ahead of it."""
        return (1.0 - ((lead - angle) % apart) / apart) * is_open

    # The light behind the beam
    p.setPen(NONE)
    for i in range(beams if is_open > 0.02 else 0):         # only the lit part is filled, the rest would cost time for nothing
        light = QConicalGradient(cx, cy, -lead - i * apart)
        light.setColorAt(0.0, see_through(main, 170 * is_open))
        light.setColorAt(0.10, see_through(main, 80 * is_open))
        light.setColorAt(0.36, see_through(main, 0))
        p.setBrush(QBrush(light))
        p.drawPie(QRectF(cx - r * 0.94, cy - r * 0.94, r * 1.88, r * 1.88), int((-lead - i * apart) * 16), 130 * 16)

    # The field of points: bright where the beam has just been
    groups: list[list[QPointF]] = [[] for _ in range(5)]
    for x, y, far, angle in _FIELD:
        groups[min(4, int(swept(angle) ** 2.2 * 5))].append(QPointF(cx + x * r, cy + y * r))
    for level, points in enumerate(groups):
        if points:
            p.setPen(QPen(see_through(second if level > 2 else main, (55 + 48 * level) * dim), r * (0.012 + 0.0035 * level), Qt.PenStyle.SolidLine, ROUND))
            p.drawPoints(points)

    # The rim: bars like a sound picture, which jump as the beam passes them
    bars: list[list[QLineF]] = [[] for _ in range(4)]
    for i in range(72):
        angle = i * 5.0
        lit = swept(angle) ** 3
        beat = 0.5 + 0.5 * math.sin(i * 1.7 + now * 5.0) * math.sin(i * 0.61 - now * 2.3)
        long = 0.035 + (0.13 * lit + 0.03 * beat + 0.20 * amp * beat) * is_open
        bars[min(3, int((lit + amp * beat * 0.5) * 4))].append(_spokes(cx, cy, r * 0.99, r * (0.99 + long), (angle,))[0])
    for level, lines in enumerate(bars):
        if lines:
            p.setPen(QPen(see_through(second if level > 1 else main, (105 + 50 * level) * dim), r * 0.017, Qt.PenStyle.SolidLine, ROUND))
            p.drawLines(lines)

    # The edge of the beam
    p.setPen(QPen(see_through("#FFFFFF", 215 * is_open), r * 0.014, Qt.PenStyle.SolidLine, ROUND))
    p.drawLines(_spokes(cx, cy, r * 0.42, r * 0.95, [lead + i * apart for i in range(beams)]))

    # What it finds flares up and spreads
    for angle, far in _ECHOES:
        fresh = swept(angle)
        at, size = _at(cx, cy, r * far, angle), r * 0.034
        p.setPen(NONE)
        p.setBrush(QBrush(see_through("#FFFFFF" if fresh > 0.8 else second, 255 * fresh ** 1.6 * dim)))
        p.drawPolygon(_regular(at.x(), at.y(), size, 4, 0.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(see_through(second, 200 * fresh ** 3 * dim), 1.3))
        p.drawPolygon(_regular(at.x(), at.y(), size * (1.6 + 2.6 * (1.0 - fresh)), 4, 0.0))

    # The beacon: large and white, with a thin dark gap and two blades that circle it
    x, y = cx + gx * r * 0.008, cy + gy * r * 0.008
    pulse = 1.0 + 0.035 * math.sin(now * 2.6) + 0.16 * amp
    core = r * 0.25 * pulse
    glow = QRadialGradient(x, y, r * 0.62 * pulse)
    glow.setColorAt(0.0, see_through(second, 235 * is_open))
    glow.setColorAt(0.42, see_through(main, 150 * is_open))
    glow.setColorAt(1.0, see_through(main, 0))
    p.setPen(NONE)
    p.setBrush(QBrush(glow))
    p.drawEllipse(QPointF(x, y), r * 0.62 * pulse, r * 0.62 * pulse)
    p.setBrush(QBrush(QColor(ground)))
    p.drawEllipse(QPointF(x, y), r * 0.345, r * 0.345)
    wide = r * 0.345
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(see_through(second, 235 * dim), r * 0.030, Qt.PenStyle.SolidLine, ROUND))
    for half in (0, 180):
        p.drawArc(QRectF(x - wide, y - wide, wide * 2, wide * 2), int((half - lead * 0.5 + 30) * 16), int((70 + 50 * is_open) * 16))
    lid = max(0.05, is_open)                            # it shuts to a line
    p.setPen(NONE)
    ball = QRadialGradient(x, y, core * 1.12)
    ball.setColorAt(0.0, QColor("#FFFFFF"))
    ball.setColorAt(0.66, QColor("#FFFFFF"))
    ball.setColorAt(0.86, QColor(second))
    ball.setColorAt(1.0, see_through(main, 0))
    p.setOpacity(p.opacity() * (0.45 + 0.55 * is_open))
    p.setBrush(QBrush(ball))
    p.drawEllipse(QPointF(x, y), core * 1.12, core * 1.12 * lid)
