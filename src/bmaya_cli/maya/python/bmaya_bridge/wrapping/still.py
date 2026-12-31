"""Vertices of the base that the target does not pull, or pulls less. Lengths are in units of the
base's bounding-box diagonal."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.borders import pairs, rims
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, edges, vertex_normals
from bmaya_bridge.wrapping.surface import Surface

Mask = NDArray[np.bool_]
Values = NDArray[np.float64]

SETTLED = 0.1
"""A vertex already lies on the target when it is within this share of the base's median edge."""
SETTLED_COSINE = 0.5
"""One triangle around the place has to face so much the way the vertex does: at the rim of a lid
the others look anywhere."""
CUT_EDGES = 4.0
"""So many median edges around the cut of a target made as a piece tell its two sides apart."""
MOSTLY = 0.5
"""And a border of the target is such a cut when more than this share of it lies on the skin."""
MOVED = 0.2
"""So far a border of the base goes in a morph, against its length: a mouth opened wide has 0.18."""

POCKET = 0.03
"""How far across a pocket is seen, in diagonals: 5 cm on a body."""

STEP = 0.5
"""The faces beside a held border take a step of this many edges by themselves."""
RIM_MOST = 400
"""So many vertices of a held border say how far the target stands off it."""

HOLE_MOST = 0.5
"""A hole is no longer around than this many diagonals: big cartoon eyes of a head have 0.38, the
rim of a hair cap 1.1."""
HOLE_SPREAD = 1.5
"""One radius off the border the skin is so many times wider than the hole: eyes have 1.7 to 2.4,
ends of sleeves, wrists and necks 1.0 to 1.3,"""
HOLE_DEEP = 0.8
"""and less than so many radii deep: eyes have 0.5, the ends of tubes about 1."""
HOLE_RIM = 0.35
"""The rim reaches this many radii from the border: both rows of a lid. At 0.5 lids stood off the
lids of another head by 1.2 % of its size, at 0.2 the second row was still pulled flat."""
HOLE_SKIN = 1.0
"""The skin around a hole reaches this many radii from its border: the lids out to the socket.
Held so on the bulge of a shut eye, the eyes of the two scanned bodies of the stand stand within
1.1 and 0.2 degrees of level, and within 0.9 and 1.8 at 1.5 and 2 radii; at 0.6 the skin beyond
slid as before and turned them by 9.8 and 3.7 degrees."""


def cavities(mesh: Mesh, depth: float = POCKET, enclosed: int = 5) -> Mask:
    """Vertices inside a pocket of the base: a mouth bag, eye sockets, a nostril.

    Seven rays leave each vertex (along the normal and tilted 50 degrees
    around it); a vertex is in a pocket when `enclosed` of them hit the base
    itself within `depth` diagonals. The target usually has nothing to match it, so
    these vertices are not pulled and follow their neighbors.
    """
    normals = vertex_normals(mesh)
    helper = np.where(np.abs(normals[:, :1]) < 0.9, [[1.0, 0.0, 0.0]], [[0.0, 1.0, 0.0]])
    u = np.cross(normals, helper)
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-12)
    v = np.cross(normals, u)
    tilt = np.radians(50.0)
    directions = [normals] + [
        np.cos(tilt) * normals + np.sin(tilt) * (np.cos(a) * u + np.sin(a) * v)
        for a in np.linspace(0.0, 2.0 * np.pi, 6, endpoint=False)
    ]
    own = Surface(mesh)
    start = depth / 8  # leave the vertex's own faces before looking
    hits = np.zeros(len(mesh.points), dtype=np.int64)
    for cast, direction in enumerate(directions):
        maybe = np.flatnonzero(hits + len(directions) - cast >= enclosed)
        ray = direction[maybe]
        found, _, _ = own.along(
            mesh.points[maybe] + start * ray, ray, depth, steps=12, both_ways=False
        )
        hits[maybe] += found
    pocket: Mask = hits >= enclosed
    return pocket


def settled(mesh: Mesh, target: Surface) -> Mask:
    """The vertices that already lie on the target, each with its whole ring: two different
    surfaces that cross touch along a line, not over a patch."""
    ends = edges(mesh)
    length = np.median(np.linalg.norm(mesh.points[ends[:, 0]] - mesh.points[ends[:, 1]], axis=1))
    hits = target.closest(mesh.points, facing=vertex_normals(mesh), least=SETTLED_COSINE)
    off = hits.distances > SETTLED * length
    around: Mask = adjacency(mesh) @ off.astype(np.float64) > 0
    return ~off & ~around


def beyond(mesh: Mesh, target: Surface) -> Mask:
    """The vertices that a target made as a piece, a chest without its body, says nothing about.

    The cut of the piece lies on the base. Next to it a vertex is past the piece when the nearest
    place of the target is the cut itself, and inside when it lies on the piece. Every other vertex
    goes with the nearest of these along the skin: seen through the air the thighs are next to a
    breast that hangs far out.
    """
    out = np.zeros(len(mesh.points), dtype=bool)
    if not target.open_edges.any():
        return out
    ends = edges(mesh)
    length = float(
        np.median(np.linalg.norm(mesh.points[ends[:, 0]] - mesh.points[ends[:, 1]], axis=1))
    )
    cuts = _cuts(mesh, target, length)
    if not len(cuts):
        return out
    beside = cKDTree(cuts).query(mesh.points)[0] < CUT_EDGES * length
    hits = target.closest(mesh.points)
    on_cut = target.on_open_border(hits)
    past = beside & on_cut & (hits.distances > length)
    inside = beside & ~on_cut & (hits.distances < length)
    if not past.any():
        return out

    known = np.flatnonzero(past | inside)
    away, _, source = dijkstra(
        adjacency(mesh, weighted=True),
        directed=False,
        indices=known,
        min_only=True,
        return_predecessors=True,
    )
    joined = np.isfinite(away)
    out[joined] = past[source[joined]]
    # a part apart from the skin, an eyeball, goes with the skin beside it
    beside_it = cKDTree(mesh.points[joined]).query(mesh.points[~joined])[1]
    out[~joined] = out[np.flatnonzero(joined)[beside_it]]
    return out


def _cuts(mesh: Mesh, target: Surface, length: float) -> Points:
    """Points along the borders of the target that cross the skin of the base and are none of its
    own borders: the lips of an opened mouth lie over the chin."""
    base = Surface(mesh)
    borders = rims(target)
    theirs = [target.mesh.points[rim] for rim in borders]
    own = {b for _, b in pairs([mesh.points[rim] for rim in rims(base)], theirs, MOVED)}
    found = [np.empty((0, 3))]
    for rim in (rim for b, rim in enumerate(borders) if b not in own):
        points = _along(target.mesh.points, rim, length / 2)
        hits = base.closest(points)
        crossing = ~base.on_open_border(hits) & (hits.distances < length)
        if crossing.mean() > MOSTLY:
            found.append(points)
    return np.concatenate(found)


def _along(points: Points, border: Index, step: float) -> Points:
    """Points along the edges of a border, no farther apart than `step`."""
    start, way = points[border[:, 0]], points[border[:, 1]] - points[border[:, 0]]
    count = np.ceil(np.linalg.norm(way, axis=1) / step).astype(np.int64) + 1
    share = np.concatenate([np.arange(n) / n for n in count])
    return np.asarray(np.repeat(start, count, 0) + share[:, None] * np.repeat(way, count, 0))


def round_holes(mesh: Mesh, borders: list[Index], reach: float = HOLE_RIM) -> list[Index]:
    """For each open border that is a hole in the skin, an eye without its eyeball, the vertices
    within `reach` radii of it along the skin: its rim, the edge of the lid and its thickness.
    Empty for a border where a tube ends, a wrist or a sleeve: beyond a hole the skin spreads
    out, along a tube it goes on."""
    lengths = adjacency(mesh, weighted=True)
    out = []
    for border in borders:
        corners = np.unique(border[:, :2])
        ends = mesh.points[border[:, :2]]
        long = np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1)
        radius = long.sum() / (2.0 * np.pi)
        out.append(np.empty(0, dtype=np.int64))
        if long.sum() > HOLE_MOST * mesh.diagonal:
            continue
        middle = long @ ends.mean(axis=1) / long.sum()
        away = dijkstra(lengths, directed=False, indices=corners, min_only=True, limit=2 * radius)
        ring = np.flatnonzero((away > 0.75 * radius) & (away < 1.5 * radius))
        if not len(ring):
            continue
        axis = np.linalg.svd(mesh.points[corners] - middle, full_matrices=False)[2][2]
        off = mesh.points[np.concatenate([corners, ring])] - middle
        high = off @ axis
        wide = np.linalg.norm(off - high[:, None] * axis, axis=1)
        spread = np.median(wide[len(corners) :]) / max(np.median(wide[: len(corners)]), 1e-30)
        if spread > HOLE_SPREAD and np.median(np.abs(high[len(corners) :])) < HOLE_DEEP * radius:
            out[-1] = np.flatnonzero(away <= reach * radius)
    return out


def aside(rest: Mesh, keep: Mask, feather: float, target: Surface) -> tuple[Points, Values]:
    """How far off the target the vertices next to a kept border are asked to lie.

    The faces at the border take a step of half an edge by themselves, and a step of a whole edge
    fades over `feather` along the surface, on a smooth curve, so there is no crease at either end;
    between the two a part of it does. A face asked to fade every small step only loses its shape.
    Beside a border the step is the mean of
    the steps around, wider the farther off: the step of the nearest vertex alone changes at once
    where another becomes the nearest, and the net is sheared there. Also returns how much of the
    step each vertex takes, 1 on kept vertices.
    """
    off = np.zeros_like(rest.points)
    held = keep.astype(np.float64)
    if feather <= 0 or not keep.any():
        return off, held
    first, second = edges(rest).T
    across = keep[first] != keep[second]
    rim = np.unique(np.where(keep[first], first, second)[across])
    if not len(rim):
        return off, held
    lengths = adjacency(rest, weighted=True)
    away = dijkstra(lengths, directed=False, indices=rim, min_only=True, limit=feather)
    near = np.flatnonzero(np.isfinite(away) & ~keep)

    rim = rim[:: 1 + len(rim) // RIM_MOST]
    steps = rest.points[rim] - target.closest(rest.points[rim]).points
    edge = np.asarray(lengths[rim].sum(axis=1)).ravel() / lengths[rim].getnnz(axis=1)
    apart = cdist(rest.points[near], rest.points[rim])
    wide = np.maximum(away[near], 0.5 * feather)[:, None]
    weight = np.exp(-0.5 * (apart / wide) ** 2)
    weight /= np.maximum(weight.sum(axis=1, keepdims=True), 1e-30)
    step = np.einsum("nr,rd->nd", weight, steps)
    height = np.linalg.norm(step, axis=1) / np.einsum("nr,r->n", weight, edge)
    step *= np.clip((height - STEP) / (1.0 - STEP), 0.0, 1.0)[:, None]
    near, step = near[height > STEP], step[height > STEP]
    t = away[near] / feather
    held[near] = 1.0 - t * t * (3.0 - 2.0 * t)
    off[near] = held[near, None] * step
    return off, held
