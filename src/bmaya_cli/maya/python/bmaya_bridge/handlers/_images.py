from __future__ import annotations

import math
import os
import tempfile
import time
from typing import TYPE_CHECKING, Any

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._qt import qt_core, qt_gui

if TYPE_CHECKING:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QImage, QPainter

LABEL_HEIGHT = 24
LABEL_GAP = 10
# Rows of tiles are cut down to what is drawn in them when that saves this share of their height.
TRIM_FROM = 0.15
TRIM_MARGIN = 0.05
PAPER = softrender.BACKGROUND
RULE = (0, 0, 0, 26)
INK = (52, 58, 70)


def output_dir() -> str:
    folder = os.path.join(tempfile.gettempdir(), "bmaya")
    os.makedirs(folder, exist_ok=True)
    return folder


def new_image_path(tag: str) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    millis = int(time.time() * 1000) % 1000
    return os.path.join(output_dir(), f"{tag}-{stamp}-{millis:03d}.png").replace("\\", "/")


def load_opaque(path: str) -> QImage:
    # Playblast PNGs have a transparent background; RGB32 drops the alpha so the background shows.
    gui = qt_gui()
    return gui.QImage(path).convertToFormat(gui.QImage.Format_RGB32)


def compose_sheet(
    tiles: list[tuple[str, QImage]],
    columns: int,
    size: tuple[int, int],
    path: str,
    footer: QImage | None = None,
    heights: list[int] | None = None,
) -> tuple[int, int]:
    """Lays labelled images out in a grid with `footer` under it, saves it and returns its size.
    `heights` is given for lines that are not as high as `size`."""
    gui = qt_gui()
    core = qt_core()
    width, height = size
    lines = [tiles[start : start + columns] for start in range(0, len(tiles), columns)]
    heights = heights or [height] * len(lines)
    tops = [sum(heights[:line]) for line in range(len(lines) + 1)]
    extra = footer.height() if footer else 0
    sheet = gui.QImage(columns * width, tops[-1] + extra, gui.QImage.Format_RGB32)
    sheet.fill(tiles[0][1].pixelColor(0, 0))

    painter = gui.QPainter(sheet)
    try:
        painter.setRenderHint(gui.QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(LABEL_HEIGHT - 10)
        font.setWeight(gui.QFont.DemiBold)
        painter.setFont(font)
        for line, row in enumerate(lines):
            for column, (label, image) in enumerate(row):
                place = core.QRect(column * width, tops[line], width, heights[line])
                painter.drawImage(place, image)
                if label:
                    draw_label(painter, label, place, image)
        painter.setRenderHint(gui.QPainter.Antialiasing, False)
        painter.setPen(gui.QPen(gui.QColor(*RULE), 1))
        for column in range(1, columns):
            painter.drawLine(column * width, 0, column * width, tops[-1])
        for top in tops[1:-1]:
            painter.drawLine(0, top, columns * width, top)
        if footer:
            painter.drawImage(0, tops[-1], footer)
    finally:
        painter.end()
    if not sheet.save(path, "PNG"):
        raise BridgeError(f"Could not write the contact sheet to {path}.")
    return sheet.width(), sheet.height()


def under_label(image: QImage) -> QImage:
    """The image with a band above it for its label, for tiles that are filled to the edge."""
    gui = qt_gui()
    band = LABEL_HEIGHT + LABEL_GAP
    out = gui.QImage(image.width(), image.height() + band, gui.QImage.Format_RGB32)
    out.fill(gui.QColor(*softrender.BACKGROUND))
    painter = gui.QPainter(out)
    painter.drawImage(0, band, image)
    painter.end()
    return out


def draw_label(painter: QPainter, label: str, place: QRect, image: QImage) -> None:
    """The label on a chip in the tile's corner, light on a dark picture and dark on a light one."""
    gui = qt_gui()
    core = qt_core()
    metrics = painter.fontMetrics()
    label = metrics.elidedText(label, core.Qt.ElideMiddle, place.width() - 2 * LABEL_GAP - 20)
    chip = core.QRectF(
        place.x() + LABEL_GAP,
        place.y() + LABEL_GAP,
        metrics.horizontalAdvance(label) + 18,
        LABEL_HEIGHT,
    )
    dark = gui.qGray(image.pixel(LABEL_GAP, LABEL_GAP)) < 128
    painter.setPen(core.Qt.NoPen)
    painter.setBrush(gui.QColor(20, 22, 28, 190) if dark else gui.QColor(255, 255, 255, 225))
    painter.drawRoundedRect(chip, LABEL_HEIGHT / 2.0, LABEL_HEIGHT / 2.0)
    painter.setPen(gui.QColor(240, 242, 245) if dark else gui.QColor(*INK))
    painter.drawText(chip, core.Qt.AlignCenter, label)


def trimmed(
    tiles: list[tuple[str, QImage]], columns: int, size: int, alike: bool = False
) -> tuple[list[tuple[str, QImage]], list[int]]:
    """Square tiles, each line cut to what is drawn in it, and the heights of the lines. A wide
    model leaves most of a square empty. `alike` cuts every line in the same place, for lines
    that show one model in several states."""
    cut = []
    heights = []
    margin = round(size * TRIM_MARGIN)
    spans = [drawn_rows(image) for _, image in tiles]
    for start in range(0, len(tiles), columns):
        line = tiles[start : start + columns]
        drawn = [found for found in (spans if alike else spans[start : start + columns]) if found]
        top = max(0, min((first for first, _ in drawn), default=0) - margin - LABEL_HEIGHT)
        bottom = min(size, max((last for _, last in drawn), default=size) + margin)
        if bottom - top > size * (1.0 - TRIM_FROM):
            top, bottom = 0, size
        cut += [(label, image.copy(0, top, size, bottom - top)) for label, image in line]
        heights.append(bottom - top)
    return cut, heights


def drawn_rows(image: QImage) -> tuple[int, int] | None:
    """The first and the last pixel row that is not all background."""
    data = np.frombuffer(image.constBits(), dtype=np.uint32)
    pixels = data.reshape(image.height(), image.bytesPerLine() // 4)[:, : image.width()]
    rows = np.flatnonzero((pixels != pixels[0, 0]).any(axis=1))
    return (int(rows[0]), int(rows[-1]) + 1) if len(rows) else None


def legend_strip(parts: list[dict[str, Any]], width: int, tile: int) -> QImage:
    """The legend as a strip for the foot of the sheet, so it never covers the model. An entry
    without a color is a remark."""
    gui = qt_gui()
    core = qt_core()
    font = gui.QFont()
    font.setPixelSize(max(12, tile // 48))
    metrics = gui.QFontMetrics(font)
    row = metrics.height() + 6
    side = metrics.ascent()
    widest = max(metrics.horizontalAdvance(part["name"]) for part in parts)
    cell = side + 7 + widest + metrics.height()
    columns = max(1, (width - 2 * LABEL_GAP) // cell)
    lines = math.ceil(len(parts) / columns)
    strip = gui.QImage(width, lines * row + 18, gui.QImage.Format_RGB32)
    strip.fill(gui.QColor(*PAPER))
    painter = gui.QPainter(strip)
    try:
        painter.setRenderHint(gui.QPainter.Antialiasing)
        painter.setFont(font)
        painter.setPen(gui.QPen(gui.QColor(*RULE), 1))
        painter.drawLine(0, 0, width, 0)
        for index, part in enumerate(parts):
            x = LABEL_GAP + 4 + (index % columns) * cell
            y = 9 + (index // columns) * row
            if part["color"]:
                swatch = core.QRectF(x, y + (metrics.height() - side) / 2.0, side, side)
                painter.setPen(core.Qt.NoPen)
                painter.setBrush(gui.QColor(part["color"]))
                painter.drawRoundedRect(swatch, 3, 3)
                x += side + 7
            painter.setPen(gui.QColor(*INK))
            painter.drawText(core.QPointF(x, y + metrics.ascent()), part["name"])
    finally:
        painter.end()
    return strip
