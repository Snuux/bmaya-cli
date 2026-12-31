"""Whether the polygons of a wrapped mesh still look like themselves, next to their rest shape.

Closeness to the target says nothing about the net itself: a mesh can lie on it and be crumpled.
Everything is read from whole polygons, so the way they are cut into triangles does not matter.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.mesh import Index, Points

Mask = NDArray[np.bool_]
Values = NDArray[np.float64]

FLAT_SHARE = 1e-4
"""A polygon whose rest area is under this share of its size squared has no shape to compare."""


THIN = 0.05
"""A polygon twenty times as long as wide is a sliver."""
DOT = 0.01
"""And one so many times smaller than most is a dot."""


def polygons(counts: Index, indices: Index) -> list[tuple[Index, Index]]:
    """The polygons by their number of corners: which ones, and their vertices (n, corners)."""
    ends = np.cumsum(counts)
    out = []
    for size in np.unique(counts):
        which = np.flatnonzero(counts == size)
        first = ends[which] - size
        out.append((which, indices[first[:, None] + np.arange(size)]))
    return out


def _frame(corners: Points) -> tuple[Points, Points]:
    """Two vectors that span a polygon and turn into each other's place with it.

    For a triangle or a quad every linear map is told exactly by them.
    """
    size = corners.shape[1]
    angle = 2 * np.pi * np.arange(size) / size
    return np.einsum("k,nkj->nj", np.cos(angle), corners), np.einsum(
        "k,nkj->nj", np.sin(angle), corners
    )


def _dots(a: Points, b: Points) -> tuple[Values, Values, Values]:
    return (a * a).sum(axis=1), (a * b).sum(axis=1), (b * b).sum(axis=1)


def stretch(
    rest: Points, now: Points, counts: Index, indices: Index
) -> tuple[Values, Values, Mask]:
    """How many times each polygon grew along its longest and its shortest way, and whether
    its rest shape allows to tell."""
    most = np.ones(len(counts))
    least = np.ones(len(counts))
    known = np.zeros(len(counts), dtype=bool)
    for which, faces in polygons(counts, indices):
        aa, ab, bb = _dots(*_frame(rest[faces]))
        pp, pq, qq = _dots(*_frame(now[faces]))
        area = aa * bb - ab**2
        solid = area > (FLAT_SHARE * (aa + bb)) ** 2
        area = np.where(solid, area, 1.0)
        half = (bb * pp - 2 * ab * pq + aa * qq) / (2 * area)
        product = np.maximum(pp * qq - pq**2, 0.0) / area
        apart = np.sqrt(np.maximum(half**2 - product, 0.0))
        most[which] = np.sqrt(np.maximum(half + apart, 0.0))
        least[which] = np.sqrt(np.maximum(half - apart, 0.0))
        known[which] = solid
    return most, least, known


def shear(most: Values, least: Values) -> Values:
    """Long side over short side of what a square became: 1 is still a square."""
    return most / np.maximum(least, 1e-6 * np.maximum(most, 1e-12))


def lean(points: Points, counts: Index, indices: Index) -> Values:
    """How far the corners of each polygon stand out of its own plane, in degrees."""
    out = np.zeros(len(counts))
    for which, faces in polygons(counts, indices):
        if faces.shape[1] == 3:
            continue
        c = points[faces]
        ahead, behind = np.roll(c, -1, axis=1) - c, np.roll(c, 1, axis=1) - c
        corner = np.cross(ahead, behind)
        plane = np.cross(c - c.mean(axis=1, keepdims=True), ahead).sum(axis=1)[:, None]
        size = np.linalg.norm(corner, axis=2) * np.linalg.norm(plane, axis=2)
        cosine = np.where(size > 0, (corner * plane).sum(axis=2) / np.where(size > 0, size, 1), 1)
        out[which] = np.degrees(np.arccos(np.clip(cosine, -1, 1))).max(axis=1)
    return out


def neighbours(counts: Index, indices: Index) -> Index:
    """Pairs of polygons that share an edge (p, 2)."""
    ends = np.cumsum(counts)
    following = np.arange(1, len(indices) + 1)
    following[ends - 1] = ends - counts
    sides = np.sort(np.stack([indices, indices[following]], axis=1), axis=1)
    owner = np.repeat(np.arange(len(counts)), counts)
    order = np.lexsort((sides[:, 1], sides[:, 0]))
    sides, owner = sides[order], owner[order]
    same = (sides[1:] == sides[:-1]).all(axis=1)
    return np.stack([owner[:-1][same], owner[1:][same]], axis=1)


@dataclass(frozen=True)
class Spread:
    """Every polygon against its rest shape."""

    counts: Index
    indices: Index
    shear: Values
    """Long side over short side of what a square became."""
    growth: Values
    """How many times longer the polygon got, both ways taken together."""
    jump: Values
    """How many times it differs in growth from the neighbour it differs from most."""
    bend: Values
    """How many degrees more its corners stand out of its plane."""
    known: Mask
    """False where the rest shape is too thin to compare."""
    thin: Mask
    """A sliver, a dot, or a quad with crossed sides, on the rest shape already: the least move
    changes its form many times over, and nothing is spoiled by that."""
    pairs: Index
    """Neighbours whose growth can be compared."""

    def seen(self, asked: float) -> tuple[Values, Values]:
        """The shear and the jump of every polygon as an eye judges them: beside the stretch
        `asked` of all of them, and without what the slivers of the rest shape do."""
        jump = np.ones(len(self.counts))
        pairs = self.pairs[~self.thin[self.pairs].any(axis=1)]
        np.maximum.at(jump, pairs.ravel(), np.repeat(_apart(self.growth, pairs), 2))
        shear = np.where(self.thin, 1.0, np.maximum(self.shear / asked, 1.0))
        return shear, jump

    def numbers(self, changing: Mask) -> dict[str, float]:
        """The worst twentieth, and hundredth, of the polygons with a changing vertex."""
        starts = np.cumsum(self.counts) - self.counts
        asked = np.logical_or.reduceat(changing[self.indices], starts)
        known = self.known & asked
        pairs = self.pairs[known[self.pairs].all(axis=1)]
        jump = _apart(self.growth, pairs)
        return {
            "shear95": float(np.quantile(self.shear[known], 0.95)),
            "shear99": float(np.quantile(self.shear[known], 0.99)),
            "jump95": float(np.quantile(jump, 0.95)),
            "bend95": float(np.quantile(self.bend[asked], 0.95)),
        }


def spread_of(rest: Points, now: Points, counts: Index, indices: Index) -> Spread:
    most, least, known = stretch(rest, now, counts, indices)
    growth = np.maximum(np.sqrt(most * least), 1e-6)
    pairs = neighbours(counts, indices)
    pairs = pairs[known[pairs].all(axis=1)]
    jump = np.ones(len(counts))
    np.maximum.at(jump, pairs.ravel(), np.repeat(_apart(growth, pairs), 2))
    bend = np.maximum(lean(now, counts, indices) - lean(rest, counts, indices), 0.0)
    return Spread(
        counts,
        indices,
        shear(most, least),
        growth,
        jump,
        bend,
        known,
        _thin(rest, counts, indices),
        pairs,
    )


def _thin(points: Points, counts: Index, indices: Index) -> Mask:
    out = np.zeros(len(counts), dtype=bool)
    size = np.zeros(len(counts))
    for which, faces in polygons(counts, indices):
        aa, ab, bb = _dots(*_frame(points[faces]))
        out[which] = np.sqrt(np.maximum(aa * bb - ab**2, 0.0)) < THIN * (aa + bb)
        size[which] = np.sqrt(aa + bb)
    return out | (size < DOT * np.median(size))


def _apart(growth: Values, pairs: Index) -> Values:
    return np.asarray(np.exp(np.abs(np.log(growth[pairs[:, 0]] / growth[pairs[:, 1]]))))
