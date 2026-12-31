"""TARGET on the sheet of `bmaya wrap`: the same views as of the result, one under the other, so
that a look answers whether BASE took that shape."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.handlers import _finish, _images, _sampling
from bmaya_bridge.handlers._common import unit_per_cm
from bmaya_bridge.handlers._rows import Box, in_unit
from bmaya_bridge.handlers.views import plan_tiles, to_image, view_cameras

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

    from bmaya_bridge.wrapping.mesh import Mesh, Points

TARGET_COLOR = (206, 214, 226)
"""A little bluer than the result, so the two rows are not taken for one another."""
FINE = 400
"""A target of more triangles than show is drawn with its vertices joined within this share of
what the tile holds."""
MOST = 200_000


def row_of(target: Mesh, views: list[str], tile: int, box: Box, points: Points | None) -> QImage:
    """The target from `views`, `tile` pixels each, in world space. `points` are those of the
    result when the whole of it was drawn, None for a close-up of the box."""
    per_unit = unit_per_cm()
    around = None if points is None else points * per_unit
    tiles = plan_tiles(views, None)
    columns = columns_of(len(views))
    drawn = _within_sight(target, box)
    part = softrender.Part(
        [tuple(point) for point in drawn.points.tolist()],
        drawn.triangles.ravel().tolist(),
        [],
        TARGET_COLOR,
    )
    scale = 2 if tile <= 800 and len(drawn.triangles) * len(views) <= 600_000 else 1
    images: list[tuple[str, Any]] = []
    with view_cameras(tiles, in_unit(box, per_unit), around) as cameras:
        for entry in tiles:
            view = _sampling.camera_view(cameras[entry.label], tile, tile)
            pixels = tile * scale
            canvas = softrender.render([part], view, pixels, pixels, "parts", False, scale)
            _finish.finish(canvas, view, scale, True, [])
            images.append((f"TARGET {entry.label}", to_image(canvas, tile)))

    path = _images.new_image_path("wrap_target")
    if points is None:
        heights = None
    else:
        images, heights = _images.trimmed(images, columns, tile, alike=False)
    _images.compose_sheet(images, columns, (tile, tile), path, None, heights)
    sheet = _images.load_opaque(path)
    os.remove(path)
    return sheet


def columns_of(views: int) -> int:
    """How many tiles stand in a row on a `views` sheet."""
    return views if views <= 3 else int(np.ceil(np.sqrt(views)))


def _within_sight(target: Mesh, box: Box) -> Mesh:
    """The target, thinned to what a tile framed on the box can show."""
    from bmaya_bridge.wrapping.partplace import coarse

    if len(target.triangles) <= MOST:
        return target
    size = float(np.linalg.norm(np.subtract(box[1], box[0])))
    return coarse(target, size / FINE)
