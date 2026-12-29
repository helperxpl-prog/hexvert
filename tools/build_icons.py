"""Regenerate the app icons from config/hexvert.svg, the logo's single source.

    python tools/build_icons.py

Writes config/hexvert.png (Linux), .ico (Windows) and .icns (macOS).
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import PIL.Image
from PySide6.QtCore import QBuffer, QRectF
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

CONFIG = Path(__file__).resolve().parent.parent / "config"
ICO_SIZES = (256, 128, 64, 48, 32, 24, 16)


def render(renderer: QSvgRenderer, size: int) -> PIL.Image.Image:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return PIL.Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


def main() -> int:
    app = QGuiApplication(sys.argv)  # noqa: F841 — QPainter needs one alive
    renderer = QSvgRenderer(str(CONFIG / "hexvert.svg"))
    if not renderer.isValid():
        print("config/hexvert.svg is missing or invalid", file=sys.stderr)
        return 1
    render(renderer, 512).save(CONFIG / "hexvert.png", optimize=True)
    frames = [render(renderer, s) for s in ICO_SIZES]
    frames[0].save(CONFIG / "hexvert.ico", format="ICO", append_images=frames[1:],
                   sizes=[(s, s) for s in ICO_SIZES])
    render(renderer, 1024).save(CONFIG / "hexvert.icns", format="ICNS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
