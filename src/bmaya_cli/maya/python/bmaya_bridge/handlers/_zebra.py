"""Reflection stripes on meshes: every pixel is dark or light by where its reflected ray goes, from
the corner normals a game shades with. No maya import."""

from __future__ import annotations

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.projection import View

# Dark stripes between a ray that leaves straight down the picture and one straight up.
STRIPES = 12
DARK = (38, 45, 62)
LIGHT = (253, 253, 252)
# The edge of a stripe blends over this many pixels, and over this share of a stripe at least.
EDGE_PIXELS = 1.6
EDGE_LEAST = 0.05
# Brightness where the surface turns away from the eye, so the shape reads between the stripes.
EDGE_ON = 0.55
BEHIND = (np.nan, np.nan, np.nan)
# Pixels shaded in one go: about 100 MB of working arrays.
BATCH_PIXELS = 500_000


def draw(
    parts: list[softrender.Part],
    normals: list[np.ndarray],
    triangle_corners: list[np.ndarray],
    view: View,
    size: int,
) -> softrender.Canvas:
    """The parts in stripes. Per part, `normals` has a world normal per face corner and
    `triangle_corners` the face corner of every item of its `triangles`."""
    drawn = [
        in_front(part, normals[index][triangle_corners[index]], view, size)
        for index, part in enumerate(parts)
    ]
    spots = np.concatenate([each[0] for each in drawn])
    turned = np.concatenate([each[1] for each in drawn]) @ rotation(view)

    # The canvas first holds the number of the triangle nearest to the eye, then its color.
    canvas = softrender.Canvas(size, size)
    for index, (a, b, c) in enumerate(spots.tolist()):
        softrender.fill_triangle(canvas, a, b, c, index)

    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32)
    covered = np.flatnonzero(np.frombuffer(canvas.depth) != softrender.NOWHERE)
    turns = np.full(size * size, np.nan)
    light = np.empty(len(covered))
    for start in range(0, len(covered), BATCH_PIXELS):
        batch = covered[start : start + BATCH_PIXELS]
        nearest = pixels[batch]
        turns[batch], light[start : start + BATCH_PIXELS] = reflections(
            batch, spots[nearest], turned[nearest], view, size
        )

    share = stripe(turns[covered], change(turns.reshape(size, size)).ravel()[covered])
    tone = np.array(DARK) + (np.array(LIGHT) - np.array(DARK)) * share[:, None]
    pixels[covered] = packed(tone * light[:, None])
    return canvas


def in_front(
    part: softrender.Part, normals: np.ndarray, view: View, size: int
) -> tuple[np.ndarray, np.ndarray]:
    """Canvas spots and normals, (n, 3, 3) each, of the triangles wholly in front of the camera."""
    placed = [softrender.place(point, view, size, size) for point in part.points]
    spots = np.array([BEHIND if each is None else each[0] for each in placed])
    triangles = np.array(part.triangles, dtype=np.int64).reshape(-1, 3)
    corners = spots[triangles]
    kept = np.isfinite(corners).all(axis=(1, 2))
    return corners[kept], normals.reshape(-1, 3, 3)[kept]


def rotation(view: View) -> np.ndarray:
    return np.array(view.inverse).reshape(4, 4)[:3, :3]


def unit(vectors: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(lengths, 1e-12)


def eye_directions(x: np.ndarray, y: np.ndarray, view: View, size: int) -> np.ndarray:
    """Per pixel, the unit vector from the surface to the eye, in camera space."""
    if view.ortho:
        return np.broadcast_to([0.0, 0.0, 1.0], (len(x), 3))
    across = view.left + x / size * (view.right - view.left)
    up = view.top - y / size * (view.top - view.bottom)
    return unit(np.stack([-across, -up, np.ones(len(x))], axis=1))


def reflections(
    pixels: np.ndarray, spots: np.ndarray, normals: np.ndarray, view: View, size: int
) -> tuple[np.ndarray, np.ndarray]:
    """Which stripe each pixel reflects, as a running number, and how light the surface is there.
    A pixel is inside the triangle given by its row of `spots` and `normals`."""
    x = pixels % size + 0.5
    y = pixels // size + 0.5
    areas = corner_areas(spots, x, y)
    shares = areas / areas.sum(axis=1, keepdims=True)
    if not view.ortho:
        # Nearness is 1 / distance: this makes the shares right on the surface, not on the picture.
        shares = shares * spots[:, :, 2]
    normal = unit(np.einsum("ij,ijk->ik", shares, normals))

    eye = eye_directions(x, y, view, size)
    facing = (normal * eye).sum(axis=1)
    reflected_up = 2.0 * facing * normal[:, 1] - eye[:, 1]

    front = areas.sum(axis=1) < 0
    light = EDGE_ON + (1.0 - EDGE_ON) * np.abs(facing)
    light = np.where(front, light, light * softrender.BACK_FACE)
    # All stripes are equally wide in degrees.
    turns = np.arcsin(np.clip(reflected_up, -1.0, 1.0)) / np.pi * STRIPES
    return turns, light


def change(turns: np.ndarray) -> np.ndarray:
    """How many stripes pass from a pixel to the next. The smaller of both sides counts, so the
    rim of a shape or a hard edge is not taken for a crowd of stripes."""
    down = np.abs(np.diff(turns, axis=0, prepend=np.nan, append=np.nan))
    across = np.abs(np.diff(turns, axis=1, prepend=np.nan, append=np.nan))
    return np.fmax(
        np.fmax(np.fmin(down[:-1], down[1:]), np.fmin(across[:, :-1], across[:, 1:])), 0.0
    )


def corner_areas(spots: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per corner, twice the signed area of the triangle its opposite edge makes with the pixel.
    They add up to that of the whole triangle, which is negative when it is seen from the front."""
    areas = np.empty((len(x), 3))
    for corner in range(3):
        start = spots[:, (corner + 1) % 3]
        end = spots[:, (corner + 2) % 3]
        along_x = end[:, 0] - start[:, 0]
        along_y = end[:, 1] - start[:, 1]
        areas[:, corner] = along_x * (y - start[:, 1]) - (x - start[:, 0]) * along_y
    return areas


def stripe(turns: np.ndarray, per_pixel: np.ndarray) -> np.ndarray:
    """0 in a dark stripe and 1 in a light one; a level ray, 0, is in the middle of a light one.
    Stripes thinner than two pixels melt into an even grey instead of a moire."""
    from_edge = np.abs(turns % 1.0 - 0.5) - 0.25
    width = np.maximum(per_pixel * EDGE_PIXELS, EDGE_LEAST)
    sharp = np.clip(from_edge / width + 0.5, 0.0, 1.0)
    melted = np.clip(per_pixel * 4.0 - 1.0, 0.0, 1.0)
    return sharp + (0.5 - sharp) * melted


def packed(tones: np.ndarray) -> np.ndarray:
    """0xffRRGGBB pixels, as `softrender.pack` makes them."""
    channels = tones.astype(np.uint32)
    return 0xFF000000 | (channels[:, 0] << 16) | (channels[:, 1] << 8) | channels[:, 2]
