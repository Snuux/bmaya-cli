"""Plain grey clay under one soft light that goes with the camera, smooth or faceted as a game
shades it: only the form is seen. No maya import."""

from __future__ import annotations

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.handlers import _pixels
from bmaya_bridge.projection import View

CLAY = np.array((230.0, 228.0, 224.0))
# In camera space: over the left shoulder of the viewer.
LIGHT = np.array((-0.52, 0.66, 0.54))
# The least light a side turned away from it gets, and how fast it falls off.
SHADE = 0.34
FALLOFF = 1.25


def draw(
    parts: list[softrender.Part],
    normals: list[np.ndarray],
    triangle_corners: list[np.ndarray],
    view: View,
    size: int,
) -> softrender.Canvas:
    """The arguments are those of `_zebra.draw`."""
    spots, kept = _pixels.in_front(parts, view, size)
    turned = _pixels.by_triangle(normals, triangle_corners)[kept] @ _pixels.rotation(view)

    canvas = _pixels.nearest(spots, size)
    light = np.empty(size * size)
    for seen in _pixels.seen(canvas, spots, view):
        light[seen.pixels] = lit(seen, turned[seen.triangles], view, size)

    covered = _pixels.covered(canvas)
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32)
    pixels[covered] = _pixels.packed(CLAY * light[covered][:, None])
    return canvas


def lit(seen: _pixels.Seen, normals: np.ndarray, view: View, size: int) -> np.ndarray:
    """How light every pixel is; the inside of a surface is darker, as in the other styles."""
    normal, _, _ = _pixels.facing(seen, normals, view, size)
    front = seen.areas.sum(axis=1) < 0
    toward = np.where(front, 1.0, -1.0) * (normal @ (LIGHT / np.linalg.norm(LIGHT)))
    # Half of the light wraps round the form, so the far side keeps its shape too.
    wrapped = np.clip(toward * 0.5 + 0.5, 0.0, 1.0) ** FALLOFF
    light = SHADE + (1.0 - SHADE) * wrapped
    return np.where(front, light, light * softrender.BACK_FACE)
