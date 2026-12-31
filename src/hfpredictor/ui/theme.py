"""Chart colours for light and dark desktops."""

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette

from hfpredictor.model.circuit import Usability


@dataclass(frozen=True)
class Theme:
    surface: QColor
    ink: QColor
    soft_ink: QColor
    grid: QColor
    axis: QColor
    line: QColor
    marker: QColor
    # One hue from strong to faint, so the order also shows without colour vision.
    fill: dict[Usability, QColor]
    text: dict[Usability, QColor]


def _theme(*colours: str) -> Theme:
    c = [QColor(colour) for colour in colours]
    return Theme(*c[:7], dict(zip(Usability, c[7:10])), dict(zip(Usability, c[10:13])))


LIGHT = _theme(
    "#ffffff", "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#257de0", "#f47230",
    "#1b64be", "#84b9f3", "#efefef", "#ffffff", "#191919", "#666666",
)  # fmt: skip
DARK = _theme(
    "#191919", "#efefef", "#9c9c9c", "#303030", "#474747", "#338ced", "#e76624",
    "#84b9f3", "#1757ac", "#2b2b2b", "#0b0b0b", "#ffffff", "#9c9c9c",
)  # fmt: skip


def theme_for(palette: QPalette) -> Theme:
    return DARK if palette.color(QPalette.ColorRole.Window).lightness() < 128 else LIGHT
