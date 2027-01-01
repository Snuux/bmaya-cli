"""Folds of the target too deep for the solver: it takes the nearest wall, and in a deep fold that
is often the wrong one, so a net fine enough to lie in the folds tears there.

So the target is evened out until its folds are gone, vertex by vertex, the net is laid onto that,
and every vertex then goes to the same spot of the same triangle on the folded target. No wall is
ever looked for."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.borders import rims
from bmaya_bridge.wrapping.corners import corners
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, vertex_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.passage import laplacian
from bmaya_bridge.wrapping.pulls import barycentric
from bmaya_bridge.wrapping.surface import Surface

ROUNDS = 4
"""The evening goes in so many equal steps: one alone leaves sharp ridges."""
SAME_SIDE = 0.3
"""A vertex belongs to a triangle that looks its way, as a cosine: cloth has two sides."""


class Evened:
    """The target with its folds taken out, and the way back into them."""

    def __init__(self, target: Mesh, width: float) -> None:
        """`width` is that of a fold along the surface, down one wall and up the other."""
        self.target = target
        self.border = rims(Surface(target))
        self.corners = np.concatenate(
            [
                np.empty(0, np.int64),
                *(corners(r[:, :2], target.points).vertices for r in self.border),
            ]
        )
        step = self._spread(target) * (width**2 / (2 * ROUNDS))
        soft = _solved(step, target.points)
        if len(self.corners):
            soft = self._with_corners(step, soft)
        self.surface = Surface(target.moved(soft))

    def _spread(self, target: Mesh) -> sp.csr_matrix:
        """What evens the vertices out with their neighbours; those of an open border along it."""
        links, area = laplacian(target)
        ends = np.concatenate([np.empty((0, 2), np.int64), *(rim[:, :2] for rim in self.border)])
        if not len(ends):
            return sp.diags(1.0 / area) @ links
        n = len(target.points)
        long = np.linalg.norm(target.points[ends[:, 0]] - target.points[ends[:, 1]], axis=1)
        long = np.maximum(long, 1e-9 * target.diagonal)
        half = sp.csr_matrix((1.0 / long, (ends[:, 0], ends[:, 1])), (n, n))
        along = half + half.T
        along = sp.diags(np.asarray(along.sum(axis=1)).ravel()) - along
        share = np.bincount(ends.ravel(), np.repeat(long, 2), n) / 2.0
        inner = np.where(share > 0, 0.0, 1.0 / area)
        return sp.diags(inner) @ links + sp.diags(1.0 / np.maximum(share, 1e-30)) @ along

    def _with_corners(self, step: sp.csr_matrix, soft: Points) -> Points:
        """Evened, a border cuts its corners. They go back out, but only along the evened surface:
        up or down they are where the last fold left them."""
        out = _solved(step, vertex_normals(self.target.moved(soft)))[self.corners]
        out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-30)
        way = self.target.points[self.corners] - soft[self.corners]
        start = self.target.points.copy()
        start[self.corners] = soft[self.corners] + way - (way * out).sum(axis=1)[:, None] * out
        loose = np.ones(len(start))
        loose[self.corners] = 0.0
        return _solved(sp.diags(loose) @ step, start)

    def marks(self, base: Net, marks: Marks | None) -> Marks | None:
        """The marks of a wrap on the evened target, and one for every corner of the base that has
        its own on the target: the evened border turns less sharply than the solver asks for."""
        rows = []
        if marks is not None:
            hits = Surface(self.target).closest(marks.targets)
            there = self._at(self.surface.mesh.points, hits.points, self.target, hits.triangles)
            rows.append(Marks(marks.corners, marks.weights, there))
        mine = [corners(rim[:, :2], base.points).vertices for rim in rims(Surface(base.mesh))]
        own = np.concatenate([np.empty(0, np.int64), *mine])
        if marks is not None:
            own = np.setdiff1d(own, marks.corners)
        if len(own) and len(own) == len(self.corners):
            places = self.surface.mesh.points[self.corners]
            one, other = linear_sum_assignment(cdist(base.points[own], places) ** 2)
            size = 1 if marks is None else marks.corners.shape[1]
            none = Marks(np.empty((0, size), np.int64), np.empty((0, size)), np.empty((0, 3)))
            rows.append(none.joined(own[one], places[other]))
        if not rows:
            return None
        return Marks(
            np.concatenate([row.corners for row in rows]),
            np.concatenate([row.weights for row in rows]),
            np.concatenate([row.targets for row in rows]),
        )

    def folded(self, base: Net, laid: Points) -> Points:
        """The net `laid` on the evened target, in the folds. What does not lie on it, a pocket or
        a part that rides along, keeps its place beside the surface."""
        facing = vertex_normals(base.mesh.moved(laid))
        hits = self.surface.closest(laid, facing=facing, least=SAME_SIDE)
        astray = ~np.isfinite(hits.distances)
        near = self.surface.closest(laid)
        at = np.where(astray[:, None], near.points, hits.points)
        triangles = np.where(astray, near.triangles, hits.triangles)
        there = self._at(self.target.points, at, self.surface.mesh, triangles)
        return np.asarray(there + laid - at)

    @staticmethod
    def _at(points: Points, at: Points, mesh: Mesh, triangles: Index) -> Points:
        corner = mesh.triangles[triangles]
        weights: NDArray[np.float64] = barycentric(at, mesh.points[corner])
        return np.asarray(np.einsum("vc,vci->vi", weights, points[corner]))


def _solved(step: sp.csr_matrix, values: Points) -> Points:
    factor = spla.splu(sp.csc_matrix(sp.identity(len(values)) + step))
    for _ in range(ROUNDS):
        values = factor.solve(values)
    return np.asarray(values)
