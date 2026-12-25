"""The base as its polygons, for a solve that does not depend on how they are cut."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, triangulate_polygons

TIES = 8
"""How many vertices of a loose shell are tied to the shells around it."""


@dataclass(frozen=True)
class Net:
    """Vertices (n, 3), corners per polygon, and the vertices of all polygons in one row."""

    points: Points
    counts: Index
    indices: Index

    @classmethod
    def of(cls, points: object, counts: object, indices: object) -> Net:
        return cls(
            np.ascontiguousarray(points, dtype=np.float64),
            np.asarray(counts, dtype=np.int64),
            np.asarray(indices, dtype=np.int64),
        )

    @cached_property
    def mesh(self) -> Mesh:
        return Mesh(self.points, triangulate_polygons(self.counts, self.indices))

    @cached_property
    def _pairs(self) -> tuple[Index, Index]:
        ends = np.cumsum(self.counts)
        sides, across = [], []
        for size in np.unique(self.counts):
            first = ends[self.counts == size] - size
            faces = self.indices[first[:, None] + np.arange(size)]
            for a in range(size):
                for b in range(a + 1, size):
                    kind = sides if b - a in (1, size - 1) else across
                    kind.append(np.sort(faces[:, [a, b]], axis=1))
        side = np.unique(np.concatenate(sides), axis=0)
        if not across:
            return side, np.zeros((0, 2), dtype=np.int64)
        other = np.unique(np.concatenate(across), axis=0)
        n = len(self.points)
        is_side = np.isin(other @ [n, 1], side @ [n, 1])
        return side, other[~is_side]

    @property
    def sides(self) -> Index:
        """The edges of the polygons (e, 2)."""
        return self._pairs[0]

    @property
    def across(self) -> Index:
        """Pairs of corners of one polygon that no edge joins (d, 2)."""
        return self._pairs[1]

    @cached_property
    def lengths(self) -> sp.csr_matrix:
        """Which vertices share a polygon and how far apart they are."""
        n = len(self.points)
        pairs = np.concatenate([self.sides, self.across])
        long = np.linalg.norm(self.points[pairs[:, 0]] - self.points[pairs[:, 1]], axis=1)
        half = sp.coo_matrix((np.maximum(long, 1e-12), (pairs[:, 0], pairs[:, 1])), (n, n))
        return (half + half.T).tocsr()

    @cached_property
    def shortest(self) -> NDArray[np.float64]:
        """The shortest polygon edge at every vertex; infinite at a vertex no polygon uses."""
        first, second = self.sides.T
        long = np.linalg.norm(self.points[first] - self.points[second], axis=1)
        out = np.full(len(self.points), np.inf)
        np.minimum.at(out, first, np.maximum(long, 1e-12))
        np.minimum.at(out, second, np.maximum(long, 1e-12))
        return out

    def ties(self) -> Index:
        """Links from every shell to the nearest vertices of the others (t, 2), so eyes and teeth
        follow the skin around them."""
        n = len(self.points)
        ones = np.ones(len(self.sides))
        graph = sp.coo_matrix((ones, (self.sides[:, 0], self.sides[:, 1])), (n, n))
        count, label = connected_components(graph, directed=False)
        if count == 1:
            return np.zeros((0, 2), dtype=np.int64)
        out = []
        for shell in np.argsort(np.bincount(label))[:-1]:
            mine, others = np.flatnonzero(label == shell), np.flatnonzero(label != shell)
            picked = mine[farthest(self.points[mine], min(TIES, len(mine)))]
            _, near = cKDTree(self.points[others]).query(self.points[picked])
            out.append(np.stack([picked, others[near]], axis=1))
        return np.unique(np.sort(np.concatenate(out), axis=1), axis=0)


def farthest(points: Points, count: int) -> Index:
    """`count` points spread evenly: each next one is the farthest from those already taken."""
    chosen = np.empty(count, dtype=np.int64)
    chosen[0] = np.linalg.norm(points - points.mean(axis=0), axis=1).argmax()
    nearest = np.linalg.norm(points - points[chosen[0]], axis=1)
    for i in range(1, count):
        chosen[i] = nearest.argmax()
        away = np.linalg.norm(points - points[chosen[i]], axis=1)
        np.minimum(nearest, away, out=nearest)
    return chosen
