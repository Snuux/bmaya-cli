"""Weights carried smoothly into a part of a surface from the skin round it.

The part bends like a thin plate held at its rim: the weights there go on inward with the slope
they come in with, one sparse system for all bones. What the rim cannot say comes from
distance, and pulls the less the farther it is.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, Mesh, edges, weld

Values = NDArray[np.float64]
Mask = NDArray[np.bool_]

SAME_POINT = 1e-6
"""Vertices this near, as a share of the mesh's size, are one point of the skin."""
TRUSTED = 0.02
"""A vertex with less of its weight on the zone's bones says nothing about them."""
SPRING = (0.05, 5.0)
"""The weakest and the strongest edge: slivers would pull with none or with thousands."""
SMALL_AREA = 0.05
NEAREST = 3
CRUMB = 1e-3


class Filled(NamedTuple):
    """`weights` for every vertex. `by_distance` are the bones no vertex round the zone holds,
    `loose` the vertices of pieces that touch nothing round it."""

    weights: Values
    by_distance: Index
    loose: Index


class Layers(NamedTuple):
    """Vertices with another layer of the cloth over or under them: the triangle there, by its
    vertices, and their shares in the place."""

    verts: Index
    corners: Index
    shares: Values

    def pull(self, spot: Index, strength: Values) -> sp.csr_matrix:
        """What holds the layers together, for the points that the vertices are welded to."""
        rows, count = np.arange(len(self.verts)), len(strength)
        own = sp.csr_matrix((np.ones(len(rows)), (rows, spot[self.verts])), (len(rows), count))
        other = sp.csr_matrix(
            (self.shares.ravel(), (np.repeat(rows, 3), spot[self.corners].ravel())),
            (len(rows), count),
        )
        apart = own - other
        return apart.T @ sp.diags(strength[spot[self.verts]]) @ apart


def plate(mesh: Mesh, trust: Values) -> tuple[sp.csr_matrix, sp.csr_matrix, Values]:
    """How stiffly each vertex is tied to those round it, the edges that tie it, its area. An
    edge ties as much as the vertices at its ends are trusted."""
    points, corners = mesh.points, mesh.triangles
    count = len(points)
    area = np.zeros(count)
    cotangents = sp.csr_matrix((count, count))
    for k in range(3):
        tip, one, two = (corners[:, (k + step) % 3] for step in range(3))
        to_one, to_two = points[one] - points[tip], points[two] - points[tip]
        doubled = np.linalg.norm(np.cross(to_one, to_two), axis=1)
        np.add.at(area, tip, doubled / 6.0)
        half = 0.5 * (to_one * to_two).sum(axis=1) / doubled.clip(1e-12)
        ends = (np.minimum(one, two), np.maximum(one, two))
        cotangents = cotangents + sp.csr_matrix((half, ends), (count, count))

    a, b = edges(mesh).T
    spring = np.asarray(cotangents[a, b]).ravel().clip(*SPRING) * trust[a] * trust[b]
    one_way = sp.csr_matrix((spring, (a, b)), (count, count))
    ties = (one_way + one_way.T).tocsr()
    ties.eliminate_zeros()
    slope = sp.diags(np.asarray(ties.sum(axis=1)).ravel()) - ties
    area = area.clip(SMALL_AREA * np.median(area))
    return (slope @ sp.diags(1.0 / area) @ slope).tocsr(), ties, area


def fill(
    mesh: Mesh,
    weights: Values,
    free: Mask,
    bones: Index,
    gaps: Values,
    layers: Layers | None = None,
) -> Filled:
    """New weights for the `free` vertices, on these `bones` alone. `weights` has a column per
    joint of the skin, `gaps` the distance from every vertex to each of `bones`. `layers` of
    cloth move as one."""
    welded, spot = weld(mesh, SAME_POINT * mesh.diagonal)
    count = len(welded.points)
    held = np.zeros((count, len(bones)))
    whole = np.zeros(count)
    np.add.at(held, spot[~free], weights[~free][:, bones])
    np.add.at(whole, spot[~free], weights[~free].sum(axis=1))
    trust = held.sum(axis=1) / whole.clip(1e-12)
    trust[trust < TRUSTED] = 0.0
    held /= held.sum(axis=1).clip(1e-12)[:, None]
    near = np.full((count, len(bones)), np.inf)
    np.minimum.at(near, spot, gaps)

    solved = np.zeros(count, bool)
    solved[spot[free]] = True
    solved &= trust == 0.0
    known = trust > 0.0
    stiff, ties, area = plate(welded, np.where(solved, 1.0, trust))
    floor = np.median(mesh_edge_lengths(welded))
    if layers is not None:
        stiff = (stiff + layers.pull(spot, area / floor**4)).tocsr()

    label = connected_components(ties[solved][:, solved], directed=False)[1]
    rim = np.asarray(ties[solved][:, known].sum(axis=1)).ravel() > 0.0
    loose = np.zeros(count, bool)
    loose[solved] = ~np.isin(label, label[rim])
    beside = known & (np.asarray(ties[:, solved].sum(axis=1)).ravel() > 0.0)
    lone = Lone.of(welded.points, known | (solved & ~loose), loose)
    beside[lone.sources] |= known[lone.sources]
    absent = ~(held[beside] > TRUSTED).any(axis=0)

    pull = np.zeros((count, len(bones)))
    pull[:, absent] = area[:, None] / near[:, absent].clip(floor) ** 4
    for part in (solved & ~loose, solved & loose):
        if not part.any():
            continue
        wish = pull[part]
        if part[loose].any():
            wish = wish + lone.wish(held, area[loose], floor)
        system = stiff[part][:, part] + sp.diags(wish.sum(axis=1))
        held[part] = solve(system, wish - stiff[part][:, known] @ held[known])
        known |= part

    out = weights.copy()
    out[free] = 0.0
    out[np.ix_(free, bones)] = held[spot[free]]
    return Filled(out, np.flatnonzero(absent), np.flatnonzero(free & loose[spot]))


class Lone(NamedTuple):
    """The skin nearest to each vertex of the loose pieces: `sources` are its vertices, `gaps`
    how far they are. Both are empty when there is no other skin."""

    sources: Index
    gaps: Values

    @classmethod
    def of(cls, points: Values, skin: Mask, loose: Mask) -> Lone:
        candidates = np.flatnonzero(skin)
        most = min(NEAREST, len(candidates))
        if not most or not loose.any():
            return cls(np.empty((loose.sum(), 0), int), np.empty((loose.sum(), 0)))
        gaps, found = cKDTree(points[candidates]).query(points[loose], k=most)
        return cls(candidates[found.reshape(-1, most)], gaps.reshape(-1, most))

    def wish(self, held: Values, area: Values, floor: float) -> Values:
        """How strongly that skin asks for its own weights."""
        if not self.gaps.size:
            return np.zeros((len(area), held.shape[1]))
        gaps = self.gaps.clip(floor)
        shares = 1.0 / gaps**2
        shares /= shares.sum(axis=1, keepdims=True)
        rows = np.einsum("nm,nmk->nk", shares, held[self.sources])
        return rows * (area / gaps[:, 0] ** 4)[:, None]


def solve(system: sp.spmatrix, right: Values) -> Values:
    """Rows that add up to 1; where the plate swings below 0, 0."""
    solver = splu(
        system.tocsc(),
        permc_spec="MMD_AT_PLUS_A",
        diag_pivot_thresh=0.0,
        options={"SymmetricMode": True},
    )
    rows = solver.solve(right).clip(0.0)
    return rows / rows.sum(axis=1, keepdims=True)


def mesh_edge_lengths(mesh: Mesh) -> Values:
    a, b = edges(mesh).T
    return np.linalg.norm(mesh.points[a] - mesh.points[b], axis=1)


def tidied(rows: Values, most: int) -> Values:
    """The `most` biggest weights of each row, without the crumbs, adding up to 1."""
    least = np.full(len(rows), CRUMB)
    if most < rows.shape[1]:
        least = np.maximum(least, np.sort(rows, axis=1)[:, -most])
    kept = np.where(rows >= least[:, None], rows, 0.0)
    over = (kept > 0.0).sum(axis=1) > most
    if over.any():
        order = np.argsort(-kept[over], axis=1, kind="stable")[:, most:]
        tied = kept[over]
        np.put_along_axis(tied, order, 0.0, axis=1)
        kept[over] = tied
    return kept / kept.sum(axis=1, keepdims=True)


def steps(weights: Values, a: Index, b: Index) -> Values:
    """How much of the weight changes hands between the ends of each edge, 0 to 1."""
    return 0.5 * np.abs(weights[a] - weights[b]).sum(axis=1)
