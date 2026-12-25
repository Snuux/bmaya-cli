"""Closest points on a target surface, and the rules for which of them to trust.

The point-to-triangle test and the open-border rule are adapted from Chameleon Warp (MIT, see
NOTICE).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, cached_property

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    components,
    face_areas,
    face_normals,
    vertex_normals,
    weld,
)

SEED_STEPS = 32
"""A big triangle gets at most this many seeds along a side."""
INSIDE, EDGE_AB, EDGE_BC, EDGE_CA, CORNER_A, CORNER_B, CORNER_C = range(7)
OPEN = 0.2
"""A part with more missing than this share of its area is a sheet, not a body with a cut: a head
without its neck has 0.06, half a ball 0.5."""
SPECK = 0.005
"""Generated models carry floating specks, each with less of the whole area than this."""
SPECKS = 0.05
"""Small pieces that together make more of the area are the model itself: locks of hair."""


@dataclass(frozen=True)
class Hits:
    """Closest surface point per query: position, triangle, distance, and where on the triangle."""

    points: Points
    triangles: Index
    distances: NDArray[np.float64]
    regions: NDArray[np.int8]


class Surface:
    """A target mesh prepared for closest-point queries.

    Large triangles get extra tree entries along their area, so a query near
    the middle of a big triangle still finds it among the nearest candidates.
    """

    def __init__(self, mesh: Mesh) -> None:
        self.mesh = mesh
        p = mesh.points
        t = mesh.triangles
        self.corner_a = p[t[:, 0]]
        self.edge_ab = p[t[:, 1]] - self.corner_a
        self.edge_ac = p[t[:, 2]] - self.corner_a
        self.normals = face_normals(mesh)

        pairs = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        # one number per edge: unique rows sort several times slower
        edge = pairs[:, 0].astype(np.int64) * len(p) + pairs[:, 1]
        _, inverse, counts = np.unique(edge, return_inverse=True, return_counts=True)
        open_edge = counts[inverse] == 1
        self.open_edges = open_edge.reshape(3, len(t)).T
        self.open_vertices = np.zeros(len(p), dtype=bool)
        self.open_vertices[pairs[open_edge].ravel()] = True

        self._sow()

    @cached_property
    def _tree(self) -> cKDTree:
        return cKDTree(self.seeds)

    def moved(self, points: Points) -> Surface:
        """The same triangles over new vertex positions; which edges are open stays known."""
        out = object.__new__(Surface)
        out.mesh = self.mesh.moved(points)
        t = self.mesh.triangles
        out.corner_a = points[t[:, 0]]
        out.edge_ab = points[t[:, 1]] - out.corner_a
        out.edge_ac = points[t[:, 2]] - out.corner_a
        out.normals = face_normals(out.mesh)
        out.open_edges, out.open_vertices = self.open_edges, self.open_vertices
        out._sow()
        return out

    def _sow(self) -> None:
        """Points for the tree: one per triangle, more on the big ones."""
        size = np.maximum(
            np.linalg.norm(self.edge_ab, axis=1), np.linalg.norm(self.edge_ac, axis=1)
        )
        typical = float(np.median(size)) if len(size) else 0.0
        self.seed_gap = 2.0 * typical
        """No point of the surface is farther than this from a seed of its triangle."""
        self.seeds = self.corner_a + (self.edge_ab + self.edge_ac) / 3.0
        self.seed_owner = np.arange(len(size))
        big = np.flatnonzero(size > self.seed_gap)
        if typical <= 0 or not len(big):
            return
        steps = np.minimum(np.ceil(size[big] / typical).astype(np.int64), SEED_STEPS)
        self.seed_gap = max(self.seed_gap, float((2.0 * size[big] / steps).max()))
        owner = np.repeat(big, steps * steps)
        grid = np.concatenate([_unit_grid(int(count)) for count in steps])
        extra = self.corner_a[owner] + grid[:, :1] * self.edge_ab[owner]
        extra += grid[:, 1:] * self.edge_ac[owner]
        self.seeds = np.concatenate([self.seeds, extra])
        self.seed_owner = np.concatenate([self.seed_owner, owner])

    @cached_property
    def vertex_normals(self) -> Points:
        return vertex_normals(self.mesh)

    def closest(
        self,
        points: Points,
        candidates: int = 12,
        chunk: int = 8192,
        facing: Points | None = None,
        least: float = 0.0,
    ) -> Hits:
        """With `facing`, only triangles whose normal is within that cosine of it count; the
        distance is infinite where no candidate does."""
        n = len(points)
        k = max(1, min(candidates, len(self.seed_owner)))
        out = np.empty((n, 3))
        tri_out = np.empty(n, dtype=np.int64)
        dist_out = np.empty(n)
        region_out = np.empty(n, dtype=np.int8)
        for lo in range(0, n, chunk):
            query = points[lo : lo + chunk]
            _, seed = self._tree.query(query, k, workers=threads(len(query)))
            tris = self.seed_owner[seed.reshape(len(query), k)].ravel()
            repeated = np.repeat(query, k, axis=0)
            found, region = closest_on_triangles(
                repeated, self.corner_a[tris], self.edge_ab[tris], self.edge_ac[tris]
            )
            d2 = np.einsum("ij,ij->i", found - repeated, found - repeated).reshape(-1, k)
            if facing is not None:
                looks = np.repeat(facing[lo : lo + chunk], k, axis=0)
                cosine = np.einsum("ij,ij->i", self.normals[tris], looks).reshape(-1, k)
                d2[cosine <= least] = np.inf
            pick = np.arange(len(query)) * k + d2.argmin(axis=1)
            hi = lo + len(query)
            out[lo:hi] = found[pick]
            tri_out[lo:hi] = tris[pick]
            region_out[lo:hi] = region[pick]
            dist_out[lo:hi] = np.sqrt(d2.min(axis=1))
        return Hits(out, tri_out, dist_out, region_out)

    def along(
        self,
        points: Points,
        directions: Points,
        reach: float,
        steps: int = 16,
        both_ways: bool = True,
    ) -> tuple[NDArray[np.bool_], Points, Index]:
        """The nearest surface crossing on the line through each point, forward or back.

        Walks both ways (or only forward) in `steps` steps up to `reach` and
        stops at the first step that comes within half a step of the surface.
        Returns which points found one, the crossing (its closest surface
        point) and its triangle.
        """
        n = len(points)
        step = reach / steps
        found = np.zeros(n, dtype=bool)
        hit = np.zeros((n, 3))
        tri = np.zeros(n, dtype=np.int64)
        for k in range(1, steps + 1):
            for sign in (1.0, -1.0) if both_ways else (1.0,):
                todo = np.flatnonzero(~found)
                if not len(todo):
                    return found, hit, tri
                probes = points[todo] + sign * k * step * directions[todo]
                h = self.closest(probes, candidates=6)
                near = h.distances <= 0.5 * step
                done = todo[near]
                found[done] = True
                hit[done] = h.points[near]
                tri[done] = h.triangles[near]
        return found, hit, tri

    def on_open_border(self, hits: Hits) -> NDArray[np.bool_]:
        """True where the closest point lies on an open border, so the rim of a hole does not pull
        vertices in."""
        f = self.mesh.triangles[hits.triangles]
        e = self.open_edges[hits.triangles]
        v = self.open_vertices
        r = hits.regions
        border: NDArray[np.bool_] = (
            ((r == EDGE_AB) & e[:, 0])
            | ((r == EDGE_BC) & e[:, 1])
            | ((r == EDGE_CA) & e[:, 2])
            | ((r == CORNER_A) & v[f[:, 0]])
            | ((r == CORNER_B) & v[f[:, 1]])
            | ((r == CORNER_C) & v[f[:, 2]])
        )
        return border


def threads(queries: int) -> int:
    """Threads worth starting for a tree search: on a busy machine each one takes longer to start
    than it needs for a few hundred points."""
    return min(8, 1 + queries // 2000)


def closest_on_triangles(
    p: Points, a: Points, ab: Points, ac: Points
) -> tuple[Points, NDArray[np.int8]]:
    """Closest point on each triangle (a, a+ab, a+ac) to each row of p (Ericson 5.1.5)."""
    ap = p - a
    across = _dot(ab, ac)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    d3, d4 = d1 - _dot(ab, ab), d2 - across
    d5, d6 = d1 - across, d2 - _dot(ac, ac)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2

    total = va + vb + vc
    v, w = _ratio(vb, total), _ratio(vc, total)
    region = np.full(len(p), INSIDE, dtype=np.int8)

    # where two cases hold, on a flat triangle or a tie, the later one stands
    m = np.flatnonzero((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0))
    w[m] = _ratio(d4[m] - d3[m], (d4[m] - d3[m]) + (d5[m] - d6[m]))
    v[m], region[m] = 1.0 - w[m], EDGE_BC
    m = np.flatnonzero((vb <= 0) & (d2 >= 0) & (d6 <= 0))
    v[m], w[m], region[m] = 0.0, _ratio(d2[m], d2[m] - d6[m]), EDGE_CA
    m = np.flatnonzero((vc <= 0) & (d1 >= 0) & (d3 <= 0))
    v[m], w[m], region[m] = _ratio(d1[m], d1[m] - d3[m]), 0.0, EDGE_AB
    m = (d6 >= 0) & (d5 <= d6)
    v[m], w[m], region[m] = 0.0, 1.0, CORNER_C
    m = (d3 >= 0) & (d4 <= d3)
    v[m], w[m], region[m] = 1.0, 0.0, CORNER_B
    m = (d1 <= 0) & (d2 <= 0)
    v[m], w[m], region[m] = 0.0, 0.0, CORNER_A
    return a + v[:, None] * ab + w[:, None] * ac, region


def _dot(a: Points, b: Points) -> NDArray[np.float64]:
    return np.asarray(np.einsum("ij,ij->i", a, b))


def _ratio(top: NDArray[np.float64], bottom: NDArray[np.float64]) -> NDArray[np.float64]:
    return top / np.where(bottom == 0, 1.0, bottom)


@cache
def _unit_grid(steps: int) -> NDArray[np.float64]:
    u, v = np.meshgrid(np.arange(steps), np.arange(steps), indexing="ij")
    uv = (np.stack([u.ravel(), v.ravel()], axis=1) + 0.5) / steps
    inside = uv.sum(axis=1) > 1
    uv[inside] = 1 - uv[inside]
    return uv


def _inside_out(corners: Points, part: Index, parts: int) -> NDArray[np.bool_]:
    """The parts whose volume is negative, seen from their own middle.

    A sheet, a lock or an ear cut off has no inside, and its volume means nothing: it stays as it
    is. A part whose triangles are wound both ways is not repaired.
    """

    def total(values: Points) -> Points:
        columns = [np.bincount(part, weights=column, minlength=parts) for column in values.T]
        return np.stack(columns, axis=1)

    across = 0.5 * np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = np.linalg.norm(across, axis=1)
    middle = corners.mean(axis=1)
    whole = np.maximum(np.bincount(part, weights=area, minlength=parts), 1e-30)
    center = total(area[:, None] * middle) / whole[:, None]
    volume = np.einsum("ij,ij->i", middle - center[part], across)
    open_share = np.linalg.norm(total(across), axis=1) / whole
    negative: NDArray[np.bool_] = np.bincount(part, weights=volume, minlength=parts) < 0
    return negative & (open_share < OPEN)


def prepare_target(mesh: Mesh) -> Mesh:
    """Weld a triangle soup and turn closed parts outward."""
    welded, _ = weld(mesh, tolerance=1e-6 * max(mesh.diagonal, 1e-12))
    label = components(welded)[welded.triangles[:, 0]]
    triangles = welded.triangles.copy()
    flip = _inside_out(welded.points[triangles], label, len(welded.points))[label]
    triangles[flip] = triangles[flip][:, [0, 2, 1]]
    return _compact(welded.points, triangles)


def without_specks(mesh: Mesh) -> Mesh:
    """The mesh without the small pieces that float about it, which would catch vertices."""
    label = components(mesh)[mesh.triangles[:, 0]]
    share = np.bincount(label, weights=face_areas(mesh))
    share /= max(share.sum(), 1e-30)
    small = share < SPECK
    if share[small].sum() > SPECKS or not small[label].any():
        return mesh
    return _compact(mesh.points, mesh.triangles[~small[label]])


def _compact(points: Points, triangles: Index) -> Mesh:
    used, corners = np.unique(triangles, return_inverse=True)
    return Mesh(points[used], corners.reshape(-1, 3))
