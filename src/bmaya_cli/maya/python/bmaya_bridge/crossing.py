"""Where edges go through triangles, and how many times a surface goes round a place: both walk the
boxes of `nearest.Surface`. In numpy, no scipy, no maya import."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import numpy as np

from bmaya_bridge.nearest import FAN, LEAF, THREADS, Surface, halved, opened, squared

CHUNK = 2_000
FAR = 2.5
"""A box this many of its own radii away counts as one point."""
FLAT = 1e-9
"""A triangle seen edge-on covers nothing, from its own corners and edges too."""


class Pierced(NamedTuple):
    """One row per edge and triangle that it goes through: where along the edge, and the place."""

    edges: np.ndarray
    triangles: np.ndarray
    shares: np.ndarray
    spots: np.ndarray


def in_threads(search: Callable[[int], None], count: int) -> None:
    with ThreadPoolExecutor(THREADS) as pool:
        list(pool.map(search, range(0, count, CHUNK)))


def pierced(surface: Surface, edges: np.ndarray) -> Pierced:
    """The edges, pairs of the surface's own points, that go through its triangles. A triangle that
    an edge only touches, or shares a corner with, is left out."""
    starts, ends = surface.points[edges[:, 0]], surface.points[edges[:, 1]]
    order = halved((starts + ends) / 2.0)
    low, high = surface.corners.min(axis=1), surface.corners.max(axis=1)
    found: dict[int, Pierced] = {}

    def search(start: int) -> None:
        asked = order[start : start + CHUNK]
        first, last = starts[asked], ends[asked]
        least, most = np.minimum(first, last), np.maximum(first, last)
        owner, boxes = everywhere(len(asked), surface)
        for number, level in enumerate(surface.levels):
            if number:
                owner, boxes = opened(owner, boxes, FAN, len(level.low))
            kept = (level.low[boxes] <= most[owner]).all(axis=1)
            kept &= (level.high[boxes] >= least[owner]).all(axis=1)
            owner, boxes = owner[kept], boxes[kept]

        owner, places = opened(owner, boxes, LEAF, len(surface.corners))
        kept = (low[places] <= most[owner]).all(axis=1) & (high[places] >= least[owner]).all(axis=1)
        owner, places = owner[kept], places[kept]
        triangles = surface.order[places]
        own = edges[asked[owner]]
        corners = surface.triangles[triangles]
        apart = ~(corners[:, :, None] == own[:, None, :]).any(axis=(1, 2))
        owner, places, triangles = owner[apart], places[apart], triangles[apart]

        through, shares = goes_through(first[owner], last[owner], surface.corners[places])
        owner, triangles, shares = owner[through], triangles[through], shares[through]
        spots = first[owner] + shares[:, None] * (last[owner] - first[owner])
        found[start] = Pierced(asked[owner], triangles, shares, spots)

    in_threads(search, len(edges))
    if not found:
        none = np.zeros(0, np.int64)
        return Pierced(none, none, np.zeros(0), np.zeros((0, 3)))
    parts = [found[start] for start in sorted(found)]
    columns = range(len(Pierced._fields))
    whole = Pierced._make(np.concatenate([part[column] for part in parts]) for column in columns)
    by_edge = np.lexsort((whole.shares, whole.edges))
    return Pierced(*(column[by_edge] for column in whole))


def everywhere(count: int, surface: Surface) -> tuple[np.ndarray, np.ndarray]:
    """Every one of `count` with every one of the biggest boxes."""
    wide = len(surface.levels[0].low)
    return np.repeat(np.arange(count), wide), np.tile(np.arange(wide), count)


def goes_through(
    starts: np.ndarray, ends: np.ndarray, corners: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Whether each edge goes through the triangle beside it, and at what share of its length."""
    a, b, c = (corners[:, corner] - starts for corner in range(3))
    way = ends - starts
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    before = dot(a, normals)
    after = before - dot(way, normals)
    through = before * after < 0.0

    sides = np.stack([dot(way, np.cross(*pair)) for pair in ((a, b), (b, c), (c, a))])
    through &= (sides >= 0.0).all(axis=0) | (sides <= 0.0).all(axis=0)
    return through, before / np.where(through, before - after, 1.0)


def dot(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", one, other)


class Rounds:
    """How many times a surface goes round a place: 0 outside, 1 inside, 2 where two parts
    overlap. A place on the surface gets the share of its own corner, between 0 and 1, and what
    the rest adds."""

    def __init__(self, surface: Surface) -> None:
        self.surface = surface
        a, b, c = (surface.corners[:, corner] for corner in range(3))
        areas = np.cross(b - a, c - a) / 2.0
        sizes = np.linalg.norm(areas, axis=1)
        moments = sizes[:, None] * surface.corners.mean(axis=1)
        self.heaps = []
        for level in reversed(surface.levels):
            starts = np.arange(0, len(sizes), FAN if self.heaps else LEAF)
            areas, sizes, moments = (
                np.add.reduceat(part, starts) for part in (areas, sizes, moments)
            )
            whole = sizes[:, None] > 0.0
            middles = (level.low + level.high) / 2.0
            middles = np.where(whole, moments / np.where(whole, sizes[:, None], 1.0), middles)
            farthest = np.maximum(middles - level.low, level.high - middles)
            self.heaps.insert(0, (middles, areas, FAR**2 * squared(farthest)))

    def of(self, spots: np.ndarray) -> np.ndarray:
        order = halved(spots)
        out = np.empty(len(spots))

        def search(start: int) -> None:
            asked = order[start : start + CHUNK]
            out[asked] = self.counted(spots[asked])

        in_threads(search, len(spots))
        return out

    def counted(self, spots: np.ndarray) -> np.ndarray:
        total = np.zeros(len(spots))
        owner, boxes = everywhere(len(spots), self.surface)
        for number, (middles, areas, reach) in enumerate(self.heaps):
            if number:
                owner, boxes = opened(owner, boxes, FAN, len(middles))
            away = middles[boxes] - spots[owner]
            gaps = squared(away)
            far = gaps > reach[boxes]
            seen = dot(away[far], areas[boxes[far]]) / (gaps[far] * np.sqrt(gaps[far]))
            total += np.bincount(owner[far], seen, minlength=len(spots))
            owner, boxes = owner[~far], boxes[~far]

        owner, places = opened(owner, boxes, LEAF, len(self.surface.corners))
        angles = solid_angles(self.surface.corners[places] - spots[owner][:, None])
        total += np.bincount(owner, angles, minlength=len(spots))
        return total / (4.0 * np.pi)


def solid_angles(corners: np.ndarray) -> np.ndarray:
    """Of triangles seen from the origin."""
    a, b, c = (corners[:, corner] for corner in range(3))
    la, lb, lc = (np.sqrt(squared(side)) for side in (a, b, c))
    box = la * lb * lc
    under = box + dot(a, b) * lc + dot(b, c) * la + dot(c, a) * lb
    volume = dot(a, np.cross(b, c))
    return np.where(np.abs(volume) <= FLAT * box, 0.0, 2.0 * np.arctan2(volume, under))
