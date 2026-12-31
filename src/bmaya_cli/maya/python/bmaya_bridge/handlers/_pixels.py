"""Which triangle each pixel of a tile shows and where on it the pixel lies, for the styles that are
shaded pixel by pixel. In numpy, no maya import."""

from __future__ import annotations

from collections.abc import Iterator
from typing import NamedTuple

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.projection import View

# The styles of `views` drawn this way: from the corner normals, without edges or a section.
STYLES = ("zebra", "checker", "clay")
# The edge of a stripe blends over this many pixels.
EDGE_PIXELS = 1.6
BEHIND = (np.nan, np.nan, np.nan)
# Pixels shaded in one go: about 100 MB of working arrays.
BATCH_PIXELS = 500_000


class Seen(NamedTuple):
    """Pixels, by their number on the canvas, each with its middle, the number of the triangle
    nearest to the eye, that triangle's corners on the canvas, `corner_areas`, and how much of each
    corner the surface has there. The shares are right to each other but do not add up to 1."""

    pixels: np.ndarray
    x: np.ndarray
    y: np.ndarray
    triangles: np.ndarray
    spots: np.ndarray
    areas: np.ndarray
    shares: np.ndarray


class Slopes(NamedTuple):
    """Per triangle, how much its values, blended by the shares, and the shares together go up from
    a pixel to the next one across the picture and down it: (n, 2, k) and (n, 2, 1)."""

    values: np.ndarray
    shares: np.ndarray


def in_front(parts: list[softrender.Part], view: View, size: int) -> tuple[np.ndarray, np.ndarray]:
    """Canvas spots, (n, 3, 3), of the triangles wholly in front of the camera, and which of all
    the triangles of the parts these are."""
    corners = []
    for part in parts:
        placed = [softrender.place(point, view, size, size) for point in part.points]
        spots = np.array([BEHIND if each is None else each[0] for each in placed])
        corners.append(spots[np.array(part.triangles, dtype=np.int64).reshape(-1, 3)])
    every = np.concatenate(corners)
    kept = np.isfinite(every).all(axis=(1, 2))
    return every[kept], kept


def by_triangle(values: list[np.ndarray], triangle_corners: list[np.ndarray]) -> np.ndarray:
    """Vectors given per part and face corner, as (n, 3, 3): per triangle and its corner.
    `triangle_corners` has the face corner of every item of a part's `triangles`."""
    picked = [values[index][corners] for index, corners in enumerate(triangle_corners)]
    return np.concatenate(picked).reshape(-1, 3, 3)


def nearest(spots: np.ndarray, size: int) -> softrender.Canvas:
    """A canvas that holds the number of the triangle nearest to the eye instead of a color."""
    canvas = softrender.Canvas(size, size)
    for index, (a, b, c) in enumerate(spots.tolist()):
        softrender.fill_triangle(canvas, a, b, c, index)
    return canvas


def covered(canvas: softrender.Canvas) -> np.ndarray:
    return np.flatnonzero(np.frombuffer(canvas.depth) != softrender.NOWHERE)


def seen(canvas: softrender.Canvas, spots: np.ndarray, view: View) -> Iterator[Seen]:
    """The covered pixels of a `nearest` canvas, in batches. The pixels of a batch may be written
    over while it is worked on."""
    numbers = np.frombuffer(canvas.pixels, dtype=np.uint32)
    every = covered(canvas)
    for start in range(0, len(every), BATCH_PIXELS):
        pixels = every[start : start + BATCH_PIXELS]
        triangles = numbers[pixels]
        corners = spots[triangles]
        x = pixels % canvas.width + 0.5
        y = pixels // canvas.width + 0.5
        areas = corner_areas(corners, x, y)
        shares = areas / areas.sum(axis=1, keepdims=True) * weights(corners, view)
        yield Seen(pixels, x, y, triangles, corners, areas, shares)


def weights(spots: np.ndarray, view: View) -> np.ndarray:
    """What makes shares on the picture right on the surface: nearness, which is 1 / distance."""
    return np.ones(spots.shape[:2]) if view.ortho else spots[:, :, 2]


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


def blended(shares: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Vectors given per pixel and corner, blended by the shares of the corners."""
    return np.einsum("ij,ijk->ik", shares, values)


def slopes(spots: np.ndarray, values: np.ndarray, view: View) -> Slopes:
    """`values` are vectors per triangle and corner, `spots` the corners on the canvas."""
    sides = np.roll(spots, -2, axis=1) - np.roll(spots, -1, axis=1)
    of_areas = np.stack([-sides[:, :, 1], sides[:, :, 0]], axis=1)
    origin = np.zeros(len(spots))
    areas = corner_areas(spots, origin, origin).sum(axis=1)
    # A triangle seen from its edge has no area and no pixels.
    areas = np.where(areas == 0.0, 1.0, areas)
    of_shares = of_areas * (weights(spots, view) / areas[:, None])[:, None, :]
    return Slopes(of_shares @ values, of_shares.sum(axis=2, keepdims=True))


def values_at(seen: Seen, values: np.ndarray, rises: Slopes) -> tuple[np.ndarray, np.ndarray]:
    """The values, given as for `slopes`, at every pixel, and how far each goes from there to the
    next pixel in the direction on the picture where it goes furthest."""
    total = seen.shares.sum(axis=1, keepdims=True)
    at = blended(seen.shares, values[seen.triangles]) / total
    rise = rises.values[seen.triangles] - at[:, None, :] * rises.shares[seen.triangles]
    return at, np.hypot(rise[:, 0], rise[:, 1]) / np.abs(total)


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


def facing(
    seen: Seen, normals: np.ndarray, view: View, size: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per pixel, the normal, the direction to the eye and the cosine between them, from the
    camera-space normals at the corners of its triangle."""
    normal = unit(blended(seen.shares, normals))
    eye = eye_directions(seen.x, seen.y, view, size)
    return normal, eye, (normal * eye).sum(axis=1)


def light(facing: np.ndarray, areas: np.ndarray, edge_on: float) -> np.ndarray:
    """How light the surface is, from the cosine between its normal and the eye; `edge_on` is the
    light where it turns away from the eye, so a shape reads between the stripes."""
    front = areas.sum(axis=1) < 0
    found = edge_on + (1.0 - edge_on) * np.abs(facing)
    return np.where(front, found, found * softrender.BACK_FACE)


def stripe(turns: np.ndarray, per_pixel: np.ndarray, least: float) -> np.ndarray:
    """0 and 1 by turns, half a turn each, with a whole number in the middle of a 1. An edge blends
    over `least` of a turn or more. Stripes thinner than two pixels melt into an even 0.5 instead
    of a moire."""
    from_edge = np.abs(turns % 1.0 - 0.5) - 0.25
    width = np.maximum(per_pixel * EDGE_PIXELS, least)
    sharp = np.clip(from_edge / width + 0.5, 0.0, 1.0)
    melted = np.clip(per_pixel * 4.0 - 1.0, 0.0, 1.0)
    return sharp + (0.5 - sharp) * melted


def packed(tones: np.ndarray) -> np.ndarray:
    """0xffRRGGBB pixels, as `softrender.pack` makes them."""
    channels = tones.astype(np.uint32)
    return 0xFF000000 | (channels[:, 0] << 16) | (channels[:, 1] << 8) | channels[:, 2]
