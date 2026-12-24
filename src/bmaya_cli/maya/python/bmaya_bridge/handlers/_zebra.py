"""Reflection stripes on meshes: every pixel is dark or light by where its reflected ray goes, from
the corner normals a game shades with. No maya import."""

from __future__ import annotations

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.handlers import _pixels
from bmaya_bridge.projection import View

# Dark stripes between a ray that leaves straight down the picture and one straight up.
STRIPES = 12
DARK = (38, 45, 62)
LIGHT = (253, 253, 252)
# The share of a stripe its edge blends over at least.
EDGE_LEAST = 0.05
# Brightness where the surface turns away from the eye.
EDGE_ON = 0.55


def draw(
    parts: list[softrender.Part],
    normals: list[np.ndarray],
    triangle_corners: list[np.ndarray],
    view: View,
    size: int,
) -> softrender.Canvas:
    """The parts in stripes. Per part, `normals` has a world normal per face corner and
    `triangle_corners` the face corner of every item of its `triangles`."""
    spots, kept = _pixels.in_front(parts, view, size)
    turned = _pixels.by_triangle(normals, triangle_corners)[kept] @ _pixels.rotation(view)

    canvas = _pixels.nearest(spots, size)
    turns = np.full(size * size, np.nan)
    light = np.empty(size * size)
    for seen in _pixels.seen(canvas, spots, view):
        turns[seen.pixels], light[seen.pixels] = reflections(
            seen, turned[seen.triangles], view, size
        )

    covered = _pixels.covered(canvas)
    crowding = change(turns.reshape(size, size)).ravel()[covered]
    share = _pixels.stripe(turns[covered], crowding, EDGE_LEAST)
    tone = np.array(DARK) + (np.array(LIGHT) - np.array(DARK)) * share[:, None]
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32)
    pixels[covered] = _pixels.packed(tone * light[covered][:, None])
    return canvas


def reflections(
    seen: _pixels.Seen, normals: np.ndarray, view: View, size: int
) -> tuple[np.ndarray, np.ndarray]:
    """Which stripe each pixel reflects, as a running number (0, a level ray, is in the middle of a
    light one), and how light the surface is there. `normals` has the corners of its triangle."""
    normal, eye, facing = _pixels.facing(seen, normals, view, size)
    reflected_up = 2.0 * facing * normal[:, 1] - eye[:, 1]
    # All stripes are equally wide in degrees.
    turns = np.arcsin(np.clip(reflected_up, -1.0, 1.0)) / np.pi * STRIPES
    return turns, _pixels.light(facing, seen.areas, EDGE_ON)


def change(turns: np.ndarray) -> np.ndarray:
    """How many stripes pass from a pixel to the next. The smaller of both sides counts, so the
    rim of a shape or a hard edge is not taken for a crowd of stripes."""
    down = np.abs(np.diff(turns, axis=0, prepend=np.nan, append=np.nan))
    across = np.abs(np.diff(turns, axis=1, prepend=np.nan, append=np.nan))
    return np.fmax(
        np.fmax(np.fmin(down[:-1], down[1:]), np.fmin(across[:, :-1], across[:, 1:])), 0.0
    )
