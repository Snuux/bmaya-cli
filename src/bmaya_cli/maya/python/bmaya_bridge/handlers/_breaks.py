"""Where a highlight breaks: vertices whose normal is off what their neighbours predict.

The normal around a vertex is taken as linear in the position: an offset and a curvature, least
squares over the edges. A sphere, a tube and an even fold so predict their own normals. `off` is
how far a vertex is from that, less what a neighbour shares: a fold along an edge loop is a shape,
a vertex no neighbour agrees with is a defect. No maya import."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.handlers._pixels import unit

# Corner normals further apart than this make a hard edge.
HARD_DEG = 1.0
# About half a zebra stripe: less does not show.
LEAST_DEG = 2.0
# How many times rougher than the surface around it a place is; less when it is known to have grown.
LEAST_TIMES = 3.0
GROWN_TIMES = 2.0
# The least a surface counts as rough, so that a perfect one has something to divide by.
SMOOTH_DEG = 0.3
RINGS = 3
NEIGHBOURS = 3


class Mesh(NamedTuple):
    """`counts` corners per face, `corners` the vertex of each corner, `normals` one per corner."""

    points: np.ndarray
    counts: np.ndarray
    corners: np.ndarray
    normals: np.ndarray


class Fans(NamedTuple):
    """Smooth edges as seen from each end: the way to the other end and the normal there."""

    start: np.ndarray
    end: np.ndarray
    step: np.ndarray
    normal: np.ndarray


class Links(NamedTuple):
    """Every edge between two measured vertices, both ways, sorted by `start`: those of vertex v
    are the `count[v]` items from `first[v]`."""

    start: np.ndarray
    end: np.ndarray
    count: np.ndarray
    first: np.ndarray


class Place(NamedTuple):
    """Vertices next to each other that stand out, the worst first, in degrees."""

    verts: list[int]
    off: float
    around: float


def summed(index: np.ndarray, values: np.ndarray, size: int) -> np.ndarray:
    out = np.zeros((size, *values.shape[1:]))
    np.add.at(out, index, values)
    return out


def ends_of(links: Links, vertex: int) -> list[int]:
    begin = links.first[vertex]
    return links.end[begin : begin + links.count[vertex]].tolist()


def measure(mesh: Mesh) -> tuple[np.ndarray, Links]:
    """`off` per vertex in degrees, 0 for one on a hard or open edge, and the links."""
    size = len(mesh.points)
    corner_normals = unit(mesh.normals)
    normals = unit(summed(mesh.corners, corner_normals, size))
    fans = smooth_fans(mesh, corner_normals, normals)

    measured = np.bincount(fans.start, minlength=size) >= NEIGHBOURS
    offset = normal_offset(normals, fans, measured)
    links = links_between(fans, measured)

    gap = np.linalg.norm(offset[links.start] - offset[links.end], axis=1)
    least = np.full(size, np.inf)
    np.minimum.at(least, links.start, gap)
    least[links.count < NEIGHBOURS] = 0.0
    return np.minimum(np.degrees(least), 180.0), links


def smooth_fans(mesh: Mesh, corner_normals: np.ndarray, normals: np.ndarray) -> Fans:
    """The smooth edges of every vertex that is on no hard and no open edge."""
    size = len(mesh.points)
    corners = mesh.corners
    here = np.arange(len(corners))
    following = here + 1
    ends = np.cumsum(mesh.counts)
    following[ends - 1] = ends - mesh.counts

    one, two = corners, corners[following]
    keys = np.minimum(one, two).astype(np.int64) * size + np.maximum(one, two)
    edges, edge_of, faces = np.unique(keys, return_inverse=True, return_counts=True)
    low, high = edges // size, edges % size
    low_corner = np.where(one < two, here, following)
    high_corner = np.where(one < two, following, here)
    low_normal = summed(edge_of, corner_normals[low_corner], len(edges))
    high_normal = summed(edge_of, corner_normals[high_corner], len(edges))

    cos_hard = np.cos(np.radians(HARD_DEG))
    left_out = np.zeros(size, dtype=bool)
    left_out[corners[(corner_normals * normals[corners]).sum(1) < cos_hard]] = True
    left_out[low[faces != 2]] = True
    left_out[high[faces != 2]] = True

    # Two unit normals sum to a length of 2 only when the edge is smooth at that end.
    smooth = (
        (faces == 2)
        & (np.linalg.norm(low_normal, axis=1) > 2 * cos_hard)
        & (np.linalg.norm(high_normal, axis=1) > 2 * cos_hard)
    )
    start = np.concatenate([low[smooth], high[smooth]])
    end = np.concatenate([high[smooth], low[smooth]])
    normal = unit(np.concatenate([high_normal[smooth], low_normal[smooth]]))
    step = mesh.points[end] - mesh.points[start]
    kept = ~left_out[start] & (np.linalg.norm(step, axis=1) > 1e-9)
    return Fans(start[kept], end[kept], step[kept], normal[kept])


def normal_offset(normals: np.ndarray, fans: Fans, measured: np.ndarray) -> np.ndarray:
    """Each measured vertex's normal less the one its neighbours predict there, in radians."""
    size = len(normals)
    start = fans.start
    helper = np.where(np.abs(normals[:, :1]) < 0.9, [[1.0, 0.0, 0.0]], [[0.0, 1.0, 0.0]])
    along = unit(np.cross(normals, helper))
    across = np.cross(normals, along)
    x = (fans.step * along[start]).sum(1)
    y = (fans.step * across[start]).sum(1)
    turn = fans.normal - normals[start]
    length = np.linalg.norm(fans.step, axis=1)

    # Unknowns: the offset (2) and the curvature xx, xy, yy (3); two equations per edge.
    one = np.ones_like(x)
    none = np.zeros_like(x)
    equations = (
        (np.stack([one, none, x, y, none], 1), (turn * along[start]).sum(1)),
        (np.stack([none, one, none, x, y], 1), (turn * across[start]).sum(1)),
    )
    left = np.zeros((size, 5, 5))
    right = np.zeros((size, 5))
    for row, turned in equations:
        weighted = row / length[:, None]
        left += summed(start, weighted[:, :, None] * row[:, None, :], size)
        right += summed(start, weighted * turned[:, None], size)

    # Keeps a vertex with few neighbours solvable without moving the others.
    count = np.maximum(np.bincount(start, minlength=size), 1)
    mean_length = np.bincount(start, length, minlength=size) / count
    damping = np.full((size, 5), 1e-9)
    damping[:, 2:] = 1e-6 * np.maximum(mean_length, 1e-9)[:, None] ** 2
    system = left[measured] + damping[measured][:, :, None] * np.eye(5)
    solved = np.linalg.solve(system, right[measured][:, :, None])[:, :, 0]

    offset = np.zeros((size, 3))
    offset[measured] = -(solved[:, :1] * along[measured] + solved[:, 1:2] * across[measured])
    return offset


def links_between(fans: Fans, measured: np.ndarray) -> Links:
    both = measured[fans.start] & measured[fans.end]
    start, end = fans.start[both], fans.end[both]
    order = np.argsort(start, kind="stable")
    count = np.bincount(start, minlength=len(measured))
    return Links(start[order], end[order], count, np.cumsum(count) - count)


def typical_around(off: np.ndarray, links: Links, picked: np.ndarray) -> np.ndarray:
    """The median `off` within a few rings of each picked vertex: one defect does not move it."""
    size = len(off)
    keys = picked.astype(np.int64) * size + picked
    for _ in range(RINGS):
        member = keys % size
        fan = links.count[member]
        source = np.repeat(np.arange(len(keys)), fan)
        nth = np.arange(len(source)) - np.repeat(np.cumsum(fan) - fan, fan)
        reached = links.end[links.first[member[source]] + nth]
        keys = np.unique(np.concatenate([keys, keys[source] - member[source] + reached]))

    vertex, member = keys // size, keys % size
    order = np.lexsort((off[member], vertex))
    _, begin, count = np.unique(vertex, return_index=True, return_counts=True)
    return off[member][order][begin + count // 2]


def places(off: np.ndarray, links: Links, base: np.ndarray | None = None) -> list[Place]:
    """Where `off` stands out from the surface around it, the most first; with `base`, the `off`
    of the same mesh in another shape, only where it grew from what was there."""
    picked = np.flatnonzero(off >= LEAST_DEG)
    around = np.full(len(off), np.inf)
    around[picked] = np.maximum(typical_around(off, links, picked), SMOOTH_DEG)
    times = off / around
    if base is None:
        found = times >= LEAST_TIMES
    else:
        before = base.copy()
        np.maximum.at(before, links.start, base[links.end])
        found = (times >= GROWN_TIMES) & (off - before >= LEAST_DEG)

    out = []
    for group in groups(found, links):
        group.sort(key=lambda vertex: -times[vertex])
        out.append(Place(group, float(off[group[0]]), float(around[group[0]])))
    return sorted(out, key=stands_out, reverse=True)


def stands_out(place: Place) -> float:
    return place.off / place.around


def groups(found: np.ndarray, links: Links) -> list[list[int]]:
    """The found vertices, those linked to each other together."""
    seen: set[int] = set()
    out = []
    for first in np.flatnonzero(found).tolist():
        if first in seen:
            continue
        seen.add(first)
        group = [first]
        for vertex in group:
            for other in ends_of(links, vertex):
                if found[other] and other not in seen:
                    seen.add(other)
                    group.append(other)
        out.append(group)
    return out


def bumps(points: np.ndarray, links: Links) -> np.ndarray:
    """How far each vertex stands off the surface its neighbours make, in edge lengths: the
    change of the offset from the neighbours' middle, which an even bend does not have."""
    size = len(points)
    count = np.maximum(links.count, 1)
    middle = summed(links.start, points[links.end], size) / count[:, None]
    offset = np.where(links.count[:, None] > 0, points - middle, 0.0)
    shared = summed(links.start, offset[links.end], size) / count[:, None]
    length = np.linalg.norm(points[links.start] - points[links.end], axis=1)
    mean_length = np.bincount(links.start, length, minlength=size) / count
    return np.linalg.norm(offset - shared, axis=1) / np.maximum(mean_length, 1e-12)


def culprits(found: list[Place], mesh: Mesh, links: Links) -> list[tuple[int, Place]]:
    """The vertex to move for each place, the most first; places that name the same vertex are one.
    It is the vertex that stands off the most in the faces around the place: a vertex out of place
    turns its neighbours' normals more than its own."""
    bump = bumps(mesh.points, links)
    order = np.argsort(bump, kind="stable")
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    in_face = np.maximum.reduceat(rank[mesh.corners], np.cumsum(mesh.counts) - mesh.counts)
    highest = rank.copy()
    np.maximum.at(highest, mesh.corners, np.repeat(in_face, mesh.counts))

    out: dict[int, Place] = {}
    for place in found:
        vertex = int(order[highest[place.verts].max()])
        first = out.get(vertex, place._replace(verts=[]))
        out[vertex] = first._replace(verts=first.verts + place.verts)
    return list(out.items())
