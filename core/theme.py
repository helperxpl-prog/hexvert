"""The colours of the window, and how an accent colour changes all of them at once.

Everything that draws reads its colours from `C` at that moment, so a new accent shows in the next picture.
Stylesheets are text with colours written into them; those are swapped by `retheme_all_widgets`.
"""
from __future__ import annotations

import re

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication


class C:
    BG = "#010810"
    PANEL = "#020d18"
    PANEL2 = "#031220"
    BORDER = "#10344c"
    BORDER_B = "#144460"
    BORDER_A = "#00e5ff"
    PRI = "#00e5ff"
    PRI_DIM = "#009bb3"
    PRI_GHO = "#001a24"
    TEXT = "#e0f7fc"
    TEXT_DIM = "#4a788c"
    TEXT_MED = "#6ba3b8"
    WHITE = "#ffffff"
    DARK = "#01070e"
    BAR_BG = "#041522"
    # These mean something (good, careful, stop), so no accent changes them.
    ACC = "#ff9900"
    ACC2 = "#ffaa00"
    PURPLE = "#a855f7"
    GREEN = "#00ff88"
    GREEN_D = "#00bb55"
    RED = "#ff1744"
    MUTED_C = "#ff7b00"


_FIXED = {"ACC", "ACC2", "PURPLE", "GREEN", "GREEN_D", "RED", "MUTED_C"}
_PALETTE_DEFAULTS: dict[str, str] = {name: colour for name, colour in vars(C).items() if name.isupper() and name not in _FIXED}
_HUE_LINKED = tuple(_PALETTE_DEFAULTS)
DEFAULT_UI_COLOR = _PALETTE_DEFAULTS["PRI"]


def apply_ui_accent(accent_hex: str) -> bool:
    """Turn every linked colour by as much as the accent is turned from the usual one. A grey accent gives a grey window."""
    from colorsys import hsv_to_rgb, rgb_to_hsv
    wanted = (accent_hex or "").strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", wanted):
        return False

    def parts(colour: str) -> tuple[float, float, float]:
        return rgb_to_hsv(*(channel / 255 for channel in bytes.fromhex(colour[1:])))

    hue, strength, _ = parts(wanted)
    turn = hue - parts(DEFAULT_UI_COLOR)[0]
    fade = 0.15 if strength < 0.08 else 1.0
    for name, usual in _PALETTE_DEFAULTS.items():
        h, s, v = parts(usual)
        turned = hsv_to_rgb((h + turn) % 1.0, s * fade, v)
        setattr(C, name, "#" + bytes(int(channel * 255 + 0.5) for channel in turned).hex())
    return True


def current_palette() -> dict[str, str]:
    return {name: getattr(C, name) for name in _HUE_LINKED}


def _recolour(css: str, table: dict[str, str]) -> str:
    """Swap colours in one pass, so a swapped-in colour is never swapped again."""
    table = {a.lower(): b.lower() for a, b in table.items() if a.lower() != b.lower()}
    if not css or not table:
        return css
    pattern = re.compile("|".join(re.escape(k) for k in table), re.IGNORECASE)
    return pattern.sub(lambda m: table[m.group(0).lower()], css)


def themed(css: str) -> str:
    """A stylesheet written in the default colours, in the active ones."""
    return _recolour(css, {usual: getattr(C, name) for name, usual in _PALETTE_DEFAULTS.items()})


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """Give every widget on screen the new colours.

    Each widget remembers its stylesheet in the default colours, and the new one is always made from that, so
    going through all eight units never drifts. A widget that was restyled since the last change (a button that
    went from "active" to "muted") gets a fresh one, worked out from the colours that were active when it was written.
    """
    app = QApplication.instance()
    if app is None:
        return
    to_usual = {old[name]: usual for name, usual in _PALETTE_DEFAULTS.items() if name in old}
    to_new = {usual: new.get(name, usual) for name, usual in _PALETTE_DEFAULTS.items()}
    for widget in app.allWidgets():
        try:
            _retheme(widget, to_usual, to_new)
        except RuntimeError:            # deleted while we were going through them
            continue


def _retheme(widget, to_usual: dict[str, str], to_new: dict[str, str]) -> None:
    now = widget.styleSheet()
    if now:
        usual = widget.property("_hexvert_orig_ss")
        if not usual or widget.property("_hexvert_last_ss") != now:
            usual = _recolour(now, to_usual)
            widget.setProperty("_hexvert_orig_ss", usual)
        changed = _recolour(usual, to_new)
        widget.setProperty("_hexvert_last_ss", changed)
        if changed != now:
            widget.setStyleSheet(changed)
    widget.update()


def qcol(colour: str, alpha: int = 255) -> QColor:
    made = QColor(colour)
    made.setAlpha(alpha)
    return made
