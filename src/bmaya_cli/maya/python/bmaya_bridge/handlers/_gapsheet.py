"""The sheets of `diff` that show where a surface is off: tiles in clay and heat, the places
ringed and numbered, and one camera for both surfaces of a close-up."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import bendview, softrender, surfacegap
from bmaya_bridge.bendview import Eye
from bmaya_bridge.handlers import _heat, _images, _pixels, _sampling, views
from bmaya_bridge.handlers._board import INK, ISSUE, MUTED, Board
from bmaya_bridge.handlers._common import hex_color, unit_per_cm
from bmaya_bridge.handlers._heat import Painted
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.handlers._rows import Box, in_unit
from bmaya_bridge.projection import View, project

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

CAPTION = 58
TITLE = 17
DETAIL = 15
LARGEST_TILE = 900
RING = 15.0
# Shares of the whole for the least a close-up shows and for the most a wide place gets, and how
# much of the place's own size it shows.
AROUND = 0.1
WIDEST = 0.3
ROOM = 2.4
# A figure is hard to know from above or below, so another side is taken unless it is much worse.
STEEP = 0.3
# A shift of a fifth of the picture is as plain as it gets.
PLAIN = 5.0
SPOTS = 40
# Half of a picture from any eye, in longest sides of the box.
AIR = 0.55


class Ring(NamedTuple):
    """A place to ring; `start` draws a line from there to it. With `normal`, the way its surface
    looks, the ring is left out of views from behind."""

    at: np.ndarray
    text: str = ""
    start: np.ndarray | None = None
    normal: np.ndarray | None = None


class Picture(NamedTuple):
    """One tile: what is in it, in centimeters, the box it frames and the view it is seen from: one
    of the straight ones by name, or an eye of any direction."""

    meshes: list[Painted]
    box: Box
    view: str | Eye
    title: str
    detail: str
    rings: list[Ring]


def box_of(meshes: list[Painted]) -> Box:
    points = np.concatenate([mesh.points for mesh in meshes])
    return tuple(points.min(axis=0).tolist()), tuple(points.max(axis=0).tolist())


def box_around(spots: np.ndarray, span: float, whole: Box) -> Box:
    """What a close-up of the spots shows: the size of the place and some of what is around it."""
    middle = (spots.min(axis=0) + spots.max(axis=0)) / 2.0
    longest = float(np.ptp(spots, axis=0).max())
    size = views.longest_side(whole)
    wide = min(ROOM * span, WIDEST * size)
    half = min(max(ROOM * longest, wide, AROUND * size), size) / 2.0
    return tuple((middle - half).tolist()), tuple((middle + half).tolist())


def eyes() -> dict[str, np.ndarray]:
    """From where every straight view looks, as a direction in the world."""
    up = _sampling.up_index()
    front = np.array((0.0, 0.0, 1.0)) if up == 1 else np.array((0.0, -1.0, 0.0))
    right = np.array((1.0, 0.0, 0.0))
    top = np.eye(3)[up]
    return {
        "front": front,
        "right": right,
        "left": -right,
        "back": -front,
        "top": top,
        "bottom": -top,
    }


class Look(NamedTuple):
    """Spots of a surface that a close-up is to show, and the meshes that may hide them."""

    spots: np.ndarray
    meshes: list[Painted]


def best_view(looks: list[Look], shift: np.ndarray, box: Box) -> str:
    """The side that sees most of the spots of every look; when the shift is long enough to be seen
    in a picture of the box, also most of it."""
    length = float(np.linalg.norm(shift))
    plain = min(1.0, PLAIN * length / views.longest_side(box))
    chosen = [(joined(look.meshes), look.spots[:: 1 + len(look.spots) // SPOTS]) for look in looks]

    def shown(name: str) -> float:
        eye = eyes()[name]
        flat = float(np.linalg.norm(shift - eye * float(shift @ eye))) / max(length, 1e-12)
        clear = [surfacegap.seen_from(eye, mesh, spots) for mesh, spots in chosen]
        seen = sum(clear) / len(clear) + 0.5 * plain * flat
        return seen - STEEP if name in ("top", "bottom") else seen

    return max(eyes(), key=shown)


def joined(meshes: list[Painted]) -> surfacegap.Mesh:
    starts = np.cumsum([0, *(len(mesh.points) for mesh in meshes)])
    triangles = [mesh.triangles + start for mesh, start in zip(meshes, starts, strict=False)]
    return surfacegap.Mesh(
        np.concatenate([mesh.points for mesh in meshes]), np.concatenate(triangles)
    )


def draw(
    tag: str,
    pictures: list[Picture | None],
    columns: int,
    longest: int,
    footer: list[dict[str, Any]],
) -> dict[str, Any]:
    """The pictures in lines of `columns`; None leaves a tile empty."""
    tile = min(longest // columns, LARGEST_TILE)
    whole = box_of([mesh for picture in pictures if picture for mesh in picture.meshes])
    images = [
        ("", picture_image(picture, whole, tile) if picture else empty_image(tile))
        for picture in pictures
    ]
    path = _images.new_image_path(tag)
    lines = math.ceil(len(images) / columns)
    strip = _images.legend_strip(footer, columns * tile, tile)
    size = (tile, tile + CAPTION)
    heights = [tile + CAPTION] * lines
    width, height = _images.compose_sheet(images, columns, size, path, strip, heights)
    return {"path": path, "width": width, "height": height}


def empty_image(tile: int) -> QImage:
    gui = qt_gui()
    image = gui.QImage(tile, tile + CAPTION, gui.QImage.Format_RGB32)
    image.fill(gui.QColor(*_images.PAPER))
    return image


def picture_image(picture: Picture, whole: Box, tile: int) -> QImage:
    view = view_of(picture, whole, tile)
    scale = 2 if tile <= views.SMOOTH_TILE else 1
    body = views.to_image(_heat.draw(picture.meshes, view, tile * scale, scale), tile)

    gui = qt_gui()
    image = empty_image(tile)
    painter = gui.QPainter(image)
    try:
        painter.drawImage(0, CAPTION, body)
        painter.setClipRect(0, CAPTION, tile, tile)
        painter.translate(0, CAPTION)
        board = Board(painter, "")
        for ring in picture.rings:
            draw_ring(board, ring, view, tile)
        painter.resetTransform()
        painter.setClipping(False)
        board.text(14, 24, picture.title, TITLE, INK, bold=True, room=tile - 28)
        board.text(14, 46, picture.detail, DETAIL, MUTED, room=tile - 28)
    finally:
        painter.end()
    return image


def view_of(picture: Picture, whole: Box, tile: int) -> View:
    if isinstance(picture.view, Eye):
        low, high = np.array(picture.box)
        return bendview.view_of(picture.view, (low + high) / 2.0, AIR * float(max(high - low)))
    per_unit = unit_per_cm()
    entry = views.Tile("place", picture.view, False)
    boxes = in_unit(picture.box, per_unit), in_unit(whole, per_unit)
    with views.view_cameras([entry], boxes[0], None, boxes[1]) as cameras:
        return _sampling.camera_view(cameras[entry.label], tile, tile)


def draw_ring(board: Board, ring: Ring, view: View, tile: int) -> None:
    eye = _pixels.rotation(view)[:, 2]
    at = project(tuple(ring.at.tolist()), view, tile, tile)
    if at is None or (ring.normal is not None and float(ring.normal @ eye) <= 0.0):
        return
    painter = board.painter
    start = None
    if ring.start is not None:
        start = project(tuple(ring.start.tolist()), view, tile, tile)
    painter.setBrush(board.core.Qt.NoBrush)
    for color, wider in ((softrender.BACKGROUND, 3.0), (INK, 0.0)):
        if start:
            board.line(start, at, color, 2.5 + wider)
        painter.setPen(board.gui.QPen(board.gui.QColor(*color), 2.5 + wider))
        painter.drawEllipse(board.core.QPointF(*at), RING, RING)
    if ring.text:
        x = at[0] + RING + 12.0
        if x > tile - 24:
            x = at[0] - RING - 12.0
        board.dot((x, at[1]), 10.0, ISSUE)
        board.text(x, at[1] + 5.0, ring.text, 14, INK, bold=True, align="middle")


def heat_legend(longest: float, nothing: str) -> list[dict[str, Any]]:
    """The colors of a sheet whose largest value is `longest`, in the scene unit."""
    unit = cmds.currentUnit(query=True, linear=True)
    entries = [{"name": nothing, "color": hex_color(_heat.color_at(0.0))}]
    if longest:
        entries += [
            {"name": f"{short(longest * root**2)} {unit}", "color": hex_color(_heat.color_at(root))}
            for root in (0.2, 0.5, 0.75, 1.0)
        ]
    return entries


def short(value: float) -> str:
    """Three figures are enough to read a picture by."""
    return f"{value:.3g}"
