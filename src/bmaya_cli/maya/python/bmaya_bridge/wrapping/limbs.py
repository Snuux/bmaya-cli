"""What sticks out of a mesh: its tips, how far each stands out and where it joins the rest.

Everything is measured along the surface, so a pose does not change it: a curled finger is as long
as a straight one. A dense mesh is first thinned to a few thousand nodes, each standing for the
vertices nearest to it along the edges; nodes never join across a gap, so two fingers that only
lie side by side stay two.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, face_areas

Values = NDArray[np.float64]
Mask = NDArray[np.bool_]

NODES = 12000
"""About so many nodes stand for a dense mesh: a finger of a whole body still gets a ring of six
around it, and one field of distances takes a few milliseconds."""
ENDS = 6
"""So many far ends are tried to find the middle of a mesh."""
APEX_TURNS = 4
"""The end of a finger is looked for this many times at most, each time around the last find: the
third find moved by less than a link on every hand of the stand."""
BANDS = 80
"""A limb is cut into so many bands from its tip to the middle of the mesh."""


@dataclass(frozen=True)
class Graph:
    """The biggest connected piece of a mesh as nodes and the ways between them."""

    points: Points
    vertices: Index
    """The mesh vertex each node stands on."""
    links: sp.csr_matrix
    """Lengths of the ways between neighbouring nodes, both directions."""
    area: Values
    """The surface each node stands for."""
    node_of: Index
    """The node of every mesh vertex, -1 outside the piece."""
    open: Mask
    """The nodes that stand for a vertex on an open border of the mesh."""

    def away(self, nodes: object) -> Values:
        """How far every node is from the nearest of `nodes`, along the surface."""
        sources = np.atleast_1d(np.asarray(nodes, dtype=np.int64))
        return np.asarray(dijkstra(self.links, directed=False, indices=sources, min_only=True))

    def way(self, start: int, end: int) -> Index:
        """The nodes of the shortest way from `start` to `end`, both included."""
        _, before = dijkstra(self.links, directed=False, indices=start, return_predecessors=True)
        nodes = [end]
        while nodes[-1] != start:
            nodes.append(int(before[nodes[-1]]))
        return np.array(nodes[::-1], dtype=np.int64)

    @property
    def middle(self) -> int:
        """The node from which the farthest end is nearest."""
        reach = self.away(int(np.argmax(self.away(int(np.argmax(self.area))))))
        nearest = reach
        for _ in range(ENDS - 1):
            far = self.away(int(np.argmax(nearest)))
            reach = np.maximum(reach, far)
            nearest = np.minimum(nearest, far)

        return int(np.argmin(reach))


def graph_of(mesh: Mesh, nodes: int = NODES) -> Graph:
    """The mesh as a graph of at most about `nodes` nodes."""
    ways = adjacency(mesh, weighted=True)
    count = len(mesh.points)
    share = np.zeros(count)
    np.add.at(share, mesh.triangles.ravel(), np.repeat(face_areas(mesh) / 3.0, 3))

    if count <= nodes:
        seeds = np.arange(count)
        cell = seeds
        links = ways
    else:
        size = np.sqrt(share.sum() / nodes)
        boxes = np.floor(mesh.points / size).astype(np.int64)
        _, seeds = np.unique(boxes, axis=0, return_index=True)
        seeds = np.sort(seeds)
        far, _, source = dijkstra(
            ways, directed=False, indices=seeds, min_only=True, return_predecessors=True
        )
        cell = np.searchsorted(seeds, source)
        first, second = ways.nonzero()
        across = cell[first] != cell[second]
        first, second = first[across], second[across]
        long = far[first] + far[second] + np.asarray(ways[first, second]).ravel()
        pair = cell[first] * len(seeds) + cell[second]
        order = np.lexsort((long, pair))
        pair, long = pair[order], long[order]
        keep = np.concatenate([[True], pair[1:] != pair[:-1]])
        ends = (pair[keep] // len(seeds), pair[keep] % len(seeds))
        links = sp.coo_matrix((long[keep], ends), (len(seeds),) * 2).tocsr()
        share = np.bincount(cell, weights=share, minlength=len(seeds))

    _, piece = connected_components(links, directed=False)
    biggest = int(np.argmax(np.bincount(piece, weights=share)))
    inside = np.flatnonzero(piece == biggest)
    place = np.full(len(seeds), -1, dtype=np.int64)
    place[inside] = np.arange(len(inside))
    node_of = place[cell]
    t = mesh.triangles
    sides = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    side, times = np.unique(sides[:, 0] * count + sides[:, 1], return_counts=True)
    rim = np.concatenate([side[times == 1] // count, side[times == 1] % count])
    on_rim = np.zeros(len(inside), dtype=bool)
    on_rim[node_of[rim][node_of[rim] >= 0]] = True
    return Graph(
        mesh.points[seeds[inside]],
        seeds[inside],
        links[inside][:, inside].tocsr(),
        share[inside],
        node_of,
        on_rim,
    )


@dataclass(frozen=True)
class Tip:
    """A place that is farther from the root than everything around it."""

    node: int
    height: float
    saddle: int
    """The node where its part joins a part with a higher tip; itself for the highest tip."""
    drop: float
    """How far below the tip that node lies: the length of what sticks out."""
    parent: int
    """The index of the tip it joins, -1 for the highest."""


def tips(graph: Graph, height: Values, least: float) -> list[Tip]:
    """The tips of `height` that stand out by `least` or more, the highest first."""
    order = np.argsort(-height, kind="stable")
    rank = np.empty(len(order), dtype=np.int64)
    rank[order] = np.arange(len(order))
    starts, near = graph.links.indptr, graph.links.indices
    owner = np.arange(len(order))
    peak = np.arange(len(order))
    found: list[tuple[int, int, int]] = []

    def root(node: int) -> int:
        top = node
        while owner[top] != top:
            top = owner[top]
        while owner[node] != top:
            owner[node], node = top, owner[node]
        return top

    for node in order.tolist():
        for other in near[starts[node] : starts[node + 1]].tolist():
            if rank[other] > rank[node]:
                continue
            a, b = root(node), root(other)
            if a == b:
                continue
            low, high = (a, b) if rank[peak[a]] > rank[peak[b]] else (b, a)
            if peak[low] != node:
                found.append((int(peak[low]), node, int(peak[high])))
            owner[low] = high

    top = int(order[0])
    rows = [(top, top, -1)] + [row for row in found if height[row[0]] - height[row[1]] >= least]
    rows.sort(key=lambda row: -height[row[0]])
    index = {row[0]: k for k, row in enumerate(rows)}
    lost = {row[0]: row[2] for row in found}
    out = []
    for node, saddle, into in rows:
        while into >= 0 and into not in index:
            into = lost[into]
        drop = float(height[node] - height[saddle]) if into >= 0 else float(height[node])
        out.append(Tip(node, float(height[node]), saddle, drop, index.get(into, -1)))
    return out


@dataclass(frozen=True)
class Bands:
    """A limb cut across into bands of one width, counted from its tip."""

    step: float
    along: Values
    """How far every node of the limb is from the level of its tip, infinite outside the limb."""
    middles: Points
    girth: Values
    """The surface of each band by its width: about the length of the cut around the limb."""
    wide: float
    """Half the width in which the nodes of a band are looked for: a coarse mesh has rows of
    vertices farther apart than the bands."""

    def nodes(self, band: int) -> Index:
        """The nodes about this band, the nearest one when none lies in it."""
        off = np.abs(self.along - (band + 0.5) * self.step)
        found = np.flatnonzero(off <= self.wide)
        return found if len(found) else np.array([int(np.argmin(off))])

    def before(self, band: int) -> Index:
        """The nodes between the tip and this band."""
        return np.flatnonzero(self.along < band * self.step)


def bands(graph: Graph, along: Values, reach: float, count: int = BANDS) -> Bands:
    """The bands of a limb out to `reach` from its tip; `along` is infinite outside the limb.

    The surface of a node is spread along its ways to the neighbours, so a band between two rows
    of a coarse mesh still has its share.
    """
    step = reach / count
    first, second = graph.links.nonzero()
    one = (first < second) & np.isfinite(along[first]) & np.isfinite(along[second])
    first, second = first[one], second[one]
    ways = np.diff(graph.links.indptr)
    share = graph.area / np.maximum(ways, 1)
    weight = share[first] + share[second]
    low = np.minimum(along[first], along[second]) / step
    high = np.maximum(along[first], along[second]) / step
    near = low < count
    first, second, weight = first[near], second[near], weight[near]
    low, high = low[near], high[near]

    edges = np.arange(count + 1)[:, None]
    passed = np.clip((edges - low) / np.maximum(high - low, 1e-9), 0.0, 1.0)
    part = np.diff(passed, axis=0) * weight
    area = part.sum(axis=1)
    at = 0.5 * (graph.points[first] + graph.points[second])
    middles = (part @ at) / np.maximum(area, 1e-30)[:, None]

    long = float(np.median(graph.links.data))
    wide = max(0.5 * step, 0.75 * long)
    soft = max(long / step, 1.0)
    offsets = np.arange(-int(3 * soft), int(3 * soft) + 1)
    bell = np.exp(-0.5 * (offsets / soft) ** 2)
    padded = np.pad(area, len(bell) // 2, mode="edge")
    girth = np.convolve(padded, bell / bell.sum(), mode="valid") / step
    return Bands(step, along, middles, girth, wide)


def above(graph: Graph, height: Values, tip: int, level: float) -> Mask:
    """The nodes joined to `tip` through nodes that are all higher than `level`."""
    high = np.flatnonzero(height > level)
    _, piece = connected_components(graph.links[high][:, high], directed=False)
    out = np.zeros(len(height), dtype=bool)
    out[high[piece == piece[np.searchsorted(high, tip)]]] = True
    return out


def apex(graph: Graph, tip: int, reach: float) -> int:
    """The node where what ends in `tip` points to: the farthest one along the line from the ring
    `reach` behind the tip to the cap within `reach` of it. The farthest place along the skin lies
    on the outside of a bent finger; this one stays on its end. The cap around a tip that is off
    the end is askew, so it is cut again around what was found."""
    for _ in range(APEX_TURNS):
        away = graph.away(tip)
        cap = np.flatnonzero(away < reach)
        ring = np.flatnonzero((away >= reach) & (away < 2 * reach))
        if not len(ring):
            return tip
        middles = [
            graph.area[part] @ graph.points[part] / graph.area[part].sum() for part in (cap, ring)
        ]
        found = int(cap[np.argmax(graph.points[cap] @ (middles[0] - middles[1]))])
        if found == tip:
            break
        tip = found
    return tip


def piece_of(mesh: Mesh, inside: Mask) -> tuple[Mesh, Index]:
    """The triangles whose corners are all `inside`, as a mesh, and the vertex each of its own
    came from."""
    kept = mesh.triangles[inside[mesh.triangles].all(axis=1)]
    vertices = np.unique(kept)
    place = np.full(len(mesh.points), -1, dtype=np.int64)
    place[vertices] = np.arange(len(vertices))
    return Mesh(mesh.points[vertices], place[kept]), vertices
