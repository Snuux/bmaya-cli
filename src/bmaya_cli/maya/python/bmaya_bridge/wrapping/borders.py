"""Open borders of the base led onto open borders of the target: a neck cut, a hem, a cuff.

A border of the base that has no counterpart on the target is left alone: a hand cut from its arm
does not look for an edge on a whole body.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment
from scipy.sparse.csgraph import connected_components

from bmaya_bridge.wrapping.corners import corners, matched
from bmaya_bridge.wrapping.evenness import stretch
from bmaya_bridge.wrapping.mesh import Index, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

ALIKE = 2.0
"""Two borders are one and the same when neither is longer than this many times the other."""
NEAR = 0.1
"""And they lie this close to each other on average, against the longer one. The right pairs of the
stand have up to 0.08, a chance hole in a scan had 0.19; a round border moved by half its width
has 0.1."""
NEAR_PAST = 0.25
"""And this close when all of a border lies past the end of the target: a plain sleeve longer than
the cuff it is led to had 0.19."""
SAME_WAY = 0.5
"""And both surfaces end the same way there, as the mean cosine: the right pairs have 0.6 and more.
A plain sleeve near the rolled end of another has -0.5, and turned itself inside out."""
FOLDED = -0.8
"""Cloth ends in a fold where its two sides look this much apart, as the cosine: 143 degrees."""
SQUARE = 0.5
"""Or it ends in a strip of faces, as Extrude leaves it: 60 degrees and more to the side,"""
NARROW = 0.5
"""and narrower than this share of the faces beside it."""
HEM_EDGES = 8
"""A fold shorter than this many edges is a crease, not a hem."""
CRUSHED = 0.5
"""A border was led onto a wrong one when the polygons beside it lost more than half of their short
side: a neck pressed into the opening of a head cut at the jaw had 0.38 left, right pairs 0.64."""
FAR = 1e6

Mask = NDArray[np.bool_]


def rims(surface: Surface) -> list[Index]:
    """The open borders of a mesh, each as its edges (m, 3): both ends and the corner across."""
    triangles = surface.mesh.triangles
    corner = np.stack([np.roll(triangles, -turn, axis=1) for turn in range(3)], axis=2)
    edges = corner[surface.open_edges]
    if not len(edges):
        return []
    n = len(surface.mesh.points)
    graph = sp.coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), (n, n))
    _, label = connected_components(graph, directed=False)
    owner = label[edges[:, 0]]
    return [edges[owner == rim] for rim in np.unique(owner)]


def hems(surface: Surface) -> list[Index]:
    """Where cloth with two sides ends, in a fold or in a narrow strip of faces between them, each
    as its edges like `rims`: on a target that has the outer side only, the cloth ends in an open
    border there. A strip goes all the way round, a crease on a body does not; of its two edges the
    longer one counts, on the outer side."""
    triangles = surface.mesh.triangles
    corner = np.stack([np.roll(triangles, -turn, axis=1) for turn in range(3)], axis=2)
    sides = corner.reshape(-1, 3)
    owner = np.repeat(np.arange(len(triangles)), 3)
    n = len(surface.mesh.points)
    key = np.sort(sides[:, :2], axis=1) @ [n, 1]
    order = np.argsort(key, kind="stable")
    same = key[order][1:] == key[order][:-1]
    first, second = order[:-1][same], order[1:][same]
    turned = np.einsum("ij,ij->i", surface.normals[owner[first]], surface.normals[owner[second]])
    folds = _chains(sides[first[turned < FOLDED]], n)

    square = np.abs(turned) < SQUARE
    side = np.concatenate([first[square], second[square]])
    strip = np.concatenate([second[square], first[square]])
    beyond = sides[strip, 2]
    ends = _narrow(surface, sides[side], beyond) & _backs(surface, owner[side], beyond)
    strips = [one for one in _chains(sides[side[ends]], n) if _closed(one)]
    over = [np.unique(beyond[ends][np.isin(sides[side[ends], 0], one[:, :2])]) for one in strips]
    length = _lengths([surface.mesh.points[one] for one in strips]) if strips else np.empty(0)
    outer = []
    for a, one in enumerate(strips):
        facing = [b for b, other in enumerate(strips) if np.isin(other[:, :2], over[a]).any()]
        if all((length[a], -a) >= (length[b], -b) for b in facing):
            outer.append(one)
    return folds + outer


def _chains(edges: Index, n: int) -> list[Index]:
    """The edges that hang together, without the short ones."""
    if not len(edges):
        return []
    graph = sp.coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), (n, n))
    _, label = connected_components(graph, directed=False)
    chain = label[edges[:, 0]]
    long = [edges[chain == name] for name in np.unique(chain)]
    return [fold for fold in long if len(fold) >= HEM_EDGES]


def _closed(edges: Index) -> bool:
    """Whether the edges lead back to where they start."""
    _, count = np.unique(edges[:, :2], return_counts=True)
    return bool((count > 1).all())


def _narrow(surface: Surface, edges: Index, beyond: Index) -> Mask:
    """Whether the corner `beyond` each edge is much nearer to it than the corner on its side."""
    points = surface.mesh.points
    along = points[edges[:, 1]] - points[edges[:, 0]]
    across = np.cross(along, points[beyond] - points[edges[:, 0]])
    beside = np.cross(along, points[edges[:, 2]] - points[edges[:, 0]])
    return np.asarray(
        np.linalg.norm(across, axis=1) < NARROW * np.linalg.norm(beside, axis=1), dtype=bool
    )


def _backs(surface: Surface, faces: Index, corners: Index) -> Mask:
    """Whether a face at each of these corners looks away from the face of its row."""
    triangles = surface.mesh.triangles
    order = np.argsort(triangles.ravel(), kind="stable")
    counts = np.bincount(triangles.ravel(), minlength=len(surface.mesh.points))
    starts = np.cumsum(counts) - counts
    many = counts[corners]
    row = np.repeat(np.arange(len(corners)), many)
    step = np.arange(many.sum()) - np.repeat(np.cumsum(many) - many, many)
    around = order[starts[corners][row] + step] // 3
    away = np.einsum("ij,ij->i", surface.normals[around], surface.normals[faces[row]]) < FOLDED
    out = np.zeros(len(corners), dtype=bool)
    out[row[away]] = True
    return out


@dataclass(frozen=True)
class Led:
    """Border vertices of the base, their places on the target's borders and its direction there,
    0 at a corner."""

    vertices: Index
    places: Points
    along: Points


class Borders:
    """`mine` are the borders of the base that may move, as edges of the solved part. With
    `same_part` the target is this very part and nothing else, so its borders are the base's however
    far away they are: the end of a lock twice as long. The `refused` of `mine` have no pair."""

    def __init__(
        self,
        mine: list[Index],
        target: Surface,
        same_part: bool = False,
        refused: frozenset[int] = frozenset(),
    ) -> None:
        self._mine = mine
        self.refused = refused
        self._whole = same_part
        self._target = target
        self._near = np.inf if same_part else NEAR
        self._far: set[int] = set()
        self._corners = [*rims(target), *hems(target)] if mine else []
        self._theirs = [target.mesh.points[rim] for rim in self._corners]
        self._their_turns = (
            [] if same_part else [corners(rim[:, :2], target.mesh.points) for rim in self._corners]
        )
        self._pairs: list[tuple[int, int]] = []
        self._turns: list[tuple[Index, Points]] = []

    @property
    def far(self) -> bool:
        """Whether a border of the base goes to its pair from well past the end of the target."""
        return len(self._far) > 0

    def pair(self, x: Points) -> bool:
        """Settle which border goes to which, one to one, by where they lie now.

        Once before the solve and once when the big proportions stand. Asked at every step, a
        face opening found a chance hole of a scan and followed it.
        """
        before = self._pairs
        open_ = [a for a in range(len(self._mine)) if a not in self.refused]
        found = pairs([x[self._mine[a]] for a in open_], self._theirs, self._near)
        self._pairs = [(open_[a], b) for a, b in found]
        reached = [] if self._whole else self._reached(x, open_)
        self._pairs += reached
        self._far = {a for a, _ in (self._pairs if self._whole else reached)}
        self._turns = (
            []
            if self._whole
            else [
                matched(corners(self._mine[a][:, :2], x), self._their_turns[b])
                for a, b in self._pairs
            ]
        )
        return self._pairs != before

    def _reached(self, x: Points, open_: list[int]) -> list[tuple[int, int]]:
        """The pairs of the borders left over that lie past the end of the target."""
        mine = [a for a in open_ if a not in {a for a, _ in self._pairs}]
        theirs = [b for b in range(len(self._theirs)) if b not in {b for _, b in self._pairs}]
        found = []
        for a, b in pairs(
            [x[self._mine[a]] for a in mine], [self._theirs[b] for b in theirs], NEAR_PAST
        ):
            hits = self._target.closest(x[np.unique(self._mine[mine[a]][:, :2])])
            corners = self._target.mesh.triangles[hits.triangles]
            at_end = np.isin(corners, self._corners[theirs[b]][:, :2]).any(axis=1)
            if (at_end & self._target.on_open_border(hits)).all():
                found.append((mine[a], theirs[b]))
        return found

    def crushed(self, net: Net, x: Points) -> frozenset[int]:
        """The borders that have a pair, and the polygons beside them pressed flat against it.
        Never those of the very same part: a lock three times as long is drawn thin there."""
        if self._whole:
            return frozenset()
        most, least, known = stretch(net.points, x, net.counts, net.indices)
        left = least / np.median(np.sqrt(most * least)[known])
        starts = np.cumsum(net.counts) - net.counts
        found = set()
        for a, _ in self._pairs:
            on_rim = np.isin(net.indices, self._mine[a][:, :2])
            beside = np.logical_or.reduceat(on_rim, starts) & known
            if beside.any() and np.median(left[beside]) < CRUSHED:
                found.add(a)
        return frozenset(found)

    def led(self) -> Index:
        """The vertices of the borders that have a counterpart."""
        ids = [self._mine[a][:, :2] for a, _ in self._pairs]
        return np.unique(np.concatenate([np.empty((0, 2), dtype=np.int64), *ids]))

    def unpaired(self) -> Index:
        """The vertices of the borders where the target goes on."""
        paired = {a for a, _ in self._pairs}
        alone = [rim[:, :2] for a, rim in enumerate(self._mine) if a not in paired]
        return np.unique(np.concatenate([np.empty((0, 2), dtype=np.int64), *alone]))

    def find(self, x: Points) -> Led:
        """The border vertices of the base that have a border of the target to go to."""
        ids_of = [np.unique(self._mine[a][:, :2]) for a, _ in self._pairs]
        seen = []
        for (a, b), ids in zip(self._pairs, ids_of):  # noqa: B905
            from_ = x[ids]
            if a in self._far:
                # from far away the closest place of every vertex is one and the same corner, and
                # the border would shut: each looks from where it is once its border is put over
                # the other
                mine, theirs = x[self._mine[a]], self._theirs[b]
                grown = _lengths([theirs])[0] / max(_lengths([mine])[0], 1e-30)
                from_ = _middle(theirs) + grown * (from_ - _middle(mine))
            seen.append(from_)
        led = self._lead(x, ids_of, seen)
        for vertices, places in self._turns:
            order = np.argsort(led.vertices)
            at = order[np.searchsorted(led.vertices, vertices, sorter=order)]
            led.places[at], led.along[at] = places, 0.0
        return led

    def off(self, x: Points) -> tuple[Index, NDArray[np.float64]]:
        """The vertices of the paired borders and how far each is from the border it belongs to."""
        led = self.find(x)
        return led.vertices, np.linalg.norm(led.places - x[led.vertices], axis=1)

    def past(self, x: Points, beside: Index, corners: Index) -> Led:
        """The vertices out of `beside` past a border where the base ends too: nothing of it
        belongs there. `corners` are of the target's triangle next to each."""
        ends = [np.unique(self._corners[b][:, :2]) for _, b in self._pairs]
        ids_of = [beside[np.isin(corners, end).any(axis=1)] for end in ends]
        return self._lead(x, ids_of, [x[ids] for ids in ids_of])

    def _lead(self, x: Points, ids_of: list[Index], seen: list[Points]) -> Led:
        vertices, places = [np.zeros(0, dtype=np.int64)], [np.zeros((0, 3))]
        along = [np.zeros((0, 3))]
        for (_, b), ids, from_ in zip(self._pairs, ids_of, seen):  # noqa: B905
            rim = self._theirs[b]
            place, edge = _closest(from_, rim)
            vertices.append(ids)
            places.append(place)
            along.append(_unit(rim[edge, 1] - rim[edge, 0]))
        return Led(np.concatenate(vertices), np.concatenate(places), np.concatenate(along))


def partly_moved(borders: list[Index], points: Points, lies: Mask, target: Surface) -> list[Index]:
    """The borders of the base of a morph that hang on what `lies` on the target and moved with
    the rest onto a border there: an eyelid that shut."""
    hanging = [rim for rim in borders if lies[rim[:, :2]].any()]
    if not hanging:
        return []
    theirs = [target.mesh.points[rim] for rim in rims(target)]
    out = []
    for a, b in pairs([points[rim] for rim in hanging], theirs):
        rim = points[hanging[a]]
        places, _ = _closest(rim[:, 0], theirs[b])
        away = np.linalg.norm(places - rim[:, 0], axis=1)
        edge = _lengths([rim])[0] / len(rim)
        if away.max() > edge:
            out.append(hanging[a])
    return out


def pairs(mine: list[Points], theirs: list[Points], near: float = NEAR) -> list[tuple[int, int]]:
    """Which border of `mine` is which of `theirs`, each given as the places of its edges."""
    if not mine or not theirs:
        return []
    long, their_long = _lengths(mine), _lengths(theirs)
    longer = np.maximum(long[:, None], their_long)
    cost = np.full(longer.shape, FAR)
    for a, b in np.argwhere(longer <= ALIKE * np.minimum(long[:, None], their_long)):
        there, edge = _closest(mine[a][:, 0], theirs[b])
        back, _ = _closest(theirs[b][:, 0], mine[a])
        off = np.linalg.norm(there - mine[a][:, 0], axis=1).mean()
        off_back = np.linalg.norm(back - theirs[b][:, 0], axis=1).mean()
        apart = 0.5 * (off + off_back) / longer[a, b]
        same_way = np.einsum("ij,ij->i", _off(mine[a]), _off(theirs[b])[edge]).mean()
        if apart <= near and same_way >= SAME_WAY:
            cost[a, b] = apart
    rows, columns = linear_sum_assignment(cost)
    found = cost[rows, columns] < FAR
    return [(int(a), int(b)) for a, b in np.stack([rows, columns], axis=1)[found]]


def _lengths(borders: list[Points]) -> NDArray[np.float64]:
    """Of every border, given as the places of its edges (m, 3, 3)."""
    return np.array([np.linalg.norm(rim[:, 1] - rim[:, 0], axis=1).sum() for rim in borders])


def _middle(rim: Points) -> Points:
    """Of a border given as the places of its edges, each edge by its length."""
    long = np.linalg.norm(rim[:, 1] - rim[:, 0], axis=1)
    return np.asarray(long @ (0.5 * (rim[:, 0] + rim[:, 1])) / max(long.sum(), 1e-30))


def _off(rim: Points) -> Points:
    """The direction that leads off the surface at every edge."""
    edge = _unit(rim[:, 1] - rim[:, 0])
    out = rim[:, 0] - rim[:, 2]
    return _unit(out - np.einsum("ij,ij->i", out, edge)[:, None] * edge)


def _unit(vectors: Points) -> Points:
    length = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.asarray(vectors / np.maximum(length, 1e-30))


def _closest(points: Points, rim: Points) -> tuple[Points, Index]:
    """The closest place on the edges (m, 3, 3) to every point, and its edge."""
    start, step = rim[:, 0], rim[:, 1] - rim[:, 0]
    squared = np.maximum(np.einsum("ij,ij->i", step, step), 1e-30)
    share = np.einsum("pmj,mj->pm", points[:, None] - start, step) / squared
    places = start + np.clip(share, 0.0, 1.0)[:, :, None] * step
    best = np.linalg.norm(places - points[:, None], axis=2).argmin(axis=1)
    return places[np.arange(len(points)), best], best
