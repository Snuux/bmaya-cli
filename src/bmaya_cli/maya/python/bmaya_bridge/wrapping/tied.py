"""Seams of the base whose two borders lie on one another without being merged: the back seam of a
skirt, a head cut in two halves. The solver sees two edges with nothing between them and leads
each where it likes, so the seam opens. Here the vertices of such borders are taken as one while
the net is laid. A seam that is open on the target stays two borders."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.asked import Marks, Masks
from bmaya_bridge.wrapping.lines import Line
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, edges
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

ONE_PLACE = 1e-6
"""Vertices this near, in diagonals of the base, are at one place."""
BACK_TO_BACK = -0.9
"""Two faces at one edge that look opposite ways, as a cosine: the two sides of a card, no seam."""
OPEN_NEAR = 0.15
ALONG = 0.8
"""A seam is open on the target when a border of the target runs beside most of it: so near, in
diagonals of the base, and the same way, as a cosine. The hem a seam ends at runs across it."""
LOOKED_AT = 400
"""So many edges of the seams are enough to tell."""


@dataclass(frozen=True)
class Tied:
    """The base with its seams closed."""

    net: Net
    into: Index
    """Per vertex of the base, its vertex in `net`."""
    first: Index
    """Per vertex of `net`, the first vertex of the base that became it."""

    def marks(self, marks: Marks | None) -> Marks | None:
        return None if marks is None else replace(marks, corners=self.into[marks.corners])

    def lines(self, lines: list[Line] | None) -> list[Line] | None:
        if lines is None:
            return None
        return [replace(line, stops=tuple(self.into[list(line.stops)].tolist())) for line in lines]

    def masks(self, masks: Masks | None) -> Masks | None:
        if masks is None:
            return None

        def any_of(named: NDArray[np.bool_] | None) -> NDArray[np.bool_] | None:
            if named is None:
                return None
            out = np.zeros(len(self.first), dtype=bool)
            out[self.into[named]] = True
            return out

        return replace(
            masks,
            free=any_of(masks.free),
            keep=any_of(masks.keep),
            lumped=any_of(masks.lumped),
            mirror=None if masks.mirror is None else self.into[masks.mirror[self.first]],
        )

    def named(self, problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The problems with the numbers of the base's own vertices."""
        out = []
        for problem in problems:
            own = dict(problem)
            for key in ("worst", "vertex"):
                if key in own:
                    own[key] = int(self.first[own[key]])
            if "sample" in own:
                own["sample"] = self.first[own["sample"]].tolist()
            out.append(own)
        return out


def tied(base: Net, target: Mesh, marks: Marks | None = None) -> Tied | None:
    """`base` with its seams closed, or None without one. Left open are those that lie at an open
    border of `target` and those that `marks` lead to two places."""
    pairs = _seams(base)
    if not len(pairs):
        return None
    whole = _joined(pairs, len(base.points))
    closed = Mesh(base.points, whole[base.mesh.triangles])
    at = whole[pairs[:, 0]]
    count, label = connected_components(adjacency(closed)[at][:, at], directed=False)
    apart = _led_apart(pairs, marks, ONE_PLACE * base.mesh.diagonal)
    open_there = np.bincount(label, apart.astype(np.float64), count) > 0
    open_there |= _open_on(target, closed, at, label, count)
    pairs = pairs[~open_there[label]]
    if not len(pairs):
        return None
    into = _joined(pairs, len(base.points))
    first, into = np.unique(into, return_inverse=True)
    return Tied(Net(base.points[first], base.counts, into[base.indices]), into, first)


def _open_on(target: Mesh, base: Mesh, at: Index, label: Index, count: int) -> NDArray[np.bool_]:
    """Which of the seams, the vertices `at` of `base` by their `label`, have an open border of the
    target running along most of them."""
    seam_of = np.full(len(base.points), -1)
    seam_of[at] = label
    links = edges(base)
    links = links[(seam_of[links] >= 0).all(axis=1)]
    links = links[:: 1 + len(links) // LOOKED_AT]
    faces, sides = np.nonzero(Surface(target).open_edges)
    border = np.stack([target.triangles[faces, sides], target.triangles[faces, (sides + 1) % 3]], 1)
    if not len(border) or not len(links):
        return np.zeros(count, dtype=bool)
    middle, along = _middles(base.points, links)
    there, runs = _middles(target.points, border)
    near = cdist(middle, there) < OPEN_NEAR * base.diagonal
    beside = (near & (np.abs(along @ runs.T) > ALONG)).any(axis=1)
    owner = seam_of[links[:, 0]]
    looked_at = np.bincount(owner, minlength=count)
    return np.asarray(2 * np.bincount(owner, beside.astype(np.float64), count) > looked_at)


def _middles(points: Points, links: Index) -> tuple[Points, Points]:
    ends = points[links]
    along = ends[:, 1] - ends[:, 0]
    long = np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-30)
    return ends.mean(axis=1), along / long


def _joined(pairs: Index, count: int) -> Index:
    """Per vertex the first one of those it is joined with, itself without any."""
    links = sp.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), (count, count))
    _, label = connected_components(links, directed=False)
    _, first = np.unique(label, return_index=True)
    return np.asarray(first[label])


def _led_apart(pairs: Index, marks: Marks | None, near: float) -> NDArray[np.bool_]:
    """The pairs whose two vertices have a mark each and the marks land in two places."""
    out = np.zeros(len(pairs), dtype=bool)
    if marks is None:
        return out
    where = {
        int(row[weights.argmax()]): to
        for row, weights, to in zip(marks.corners, marks.weights, marks.targets)  # noqa: B905
    }
    for k, (one, other) in enumerate(pairs.tolist()):
        if one in where and other in where:
            out[k] = np.linalg.norm(where[one] - where[other]) > near
    return out


def _seams(base: Net) -> Index:
    """Pairs of vertices (p, 2) at one place where an open edge lies on another one that runs the
    other way: the faces of both go on over the seam."""
    surface = Surface(base.mesh)
    triangles, n = base.mesh.triangles, len(base.points)
    faces, sides = np.nonzero(surface.open_edges)
    open_edges = np.stack([triangles[faces, sides], triangles[faces, (sides + 1) % 3]], axis=1)
    border = np.unique(open_edges)
    if not len(border):
        return np.empty((0, 2), dtype=np.int64)
    near = ONE_PLACE * base.mesh.diagonal
    found = cKDTree(base.points[border]).query_pairs(near, output_type="ndarray")
    place = _joined(border[found], n)
    runs = place[open_edges] @ [n, 1]
    back = place[open_edges] @ [1, n]
    order = np.argsort(runs)
    met = order[np.minimum(np.searchsorted(runs, back, sorter=order), len(order) - 1)]
    _, which, times = np.unique(runs, return_inverse=True, return_counts=True)
    alone = times[which] == 1
    normals = surface.normals[faces]
    level = np.einsum("ij,ij->i", normals, normals[met]) > BACK_TO_BACK
    seam = (runs[met] == back) & alone & alone[met] & level
    pairs = np.concatenate(
        [np.stack([open_edges[seam, k], open_edges[met[seam], 1 - k]], 1) for k in (0, 1)]
    )
    pairs = np.sort(pairs[pairs[:, 0] != pairs[:, 1]], axis=1)
    return np.unique(pairs, axis=0).reshape(-1, 2)
