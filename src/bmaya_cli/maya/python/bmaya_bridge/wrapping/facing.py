"""The closest place on a surface that also looks the same way.

Distance and the turn of the normal are weighed together: a crotch finds the crotch under it and
not the thigh beside it, and a thin part never finds its own other side.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Points
from bmaya_bridge.wrapping.surface import Hits, Surface, closest_on_triangles, threads

LEAST_COSINE = float(np.cos(np.radians(70.0)))
"""A place turned away by more than this is on another side of the body."""
MOST_TURNED = 2.0 * np.sin(np.radians(35.0))
"""How far apart the tips of two unit normals are at that turn."""
TURN = 0.5
"""A normal turned by 60 degrees counts as this share of the reach in distance."""
CANDIDATES = 8


class Facing:
    """`surface` ready for queries whose far limit is about `reach`."""

    def __init__(self, surface: Surface, reach: float) -> None:
        self.surface = surface
        self._turn = TURN * reach
        self._tree = cKDTree(
            np.hstack([surface.seeds, self._turn * surface.normals[surface.seed_owner]])
        )

    def closest(self, points: Points, normals: Points, within: float = np.inf) -> Hits:
        """The distance is infinite where nothing looks the same way, or nothing is `within` that
        distance: points left out early cost next to nothing."""
        surface, count = self.surface, len(points)
        out = Hits(
            np.zeros((count, 3)),
            np.zeros(count, dtype=np.int64),
            np.full(count, np.inf),
            np.zeros(count, dtype=np.int8),
        )
        k = min(CANDIDATES, len(surface.seed_owner))
        query = np.hstack([points, self._turn * normals])
        bound = np.hypot(within + surface.seed_gap, self._turn * MOST_TURNED)
        apart, seed = self._tree.query(query, k, distance_upper_bound=bound, workers=threads(count))
        near = np.flatnonzero(np.isfinite(apart.reshape(count, k)[:, 0]))
        if not len(near):
            return out

        n, seed = len(near), seed.reshape(count, k)[near]
        seed = np.where(seed < len(surface.seed_owner), seed, seed[:, :1])
        triangles = surface.seed_owner[seed].ravel()
        asked = np.repeat(points[near], k, axis=0)
        found, region = closest_on_triangles(
            asked,
            surface.corner_a[triangles],
            surface.edge_ab[triangles],
            surface.edge_ac[triangles],
        )
        off = found - asked
        squared = np.einsum("ij,ij->i", off, off)
        looks = np.repeat(normals[near], k, axis=0)
        cosine = np.einsum("ij,ij->i", surface.normals[triangles], looks)
        cost: NDArray[np.float64] = squared + 2.0 * self._turn**2 * (1.0 - cosine)
        cost[cosine <= LEAST_COSINE] = np.inf
        cost = cost.reshape(n, k)
        best = np.arange(n) * k + cost.argmin(axis=1)
        out.points[near], out.triangles[near], out.regions[near] = (
            found[best],
            triangles[best],
            region[best],
        )
        out.distances[near] = np.where(
            np.isfinite(cost.min(axis=1)), np.sqrt(squared[best]), np.inf
        )
        return out
