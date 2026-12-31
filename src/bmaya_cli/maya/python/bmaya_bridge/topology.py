"""Edge loops around tubes, the tubes they make, and joint places in them.

Pure Python: no maya import. A loop here is a closed edge loop that goes around a tube, like
the loops of a finger: it is walked across four-edge vertices, always taking the edge that
shares no face with the one it came along. Faces are lists of point indices.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import NamedTuple

from bmaya_bridge.skeleton import centroid, largest_eigenvector, length, sub
from bmaya_bridge.uvcheck import shell_faces

Vec = tuple[float, float, float]
Edge = tuple[int, int]

RADIUS_RATIO = 1.3
NEAR_SHARE = 0.5
RUN_GAP = 1.2
RUN_LENGTH = 3
PARALLEL = 0.5
STACKED = 0.7
APART = 0.05
MOSTLY = 0.5
SAME_PLACE = 1e-5
"""Vertices this near, against the size of the mesh, are at one place."""


class Loop(NamedTuple):
    """`ids` sorted; `walk` the same vertices in their order along the loop."""

    ids: list[int]
    center: Vec
    radius: float
    normal: Vec
    walk: list[int]


class Tube(NamedTuple):
    loops: list[int]
    gaps: list[float]
    runs: list[list[int]]
    axis: Vec


def edge_key(a: int, b: int) -> Edge:
    return (a, b) if a < b else (b, a)


def edge_faces(faces: Sequence[Sequence[int]]) -> dict[Edge, set[int]]:
    found: dict[Edge, set[int]] = {}
    for index, face in enumerate(faces):
        count = len(face)
        for corner in range(count):
            key = edge_key(face[corner], face[(corner + 1) % count])
            found.setdefault(key, set()).add(index)
    return found


def vertex_edges(edges: dict[Edge, set[int]]) -> dict[int, list[Edge]]:
    found: dict[int, list[Edge]] = {}
    for edge in edges:
        for vertex in edge:
            found.setdefault(vertex, []).append(edge)
    return found


def valence(faces: Sequence[Sequence[int]]) -> dict[int, int]:
    """How many vertices have each number of edges."""
    counts: dict[int, int] = {}
    for edges in vertex_edges(edge_faces(faces)).values():
        counts[len(edges)] = counts.get(len(edges), 0) + 1
    return dict(sorted(counts.items()))


def border_edges(faces: Sequence[Sequence[int]]) -> int:
    return sum(1 for owners in edge_faces(faces).values() if len(owners) == 1)


def seam_edges(points: Sequence[Vec], faces: Sequence[Sequence[int]]) -> int:
    """Open edges that lie on another open edge: a tube closed to the eye, its two borders never
    merged."""
    cell = SAME_PLACE * max(
        (max(p[axis] for p in points) - min(p[axis] for p in points) for axis in range(3)),
        default=0.0,
    )
    open_edges = [edge for edge, owners in edge_faces(faces).items() if len(owners) == 1]
    places: dict[frozenset[tuple[int, ...]], int] = {}
    for edge in open_edges:
        ends = frozenset(
            tuple(round(value / max(cell, 1e-12)) for value in points[v]) for v in edge
        )
        places[ends] = places.get(ends, 0) + 1
    return sum(count for count in places.values() if count > 1)


def why_no_loops(points: Sequence[Vec], faces: Sequence[Sequence[int]]) -> str:
    """What about this mesh leaves it without a closed edge loop around a tube."""
    quads = sum(len(face) == 4 for face in faces) / max(len(faces), 1)
    walked = "Closed loops are walked across vertices with four edges. "
    if quads < MOSTLY:
        return walked + (
            f"{quads:.0%} of the faces here are quads, and loops need quads around the tube: "
            "`bmaya audit NAME` shows the faces by kind."
        )
    seam = seam_edges(points, faces)
    if seam:
        return walked + (
            f"The faces are quads, but {seam} open edges lie on one another in pairs: a seam whose "
            "vertices were never merged, and every loop ends at it. `cmds.polyMergeVertex(COPY, "
            "d=0.001)` on a copy closes it."
        )
    if border_edges(faces):
        return walked + (
            "The faces are quads, but none of their loops comes back to its start: the mesh is "
            "an open sheet, or its loops end at a border."
        )
    return walked + (
        "The faces are quads, but every loop runs into a vertex with more or fewer edges: "
        "`valence` counts them."
    )


def shells(faces: Sequence[Sequence[int]]) -> int:
    return len(shell_faces(faces))


def spread_matrix(points: Sequence[Vec], center: Vec) -> list[list[float]]:
    offsets = [sub(point, center) for point in points]
    return [
        [sum(offset[row] * offset[column] for offset in offsets) for column in range(3)]
        for row in range(3)
    ]


def main_axis(points: Sequence[Vec]) -> Vec:
    """The direction the points spread along most (first principal component)."""
    middle = centroid(points)
    spread = spread_matrix(points, middle)
    x, y, z = largest_eigenvector(spread)
    size = length((x, y, z)) or 1.0
    return (x / size, y / size, z / size)


def ring_normal(points: Sequence[Vec], center: Vec) -> Vec:
    """The normal of the plane a loop lies in: the axis the points spread along least."""
    spread = spread_matrix(points, center)
    biggest = max(spread[index][index] for index in range(3)) or 1.0
    flipped = [
        [(biggest if row == column else 0.0) * 1.0001 - spread[row][column] for column in range(3)]
        for row in range(3)
    ]
    x, y, z = largest_eigenvector(flipped)
    size = length((x, y, z)) or 1.0
    return (x / size, y / size, z / size)


def loops(points: Sequence[Vec], faces: Sequence[Sequence[int]]) -> list[Loop]:
    """Closed edge loops through four-edge vertices, each found once."""
    owners = edge_faces(faces)
    around = vertex_edges(owners)

    def across(edge: Edge, vertex: int) -> Edge | None:
        edges = around[vertex]
        if len(edges) != 4:
            return None
        out = [other for other in edges if other != edge and not owners[other] & owners[edge]]
        return out[0] if len(out) == 1 else None

    seen: set[Edge] = set()
    found = []
    for start in owners:
        if start in seen:
            continue
        walked = [start]
        edge: Edge | None = start
        vertex = max(start)
        closed = False
        while True:
            edge = across(edge, vertex) if edge is not None else None
            if edge is None or len(walked) > len(owners):
                break
            if edge == start:
                closed = True
                break
            if edge in seen:
                break
            walked.append(edge)
            vertex = edge[0] if edge[1] == vertex else edge[1]
        seen.update(walked)
        if not closed:
            continue
        ids = sorted({vertex for edge in walked for vertex in edge})
        ring = [points[index] for index in ids]
        center = centroid(ring)
        radius = sum(length(sub(point, center)) for point in ring) / len(ring)
        found.append(Loop(ids, center, radius, ring_normal(ring, center), walk_order(walked)))
    return found


def walk_order(walked: list[Edge]) -> list[int]:
    """The vertices of a closed chain of edges in the order the chain visits them."""
    if len(walked) < 2:
        return list(walked[0]) if walked else []
    first, second = walked[0], walked[1]
    start = first[0] if first[0] not in second else first[1]
    order = [start]
    for edge in walked:
        here = order[-1]
        order.append(edge[1] if edge[0] == here else edge[0])
    return order[:-1]


def joined(one: Loop, other: Loop) -> bool:
    """Neighbouring loops of one tube: of a size, closer than their radius, lying in
    parallel planes, and one further along the tube than the other, not beside it."""
    small = min(one.radius, other.radius)
    big = max(one.radius, other.radius)
    if big >= RADIUS_RATIO * small:
        return False
    offset = sub(other.center, one.center)
    apart = length(offset)
    if apart >= NEAR_SHARE * (one.radius + other.radius):
        return False
    if abs(sum(one.normal[k] * other.normal[k] for k in range(3))) < PARALLEL:
        return False
    along = abs(sum(offset[k] * one.normal[k] for k in range(3)))
    return along >= APART * small and along >= STACKED * apart


def tree_distances(
    members: list[int], links: dict[int, list[tuple[int, float]]], start: int
) -> dict[int, float]:
    reach = {start: 0.0}
    waiting = [start]
    while waiting:
        here = waiting.pop()
        for other, step in links[here]:
            if other not in reach:
                reach[other] = reach[here] + step
                waiting.append(other)
    return reach


def order_tube(members: list[int], found: Sequence[Loop]) -> list[int]:
    """The loops of a tube from one end to the other, the thicker end first: along the
    shortest tree that joins their centres, so a bent tube keeps its order."""
    if len(members) < 3:
        ordered = list(members)
    else:
        centers = {index: found[index].center for index in members}
        links: dict[int, list[tuple[int, float]]] = {index: [] for index in members}
        best = {index: math.inf for index in members}
        via = {index: -1 for index in members}
        left = set(members)
        current = members[0]
        left.discard(current)
        while left:
            for other in left:
                step = length(sub(centers[other], centers[current]))
                if step < best[other]:
                    best[other] = step
                    via[other] = current
            current = min(left, key=lambda index: best[index])
            left.discard(current)
            links[current].append((via[current], best[current]))
            links[via[current]].append((current, best[current]))
        first = tree_distances(members, links, members[0])
        end = max(first, key=lambda index: first[index])
        along = tree_distances(members, links, end)
        ordered = sorted(members, key=lambda index: along[index])
    if found[ordered[0]].radius < found[ordered[-1]].radius:
        ordered.reverse()
    return ordered


def tubes(found: Sequence[Loop], gap: float = RUN_GAP) -> list[Tube]:
    """Loops joined into tubes, thinnest tube first; a loop alone is not a tube."""
    parent = list(range(len(found)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    by_x = sorted(range(len(found)), key=lambda index: found[index].center[0])
    widest = max((loop.radius for loop in found), default=0.0)
    for position, one in enumerate(by_x):
        reach = found[one].center[0] + NEAR_SHARE * (found[one].radius + widest)
        for other in by_x[position + 1 :]:
            if found[other].center[0] > reach:
                break
            if joined(found[one], found[other]):
                parent[root(one)] = root(other)
    groups: dict[int, list[int]] = {}
    for index in range(len(found)):
        groups.setdefault(root(index), []).append(index)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        ordered = order_tube(members, found)
        centers = [found[index].center for index in ordered]
        gaps = [length(sub(centers[k + 1], centers[k])) for k in range(len(centers) - 1)]
        axis = main_axis(centers) if len(centers) > 2 else sub(centers[-1], centers[0])
        span = sub(centers[-1], centers[0])
        if sum(axis[k] * span[k] for k in range(3)) < 0:
            axis = (-axis[0], -axis[1], -axis[2])
        size = length(axis) or 1.0
        out.append(
            Tube(
                ordered,
                gaps,
                runs(ordered, gaps, gap),
                (axis[0] / size, axis[1] / size, axis[2] / size),
            )
        )
    out.sort(key=lambda tube: sum(found[index].radius for index in tube.loops) / len(tube.loops))
    return out


def runs(ordered: list[int], gaps: list[float], gap: float = RUN_GAP) -> list[list[int]]:
    """Runs of tightly spaced loops. Gaps within `gap` times the closest of them make a run
    when those on both sides of it are wider; every other loop is a run of its own. So a
    tighter pair elsewhere in the tube does not hide a run that stands out where it is."""
    if not gaps:
        return [list(ordered)]

    taken = [False] * len(gaps)
    linked = [False] * len(gaps)
    for first in sorted(range(len(gaps)), key=gaps.__getitem__):
        if taken[first]:
            continue
        near = gap * gaps[first]
        low = high = first
        while low > 0 and not taken[low - 1] and gaps[low - 1] <= near:
            low -= 1
        while high < len(gaps) - 1 and not taken[high + 1] and gaps[high + 1] <= near:
            high += 1
        beside = gaps[max(low - 1, 0) : low] + gaps[high + 1 : high + 2]
        tighter = all(step > near for step in beside)
        for index in range(low, high + 1):
            taken[index] = True
            linked[index] = tighter

    out = [[ordered[0]]]
    for index, link in enumerate(linked):
        if link:
            out[-1].append(ordered[index + 1])
        else:
            out.append([ordered[index + 1]])
    return out


def joint_loops(tube: Tube, shortest: int = RUN_LENGTH) -> list[list[int]]:
    """Where joints go: the middle loop of each run of at least `shortest` loops, or the two
    middle loops of a run with an even count. A tube that is one run, its loops evenly
    spaced, has no place that stands out and gives none."""
    if len(tube.runs) < 2:
        return []
    out = []
    for run in tube.runs:
        if len(run) < shortest:
            continue
        middle = len(run) // 2
        out.append([run[middle]] if len(run) % 2 else [run[middle - 1], run[middle]])
    return out


def joint_place(loops_at: list[int], found: Sequence[Loop]) -> Vec:
    return centroid([found[index].center for index in loops_at])
