"""Cut a piece out of a target surface along a closed loop.

The loop comes from the border of a piece of the base. It becomes edges of the target: a
vertex goes in at every loop point, and the edges between them are split where the straight
way from one loop point to the next crosses them. The surface itself does not change.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from copy import copy
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Faces, Index, Points
from bmaya_bridge.wrapping.surface import closest_on_triangles

ON_CORNER = 1e-4
"""A loop point or a crossing this near an existing vertex or edge, as a share, falls on it."""
LEFT_OUT = 1 / 3
"""The share of loop points that may be left out before the loop counts as folded."""
AROUND = 2.0
"""Triangles this many loop steps around the loop can be split by it."""
STEPS = 4000

Vector = tuple[float, float, float]


class CutError(Exception):
    """The loop cannot be followed on the target."""


class _Crossed(CutError):
    """The loop runs into itself; without the points `between` it does not."""

    def __init__(self, between: list[int]) -> None:
        super().__init__("the edge of the part folds over itself on the target")
        self.between = between


class _Wall(CutError):
    """A new edge would cross the loop where its step `step` already runs."""

    def __init__(self, step: int) -> None:
        super().__init__("the loop crosses itself")
        self.step = step


@dataclass(frozen=True)
class Cut:
    """The piece of the target inside the loop."""

    points: Points
    triangles: Faces
    border: Index
    """Its border vertices in the loop's order."""
    place: NDArray[np.float64]
    """Where each border vertex lies on the loop: 3.5 is halfway from loop point 3 to 4."""
    left_out: int
    """Loop points left out because the loop would have crossed itself."""


def split_fans(triangles: Faces) -> tuple[Faces, Index]:
    """The triangles over their own vertices, and the source vertex of each.

    A vertex where two parts of a surface only touch becomes two, and so do both ends of an
    edge that more than two triangles share, so every border is a set of simple loops.
    """
    count = len(triangles)
    start = triangles.ravel()
    end = np.roll(triangles, -1, axis=1).ravel()
    size = int(triangles.max()) + 1
    forward = start * size + end
    backward = end * size + start
    order = np.argsort(forward)
    ordered = forward[order]
    at = np.clip(np.searchsorted(ordered, backward), 0, len(ordered) - 1)
    met = ordered[at] == backward
    _, inverse, uses = np.unique(forward, return_inverse=True, return_counts=True)
    single = uses[inverse.ravel()] == 1
    partner = order[at]
    met &= single & single[partner]

    here = np.flatnonzero(met)
    there = partner[here]
    corner = np.arange(3 * count).reshape(count, 3)
    following = np.roll(corner, -1, axis=1).ravel()
    rows = np.concatenate([here, following[here]])
    cols = np.concatenate([following[there], there])
    graph = sp.coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(3 * count, 3 * count))
    total, label = connected_components(graph, directed=False)
    source = np.empty(total, dtype=np.int64)
    source[label] = start
    return label.reshape(count, 3).astype(np.int64), source


def border_loops(triangles: Faces) -> list[Index]:
    """The closed borders of a surface, the triangles on the left. Needs split fans."""
    start = triangles.ravel()
    end = np.roll(triangles, -1, axis=1).ravel()
    size = int(triangles.max()) + 1
    lone = ~np.isin(start * size + end, end * size + start)
    after = dict(zip(start[lone].tolist(), end[lone].tolist(), strict=True))
    loops = []
    while after:
        first, at = after.popitem()
        loop = [first]
        while at != first:
            loop.append(at)
            at = after.pop(at)
        loops.append(np.array(loop, dtype=np.int64))
    return loops


def euler(triangles: Faces) -> int:
    """Vertices minus edges plus faces; 1 for a disc."""
    used = np.unique(triangles)
    pairs = np.sort(
        np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1
    )
    return len(used) - len(np.unique(pairs, axis=0)) + len(triangles)


def cut_out(
    points: Points,
    triangles: Faces,
    loop: Points,
    loop_triangles: Index,
    normals: Points,
    usable: NDArray[np.bool_],
) -> Cut:
    """The part of a surface left of the closed `loop`, whose points lie on `loop_triangles`.

    Only the `usable` loop points lie on the surface, the others are passed by.
    `normals` are the directions the surface faces along the loop. A loop laid over from
    another mesh may cross itself in small knots; the points of a knot are left out.
    The surface needs split fans.
    """
    keep = np.flatnonzero(usable).tolist()
    line = loop[keep]
    step = np.linalg.norm(line - np.roll(line, -1, axis=0), axis=1).max()
    corners = points[triangles]
    size = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2).max(axis=1)
    away, _ = cKDTree(line).query(corners.mean(axis=1))
    near = away <= AROUND * step + size
    near[loop_triangles[keep]] = True
    inner = np.flatnonzero(near)
    slot = np.full(len(triangles), -1, dtype=np.int64)
    slot[inner] = np.arange(len(inner))

    whole_sheet = _Sheet(points, triangles[inner])
    while True:
        sheet = whole_sheet.copy()
        try:
            border, place = _follow(sheet, loop, slot[loop_triangles], normals, keep)
            break
        except _Crossed as exc:
            keep = [i for i in keep if i not in exc.between]
            if len(loop) - len(keep) > LEFT_OUT * len(loop):
                raise CutError(str(exc)) from exc

    new_points = np.array(sheet.points)
    whole = np.concatenate([triangles[~near], np.array(list(sheet.triangles.values()))])
    piece = _left_of(whole, border)
    used, local = np.unique(piece, return_inverse=True)
    remap = np.full(len(new_points), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return Cut(
        new_points[used],
        local.reshape(-1, 3),
        remap[border],
        np.array(place) % len(loop),
        len(loop) - len(keep),
    )


def _follow(
    sheet: _Sheet, loop: Points, loop_triangles: Index, normals: Points, keep: list[int]
) -> tuple[list[int], list[float]]:
    """Cut the loop into the sheet; the loop's vertices and their place on it."""
    ids: list[int] = []
    for i in keep:
        new = sheet.insert(_vector(loop[i]), int(loop_triangles[i]))
        if new in ids:
            raise _Crossed([i])
        ids.append(new)

    border: list[int] = []
    place: list[float] = []
    taken = set(ids)
    count, total = len(ids), len(loop)
    for k in range(count):
        after = (k + 1) % count
        facing = _vector(normals[keep[k]] + normals[keep[after]])
        try:
            chain = [ids[k], *sheet.join(ids[k], ids[after], facing, taken)]
        except _Wall as exc:
            inner = [keep[j] for j in range(exc.step + 1, k + 1)]
            outer = [keep[j % count] for j in range(k + 1, exc.step + count + 1)]
            raise _Crossed(min(inner, outer, key=len)) from exc
        except CutError as exc:
            raise _Crossed([keep[after]]) from exc
        taken.update(chain)
        sheet.walls.update(dict.fromkeys(pairwise(chain), k))

        lengths = [0.0]
        for a, b in pairwise(chain):
            lengths.append(lengths[-1] + _length(_minus(sheet.points[b], sheet.points[a])))
        first = keep[k]
        last = keep[after] + (total if after == 0 else 0)
        border.extend(chain[:-1])
        place.extend(first + (last - first) * s / lengths[-1] for s in lengths[:-1])
    return border, place


def _left_of(triangles: Faces, border: list[int]) -> Faces:
    """The triangles reached from the left side of the border without crossing it."""
    size = int(triangles.max()) + 1
    start = triangles.ravel()
    end = np.roll(triangles, -1, axis=1).ravel()
    forward = start * size + end
    backward = end * size + start
    line = np.array(border, dtype=np.int64)
    ahead = np.roll(line, -1)
    left = line * size + ahead
    right = ahead * size + line
    walled = np.isin(forward, left) | np.isin(forward, right)

    order = np.argsort(forward)
    at = np.clip(np.searchsorted(forward[order], backward), 0, len(order) - 1)
    met = (forward[order][at] == backward) & ~walled
    owner = np.repeat(np.arange(len(triangles)), 3)
    graph = sp.coo_matrix(
        (np.ones(int(met.sum())), (owner[met], owner[order[at[met]]])),
        shape=(len(triangles), len(triangles)),
    )
    _, label = connected_components(graph, directed=False)
    inside = np.unique(label[owner[np.isin(forward, left)]])
    outside = np.unique(label[owner[np.isin(forward, right)]])
    if np.intersect1d(inside, outside).size:
        raise CutError("the target is one sheet on both sides of the edge of the part")
    return np.asarray(triangles[np.isin(label, inside)])


class _Sheet:
    """Triangles that can take new vertices on their faces and edges."""

    def __init__(self, points: Points, triangles: Faces) -> None:
        self.points: list[Vector] = [(p[0], p[1], p[2]) for p in points.tolist()]
        self.triangles: dict[int, tuple[int, int, int]] = {}
        self.walls: dict[tuple[int, int], int] = {}
        """Edges of the loop so far and the step of the loop they belong to."""
        self._left_of: dict[tuple[int, int], int] = {}
        self._around: dict[int, set[int]] = {}
        self._pieces: dict[int, list[int]] = {}
        self._next = 0
        for a, b, c in triangles.tolist():
            self._add(a, b, c)

    def copy(self) -> _Sheet:
        """A sheet of its own, made before anything was cut into this one."""
        other = copy(self)
        other.points = self.points.copy()
        other.triangles = self.triangles.copy()
        other.walls = {}
        other._left_of = self._left_of.copy()
        other._around = {vertex: keys.copy() for vertex, keys in self._around.items()}
        other._pieces = {}
        return other

    def _add(self, a: int, b: int, c: int) -> int:
        key = self._next
        self._next += 1
        for side in ((a, b), (b, c), (c, a)):
            assert side not in self._left_of, "the target's fans are not split"
            self._left_of[side] = key
        self.triangles[key] = (a, b, c)
        for v in (a, b, c):
            self._around.setdefault(v, set()).add(key)
        return key

    def _drop(self, key: int) -> tuple[int, int, int]:
        a, b, c = self.triangles.pop(key)
        for side in ((a, b), (b, c), (c, a)):
            del self._left_of[side]
        for v in (a, b, c):
            self._around[v].discard(key)
        return a, b, c

    def _split_edge(self, a: int, b: int, at: Vector) -> int:
        step = self.walls.get((a, b), self.walls.get((b, a)))
        if step is not None:
            raise _Wall(step)
        new = len(self.points)
        self.points.append(at)
        for u, v in ((a, b), (b, a)):
            key = self._left_of.get((u, v))
            if key is None:
                continue
            c = next(w for w in self._drop(key) if w not in (u, v))
            self._pieces[key] = [self._add(u, new, c), self._add(new, v, c)]
        return new

    def _split_face(self, key: int, at: Vector) -> int:
        a, b, c = self._drop(key)
        new = len(self.points)
        self.points.append(at)
        self._pieces[key] = [self._add(a, b, new), self._add(b, c, new), self._add(c, a, new)]
        return new

    def _now(self, key: int) -> Iterable[int]:
        """The triangles an original triangle has been split into."""
        todo = [key]
        while todo:
            one = todo.pop()
            if one in self.triangles:
                yield one
            else:
                todo.extend(self._pieces[one])

    def insert(self, at: Vector, triangle: int) -> int:
        """A vertex at a point of an original triangle; an existing one when it is there."""
        keys = list(self._now(triangle))
        corners = np.array([[self.points[v] for v in self.triangles[key]] for key in keys])
        a = corners[:, 0]
        ab, ac = corners[:, 1] - a, corners[:, 2] - a
        found, _ = closest_on_triangles(np.tile(at, (len(keys), 1)), a, ab, ac)
        best = int(np.argmin(np.linalg.norm(found - at, axis=1)))
        ids = self.triangles[keys[best]]
        weights = _weights(at, [self.points[v] for v in ids])

        largest = max(range(3), key=lambda i: weights[i])
        if weights[largest] > 1 - ON_CORNER:
            return ids[largest]
        smallest = min(range(3), key=lambda i: weights[i])
        if weights[smallest] < ON_CORNER:
            return self._split_edge(ids[(smallest + 1) % 3], ids[(smallest + 2) % 3], at)
        return self._split_face(keys[best], at)

    def join(self, a: int, b: int, facing: Vector, taken: set[int]) -> list[int]:
        """Edges from `a` to `b` in the plane through both along `facing`; the vertices after a."""
        path: list[int] = []
        here = a
        goal = self.points[b]
        for _ in range(STEPS):
            if (here, b) in self._left_of or (b, here) in self._left_of:
                return [*path, b]
            at = self.points[here]
            ahead = _minus(goal, at)
            side = _cross(facing, ahead)
            best: tuple[float, int, int, float, Vector] | None = None
            for key in self._around[here]:
                ids = self.triangles[key]
                turn = ids.index(here)
                u, v = ids[(turn + 1) % 3], ids[(turn + 2) % 3]
                pu, pv = self.points[u], self.points[v]
                su, sv = _dot(side, _minus(pu, at)), _dot(side, _minus(pv, at))
                if su == sv or su * sv > 0:
                    continue
                share = su / (su - sv)
                x = _between(pu, pv, share)
                if _dot(_minus(x, at), ahead) <= 0:
                    continue
                left = _length(_minus(goal, x))
                if best is None or left < best[0]:
                    best = (left, u, v, share, x)
            if best is None or best[0] >= _length(ahead):
                raise CutError("the edge of the part cannot be followed on the target")

            _, u, v, share, x = best
            if ON_CORNER <= share <= 1 - ON_CORNER:
                here = self._split_edge(u, v, x)
            else:
                here = u if share < ON_CORNER else v
                if here in taken:
                    raise CutError("the edge of the part touches itself on the target")
            path.append(here)
        raise CutError("the edge of the part cannot be followed on the target")


def _vector(p: Points) -> Vector:
    x, y, z = p.tolist()
    return x, y, z


def _minus(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _between(a: Vector, b: Vector, share: float) -> Vector:
    return (
        a[0] + share * (b[0] - a[0]),
        a[1] + share * (b[1] - a[1]),
        a[2] + share * (b[2] - a[2]),
    )


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _length(a: Vector) -> float:
    return _dot(a, a) ** 0.5


def _weights(p: Vector, corners: Sequence[Vector]) -> tuple[float, float, float]:
    """Barycentric weights of a point in the plane of a triangle."""
    a, b, c = corners
    normal = _cross(_minus(b, a), _minus(c, a))
    area = max(_dot(normal, normal), 1e-300)
    wa = _dot(_cross(_minus(c, b), _minus(p, b)), normal) / area
    wb = _dot(_cross(_minus(a, c), _minus(p, c)), normal) / area
    return wa, wb, 1.0 - wa - wb
