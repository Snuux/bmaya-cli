"""Silhouettes as numpy masks: triangles filled at pixel centers, how far one outline lies
from another in pixels, and the two drawn over each other. No maya import."""

from __future__ import annotations

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.projection import View

NONE, BOTH, ADDED, LOST = 0, 1, 2, 3
COLORS = {
    NONE: softrender.BACKGROUND,
    BOTH: (180, 185, 194),
    ADDED: (52, 118, 196),
    LOST: (218, 62, 66),
}
# Pixel rows of triangles filled in one go: about 100 MB of working arrays.
BATCH_ROWS = 1_000_000
# Shifts are first measured on blocks of COARSE x COARSE pixels; only one under FINE pixels
# is measured again pixel by pixel.
COARSE = 4
FINE = 16


def to_pixels(points: np.ndarray, view: View, size: int) -> np.ndarray:
    """World points (n, 3) to pixel positions (n, 2) in an orthographic view."""
    matrix = np.array(view.inverse, dtype=np.float64).reshape(4, 4)
    camera = points @ matrix[:3, :3] + matrix[3, :3]
    x = (camera[:, 0] - view.left) / (view.right - view.left) * size
    y = (1.0 - (camera[:, 1] - view.bottom) / (view.top - view.bottom)) * size
    return np.stack([x, y], axis=1)


def fill(spots: np.ndarray, triangles: np.ndarray, size: int) -> np.ndarray:
    """A size x size mask of the pixels whose centers lie in a triangle, edges included. Every
    triangle is cut into pixel rows; each row marks where its run starts and ends, and a running
    sum along the row fills the runs."""
    width = size + 1
    marks = np.zeros(size * width, dtype=np.int64)
    if len(triangles):
        a = spots[triangles[:, 0]]
        b = spots[triangles[:, 1]]
        c = spots[triangles[:, 2]]
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        top = np.maximum(np.ceil(np.minimum(np.minimum(a, b), c)[:, 1] - 0.5), 0)
        bottom = np.minimum(np.floor(np.maximum(np.maximum(a, b), c)[:, 1] - 0.5), size - 1)
        drawn = np.flatnonzero((bottom >= top) & (np.abs(area) > 1e-12))
        heights = (bottom[drawn] - top[drawn] + 1).astype(np.int64)
        cuts = np.searchsorted(np.cumsum(heights), np.arange(BATCH_ROWS, heights.sum(), BATCH_ROWS))
        for picked in np.split(drawn, cuts):
            rows, starts, ends = runs(
                a[picked], b[picked], c[picked], top[picked], bottom[picked], size
            )
            marks += np.bincount(rows * width + starts, minlength=len(marks))
            marks -= np.bincount(rows * width + ends + 1, minlength=len(marks))
    return np.cumsum(marks.reshape(size, width)[:, :size], axis=1) > 0


def runs(
    a: np.ndarray, b: np.ndarray, c: np.ndarray, top: np.ndarray, bottom: np.ndarray, size: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per pixel row of every triangle: the row and its first and last covered column."""
    heights = (bottom - top + 1).astype(np.int64)
    which = np.repeat(np.arange(len(heights)), heights)
    rows = np.arange(heights.sum()) - np.repeat(np.cumsum(heights) - heights, heights)
    rows += top[which].astype(np.int64)
    center = rows + 0.5
    left = np.full(len(rows), np.inf)
    right = np.full(len(rows), -np.inf)
    for start, end in ((a, b), (b, c), (c, a)):
        x0, y0 = start[which, 0], start[which, 1]
        x1, y1 = end[which, 0], end[which, 1]
        crosses = ((y0 - center) * (y1 - center) <= 0) & (y0 != y1)
        along = (center - y0) / np.where(crosses, y1 - y0, 1.0)
        x = np.where(crosses, x0 + along * (x1 - x0), np.nan)
        left = np.fmin(left, x)
        right = np.fmax(right, x)
    kept = np.isfinite(left)
    first = np.maximum(np.ceil(left[kept] - 0.5), 0)
    last = np.minimum(np.floor(right[kept] - 0.5), size - 1)
    covered = last >= first
    return (
        rows[kept][covered],
        first[covered].astype(np.int64),
        last[covered].astype(np.int64),
    )


def grown(mask: np.ndarray, corners: bool) -> np.ndarray:
    out = mask.copy()
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    if corners:
        out[1:, 1:] |= mask[:-1, :-1]
        out[1:, :-1] |= mask[:-1, 1:]
        out[:-1, 1:] |= mask[1:, :-1]
        out[:-1, :-1] |= mask[1:, 1:]
    return out


def pooled(mask: np.ndarray, factor: int) -> np.ndarray:
    """A block of factor x factor pixels is set when any of its pixels is."""
    height = -(-mask.shape[0] // factor)
    width = -(-mask.shape[1] // factor)
    padded = np.zeros((height * factor, width * factor), dtype=bool)
    padded[: mask.shape[0], : mask.shape[1]] = mask
    return padded.reshape(height, factor, width, factor).any(axis=(1, 3))


def reach(sources: np.ndarray, target: np.ndarray, cap: int) -> int:
    """How far, in pixels, the farthest source pixel lies from the target, up to `cap`. Far
    ones are measured on pixel blocks, to within a block."""
    if not sources.any():
        return 0
    if not target.any():
        return cap
    rough = steps(pooled(sources, COARSE), pooled(target, COARSE), cap // COARSE + 1)
    if rough * COARSE > FINE:
        return min(cap, rough * COARSE)
    return steps(sources, target, cap)


def steps(sources: np.ndarray, target: np.ndarray, cap: int) -> int:
    """The target grows a pixel at a time, straight and diagonal steps taking turns, so the
    distance is within a few percent of a straight line."""
    rows = np.flatnonzero((sources | target).any(axis=1))
    columns = np.flatnonzero((sources | target).any(axis=0))
    window = (slice(rows[0], rows[-1] + 1), slice(columns[0], columns[-1] + 1))
    left = sources[window] & ~target[window]
    reached = target[window]
    step = 0
    while left.any():
        if step >= cap:
            return cap
        step += 1
        reached = grown(reached, corners=step % 2 == 0)
        left &= ~reached
    return step


def overlay(source: np.ndarray, level: np.ndarray) -> np.ndarray:
    codes = np.full(source.shape, NONE, dtype=np.uint8)
    codes[source & level] = BOTH
    codes[level & ~source] = ADDED
    codes[source & ~level] = LOST
    return codes


def shrunk(codes: np.ndarray, tile: int) -> np.ndarray:
    """The overlay at tile size, each tile pixel showing the strongest code of its block, so a
    one-pixel difference still shows."""
    size = codes.shape[0]
    starts = (np.arange(tile) * size) // tile
    return np.maximum.reduceat(np.maximum.reduceat(codes, starts, axis=0), starts, axis=1)


def rgb(codes: np.ndarray) -> np.ndarray:
    """Packed 0xffRRGGBB pixels for a QImage in Format_RGB32."""
    table = np.zeros(4, dtype=np.uint32)
    for code, (red, green, blue) in COLORS.items():
        table[code] = 0xFF000000 | (red << 16) | (green << 8) | blue
    return table[codes]
