"""Closest points on a target surface, and the rules for which of them to trust.

The point-to-triangle test, the open-border rule and fold damping are adapted
from Chameleon Warp (MIT, see NOTICE).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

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

INSIDE, EDGE_AB, EDGE_BC, EDGE_CA, CORNER_A, CORNER_B, CORNER_C = range(7)


@dataclass(frozen=True)
class Hits:
    """Closest surface point per query: position, triangle, distance, and where on the triangle."""

    points: Points
    triangles: Index
    distances: NDArray[np.float64]
    regions: NDArray[np.int8]


@dataclass(frozen=True)
class Matches:
    """Query indices that survived pruning, with their surface points and normals."""

    index: Index
    points: Points
    normals: Points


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
        _, inverse, counts = np.unique(pairs, axis=0, return_inverse=True, return_counts=True)
        open_edge = counts[inverse.ravel()] == 1
        self.open_edges = open_edge.reshape(3, len(t)).T
        self.open_vertices = np.zeros(len(p), dtype=bool)
        self.open_vertices[pairs[open_edge].ravel()] = True

        seeds, owners = _tree_seeds(self.corner_a, self.edge_ab, self.edge_ac)
        self._seed_owner = owners
        self._tree = cKDTree(seeds)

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
        k = max(1, min(candidates, len(self._seed_owner)))
        out = np.empty((n, 3))
        tri_out = np.empty(n, dtype=np.int64)
        dist_out = np.empty(n)
        region_out = np.empty(n, dtype=np.int8)
        for lo in range(0, n, chunk):
            query = points[lo : lo + chunk]
            _, seed = self._tree.query(query, k, workers=-1)
            tris = self._seed_owner[seed.reshape(len(query), k)].ravel()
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

    def match(
        self,
        points: Points,
        normals: Points,
        max_angle: float = 60.0,
        distance_floor: float = 0.0,
        spread: float = 3.0,
    ) -> Matches:
        """Closest points that face the same way, are not on a hole border, and are not outliers.

        The distance cut is `spread` times the median distance, never below
        `distance_floor`: early on everything is far and keeps its pull, later
        the cut tightens and regions with nothing under them let go.
        """
        hits = self.closest(points)
        facing = np.einsum("ij,ij->i", self.normals[hits.triangles], normals)
        keep = facing >= np.cos(np.radians(max_angle))
        keep &= ~self.on_open_border(hits)
        if keep.any():
            cut = max(distance_floor, spread * float(np.median(hits.distances[keep])))
            keep &= hits.distances <= cut
        index = np.flatnonzero(keep)
        return Matches(index, hits.points[index], self.normals[hits.triangles[index]])


def closest_on_triangles(
    p: Points, a: Points, ab: Points, ac: Points
) -> tuple[Points, NDArray[np.int8]]:
    """Closest point on each triangle (a, a+ab, a+ac) to each row of p (Ericson 5.1.5)."""
    b = a + ab
    c = a + ac
    ap = p - a
    bp = p - b
    cp = p - c
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4

    out = np.empty_like(p)
    region = np.full(len(p), INSIDE, dtype=np.int8)
    todo = np.ones(len(p), dtype=bool)

    def take(mask: NDArray[np.bool_], value: Points, code: int) -> None:
        out[mask] = value
        region[mask] = code
        todo[mask] = False

    m = todo & (d1 <= 0) & (d2 <= 0)
    take(m, a[m], CORNER_A)
    m = todo & (d3 >= 0) & (d4 <= d3)
    take(m, b[m], CORNER_B)
    m = todo & (d6 >= 0) & (d5 <= d6)
    take(m, c[m], CORNER_C)
    m = todo & (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    take(m, a[m] + _ratio(d1[m], d1[m] - d3[m])[:, None] * ab[m], EDGE_AB)
    m = todo & (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    take(m, a[m] + _ratio(d2[m], d2[m] - d6[m])[:, None] * ac[m], EDGE_CA)
    m = todo & (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)
    w = _ratio(d4[m] - d3[m], (d4[m] - d3[m]) + (d5[m] - d6[m]))
    take(m, b[m] + w[:, None] * (c[m] - b[m]), EDGE_BC)
    m = todo
    total = va[m] + vb[m] + vc[m]
    v = _ratio(vb[m], total)
    w = _ratio(vc[m], total)
    take(m, a[m] + v[:, None] * ab[m] + w[:, None] * ac[m], INSIDE)
    return out, region


def _ratio(top: NDArray[np.float64], bottom: NDArray[np.float64]) -> NDArray[np.float64]:
    return top / np.where(bottom == 0, 1.0, bottom)


def _tree_seeds(a: Points, ab: Points, ac: Points) -> tuple[Points, Index]:
    centroids = a + (ab + ac) / 3.0
    owners = np.arange(len(a))
    size = np.maximum(np.linalg.norm(ab, axis=1), np.linalg.norm(ac, axis=1))
    typical = float(np.median(size)) if len(size) else 0.0
    big = np.flatnonzero(size > 2.0 * typical) if typical > 0 else np.empty(0, np.int64)
    if not len(big):
        return centroids, owners
    steps = np.minimum(np.ceil(size[big] / typical).astype(np.int64), 32)
    owner = np.repeat(big, steps * steps)
    grid = np.concatenate([_unit_grid(int(s)) for s in steps])
    extra = a[owner] + grid[:, :1] * ab[owner] + grid[:, 1:] * ac[owner]
    return np.concatenate([centroids, extra]), np.concatenate([owners, owner])


def _unit_grid(steps: int) -> NDArray[np.float64]:
    u, v = np.meshgrid(np.arange(steps), np.arange(steps), indexing="ij")
    uv = (np.stack([u.ravel(), v.ravel()], axis=1) + 0.5) / steps
    inside = uv.sum(axis=1) > 1
    uv[inside] = 1 - uv[inside]
    return uv


def prepare_target(mesh: Mesh, min_component_share: float = 0.005) -> Mesh:
    """Weld a triangle soup, drop specks of geometry, and turn closed parts outward.

    Pieces whose area is under `min_component_share` of the total are dropped:
    generated models carry floating specks that would catch vertices.
    """
    welded, _ = weld(mesh, tolerance=1e-6 * max(mesh.diagonal, 1e-12))
    labels = components(welded)
    tri_label = labels[welded.triangles[:, 0]]
    area = face_areas(welded)
    share = np.bincount(tri_label, weights=area) / max(area.sum(), 1e-30)
    keep_tri = share[tri_label] >= min_component_share
    tris = welded.triangles[keep_tri].copy()
    tri_label = tri_label[keep_tri]

    # The sign of a part's volume says whether the whole part is inside out. A part whose
    # triangles are wound both ways is not repaired.
    p = welded.points
    signed = np.einsum("ij,ij->i", p[tris[:, 0]], np.cross(p[tris[:, 1]], p[tris[:, 2]]))
    volume = np.bincount(tri_label, weights=signed, minlength=len(share))
    flip = volume[tri_label] < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]

    used = np.unique(tris)
    remap = np.full(len(p), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return Mesh(p[used], remap[tris])


def damp_folds(before: Points, after: Points, triangles: Index, rounds: int = 4) -> Points:
    """Pull the corners of triangles that turned over halfway back, a few times."""

    def raw(points: Points) -> Points:
        return np.cross(
            points[triangles[:, 1]] - points[triangles[:, 0]],
            points[triangles[:, 2]] - points[triangles[:, 0]],
        )

    reference = raw(before)
    out = after.copy()
    for _ in range(rounds):
        flipped = np.einsum("ij,ij->i", raw(out), reference) < 0
        if not flipped.any():
            break
        corners = np.unique(triangles[flipped])
        out[corners] = 0.5 * (out[corners] + before[corners])
    return out
