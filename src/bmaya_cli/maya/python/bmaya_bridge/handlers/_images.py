from __future__ import annotations

import math
import os
import tempfile
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._qt import qt_core, qt_gui

LABEL_HEIGHT = 22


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
) -> tuple[int, int]:
    """Lays labelled images out in a grid with `footer` under it, saves it and returns its size."""
    gui = qt_gui()
    core = qt_core()
    rows = math.ceil(len(tiles) / columns)
    width, height = size
    extra = footer.height() if footer else 0
    sheet = gui.QImage(columns * width, rows * height + extra, gui.QImage.Format_RGB32)
    sheet.fill(gui.QColor(40, 40, 40))

    painter = gui.QPainter(sheet)
    try:
        font = painter.font()
        font.setPixelSize(LABEL_HEIGHT - 6)
        font.setBold(True)
        painter.setFont(font)
        for index, (label, image) in enumerate(tiles):
            x = (index % columns) * width
            y = (index // columns) * height
            painter.drawImage(core.QRect(x, y, width, height), image)
            metrics = painter.fontMetrics()
            label = metrics.elidedText(label, core.Qt.ElideLeft, width - 12)
            label_width = metrics.horizontalAdvance(label) + 12
            box = core.QRect(x, y, label_width, LABEL_HEIGHT)
            painter.fillRect(box, gui.QColor(0, 0, 0, 170))
            painter.setPen(gui.QColor(255, 255, 255))
            painter.drawText(box, core.Qt.AlignCenter, label)
        if footer:
            painter.drawImage(0, rows * height, footer)
    finally:
        painter.end()
    if not sheet.save(path, "PNG"):
        raise BridgeError(f"Could not write the contact sheet to {path}.")
    return sheet.width(), sheet.height()
