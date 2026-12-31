"""The closest place of a surface to many points at once: numpy alone, no scipy, no maya import.

Maya's own search takes minutes for a hundred thousand points that lie off a dense mesh."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import numpy as np

LEAF = 8
"""Triangles in the smallest box."""
FAN = 8
"""Boxes under a bigger one."""
CHUNK = 4_000
THREADS = 8
STRIDE = 16


class Hits(NamedTuple):
    """Per point: how far the surface is, its closest place, the triangle and the shares of its
    corners there."""

    distances: np.ndarray
    points: np.ndarray
    triangles: np.ndarray
    shares: np.ndarray


class Level(NamedTuple):
    """The boxes of one size."""

    low: np.ndarray
    high: np.ndarray


class Surface:
    """Triangles in boxes of boxes, each half of the one above it."""

    def __init__(self, points: np.ndarray, triangles: np.ndarray) -> None:
        self.points = np.asarray(points, dtype=np.float64)
        self.triangles = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
        corners = self.points[self.triangles]
        order = halved(corners.mean(axis=1))
        self.order = order
        self.corners = corners[order]
        self.levels = self._levels()

    def _levels(self) -> list[Level]:
        """From the biggest boxes to the leaves."""
        starts = np.arange(0, len(self.corners), LEAF)
        low = np.minimum.reduceat(self.corners.min(axis=1), starts)
        high = np.maximum.reduceat(self.corners.max(axis=1), starts)
        levels = [Level(low, high)]
        while len(low) > FAN:
            starts = np.arange(0, len(low), FAN)
            low = np.minimum.reduceat(low, starts)
            high = np.maximum.reduceat(high, starts)
            levels.append(Level(low, high))
        return levels[::-1]

    def closest(self, points: np.ndarray) -> Hits:
        points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        out = Hits(
            np.empty(len(points)),
            np.empty((len(points), 3)),
            np.empty(len(points), dtype=np.int64),
            np.empty((len(points), 3)),
        )
        if not len(points):
            return out
        order = halved(points)

        def search(start: int) -> None:
            asked = order[start : start + CHUNK]
            for whole, part in zip(out, self._near_ones(points[asked]), strict=True):
                whole[asked] = part

        # numpy lets the other threads run while it counts.
        with ThreadPoolExecutor(THREADS) as pool:
            list(pool.map(search, range(0, len(points), CHUNK)))
        return out

    def _near_ones(self, points: np.ndarray) -> Hits:
        """Points that lie by each other: what is found for a few tells the rest how far to look."""
        few = self._closest(points[::STRIDE], np.full(len(points[::STRIDE]), np.inf))
        beside = np.arange(len(points)) // STRIDE
        reach = np.full(len(points), np.inf)
        for step in (-1, 0, 1):
            spots = few.points[np.clip(beside + step, 0, len(few.points) - 1)]
            reach = np.minimum(reach, squared(spots - points))
        return self._closest(points, reach * (1.0 + 1e-9) + 1e-30)

    def _closest(self, points: np.ndarray, reach: np.ndarray) -> Hits:
        """Goes from the biggest boxes to the leaves and keeps those that may hold the closest
        place: none nearer to the point than the far end of some other box."""
        count = len(points)
        first = self.levels[0]
        owner = np.repeat(np.arange(count), len(first.low))
        boxes = np.tile(np.arange(len(first.low)), count)
        for number, level in enumerate(self.levels):
            if number:
                owner, boxes = opened(owner, boxes, FAN, len(level.low))
            near = points[owner]
            to_low, to_high = level.low[boxes] - near, near - level.high[boxes]
            gaps = squared(np.maximum(np.maximum(to_low, to_high), 0.0))
            far = squared(np.minimum(to_low, to_high))
            reach = np.minimum(reach, lowest(far, owner))
            kept = gaps <= reach[owner]
            owner, boxes, gaps = owner[kept], boxes[kept], gaps[kept]

        # The nearest leaf of every point first: it leaves few of the others to look into.
        order = np.lexsort((gaps, owner))
        owner, boxes, gaps = owner[order], boxes[order], gaps[order]
        nearest = starts_of(owner)
        found = self._in_leaves(points, owner[nearest], boxes[nearest])
        kept = gaps <= found.distances[owner]
        kept[nearest] = False
        if kept.any():
            asked = owner[kept][starts_of(owner[kept])]
            other = self._in_leaves(points, owner[kept], boxes[kept])
            closer = other.distances < found.distances[asked]
            for whole, part in zip(found, other, strict=True):
                whole[asked[closer]] = part[closer]
        return found._replace(distances=np.sqrt(found.distances))

    def _in_leaves(self, points: np.ndarray, owner: np.ndarray, boxes: np.ndarray) -> Hits:
        """The closest place in the leaves of each point named, with its squared distance; the
        points of `owner` go up."""
        owner, places = opened(owner, boxes, LEAF, len(self.corners))
        found, shares = on_triangles(points[owner], self.corners[places])
        away = squared(found - points[owner])
        best = np.lexsort((away, owner))
        best = best[starts_of(owner)]
        return Hits(away[best], found[best], self.order[places[best]], shares[best])


def lowest(values: np.ndarray, owner: np.ndarray) -> np.ndarray:
    """The least value of each owner; every owner has some, and they go up."""
    return np.minimum.reduceat(values, starts_of(owner))


def starts_of(owner: np.ndarray) -> np.ndarray:
    return np.flatnonzero(np.r_[True, owner[1:] != owner[:-1]])


def opened(
    owner: np.ndarray, boxes: np.ndarray, count: int, total: int
) -> tuple[np.ndarray, np.ndarray]:
    """What is in every box, `count` in each but the last one."""
    inside = (boxes[:, None] * count + np.arange(count)).ravel()
    owner = np.repeat(owner, count)
    real = inside < total
    return owner[real], inside[real]


def squared(vectors: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", vectors, vectors)


def halved(points: np.ndarray) -> np.ndarray:
    """An order in which every box of points is cut in two across its longest side, down to the
    leaves."""
    size = LEAF
    while size < len(points):
        size *= FAN
    order = np.arange(len(points))
    places = np.arange(len(points))
    while size > LEAF:
        now = points[order]
        starts = np.arange(0, len(points), size)
        sides = np.maximum.reduceat(now, starts) - np.minimum.reduceat(now, starts)
        block = places // size
        along = now[places, sides.argmax(axis=1)[block]]
        order = order[np.lexsort((along, block))]
        size //= 2
    return order


def on_triangles(points: np.ndarray, corners: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The closest place to every point on the triangle beside it, and the shares of its corners."""
    first = corners[:, 0]
    one = corners[:, 1] - first
    two = corners[:, 2] - first
    to_point = points - first
    aa, bb, ab = squared(one), squared(two), np.einsum("ij,ij->i", one, two)
    pa = np.einsum("ij,ij->i", one, to_point)
    pb = np.einsum("ij,ij->i", two, to_point)
    size = aa * bb - ab * ab
    safe = np.where(size > 1e-12 * aa * bb, size, np.inf)
    along = (bb * pa - ab * pb) / safe
    across = (aa * pb - ab * pa) / safe
    inside = np.isfinite(safe) & (along >= 0) & (across >= 0) & (along + across <= 1)

    # Off the triangle the closest place is on one of its three sides.
    on_one = np.clip(ratio(pa, aa), 0.0, 1.0)
    on_two = np.clip(ratio(pb, bb), 0.0, 1.0)
    third = aa + bb - 2.0 * ab
    on_third = np.clip(ratio(aa - ab - pa + pb, third), 0.0, 1.0)
    zero = np.zeros(len(points))
    sides = np.stack(
        [
            np.stack([on_one, zero], axis=1),
            np.stack([zero, on_two], axis=1),
            np.stack([1.0 - on_third, on_third], axis=1),
        ]
    )
    # The distance to the place u, v without what is the same for all three.
    u, v = sides[..., 0], sides[..., 1]
    away = u * u * aa + v * v * bb + 2.0 * (u * v * ab - u * pa - v * pb)
    chosen = sides[away.argmin(axis=0), np.arange(len(points))]
    chosen[inside] = np.stack([along, across], axis=1)[inside]
    found = first + chosen[:, :1] * one + chosen[:, 1:] * two
    shares = np.column_stack([1.0 - chosen.sum(axis=1), chosen])
    return found, shares


def ratio(top: np.ndarray, bottom: np.ndarray) -> np.ndarray:
    return top / np.where(bottom > 0.0, bottom, 1.0)
