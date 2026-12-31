"""A posed body as grey clay with its bad places in color, on nothing. No maya import."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from bmaya_bridge.bendview import Eye, Sight, view_of
from bmaya_bridge.handlers import _clay, _finish, _pixels
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.softrender import NOWHERE, Color

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

SMOOTH = 2
"""Canvas pixels to one of the picture."""
THICKEST = 0.8
HEAT = (
    (0.75, tuple(_clay.CLAY.tolist())),
    (1.1, (250.0, 214.0, 150.0)),
    (2.0, (245.0, 154.0, 27.0)),
    (3.0, (216.0, 62.0, 52.0)),
    (4.5, (150.0, 16.0, 58.0)),
)
"""The color of skin that is so many times worse than usual."""


def heat_color(score: np.ndarray) -> np.ndarray:
    """Red, green and blue from 0 to 255 for every score."""
    at = [stop for stop, _ in HEAT]
    return np.stack(
        [np.interp(score, at, [color[channel] for _, color in HEAT]) for channel in range(3)],
        axis=-1,
    )


def clay_picture(
    sight: Sight,
    heat: np.ndarray,
    eye: Eye,
    middle: np.ndarray,
    half: float,
    side: int,
    haze: tuple[float, Color] | None = None,
) -> QImage:
    """A square `side` pixels wide of what lies `half` round a point. With a `haze` what lies
    farther behind the point than this goes over into this color."""
    view = view_of(eye, middle, half)
    size = side * SMOOTH
    inverse = np.array(view.inverse).reshape(4, 4)
    seen_from = sight.points @ inverse[:3, :3] + inverse[3, :3]
    places = np.stack(
        [
            (seen_from[:, 0] / half + 1.0) / 2.0 * size,
            (1.0 - seen_from[:, 1] / half) / 2.0 * size,
            seen_from[:, 2],
        ],
        axis=1,
    )
    spots = places[sight.triangles]
    flat = spots[:, :, :2]
    inside = ((flat.max(axis=1) > 0.0) & (flat.min(axis=1) < size)).all(axis=1)
    if sight.closed:
        inside &= sight.ways @ eye.toward > 0.0
    spots, triangles = spots[inside], sight.triangles[inside]

    canvas = _pixels.nearest(spots, size)
    turned = sight.normals[triangles] @ _pixels.rotation(view)
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32)
    for seen in _pixels.seen(canvas, spots, view):
        light = _clay.lit(seen, turned[seen.triangles], view, size)
        shares = seen.shares / seen.shares.sum(axis=1, keepdims=True)
        score = (shares * heat[triangles[seen.triangles]]).sum(axis=1)
        pixels[seen.pixels] = _pixels.packed(heat_color(score) * light[:, None])
    _finish.finish(canvas, view, SMOOTH)

    depth = np.frombuffer(canvas.depth)
    if haze:
        far, color = haze
        behind = np.flatnonzero((depth < -far) & (depth != NOWHERE))
        share = THICKEST * np.clip(-depth[behind] / far - 1.0, 0.0, 1.0)[:, None]
        tones = np.stack([pixels[behind] >> shift & 255 for shift in (16, 8, 0)], axis=1)
        pixels[behind] = _pixels.packed(tones + (np.array(color) - tones) * share)
    pixels[depth == NOWHERE] = 0
    kind = qt_gui().QImage
    image = kind(pixels.tobytes(), size, size, size * 4, kind.Format_ARGB32_Premultiplied)
    modes = qt_core().Qt
    return image.scaled(side, side, modes.IgnoreAspectRatio, modes.SmoothTransformation)
