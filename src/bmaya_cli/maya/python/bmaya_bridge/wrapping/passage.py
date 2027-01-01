"""The skin between a held part and the target, where the target does not pass through the border.

The border is led onto the target first and the net laid from there, so the wrapped part lies as
if nothing were held. Then the held part goes back to its place, and the skin beside it bridges the
step with as little bending as it can. How far that skin reaches follows from the step. Lengths are
in units of the base's bounding-box diagonal."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, vertex_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

Mask = NDArray[np.bool_]
Values = NDArray[np.float64]

STEP = 0.5
"""The faces beside a held border take a step of this many edges by themselves, and one edge is
the least that gets a whole passage. What counts is the biggest step whose passage gets there."""
EDGES = 3.0
"""And a passage is so many edges wider: one of a single row is a kink."""
WIDE = 7.0
"""The passage is so many times as wide as the step. On a head whose target is narrower one of 4
steps still showed a groove at the temples, one of 7 did not."""
DEEP = 0.6
"""And takes no more than this share of the way from the border to the middle of the part."""
RIM_MOST = 400
"""So many vertices of a held border say how wide the passage is."""
THIN = 0.02
STEEP = 5.0
"""The cotangents of slivers are kept between these: at 0 a vertex would hang on nothing."""
BENT = 15.0
"""An edge of the passage where the skin turns so many degrees more than on the base is a kink."""
KINKED = 0.2
"""So many of them for every vertex of the held border show as a groove, a ledge or ripples.
Heads on other heads had 0.25 to 0.85 where one showed, 0.18 and less where none did."""
LEANS = 20.0
"""Where the skin of a passage leans so many degrees out of everything between the base and the
target it lies on a slope of its own."""
LEDGE = 0.25
"""And so much of a passage on such slopes shows as a ledge, as even as it may bend. Heads on other
heads had 0.31 and more where one showed, 0.18 and less where none did."""


@dataclass(frozen=True)
class Passage:
    """What was found out about the skin beside a held border, lengths in diagonals of the base."""

    step: float
    """How far the target stands off the border at its worst."""
    used: float
    """How wide the passage is there."""
    wanted: float
    """And how wide it had to be to go over smoothly."""
    lacking: float
    """How much farther the border has to be from the middle of the wrapped part for that."""
    ledge: Mask
    """The vertices on the slope of a ledge, none when the passage has no ledge."""

    def summary(self, diagonal: float) -> dict[str, Any]:
        """Lengths in the units of the base; `feather` is the width as the option takes it."""

        def told(length: float) -> float:
            return float(f"{length * diagonal:.3g}")

        return {
            "step": told(self.step),
            "used": {"width": told(self.used), "feather": round(100.0 * self.used, 1)},
            "wanted": {
                "width": told(self.wanted),
                "feather": float(math.ceil(100.0 * self.wanted)),
            },
            "lacking": told(self.lacking),
        }


def border_of(net: Net, keep: Mask) -> Index:
    """The kept vertices that share a polygon with one that is not."""
    starts = np.cumsum(net.counts) - net.counts
    live = np.logical_or.reduceat(~keep[net.indices], starts)
    corners = net.indices[np.repeat(live, net.counts)]
    return np.unique(corners[keep[corners]])


def onto(net: Net, keep: Mask, target: Surface) -> Points:
    """Per vertex the way from the held border to the target, 0 on all others. 0 too where the
    target has nothing for the border: its nearest place is an open edge."""
    out = np.zeros_like(net.points)
    rim = border_of(net, keep)
    if not len(rim):
        return out
    hits = target.closest(net.points[rim])
    way = hits.points - net.points[rim]
    way[target.on_open_border(hits)] = 0.0
    step, edge = np.linalg.norm(way, axis=1), _edges_at(net, rim)
    some = slice(None, None, 1 + len(rim) // RIM_MOST)
    reach = WIDE * step[some] + EDGES * edge[some]
    near = np.maximum(1.0 - cdist(net.points[rim], net.points[rim[some]]) / reach, 0.0)
    felt = np.maximum(near * (step / edge)[some], 0.0).max(axis=1)
    out[rim] = way * np.clip((felt - STEP) / (1.0 - STEP), 0.0, 1.0)[:, None]
    return out


def _edges_at(net: Net, vertices: Index) -> Values:
    """How long the edges around each of these vertices are, their mean."""
    lengths = net.lengths[vertices]
    mean = np.asarray(lengths.sum(axis=1)).ravel() / np.maximum(lengths.getnnz(axis=1), 1)
    return np.maximum(mean, 1e-30)


def bridged(
    net: Net, keep: Mask, way: Points, laid: Points, feather: float | None
) -> tuple[Points, Values, Passage | None]:
    """`laid` with the kept vertices back in their places and a passage beside them, how much of
    the step each vertex takes, 1 on kept ones, and the passage. `feather` is its width; None lets
    the step say it."""
    held = keep.astype(np.float64)
    out = np.where(keep[:, None], net.points, laid)
    rim = border_of(net, keep)
    step = np.linalg.norm(way[rim], axis=1)
    edge = _edges_at(net, rim)
    asked = WIDE * step + EDGES * edge * np.clip(step / (STEP * edge), 0.0, 1.0)
    if not step.any():
        return out, held, None
    links = adjacency(net.mesh, weighted=True)
    away = dijkstra(links, directed=False, indices=rim, min_only=True)
    near = np.flatnonzero(np.isfinite(away) & ~keep)
    wanted = _width(net, rim, asked, near, away[near])
    depth = _depth(links, near, away)
    width = np.minimum(wanted, DEEP * depth) if feather is None else np.full(len(near), feather)
    share = away[near] / np.maximum(width, 1e-30)
    inside = share < 1.0
    held[near[inside]] = 1.0 - share[inside] ** 2 * (3.0 - 2.0 * share[inside])
    free = near[inside]
    if len(free):
        out[free] = net.points[free] + _least_bent(net.mesh, free, out - net.points)
    widest = int(wanted.argmax()) if len(near) else 0
    passage = Passage(
        step=float(step.max()),
        used=float(width[widest]) if len(near) else 0.0,
        wanted=float(wanted[widest]) if len(near) else 0.0,
        lacking=max(0.0, float((wanted / DEEP - depth).max(initial=0.0))),
        ledge=_ledge(net.mesh, free, laid, out),
    )
    return out, held, passage


def _ledge(mesh: Mesh, free: Index, laid: Points, points: Points) -> Mask:
    """The vertices out of `free`, those of a passage, that lean out of everything between the
    base and the net as it was `laid` on the target, unless there are only a few."""
    base, target, now = (vertex_normals(mesh.moved(at))[free] for at in (mesh.points, laid, points))
    out = np.zeros(len(points), dtype=bool)
    leans = (_angle(base, now) + _angle(now, target) - _angle(base, target)) / 2 > LEANS
    _, area = laplacian(mesh)
    if area[free[leans]].sum() > LEDGE * area[free].sum():
        out[free[leans]] = True
    return out


def kinks(net: Net, held: Values, points: Points) -> Mask:
    """The vertices of a passage with a kink: where the skin at `points` turns sharply along its
    edges, unless there are only a few such edges."""
    out = np.zeros(len(points), dtype=bool)
    first, second = net.sides.T
    beside = (np.maximum(held[first], held[second]) > 0) & (
        np.minimum(held[first], held[second]) < 1
    )
    first, second = first[beside], second[beside]
    rim = np.unique(np.concatenate([first[held[first] == 1], second[held[second] == 1]]))
    before, after = (
        _angle(normals[first], normals[second])
        for normals in (vertex_normals(net.mesh.moved(at)) for at in (net.points, points))
    )
    bent = after - before > BENT
    if bent.sum() > KINKED * len(rim):
        out[first[bent]] = out[second[bent]] = True
    return out


def _angle(one: Points, other: Points) -> Values:
    """Between unit vectors, in degrees."""
    cosine = np.einsum("ij,ij->i", one, other)
    return np.asarray(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0))))


def _width(net: Net, rim: Index, asked: Values, near: Index, away: Values) -> Values:
    """How wide the passage is asked to be at the vertices `near`: as at the border around,
    looked at the wider the farther off, or it would change at once where another vertex of the
    border becomes the nearest."""
    some = slice(None, None, 1 + len(rim) // RIM_MOST)
    apart = cdist(net.points[near], net.points[rim[some]])
    wide = np.maximum(away, np.median(net.shortest))[:, None]
    weight = np.exp(-0.5 * ((apart - apart.min(axis=1, keepdims=True)) / wide) ** 2)
    return np.asarray((weight @ asked[some]) / weight.sum(axis=1))


def _depth(links: sp.csr_matrix, near: Index, away: Values) -> Values:
    """How far the middle of its part is from the border, for each of the vertices `near`."""
    count, label = connected_components(links[near][:, near], directed=False)
    deepest = np.zeros(count)
    np.maximum.at(deepest, label, away[near])
    return np.asarray(deepest[label])


def _least_bent(mesh: Mesh, free: Index, move: Points) -> Points:
    """The move of the vertices `free` that goes over into the given move of all others with the
    least bending, as a thin plate does."""
    laplace, area = laplacian(mesh)
    beside = np.flatnonzero(np.asarray((abs(laplace[free])).sum(axis=0)).ravel())
    beside = np.flatnonzero(np.asarray((abs(laplace[beside])).sum(axis=0)).ravel())
    fixed = np.setdiff1d(beside, free)
    rows = laplace @ sp.diags(1.0 / area)
    plate = rows[free] @ laplace
    inner = sp.csc_matrix(plate[:, free])
    return np.asarray(spla.splu(inner).solve(-(plate[:, fixed] @ move[fixed])))


def laplacian(mesh: Mesh) -> tuple[sp.csr_matrix, Values]:
    points, triangles = mesh.points, mesh.triangles
    n = len(points)
    first, second, weight = [], [], []
    for corner in range(3):
        a, b, c = (triangles[:, (corner + step) % 3] for step in range(3))
        one, two = points[b] - points[a], points[c] - points[a]
        twice = np.linalg.norm(np.cross(one, two), axis=1)
        cotangent = np.einsum("ij,ij->i", one, two) / np.maximum(twice, 1e-30)
        first += [b, c]
        second += [c, b]
        weight += [0.5 * np.clip(cotangent, THIN, STEEP)] * 2
    ends = (np.concatenate(first), np.concatenate(second))
    links = sp.csr_matrix((np.concatenate(weight), ends), (n, n))
    area = np.zeros(n)
    corners = points[triangles]
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    np.add.at(area, triangles, np.linalg.norm(normal, axis=1)[:, None] / 6.0)
    area = np.maximum(area, 1e-9 * max(float(area.max()), 1e-30))
    return sp.diags(np.asarray(links.sum(axis=1)).ravel()) - links, area
