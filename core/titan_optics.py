"""
core/titan_optics.py — Unique Vector SVG & PyQt6 Optical Sensor Renderers
for all 8 Titanfall 2 Titan Chassis.

Guarantees:
  - Identical 1:1 square container geometry (`viewBox="0 0 120 120"` / square
    widget sizing) so switching Titans NEVER shifts surrounding UI panels.
  - Pure crisp vector geometry — zero raster assets, perfect at any DPI/Wayland scale.
  - Full 6-state machine: IDLE, LISTENING, THINKING, SPEAKING, BACKGROUND_TASK, ALERT.
  - Heavy animation timer pauses automatically when hidden/minimized.
  - Import-safe in headless environments without PyQt6.
"""
from __future__ import annotations

import math
from typing import Optional

from core.titan_modes import OpticState, TITAN_LOADOUTS, get_titan

try:
    from PyQt6.QtCore import QRectF, QSize, Qt, QTimer
    from PyQt6.QtGui import QColor, QPainter, QPen
    from PyQt6.QtWidgets import QWidget

    _QT_OK = True
except Exception:
    _QT_OK = False
    QWidget = object  # type: ignore[assignment,misc]

_ALERT_AMBER = "#F59E0B"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = (hex_color or "#38BDF8").strip().lstrip("#")
    if len(h) != 6:
        return (56, 189, 248)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _blend_qcolor(hex_a: str, hex_b: str, t: float, alpha: int = 255):
    t = max(0.0, min(1.0, float(t)))
    ar, ag, ab = _hex_to_rgb(hex_a)
    br, bg, bb = _hex_to_rgb(hex_b)
    return QColor(
        int(ar + (br - ar) * t),
        int(ag + (bg - ag) * t),
        int(ab + (bb - ab) * t),
        max(0, min(255, int(alpha))),
    )


def _with_alpha(hex_color: str, alpha: int):
    r, g, b = _hex_to_rgb(hex_color)
    return QColor(r, g, b, max(0, min(255, int(alpha))))


def _effective_accent(titan_id: str, state: OpticState) -> tuple[str, str]:
    ch = get_titan(titan_id)
    if state == OpticState.ALERT:
        return _ALERT_AMBER, "#EF4444"
    return ch.palette.primary, ch.palette.secondary


def paint_titan_backdrop(p, titan_id: str, width: float, height: float, phase: float = 0.0) -> None:
    """Paint a distinct, subtle per-Titan geometric watermark/grid (zero hardcoded blue)."""
    if not _QT_OK:
        return
    ch = get_titan(titan_id)
    pri = ch.palette.primary
    sec = ch.palette.secondary
    bg = QColor(ch.palette.bg)
    p.fillRect(QRectF(0, 0, width, height), bg)

    cx, cy = width / 2.0, height * 0.43
    min_dim = min(width, height)
    style = ch.optic_style

    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    if style == "thermal_shutter":
        # Scorch: industrial thermal diamond lattice & furnace heat bands
        step = 36.0
        p.setPen(QPen(_with_alpha(pri, 20), 1.0))
        x = -height
        while x < width + height:
            p.drawLine(int(x), 0, int(x + height * 0.6), int(height))
            p.drawLine(int(x), int(height), int(x + height * 0.6), 0)
            x += step
        p.setPen(QPen(_with_alpha(sec, 24), 1.2, Qt.PenStyle.DashLine))
        for rr in (min_dim * 0.34, min_dim * 0.48):
            p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))
    elif style == "hex_laser":
        # Ion: crisp precision hex-grid optics backdrop
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QPolygonF
        p.setPen(QPen(_with_alpha(pri, 22), 1.0))
        hr = 28.0
        dx = hr * 1.5
        dy = hr * math.sqrt(3.0)
        cols = int(width / dx) + 2
        rows = int(height / dy) + 2
        for c in range(cols):
            for rw in range(rows):
                hx = c * dx
                hy = rw * dy + (dy / 2.0 if c % 2 else 0.0)
                if math.hypot(hx - cx, hy - cy) < min_dim * 0.56:
                    pts = [
                        QPointF(hx + math.cos(math.radians(a)) * (hr * 0.92),
                                hy + math.sin(math.radians(a)) * (hr * 0.92))
                        for a in range(0, 360, 60)
                    ]
                    p.drawPolygon(QPolygonF(pts))
    elif style == "sniper_reticle":
        # Northstar: aerial elevation grid + rangefinder compass lines
        p.setPen(QPen(_with_alpha(pri, 18), 1.0))
        for gx in range(0, int(width), 48):
            p.drawLine(gx, 0, gx, int(height))
        for gy in range(0, int(height), 48):
            p.drawLine(0, gy, int(width), gy)
        p.setPen(QPen(_with_alpha(sec, 26), 1.0, Qt.PenStyle.DotLine))
        p.drawLine(0, int(cy), int(width), int(cy))
        p.drawLine(int(cx), 0, int(cx), int(height))
    elif style == "phase_visor":
        # Ronin: sleek diagonal katana/phase slash grid (zero circles!)
        p.setPen(QPen(_with_alpha(pri, 22), 1.1))
        for off in range(-int(height), int(width + height), 34):
            p.drawLine(off, 0, off - int(height * 0.45), int(height))
        p.setPen(QPen(_with_alpha(sec, 18), 1.0))
        p.drawLine(0, int(cy), int(width), int(cy - 18))
    elif style == "sonar_ring":
        # Tone: concentric range-finding radar rings
        p.setPen(QPen(_with_alpha(pri, 24), 1.0))
        for k in range(1, 6):
            rr = min_dim * 0.11 * k
            p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))
        p.setPen(QPen(_with_alpha(sec, 16), 1.0))
        p.drawLine(0, int(cy), int(width), int(cy))
        p.drawLine(int(cx), 0, int(cx), int(height))
    elif style == "gun_shield":
        # Legion: heavy armored horizontal bunker plates & vertical struts
        p.setPen(QPen(_with_alpha(pri, 18), 1.2))
        for gy in range(0, int(height), 28):
            p.drawLine(0, gy, int(width), gy)
        p.setPen(QPen(_with_alpha(sec, 20), 2.0))
        p.drawLine(int(cx - min_dim * 0.44), 0, int(cx - min_dim * 0.44), int(height))
        p.drawLine(int(cx + min_dim * 0.44), 0, int(cx + min_dim * 0.44), int(height))
    elif style == "upgrade_core":
        # Monarch: subtle orbital triangular upgrade-node lattice
        p.setPen(QPen(_with_alpha(pri, 20), 1.0))
        for k in range(1, 4):
            rr = min_dim * 0.18 * k
            p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))
        for deg in (30, 150, 270):
            rad = math.radians(deg + phase * 4.0)
            p.setPen(QPen(_with_alpha(sec, 26), 1.2, Qt.PenStyle.DashLine))
            p.drawLine(int(cx), int(cy), int(cx + math.cos(rad) * min_dim * 0.55), int(cy + math.sin(rad) * min_dim * 0.55))
    else:
        # Vanguard: tactical blueprint square grid + subtle reticle
        p.setPen(QPen(_with_alpha(pri, 16), 1.0))
        for gx in range(0, int(width), 40):
            p.drawLine(gx, 0, gx, int(height))
        for gy in range(0, int(height), 40):
            p.drawLine(0, gy, int(width), gy)
    p.restore()


def paint_titan_emblem(p, rect, titan_id: str) -> None:
    """Paint a themed geometric crest/emblem in the active Titan's primary/secondary colors."""
    if not _QT_OK:
        return
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QBrush, QLinearGradient, QPolygonF

    ch = get_titan(titan_id)
    pri = ch.palette.primary
    sec = ch.palette.secondary
    style = ch.optic_style
    ox, oy = rect.x(), rect.y()
    sx = rect.width() / 256.0
    sy = rect.height() / 256.0

    def poly(pts):
        return QPolygonF([QPointF(ox + x * sx, oy + y * sy) for x, y in pts])

    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)

    g_main = QLinearGradient(ox + 28 * sx, oy + 26 * sy, ox + 228 * sx, oy + 220 * sy)
    g_main.setColorAt(0.0, _blend_qcolor(pri, "#FFFFFF", 0.55))
    g_main.setColorAt(0.45, QColor(pri))
    g_main.setColorAt(1.0, _blend_qcolor(pri, "#000000", 0.35))

    g_sec = QLinearGradient(ox + 60 * sx, oy + 80 * sy, ox + 196 * sx, oy + 216 * sy)
    g_sec.setColorAt(0.0, _blend_qcolor(sec, "#FFFFFF", 0.4))
    g_sec.setColorAt(1.0, QColor(sec))

    if style == "thermal_shutter":
        # Scorch: heavy flame-shield hexagon crest
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(128, 18), (226, 74), (226, 182), (128, 238), (30, 182), (30, 74)]))
        p.setBrush(QBrush(QColor(ch.palette.bg)))
        p.drawPolygon(poly([(128, 48), (196, 88), (196, 168), (128, 208), (60, 168), (60, 88)]))
        p.setBrush(QBrush(g_sec))
        p.drawPolygon(poly([(128, 66), (170, 152), (144, 152), (128, 120), (112, 152), (86, 152)]))
        p.drawPolygon(poly([(128, 164), (156, 180), (128, 198), (100, 180)]))
    elif style == "hex_laser":
        # Ion: triangular laser-prism crest
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(128, 22), (232, 208), (24, 208)]))
        p.setBrush(QBrush(QColor(ch.palette.bg)))
        p.drawPolygon(poly([(128, 68), (188, 178), (68, 178)]))
        p.setBrush(QBrush(g_sec))
        p.drawEllipse(QRectF(ox + 100 * sx, oy + 118 * sy, 56 * sx, 56 * sy))
    elif style == "phase_visor":
        # Ronin: twin crossed diamond phase blades
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(34, 212), (196, 36), (224, 44), (62, 220)]))
        p.setBrush(QBrush(g_sec))
        p.drawPolygon(poly([(128, 70), (174, 128), (128, 186), (82, 128)]))
    elif style == "sniper_reticle":
        # Northstar: winged flight/overwatch chevron
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(128, 30), (236, 134), (198, 148), (128, 86), (58, 148), (20, 134)]))
        p.setBrush(QBrush(g_sec))
        p.drawPolygon(poly([(128, 112), (176, 188), (128, 168), (80, 188)]))
    elif style == "sonar_ring":
        # Tone: concentric tracker diamond + pulse bar
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(pri), max(2.0, 14.0 * sx)))
        p.drawEllipse(QRectF(ox + 40 * sx, oy + 40 * sy, 176 * sx, 176 * sy))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g_sec))
        p.drawPolygon(poly([(128, 72), (184, 128), (128, 184), (72, 128)]))
    elif style == "gun_shield":
        # Legion: broad armored gun-shield emblem
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(36, 40), (220, 40), (236, 140), (128, 226), (20, 140)]))
        p.setBrush(QBrush(QColor(ch.palette.bg)))
        p.drawPolygon(poly([(64, 68), (192, 68), (202, 134), (128, 194), (54, 134)]))
        p.setBrush(QBrush(g_sec))
        p.drawRect(QRectF(ox + 92 * sx, oy + 96 * sy, 72 * sx, 56 * sy))
    elif style == "upgrade_core":
        # Monarch: triple-tier crown chevron
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(128, 24), (228, 212), (196, 212), (128, 86), (60, 212), (28, 212)]))
        p.setBrush(QBrush(g_sec))
        p.drawPolygon(poly([(128, 114), (166, 192), (128, 170), (90, 192)]))
        p.drawEllipse(QRectF(ox + 112 * sx, oy + 52 * sy, 32 * sx, 32 * sy))
    else:
        # Vanguard: SRS geometric triangle-chevron crest in active Titan colors
        p.setBrush(QBrush(_with_alpha(pri, 200)))
        p.drawPolygon(poly([(108, 34), (10, 218), (16, 218), (114, 34)]))
        p.drawPolygon(poly([(148, 34), (246, 218), (240, 218), (142, 34)]))
        p.setBrush(QBrush(g_main))
        p.drawPolygon(poly([(118, 24), (125, 24), (125, 84), (53, 218), (24, 218)]))
        p.drawPolygon(poly([(138, 24), (131, 24), (131, 84), (203, 218), (232, 218)]))
        p.setBrush(QBrush(g_sec))
        p.drawPolygon(poly([(73, 196), (116, 196), (105, 218), (61, 218)]))
        p.drawPolygon(poly([(183, 196), (140, 196), (151, 218), (195, 218)]))
        p.setBrush(QBrush(_blend_qcolor(pri, "#FFFFFF", 0.72)))
        p.drawPolygon(poly([(128, 100), (172, 182), (150, 182), (128, 140), (106, 182), (84, 182)]))
        p.setBrush(QBrush(QColor(255, 255, 255, 240)))
        p.drawPolygon(poly([(128, 156), (141, 182), (115, 182)]))
        p.drawPolygon(poly([(128, 192), (138, 207), (128, 218), (118, 207)]))

    p.restore()


def _draw_tick_dial(
    p,
    cx: float,
    cy: float,
    radius: float,
    *,
    count: int,
    rot_deg: float,
    color_hex: str,
    dim: float,
    cardinal_every: int = 18,
    major_every: int = 6,
    cardinal_len: float = 13.0,
    major_len: float = 8.0,
    minor_len: float = 5.0,
    cardinal_w: float = 3.0,
    major_w: float = 1.8,
    minor_w: float = 1.0,
) -> None:
    from PyQt6.QtCore import QPointF
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_with_alpha(color_hex, int(220 * dim)), 1.4))
    p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
    step = 360.0 / max(1, count)
    for ti in range(count):
        rad = math.radians(ti * step + rot_deg)
        if cardinal_every and ti % cardinal_every == 0:
            ln, wd, al = cardinal_len, cardinal_w, int(255 * dim)
            cap = Qt.PenCapStyle.RoundCap
        elif major_every and ti % major_every == 0:
            ln, wd, al = major_len, major_w, int(200 * dim)
            cap = Qt.PenCapStyle.FlatCap
        else:
            ln, wd, al = minor_len, minor_w, int(145 * dim)
            cap = Qt.PenCapStyle.FlatCap
        p.setPen(QPen(_with_alpha(color_hex, al), wd, Qt.PenStyle.SolidLine, cap))
        p.drawLine(
            QPointF(cx + math.cos(rad) * (radius - ln), cy + math.sin(rad) * (radius - ln)),
            QPointF(cx + math.cos(rad) * radius, cy + math.sin(rad) * radius),
        )


def _draw_lens_flare(p, fx: float, fy: float, fw: float, fh: float, hex_col: str, alpha: int = 185) -> None:
    from PyQt6.QtGui import QBrush, QLinearGradient
    gf = QLinearGradient(fx - fw, fy, fx + fw, fy)
    gf.setColorAt(0.0, _with_alpha(hex_col, 0))
    gf.setColorAt(0.32, _with_alpha(hex_col, int(alpha * 0.42)))
    gf.setColorAt(0.50, QColor(255, 255, 255, max(0, min(255, alpha))))
    gf.setColorAt(0.68, _with_alpha(hex_col, int(alpha * 0.42)))
    gf.setColorAt(1.0, _with_alpha(hex_col, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(gf))
    p.drawEllipse(QRectF(fx - fw, fy - fh / 2.0, fw * 2.0, fh))


def _draw_cardinal_crosshairs(p, cx: float, cy: float, dist: float, hex_col: str, dim: float, size: float = 5.5) -> None:
    from PyQt6.QtCore import QPointF
    p.setPen(QPen(_with_alpha(hex_col, int(245 * dim)), 1.5))
    for ang in (0, 90, 180, 270):
        rad = math.radians(ang)
        px = cx + math.cos(rad) * dist
        py = cy + math.sin(rad) * dist
        p.drawLine(QPointF(px - size, py), QPointF(px + size, py))
        p.drawLine(QPointF(px, py - size), QPointF(px, py + size))


def _draw_vanguard_grade_lens(
    p,
    cx: float,
    cy: float,
    r_shutter: float,
    *,
    pri_hex: str,
    sec_hex: str,
    bg_hex: str,
    eye_open: float,
    speech_amp: float,
    servo_ang: float,
    gx: float,
    gy: float,
    now: float,
    prism_count: int = 6,
    prism_hex: str = "",
    pupil_dark: str = "#020A14",
    is_think: bool = False,
    draw_vertical_slit: bool = False,
) -> None:
    """Multi-layer glass optical barrel matching BT-7274 Vanguard's exact visual fidelity."""
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QBrush, QPainterPath, QRadialGradient

    ret_dim = 0.42 + 0.58 * max(0.0, min(1.0, eye_open))
    breath = 0.036 * math.sin(now * 2.1)
    p_col = prism_hex or _blend_qcolor(pri_hex, "#FFFFFF", 0.58).name()
    dark_mid = _blend_qcolor(pri_hex, "#000000", 0.52)
    dark_edge = _blend_qcolor(pri_hex, "#000000", 0.78)
    tint_hi = _blend_qcolor(pri_hex, "#FFFFFF", 0.76)

    # Outer recessed aperture well bezel
    r_bezel = r_shutter * 1.56
    p.setPen(QPen(_with_alpha(pri_hex, int(215 * ret_dim)), 1.8))
    p.setBrush(QBrush(_blend_qcolor(bg_hex, "#000000", 0.55)))
    p.drawEllipse(QRectF(cx - r_bezel, cy - r_bezel, r_bezel * 2, r_bezel * 2))

    # Recessed sphere housing gradient
    g_house = QRadialGradient(cx - 8, cy - 8, r_shutter)
    g_house.setColorAt(0.0, _blend_qcolor(pri_hex, bg_hex, 0.80))
    g_house.setColorAt(0.7, _blend_qcolor(bg_hex, "#000000", 0.45))
    g_house.setColorAt(1.0, QColor("#02050A"))
    p.setBrush(QBrush(g_house))
    p.setPen(QPen(_with_alpha(pri_hex, int(155 * ret_dim)), 1.5))
    p.drawEllipse(QRectF(cx - r_shutter, cy - r_shutter, r_shutter * 2, r_shutter * 2))

    if eye_open <= 0.02:
        return

    clip = QPainterPath()
    clip.addEllipse(QRectF(cx - r_shutter, cy - r_shutter, r_shutter * 2, r_shutter * 2))
    p.save()
    p.setClipPath(clip)

    # Deep multi-stop optical glass iris
    r_lens = r_shutter * (1.0 + (speech_amp * 0.22 + breath) * 0.35)
    g_lens = QRadialGradient(cx, cy, r_lens)
    w_bloom = min(0.36, 0.14 + speech_amp * 0.12)
    g_lens.setColorAt(0.00, QColor("#FFFFFF"))
    g_lens.setColorAt(w_bloom, tint_hi)
    g_lens.setColorAt(0.36, QColor(pri_hex))
    g_lens.setColorAt(0.66, dark_mid)
    g_lens.setColorAt(0.90, dark_edge)
    g_lens.setColorAt(1.00, QColor(pupil_dark))
    p.setBrush(QBrush(g_lens))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(cx - r_lens, cy - r_lens, r_lens * 2, r_lens * 2))

    # Inner retainer neon ring
    r_inner_neon = r_shutter * 0.62 * (1.0 + speech_amp * 0.10 + breath * 0.35)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_with_alpha(pri_hex, int(min(255, 205 * eye_open + speech_amp * 50))), 1.5))
    p.drawEllipse(QRectF(cx - r_inner_neon, cy - r_inner_neon, r_inner_neon * 2, r_inner_neon * 2))

    # Acoustic resonance wavefront rings inside lens when speaking
    if speech_amp > 0.02 and eye_open > 0.10:
        for wi in range(3):
            wp = (now * 2.8 + wi * 0.33) % 1.0
            wr = r_shutter * 0.16 + wp * (r_inner_neon - r_shutter * 0.16)
            wa = int(min(255, (1.0 - wp) * speech_amp * 210 * eye_open))
            if wa > 5:
                p.setPen(QPen(_with_alpha(pri_hex, wa), 1.4))
                p.drawEllipse(QRectF(cx + gx - wr, cy + gy - wr, wr * 2, wr * 2))

    # Laser collimator ring + rotating micro-prism ticks
    r_collim = r_shutter * 0.38
    p.setPen(QPen(_with_alpha(p_col, int(185 * eye_open)), 1.2))
    p.drawEllipse(QRectF(cx - r_collim, cy - r_collim, r_collim * 2, r_collim * 2))
    if prism_count > 0:
        ang_step = 360.0 / prism_count
        for pi in range(prism_count):
            pa = math.radians(pi * ang_step - servo_ang * 0.6)
            p.setPen(QPen(_with_alpha(p_col, int(175 * eye_open)), 1.35))
            p.drawLine(
                QPointF(cx + math.cos(pa) * (r_collim - 4.0), cy + math.sin(pa) * (r_collim - 4.0)),
                QPointF(cx + math.cos(pa) * (r_collim + 4.0), cy + math.sin(pa) * (r_collim + 4.0)),
            )

    # Dark recessed pupil ring + blazing diode hotspot (or vertical furnace slit for Scorch)
    r_pup = r_shutter * (0.16 + 0.08 * eye_open)
    p.setPen(QPen(_blend_qcolor(pri_hex, "#000000", 0.72), 1.3))
    p.setBrush(QBrush(QColor(pupil_dark)))
    p.drawEllipse(QRectF(cx - r_pup, cy - r_pup, r_pup * 2, r_pup * 2))

    if draw_vertical_slit:
        from PyQt6.QtGui import QLinearGradient
        sw = r_shutter * 0.14
        sh = r_shutter * 0.50
        gs = QLinearGradient(cx + gx - sw, cy, cx + gx + sw, cy)
        gs.setColorAt(0.0, _with_alpha(sec_hex, 0))
        gs.setColorAt(0.35, QColor(sec_hex))
        gs.setColorAt(0.50, QColor("#FFFBEB"))
        gs.setColorAt(0.65, QColor(sec_hex))
        gs.setColorAt(1.0, _with_alpha(sec_hex, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(gs))
        p.drawRoundedRect(QRectF(cx + gx - sw, cy + gy - sh / 2.0, sw * 2, sh), 4, 4)
    else:
        r_diode = r_shutter * (0.13 + 0.04 * eye_open) * (1.0 + speech_amp * 0.75)
        gd = QRadialGradient(cx + gx, cy + gy, r_diode)
        gd.setColorAt(0.0, QColor("#FFFFFF"))
        gd.setColorAt(0.55, tint_hi)
        gd.setColorAt(1.0, _with_alpha(pri_hex, 0))
        p.setBrush(QBrush(gd))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx + gx - r_diode, cy + gy - r_diode, r_diode * 2, r_diode * 2))

    # Signature horizontal anamorphic lens flare
    _draw_lens_flare(
        p,
        cx + gx,
        cy + gy,
        r_shutter * (1.42 + speech_amp * 1.15),
        max(2.6, 3.8 + speech_amp * 6.0),
        pri_hex,
        int(min(255, (125 + speech_amp * 125) * eye_open)),
    )

    # Thinking scanner arc
    if is_think:
        scan_ang = (now * 280.0) % 360.0
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, 230), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(cx - r_shutter * 0.96, cy - r_shutter * 0.96, r_shutter * 1.92, r_shutter * 1.92), int(scan_ang * 16), int(50 * 16))

    # Twin curved specular glass glints (gives real convex glass depth!)
    shimmer = math.sin(now * 3.0) * 4.0
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, int(235 * eye_open)), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(cx - r_inner_neon, cy - r_inner_neon, r_inner_neon * 2, r_inner_neon * 2), int((105 + shimmer) * 16), int(54 * 16))
    p.setPen(QPen(_with_alpha(pri_hex, int(145 * eye_open)), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(QRectF(cx - r_shutter * 0.82, cy - r_shutter * 0.82, r_shutter * 1.64, r_shutter * 1.64), int(290 * 16), int(36 * 16))
    p.restore()

    # Crisp retaining bezel ring
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(_with_alpha(pri_hex, int(235 * ret_dim)), 1.9))
    p.drawEllipse(QRectF(cx - r_shutter, cy - r_shutter, r_shutter * 2, r_shutter * 2))


def paint_titan_optic(
    p,
    titan_id: str,
    cx: float,
    cy: float,
    r: float,
    *,
    state: str = "IDLE",
    eye_open: float = 1.0,
    speech_amp: float = 0.0,
    servo_ang: float = 0.0,
    gaze_x: float = 0.0,
    gaze_y: float = 0.0,
    now: float = 0.0,
    upgrade_tier: int = 1,
    sleeping: bool = False,
) -> None:
    """Paint the central non-Vanguard Titan optics at full BT-7274 Vanguard HUD fidelity."""
    if not _QT_OK:
        return
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QBrush, QFont, QLinearGradient, QPainterPath, QPolygonF, QRadialGradient

    ch = get_titan(titan_id)
    style = ch.optic_style
    st = str(state or "IDLE").upper()
    is_alert = (st == "ALERT")
    is_think = st in ("THINKING", "PROCESSING", "BACKGROUND_TASK")
    pri_hex = _ALERT_AMBER if is_alert else ch.palette.primary
    sec_hex = "#EF4444" if is_alert else ch.palette.secondary
    bg_hex = ch.palette.bg
    border_hex = ch.palette.border
    ret_dim = 0.42 + 0.58 * max(0.0, min(1.0, eye_open))
    breath = 0.65 + 0.35 * math.sin(now * 2.1)
    amp = max(0.0, min(1.0, float(speech_amp)))
    gx = gaze_x * eye_open
    gy = gaze_y * eye_open
    dial_rot = servo_ang * (0.30 if not sleeping else 0.08)

    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    if style == "hex_laser":
        # ── ION (ATLAS-01): Razor Hexagonal Precision Shroud + Splitter Capacitor HUD Bars + Glass Laser Barrel ──
        _draw_cardinal_crosshairs(p, cx, cy, r * 1.15, pri_hex, ret_dim)

        # Outer 6-segment beveled hexagonal arc shroud (transparent HUD rings, NO chunky solid slab!)
        hex_outer = [
            QPointF(cx + math.cos(math.radians(a)) * r * 1.02, cy + math.sin(math.radians(a)) * r * 1.02)
            for a in (0, 60, 120, 180, 240, 300)
        ]
        p.setPen(QPen(_with_alpha(pri_hex, int(230 * ret_dim)), 2.2))
        for i in range(6):
            a, b = hex_outer[i], hex_outer[(i + 1) % 6]
            # Draw corner segments leaving crisp technical gap in middle of each edge
            p.drawLine(a, QPointF(a.x() * 0.68 + b.x() * 0.32, a.y() * 0.68 + b.y() * 0.32))
            p.drawLine(QPointF(a.x() * 0.32 + b.x() * 0.68, a.y() * 0.32 + b.y() * 0.68), b)

        # Inner fine hexagonal guide frame + faint rotated hex
        for scale, rot, alpha, wd in ((0.91, 0.0, 105, 1.0), (0.86, 30.0, 80, 1.0)):
            hp = QPolygonF([
                QPointF(cx + math.cos(math.radians(a + rot + dial_rot * 0.15)) * r * scale,
                        cy + math.sin(math.radians(a + rot + dial_rot * 0.15)) * r * scale)
                for a in (0, 60, 120, 180, 240, 300)
            ])
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_with_alpha(pri_hex, int(alpha * ret_dim)), wd))
            p.drawPolygon(hp)

        # Precision 72-tick Atlas dial & inner dashed ring
        _draw_tick_dial(p, cx, cy, r * 0.80, count=72, rot_deg=dial_rot, color_hex=pri_hex, dim=ret_dim, cardinal_every=12)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex if is_alert else pri_hex, int(155 * ret_dim)), 1.2, Qt.PenStyle.DashLine))
        p.drawEllipse(QRectF(cx - r * 0.65, cy - r * 0.65, r * 1.30, r * 1.30))

        # Subtle corner Splitter-Rifle triangular lock pips at 60° vertices
        for a_deg in (30, 150, 270):
            rad = math.radians(a_deg)
            tx = cx + math.cos(rad) * r * 0.90
            ty = cy + math.sin(rad) * r * 0.90
            p.setBrush(QBrush(_with_alpha(sec_hex if is_alert else pri_hex, int(190 * ret_dim))))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(tx, ty), 2.5, 2.5)

        # Flanking razor vertical Splitter Energy capacitor HUD gauges
        n_segs = 10
        bar_h = r * 1.18
        seg_h = (bar_h / n_segs) * 0.62
        load = 0.50 + 0.50 * (amp if amp > 0.05 else (0.78 if is_think else breath * 0.55))
        lit = max(1, int(round(load * n_segs)))
        for side in (-1, 1):
            bx = cx + side * r * 1.20 - 5.0
            # Thin outer bracket rails
            p.setPen(QPen(_with_alpha(pri_hex, int(120 * ret_dim)), 1.0))
            p.drawLine(QPointF(bx - 3, cy - bar_h / 2.0 - 4), QPointF(bx + 13, cy - bar_h / 2.0 - 4))
            p.drawLine(QPointF(bx - 3, cy + bar_h / 2.0 + 4), QPointF(bx + 13, cy + bar_h / 2.0 + 4))
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(n_segs):
                by = cy + bar_h / 2.0 - (i + 1) * (bar_h / n_segs) + 1
                active = i < lit
                sc = sec_hex if (is_alert or i == n_segs - 1) else pri_hex
                p.setBrush(QBrush(_with_alpha(sc, int((235 if active else 38) * ret_dim))))
                p.drawRoundedRect(QRectF(bx, by, 10.0, seg_h), 1.5, 1.5)

        # Vanguard-grade multi-layer cyan glass laser lens barrel
        _draw_vanguard_grade_lens(
            p, cx, cy, r * 0.35,
            pri_hex=pri_hex, sec_hex=sec_hex, bg_hex=bg_hex,
            eye_open=eye_open, speech_amp=amp, servo_ang=servo_ang,
            gx=gx, gy=gy, now=now, prism_count=6, prism_hex="#CFFAFE",
            pupil_dark="#011222", is_think=is_think,
        )

    elif style == "thermal_shutter":
        # ── SCORCH (OGRE-02): Heavy Segmented Thermal Rings + Precision Furnace Louvers + Molten Optical Barrel (ZERO BLUE!) ──
        _draw_cardinal_crosshairs(p, cx, cy, r * 1.15, pri_hex, ret_dim)

        # Heavy chamfered outer segmented Ogre arc ring (thick armored arcs)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(pri_hex, int(235 * ret_dim)), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        for a_deg in (18, 108, 198, 288):
            p.drawArc(QRectF(cx - r * 1.01, cy - r * 1.01, r * 2.02, r * 2.02), int(a_deg * 16), int(54 * 16))
        # Outer thin amber thermal guide ring
        p.setPen(QPen(_with_alpha(sec_hex, int(95 * ret_dim)), 1.0))
        p.drawEllipse(QRectF(cx - r * 0.94, cy - r * 0.94, r * 1.88, r * 1.88))

        # Octagonal armored heat-shield shroud frame
        oct_pts = QPolygonF([
            QPointF(cx + math.cos(math.radians(a)) * r * 0.90, cy + math.sin(math.radians(a)) * r * 0.90)
            for a in (22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5)
        ])
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, int(135 * ret_dim)), 1.5))
        p.drawPolygon(oct_pts)

        # Heavy 48-tick notched industrial furnace dial
        _draw_tick_dial(
            p, cx, cy, r * 0.81, count=48, rot_deg=dial_rot * 0.7,
            color_hex=pri_hex, dim=ret_dim, cardinal_every=12, major_every=4,
            cardinal_len=15.0, major_len=9.0, minor_len=5.0, cardinal_w=3.8, major_w=2.0,
        )

        # Dashed heat-containment ring
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, int(170 * ret_dim)), 1.3, Qt.PenStyle.DashLine))
        p.drawEllipse(QRectF(cx - r * 0.65, cy - r * 0.65, r * 1.30, r * 1.30))

        # Precision translucent thermal exhaust louver fins (top/bottom + angled flanks — razor HUD lines!)
        for side_y in (-1, 1):
            for k in range(-3, 4):
                lx = cx + k * r * 0.14
                ly = cy + side_y * r * 1.07
                p.setPen(QPen(_with_alpha(sec_hex, int((130 + 75 * breath) * ret_dim)), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(lx - 4, ly - 3 * side_y), QPointF(lx + 4, ly + 3 * side_y))

        # Expanding thermal ripple shockwaves
        ripple_speed = 1.4 if (amp > 0.05 or is_think) else 0.55
        for ri in range(2):
            rp = (now * ripple_speed + ri * 0.50) % 1.0
            rr = r * (0.58 + rp * 0.34)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_with_alpha(sec_hex, int((1.0 - rp) * 110 * ret_dim)), 1.4))
            p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))

        # Vanguard-grade molten-amber glass barrel with vertical furnace slit iris (zero blue!)
        _draw_vanguard_grade_lens(
            p, cx, cy, r * 0.36,
            pri_hex=pri_hex, sec_hex=sec_hex, bg_hex=bg_hex,
            eye_open=eye_open, speech_amp=amp, servo_ang=servo_ang,
            gx=gx, gy=gy, now=now, prism_count=8, prism_hex="#FDE68A",
            pupil_dark="#1B0A04", is_think=is_think, draw_vertical_slit=True,
        )

    elif style == "sniper_reticle":
        # ── NORTHSTAR (STRYDER-01): Ultra-Fine Plasma Railgun Compass Dial + Mil-Dot Crosshairs + VTOL Horizon ──
        # Extended razor mil-dot crosshairs
        p.setPen(QPen(_with_alpha(sec_hex, int(135 * ret_dim)), 1.0))
        p.drawLine(QPointF(cx - r * 1.24, cy), QPointF(cx - r * 0.56, cy))
        p.drawLine(QPointF(cx + r * 0.56, cy), QPointF(cx + r * 1.24, cy))
        p.drawLine(QPointF(cx, cy - r * 1.14), QPointF(cx, cy - r * 0.56))
        p.drawLine(QPointF(cx, cy + r * 0.56), QPointF(cx, cy + r * 1.14))
        for k in range(1, 5):
            off = r * (0.62 + k * 0.13)
            p.drawLine(QPointF(cx - off, cy - 3.5), QPointF(cx - off, cy + 3.5))
            p.drawLine(QPointF(cx + off, cy - 3.5), QPointF(cx + off, cy + 3.5))

        # Outer segmented corner arcs
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(pri_hex, int(215 * ret_dim)), 2.0))
        for a_deg in (22, 112, 202, 292):
            p.drawArc(QRectF(cx - r * 1.00, cy - r * 1.00, r * 2.00, r * 2.00), int(a_deg * 16), int(46 * 16))

        # Precision 72-tick compass azimuth dial
        _draw_tick_dial(p, cx, cy, r * 0.86, count=72, rot_deg=dial_rot * 0.4, color_hex=pri_hex, dim=ret_dim, cardinal_every=18, major_every=6, cardinal_len=14.0, major_len=7.5, minor_len=4.0, cardinal_w=2.4)

        # Dashed altitude & range rings
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, int(130 * ret_dim)), 1.1, Qt.PenStyle.DashLine))
        p.drawEllipse(QRectF(cx - r * 0.69, cy - r * 0.69, r * 1.38, r * 1.38))

        # Crisp degree compass readouts
        p.setFont(QFont("Courier New", 7, QFont.Weight.Bold))
        p.setPen(QPen(_with_alpha(sec_hex, int(215 * ret_dim)), 1.0))
        p.drawText(QRectF(cx - 24, cy - r * 1.16, 48, 14), Qt.AlignmentFlag.AlignCenter, "000°")
        p.drawText(QRectF(cx - 24, cy + r * 1.03, 48, 14), Qt.AlignmentFlag.AlignCenter, "180°")
        p.drawText(QRectF(cx + r * 1.04, cy - 18, 40, 14), Qt.AlignmentFlag.AlignCenter, "090°")
        p.drawText(QRectF(cx - r * 1.44, cy - 18, 40, 14), Qt.AlignmentFlag.AlignCenter, "270°")

        # Live tilted VTOL artificial-horizon pitch ladder
        tilt = math.sin(now * 0.85) * (4.5 if not is_think else 12.0) + gx * 1.2
        p.save()
        p.translate(cx, cy)
        p.rotate(tilt)
        p.setPen(QPen(_with_alpha(sec_hex, int(175 * ret_dim)), 1.5))
        p.drawLine(QPointF(-r * 0.62, 0), QPointF(-r * 0.36, 0))
        p.drawLine(QPointF(r * 0.36, 0), QPointF(r * 0.62, 0))
        p.drawLine(QPointF(-r * 0.62, -6), QPointF(-r * 0.62, 6))
        p.drawLine(QPointF(r * 0.62, -6), QPointF(r * 0.62, 6))
        for p_off in (-r * 0.22, r * 0.22):
            p.setPen(QPen(_with_alpha(pri_hex, int(110 * ret_dim)), 1.0))
            p.drawLine(QPointF(-r * 0.50, p_off), QPointF(-r * 0.42, p_off))
            p.drawLine(QPointF(r * 0.42, p_off), QPointF(r * 0.50, p_off))
        p.restore()

        # Vanguard-grade ice-blue plasma sniper glass barrel
        _draw_vanguard_grade_lens(
            p, cx, cy, r * 0.32,
            pri_hex=pri_hex, sec_hex=sec_hex, bg_hex=bg_hex,
            eye_open=eye_open, speech_amp=amp, servo_ang=servo_ang,
            gx=gx, gy=gy, now=now, prism_count=4, prism_hex="#E2E8F0",
            pupil_dark="#030B18", is_think=is_think,
        )

    elif style == "phase_visor":
        # ── RONIN (STRYDER-02): Razor-Sharp Tactical Samurai HUD Visor Frame + Phase Scanline Sweep (NO BIG CIRCLE!) ──
        # Swept multi-layer translucent HUD wireframe mask (echoing Vanguard's crisp delicacy!)
        def _visor_poly(sx: float, sy: float):
            return QPolygonF([
                QPointF(cx, cy - r * 0.56 * sy),
                QPointF(cx + r * 0.78 * sx, cy - r * 0.40 * sy),
                QPointF(cx + r * 1.24 * sx, cy - r * 0.14 * sy),
                QPointF(cx + r * 1.12 * sx, cy + r * 0.22 * sy),
                QPointF(cx + r * 0.58 * sx, cy + r * 0.56 * sy),
                QPointF(cx, cy + r * 0.46 * sy),
                QPointF(cx - r * 0.58 * sx, cy + r * 0.56 * sy),
                QPointF(cx - r * 1.12 * sx, cy + r * 0.22 * sy),
                QPointF(cx - r * 1.24 * sx, cy - r * 0.14 * sy),
                QPointF(cx - r * 0.78 * sx, cy - r * 0.40 * sy),
            ])

        p.setBrush(QBrush(_with_alpha(bg_hex, 195)))
        p.setPen(QPen(_with_alpha(pri_hex, int(235 * ret_dim)), 2.2))
        p.drawPolygon(_visor_poly(1.0, 1.0))

        # Inner dashed tactical frame
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, int(115 * ret_dim)), 1.1, Qt.PenStyle.DashLine))
        p.drawPolygon(_visor_poly(0.92, 0.88))

        # Precision ruler ticks along top & bottom horizon edges
        for ti in range(-12, 13):
            tx = cx + ti * r * 0.088
            t_len = 8.0 if ti % 4 == 0 else 4.0
            al = 220 if ti % 4 == 0 else 115
            p.setPen(QPen(_with_alpha(pri_hex, int(al * ret_dim)), 1.4 if ti % 4 == 0 else 0.9))
            p.drawLine(QPointF(tx, cy - r * 0.68), QPointF(tx, cy - r * 0.68 + t_len))
            p.drawLine(QPointF(tx, cy + r * 0.68), QPointF(tx, cy + r * 0.68 - t_len))

        # Outer katana corner bracket chevrons
        p.setPen(QPen(_with_alpha(sec_hex, int(210 * ret_dim)), 2.2))
        for side in (-1, 1):
            p.drawLine(QPointF(cx + side * r * 1.28, cy - r * 0.24), QPointF(cx + side * r * 1.38, cy))
            p.drawLine(QPointF(cx + side * r * 1.38, cy), QPointF(cx + side * r * 1.28, cy + r * 0.24))

        # Deep recessed horizontal visor channel
        slit_h = max(11.0, r * (0.13 + 0.10 * amp + 0.02 * breath) * max(0.32, eye_open))
        channel = QPolygonF([
            QPointF(cx - r * 1.08, cy - slit_h * 0.9),
            QPointF(cx - r * 0.56, cy - slit_h * 1.45),
            QPointF(cx, cy - slit_h * 0.72),
            QPointF(cx + r * 0.56, cy - slit_h * 1.45),
            QPointF(cx + r * 1.08, cy - slit_h * 0.9),
            QPointF(cx + r * 0.96, cy + slit_h * 0.95),
            QPointF(cx, cy + slit_h * 1.25),
            QPointF(cx - r * 0.96, cy + slit_h * 0.95),
        ])
        p.setBrush(QBrush(QColor("#07040E")))
        p.setPen(QPen(_with_alpha(pri_hex, int(200 * ret_dim)), 1.6))
        p.drawPolygon(channel)

        # Twin razor violet-white phase visor slits split by fine center bridge
        for side in (-1, 1):
            seg = QPolygonF([
                QPointF(cx + side * r * 0.07, cy - slit_h * 0.24),
                QPointF(cx + side * r * 0.54, cy - slit_h * 0.95),
                QPointF(cx + side * r * 0.96, cy - slit_h * 0.42),
                QPointF(cx + side * r * 0.88, cy + slit_h * 0.48),
                QPointF(cx + side * r * 0.44, cy + slit_h * 0.68),
                QPointF(cx + side * r * 0.07, cy + slit_h * 0.40),
            ])
            gv = QLinearGradient(cx, cy, cx + side * r * 0.98, cy)
            gv.setColorAt(0.0, QColor("#FFFFFF"))
            gv.setColorAt(0.24, _blend_qcolor(pri_hex, "#FFFFFF", 0.50))
            gv.setColorAt(0.70, _with_alpha(pri_hex, int(245 * ret_dim)))
            gv.setColorAt(1.0, _with_alpha(pri_hex, int(65 * ret_dim)))
            p.setBrush(QBrush(gv))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(seg)

            # Fine interior micro-shutter vertical ticks inside the visor
            for mt in range(1, 5):
                mx = cx + side * r * (0.18 + mt * 0.16)
                p.setPen(QPen(_with_alpha("#0B0616", 125), 1.0))
                p.drawLine(QPointF(mx, cy - slit_h * 0.72), QPointF(mx, cy + slit_h * 0.55))

        # Fine center titanium spine seam
        p.setPen(QPen(_with_alpha(sec_hex, int(200 * ret_dim)), 1.6))
        p.drawLine(QPointF(cx, cy - r * 0.54), QPointF(cx, cy - slit_h * 0.74))
        p.drawLine(QPointF(cx, cy + slit_h * 1.24), QPointF(cx, cy + r * 0.45))

        # Fast dual center-outward phase-dash scanline cursors
        sweep_speed = 2.6 if is_think or amp > 0.05 else 1.25
        sp = (now * sweep_speed) % 1.0
        sw_x = sp * r * 1.04
        p.setPen(QPen(_with_alpha(sec_hex, int((1.0 - sp) * 255 * ret_dim)), 2.8))
        p.drawLine(QPointF(cx - sw_x, cy - slit_h * 1.4), QPointF(cx - sw_x, cy + slit_h * 1.3))
        p.drawLine(QPointF(cx + sw_x, cy - slit_h * 1.4), QPointF(cx + sw_x, cy + slit_h * 1.3))

        # Dramatic horizontal anamorphic phase streak
        _draw_lens_flare(p, cx + gx * 0.5, cy + gy * 0.2, r * (1.28 + 0.35 * amp), 3.2 + amp * 5.0, pri_hex, int((155 + amp * 95) * ret_dim))

    elif style == "sonar_ring":
        # ── TONE (ATLAS-02): Razor Sonar Lock Dish + 72-Tick Azimuth Dial + Salvo Lock Pips + Glass Radar Barrel ──
        _draw_cardinal_crosshairs(p, cx, cy, r * 1.15, pri_hex, ret_dim)

        # Outer segmented radar arc ring
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(pri_hex, int(225 * ret_dim)), 2.2))
        for a_deg in (15, 105, 195, 285):
            p.drawArc(QRectF(cx - r * 1.00, cy - r * 1.00, r * 2.00, r * 2.00), int(a_deg * 16), int(60 * 16))

        # 3-segment Signature Tone Salvo Tracker Lock pips at top
        locks_lit = 3 if (is_think or amp > 0.08) else (1 + int(now * 0.85) % 3)
        for li in range(3):
            lx = cx - 44.0 + li * 31.0
            p.setBrush(QBrush(_with_alpha(sec_hex if li < locks_lit else border_hex, 240 if li < locks_lit else 90)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(lx, cy - r * 1.14, 26.0, 6.0), 2, 2)

        # 72-tick azimuth dial + dashed range rings
        _draw_tick_dial(p, cx, cy, r * 0.82, count=72, rot_deg=dial_rot * 0.5, color_hex=pri_hex, dim=ret_dim)
        for mult in (0.66, 0.50):
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_with_alpha(sec_hex, int(115 * ret_dim)), 1.0, Qt.PenStyle.DashLine))
            p.drawEllipse(QRectF(cx - r * mult, cy - r * mult, r * mult * 2, r * mult * 2))

        # Soft 360° rotating sonar sweep cone + crisp leading edge
        sweep_deg = (now * (185.0 if is_think else 95.0)) % 360.0
        p.setBrush(QBrush(_with_alpha(pri_hex, int(48 * ret_dim))))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPie(QRectF(cx - r * 0.80, cy - r * 0.80, r * 1.60, r * 1.60), int(sweep_deg * 16), int(44 * 16))
        srad = math.radians(-sweep_deg)
        p.setPen(QPen(_with_alpha(sec_hex, int(235 * ret_dim)), 1.8))
        p.drawLine(QPointF(cx, cy), QPointF(cx + math.cos(srad) * r * 0.80, cy + math.sin(srad) * r * 0.80))

        # Target pings with tiny lock rings
        for idx, (ang, dist) in enumerate(((42, 0.62), (218, 0.72), (305, 0.56))):
            rad = math.radians(ang)
            px, py = cx + math.cos(rad) * r * dist, cy + math.sin(rad) * r * dist
            pa = int(105 + 145 * max(0.0, math.sin(now * 3.0 + idx * 2.1)))
            p.setBrush(QBrush(_with_alpha(sec_hex, pa)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(px, py), 3.0, 3.0)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_with_alpha(sec_hex, int(pa * 0.7)), 1.0))
            p.drawEllipse(QPointF(px, py), 7.0, 7.0)

        # 4 sharp cardinal lock-on corner brackets (tighten inward on thinking/tasks)
        lock_dist = r * (0.78 if is_think else 1.02 - 0.04 * breath)
        p.setPen(QPen(_with_alpha(sec_hex, int(235 * ret_dim)), 2.5))
        bl = 16.0
        for sx_c, sy_c in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            bx, by = cx + sx_c * lock_dist, cy + sy_c * lock_dist
            p.drawLine(QPointF(bx, by), QPointF(bx - sx_c * bl, by))
            p.drawLine(QPointF(bx, by), QPointF(bx, by - sy_c * bl))

        # Vanguard-grade teal glass radar barrel
        _draw_vanguard_grade_lens(
            p, cx, cy, r * 0.34,
            pri_hex=pri_hex, sec_hex=sec_hex, bg_hex=bg_hex,
            eye_open=eye_open, speech_amp=amp, servo_ang=servo_ang,
            gx=gx, gy=gy, now=now, prism_count=6, prism_hex="#99F6E4",
            pupil_dark="#031617", is_think=is_think,
        )

    elif style == "gun_shield":
        # ── LEGION (OGRE-03): Heavy Quadrant Gun-Shield HUD Frame + 48-Tick Smart-Core Dial + Crimson Glass Barrel ──
        _draw_cardinal_crosshairs(p, cx, cy, r * 1.15, pri_hex, ret_dim)

        # Heavy segmented quadrant gun-shield outer arcs (steel-gold & crimson!)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for q_i, a_deg in enumerate((20, 110, 200, 290)):
            p.setPen(QPen(_with_alpha(sec_hex if q_i % 2 else pri_hex, int(230 * ret_dim)), 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(QRectF(cx - r * 1.02, cy - r * 1.02, r * 2.04, r * 2.04), int(a_deg * 16), int(50 * 16))

        # Flanking tactical curved gun-shield chevron brackets (left & right)
        p.setPen(QPen(_with_alpha(sec_hex, int(195 * ret_dim)), 2.4))
        for side in (-1, 1):
            fx = cx + side * r * 1.14
            p.drawLine(QPointF(fx, cy - r * 0.56), QPointF(fx + side * 14, cy - r * 0.34))
            p.drawLine(QPointF(fx + side * 14, cy - r * 0.34), QPointF(fx + side * 14, cy + r * 0.34))
            p.drawLine(QPointF(fx + side * 14, cy + r * 0.34), QPointF(fx, cy + r * 0.56))
            # Thin Predator spin-up bar pips inside cheek bracket
            n_p = 7
            lit_p = max(1, int(round((0.55 + 0.45 * (amp if amp > 0.05 else breath)) * n_p)))
            p.setPen(Qt.PenStyle.NoPen)
            for pi in range(n_p):
                py = cy + r * 0.30 - (pi + 1) * (r * 0.60 / n_p) + 2
                p.setBrush(QBrush(_with_alpha(pri_hex if pi < lit_p else border_hex, int((230 if pi < lit_p else 60) * ret_dim))))
                p.drawRect(QRectF(fx + side * 6 - 2.5, py, 5.0, 5.5))
            p.setPen(QPen(_with_alpha(sec_hex, int(195 * ret_dim)), 2.4))

        # Counter-rotating heavy 48-tick Smart-Core drum dial
        spin = (now * (36.0 if is_think else 9.0)) % 360.0
        _draw_tick_dial(
            p, cx, cy, r * 0.83, count=48, rot_deg=spin,
            color_hex=pri_hex, dim=ret_dim, cardinal_every=12, major_every=4,
            cardinal_len=15.0, major_len=9.0, minor_len=5.0, cardinal_w=3.5,
        )

        # Wide subtle recessed inner visor guide frame + dashed ring
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, int(155 * ret_dim)), 1.2, Qt.PenStyle.DashLine))
        p.drawEllipse(QRectF(cx - r * 0.66, cy - r * 0.66, r * 1.32, r * 1.32))
        p.setPen(QPen(_with_alpha(pri_hex, int(130 * ret_dim)), 1.4))
        p.drawRoundedRect(QRectF(cx - r * 0.88, cy - r * 0.44, r * 1.76, r * 0.88), 8, 8)

        # Vanguard-grade commanding crimson glass barrel
        _draw_vanguard_grade_lens(
            p, cx, cy, r * 0.35,
            pri_hex=pri_hex, sec_hex=sec_hex, bg_hex=bg_hex,
            eye_open=eye_open, speech_amp=amp, servo_ang=servo_ang,
            gx=gx, gy=gy, now=now, prism_count=4, prism_hex="#FECACA",
            pupil_dark="#1A0507", is_think=is_think,
        )

    elif style == "upgrade_core":
        # ── MONARCH (VANGUARD-MK2): BT-7274 Sibling Precision Iris + 3 Glowing Upgrade-Core Arcs ──
        tier = max(1, min(3, int(upgrade_tier)))
        _draw_cardinal_crosshairs(p, cx, cy, r * 1.15, pri_hex, ret_dim)

        # 3 thick distinct segmented Upgrade-Core outer arcs (lighting 1/2/3 by tier) + node pips
        p.setBrush(Qt.BrushStyle.NoBrush)
        arc_r = r * 1.02
        for i, start_deg in enumerate((25, 145, 265)):
            lit = i < tier
            p.setPen(QPen(_with_alpha(sec_hex if lit else border_hex, int((250 if lit else 135) * ret_dim)), 5.0 if lit else 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2), int(start_deg * 16), int(70 * 16))
            # Core tier endpoint node pip
            n_rad = math.radians(-(start_deg + 35))
            nx, ny = cx + math.cos(n_rad) * arc_r, cy + math.sin(n_rad) * arc_r
            p.setBrush(QBrush(_with_alpha(sec_hex if lit else border_hex, 255 if lit else 130)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(nx, ny), 3.6 if lit else 2.4, 3.6 if lit else 2.4)
            p.setBrush(Qt.BrushStyle.NoBrush)

        # Outer thin guide ring
        p.setPen(QPen(_with_alpha(pri_hex, int(105 * ret_dim)), 1.0))
        p.drawEllipse(QRectF(cx - r * 0.93, cy - r * 0.93, r * 1.86, r * 1.86))

        # Exact BT-7274 sibling 72-tick rotating precision dial
        _draw_tick_dial(p, cx, cy, r * 0.81, count=72, rot_deg=dial_rot, color_hex=pri_hex, dim=ret_dim)

        # Inner dashed neural-link ring (gold accent!)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_with_alpha(sec_hex, int(165 * ret_dim)), 1.2, Qt.PenStyle.DashLine))
        p.drawEllipse(QRectF(cx - r * 0.66, cy - r * 0.66, r * 1.32, r * 1.32))

        # Vanguard-grade royal indigo/gold glass barrel
        _draw_vanguard_grade_lens(
            p, cx, cy, r * 0.35,
            pri_hex=pri_hex, sec_hex=sec_hex, bg_hex=bg_hex,
            eye_open=eye_open, speech_amp=amp, servo_ang=servo_ang,
            gx=gx, gy=gy, now=now, prism_count=6, prism_hex="#FDE68A",
            pupil_dark="#0C0D1E", is_think=is_think,
        )

    p.restore()

def render_optic_svg(
    titan_id: str,
    state: OpticState | str = OpticState.IDLE,
    *,
    amplitude: float = 0.0,
    progress: float = 0.0,
    upgrade_tier: int = 1,
    size: int = 120,
) -> str:
    """Return a crisp, self-contained 1:1 vector SVG string for `titan_id`."""
    ch = get_titan(titan_id)
    st = OpticState(state) if not isinstance(state, OpticState) else state
    amp = max(0.0, min(1.0, float(amplitude)))
    prog = max(0.0, min(1.0, float(progress)))
    p, s = _effective_accent(ch.titan_id, st)
    bg = ch.palette.bg
    border = ch.palette.border
    cx = cy = 60.0
    iris_r = 16.0 + (amp * 6.0 if st == OpticState.SPEAKING else 0.0)
    pulse_op = 0.85 if st in (OpticState.LISTENING, OpticState.SPEAKING, OpticState.ALERT) else 0.55

    # Optional outer background-task orbital pip
    task_pip = ""
    if st == OpticState.BACKGROUND_TASK or prog > 0.0:
        angle = prog * 2.0 * math.pi - math.pi / 2.0
        px = cx + math.cos(angle) * 53.0
        py = cy + math.sin(angle) * 53.0
        task_pip = (
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.5" fill="{s}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="53" fill="none" stroke="{s}" stroke-width="1" stroke-dasharray="4 6" opacity="0.5"/>'
        )

    style = ch.optic_style
    if style == "armored_iris":
        # Vanguard: multi-ring concentric armored circular optic + 4 bezel notches
        inner = (
            f'<circle cx="{cx}" cy="{cy}" r="42" fill="{bg}" stroke="{border}" stroke-width="5"/>'
            f'<circle cx="{cx}" cy="{cy}" r="32" fill="none" stroke="{s}" stroke-width="2" opacity="0.8"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{iris_r:.1f}" fill="{p}" opacity="{pulse_op:.2f}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="8" fill="#E0F2FE"/>'
            f'<path d="M60 12v8M60 100v8M12 60h8M100 60h8" stroke="{s}" stroke-width="3"/>'
        )
    elif style == "hex_laser":
        # Ion: beveled hexagonal housing + tight laser aperture + side energy ticks
        bars = "".join(
            f'<rect x="{x}" y="{42 + i * 9}" width="6" height="5" rx="1" fill="{p}" opacity="{0.9 if i < 2 + int(amp*2) else 0.3}"/>'
            for x in (14, 100)
            for i in range(4)
        )
        inner = (
            f'<polygon points="60,14 96,35 96,85 60,106 24,85 24,35" fill="{bg}" stroke="{border}" stroke-width="4"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{max(9.0, iris_r - 3.0):.1f}" fill="none" stroke="{p}" stroke-width="3"/>'
            f'<circle cx="{cx}" cy="{cy}" r="7" fill="{p}" opacity="{pulse_op:.2f}"/>'
            f'{bars}'
        )
    elif style == "thermal_shutter":
        # Scorch: heavy louver vents around deep molten-amber core
        louvers = "".join(
            f'<line x1="20" y1="{y}" x2="100" y2="{y}" stroke="{border}" stroke-width="4"/>'
            for y in (26, 36, 84, 94)
        )
        inner = (
            f'<rect x="16" y="16" width="88" height="88" rx="10" fill="{bg}" stroke="{border}" stroke-width="4"/>'
            f'{louvers}'
            f'<circle cx="{cx}" cy="{cy}" r="{iris_r + 3.0:.1f}" fill="{p}" opacity="0.32"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{iris_r - 2.0:.1f}" fill="{p}" opacity="{pulse_op:.2f}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="8" fill="{s}"/>'
        )
    elif style == "sniper_reticle":
        # Northstar: razor-fine crosshair / rangefinder reticle + horizon line
        inner = (
            f'<circle cx="{cx}" cy="{cy}" r="42" fill="{bg}" stroke="{p}" stroke-width="1.5" opacity="0.85"/>'
            f'<line x1="12" y1="60" x2="108" y2="60" stroke="{s}" stroke-width="1" opacity="0.5"/>'
            f'<line x1="60" y1="12" x2="60" y2="108" stroke="{s}" stroke-width="1" opacity="0.5"/>'
            f'<path d="M60 14v7M60 99v7M14 60h7M99 60h7" stroke="{p}" stroke-width="2.5"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{iris_r - 3.0:.1f}" fill="none" stroke="{p}" stroke-width="2"/>'
            f'<circle cx="{cx}" cy="{cy}" r="6" fill="{p}" opacity="{pulse_op:.2f}"/>'
        )
    elif style == "phase_visor":
        # Ronin: razor-narrow angled horizontal visor slit + phase scanline
        slit_h = 10.0 + amp * 6.0
        inner = (
            f'<polygon points="10,48 110,42 110,72 10,78" fill="{bg}" stroke="{border}" stroke-width="3"/>'
            f'<rect x="18" y="{60 - slit_h / 2:.1f}" width="84" height="{slit_h:.1f}" rx="3" fill="{p}" opacity="{pulse_op:.2f}"/>'
            f'<line x1="28" y1="60" x2="92" y2="60" stroke="{s}" stroke-width="2" opacity="0.9"/>'
        )
    elif style == "sonar_ring":
        # Tone: sonar circular lens + sweeping arc + cardinal lock brackets
        inner = (
            f'<circle cx="{cx}" cy="{cy}" r="40" fill="{bg}" stroke="{border}" stroke-width="3"/>'
            f'<circle cx="{cx}" cy="{cy}" r="26" fill="none" stroke="{p}" stroke-width="1.5" opacity="0.6"/>'
            f'<path d="M60 60 L60 20 A40 40 0 0 1 94 40 Z" fill="{p}" opacity="0.28"/>'
            f'<path d="M22 30h-6v10M98 30h6v10M22 90h-6v-10M98 90h6v-10" stroke="{s}" stroke-width="2.5" fill="none"/>'
            f'<circle cx="{cx}" cy="{cy}" r="8" fill="{p}" opacity="{pulse_op:.2f}"/>'
        )
    elif style == "gun_shield":
        # Legion: broad armored visor + segmented quadrant targeting ring
        inner = (
            f'<rect x="10" y="24" width="100" height="72" rx="8" fill="{bg}" stroke="{border}" stroke-width="5"/>'
            f'<path d="M60 28 A32 32 0 0 1 90 56" fill="none" stroke="{p}" stroke-width="4"/>'
            f'<path d="M90 64 A32 32 0 0 1 60 92" fill="none" stroke="{s}" stroke-width="4"/>'
            f'<path d="M56 92 A32 32 0 0 1 28 64" fill="none" stroke="{p}" stroke-width="4"/>'
            f'<path d="M28 56 A32 32 0 0 1 56 28" fill="none" stroke="{s}" stroke-width="4"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{iris_r - 2.0:.1f}" fill="{p}" opacity="{pulse_op:.2f}"/>'
        )
    else:
        # Monarch: Vanguard-lineage iris + royal indigo/gold core + 3 curved upgrade arcs
        tier = max(1, min(3, int(upgrade_tier)))
        arcs = "".join(
            f'<path d="{d}" fill="none" stroke="{s if i < tier else border}" stroke-width="4" stroke-linecap="round"/>'
            for i, d in enumerate((
                "M30 26 A42 42 0 0 1 90 26",
                "M96 42 A42 42 0 0 1 82 96",
                "M38 96 A42 42 0 0 1 24 42",
            ))
        )
        inner = (
            f'<circle cx="{cx}" cy="{cy}" r="36" fill="{bg}" stroke="{border}" stroke-width="3"/>'
            f'{arcs}'
            f'<circle cx="{cx}" cy="{cy}" r="{iris_r:.1f}" fill="{p}" opacity="{pulse_op:.2f}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="8" fill="{s}"/>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" '
        f'width="{int(size)}" height="{int(size)}" data-titan="{ch.titan_id}" data-state="{st.value}">'
        f'<rect width="120" height="120" rx="16" fill="{bg}"/>'
        f'{inner}'
        f'{task_pip}'
        f'</svg>'
    )


def all_optic_svgs(state: OpticState = OpticState.IDLE) -> dict[str, str]:
    """Generate SVG markup for all 8 Titan chassis."""
    return {tid: render_optic_svg(tid, state) for tid in TITAN_LOADOUTS}


if _QT_OK:
    class TitanOpticWidget(QWidget):  # type: ignore[misc]
        """Fixed 1:1 square animated Titan optic widget (60 FPS, pauses when hidden)."""

        def __init__(self, titan_id: str = "vanguard", size: int = 44, parent=None) -> None:
            super().__init__(parent)
            self._titan_id = get_titan(titan_id).titan_id
            self._state = OpticState.IDLE
            self._phase = 0.0
            self._amplitude = 0.0
            self._progress = 0.0
            self._upgrade_tier = 1
            self.setFixedSize(QSize(int(size), int(size)))
            self._timer = QTimer(self)
            self._timer.setInterval(16)  # ~60 FPS
            self._timer.timeout.connect(self._tick)

        def set_titan(self, titan_id: str) -> None:
            self._titan_id = get_titan(titan_id).titan_id
            self.update()

        def set_optic_state(self, state: OpticState | str, *, amplitude: float = 0.0, progress: float = 0.0) -> None:
            self._state = OpticState(state) if not isinstance(state, OpticState) else state
            self._amplitude = max(0.0, min(1.0, float(amplitude)))
            self._progress = max(0.0, min(1.0, float(progress)))
            self.update()

        def set_upgrade_tier(self, tier: int) -> None:
            self._upgrade_tier = max(1, min(3, int(tier)))
            self.update()

        def showEvent(self, event) -> None:
            super().showEvent(event)
            if not self._timer.isActive():
                self._timer.start()

        def hideEvent(self, event) -> None:
            self._timer.stop()
            super().hideEvent(event)

        def _tick(self) -> None:
            if not self.isVisible():
                self._timer.stop()
                return
            speed = 0.08 if self._state in (OpticState.THINKING, OpticState.SPEAKING) else 0.03
            self._phase = (self._phase + speed) % (2.0 * math.pi)
            self.update()

        def paintEvent(self, _event) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            ch = get_titan(self._titan_id)
            primary_hex, sec_hex = _effective_accent(ch.titan_id, self._state)
            bg = QColor(ch.palette.bg)
            border = QColor(ch.palette.border)
            prim = QColor(primary_hex)
            sec = QColor(sec_hex)

            w = float(self.width())
            h = float(self.height())
            cx, cy = w / 2.0, h / 2.0
            r = min(w, h) * 0.42
            pulse = 0.5 + 0.5 * math.sin(self._phase)
            core_r = r * (0.34 + 0.12 * (self._amplitude if self._state == OpticState.SPEAKING else pulse))

            p.setPen(QPen(border, 1.5))
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 6, 6)

            if ch.optic_style == "phase_visor":
                # Ronin: angled horizontal visor slit
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(prim)
                sh = max(3.0, r * 0.30 * (0.8 + 0.3 * pulse))
                p.drawRoundedRect(QRectF(cx - r * 0.90, cy - sh / 2.0, r * 1.8, sh), 2, 2)
                p.setPen(QPen(sec, 1.2))
                p.drawLine(int(cx - r * 0.6), int(cy + 1), int(cx + r * 0.6), int(cy - 1))
            elif ch.optic_style == "hex_laser":
                from PyQt6.QtCore import QPointF
                from PyQt6.QtGui import QPolygonF
                pts = [QPointF(cx + math.cos(math.radians(a)) * r * 0.92, cy + math.sin(math.radians(a)) * r * 0.92) for a in (30, 90, 150, 210, 270, 330)]
                p.setPen(QPen(prim, 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolygon(QPolygonF(pts))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(prim)
                p.drawEllipse(QRectF(cx - core_r * 0.7, cy - core_r * 0.7, core_r * 1.4, core_r * 1.4))
            elif ch.optic_style == "thermal_shutter":
                p.setPen(QPen(border, 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(cx - r * 0.85, cy - r * 0.78, r * 1.7, r * 1.56), 3, 3)
                p.drawLine(int(cx - r * 0.7), int(cy - r * 0.52), int(cx + r * 0.7), int(cy - r * 0.52))
                p.drawLine(int(cx - r * 0.7), int(cy + r * 0.52), int(cx + r * 0.7), int(cy + r * 0.52))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(prim)
                p.drawEllipse(QRectF(cx - core_r, cy - core_r, core_r * 2, core_r * 2))
            elif ch.optic_style == "gun_shield":
                p.setPen(QPen(sec, 1.8))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(cx - r * 0.92, cy - r * 0.64, r * 1.84, r * 1.28), 3, 3)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(prim)
                p.drawEllipse(QRectF(cx - core_r * 0.9, cy - core_r * 0.9, core_r * 1.8, core_r * 1.8))
            else:
                p.setPen(QPen(sec if ch.optic_style == "upgrade_core" else border, 2.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(prim)
                p.drawEllipse(QRectF(cx - core_r, cy - core_r, core_r * 2, core_r * 2))
                if ch.optic_style in ("sniper_reticle", "sonar_ring"):
                    p.setPen(QPen(sec, 1.0))
                    p.drawLine(int(cx - r), int(cy), int(cx + r), int(cy))
                    p.drawLine(int(cx), int(cy - r), int(cx), int(cy + r))
            p.end()
else:
    class TitanOpticWidget:  # type: ignore[no-redef]
        """Headless stub when PyQt6 is unavailable."""

        def __init__(self, titan_id: str = "vanguard", size: int = 44, parent=None) -> None:
            self._titan_id = get_titan(titan_id).titan_id
            self._state = OpticState.IDLE

        def set_titan(self, titan_id: str) -> None:
            self._titan_id = get_titan(titan_id).titan_id

        def set_optic_state(self, state: OpticState | str, **_kw) -> None:
            self._state = OpticState(state) if not isinstance(state, OpticState) else state


__all__ = [
    "TitanOpticWidget",
    "all_optic_svgs",
    "paint_titan_backdrop",
    "paint_titan_emblem",
    "paint_titan_optic",
    "render_optic_svg",
]
