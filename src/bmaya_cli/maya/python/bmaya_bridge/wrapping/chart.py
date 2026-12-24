"""Lay a part of the base over new volume evenly: a belly, a chest, a hump.

Closest points fail there: the base's vertices stop at the foot of the volume and leave its
top bare. Here the part of the base and the matching piece of the target are both flattened
onto one disc, their borders on the circle. Every vertex moves inside the disc only, so it can
neither leave the surface nor pass its neighbours. In the disc each vertex sits in the weighted
middle of its neighbours (Tutte 1963, Floater 2003), and the pull of an edge grows with how
much the surface stretches it, so the mesh spreads to where the skin has grown most.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.cutting import CutError, border_loops, cut_out, euler, split_fans
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    adjacency,
    edges,
    face_areas,
    vertex_normals,
)
from bmaya_bridge.wrapping.parts import ChartError, Part
from bmaya_bridge.wrapping.surface import Hits, Surface

POWER = 4.0
"""How the pull of an edge grows with its stretch: at 2 the top of a volume thins out, above it
the whole part shares the stretch."""
BEND = 2.0
"""A full turn of the surface under an edge pulls like this many base edges of length. Without
it faces cut the corner of a crease and leave the crease bare."""
DAMPING = 0.25
"""The share of the new pull taken in a round; from 0.5 up the mesh swings and never settles."""
ROUNDS = 120
STILL = 1e-2
"""The mesh has settled when no vertex moves farther than this share of an edge in a round."""
LEAD = 20
"""Rounds over which the points are led to their places, so the skin around them follows."""
LEAST_PULL = 0.02
"""The least pull of an edge, against 1 for a square's side: diagonals of quads carry none."""
EDGE_OFF = 0.01
"""How far, in base diagonals, the edge of a part may stand off the target."""
EDGE_SHARE = 0.1
"""The share of border vertices that may stand off farther, like one deep in an armpit."""
POINT_OFF = 0.01
"""How far, in base diagonals, a point's place may stand off the target."""
HOLE = 0.25
"""A hole in the target is bridged when it is shorter around than this share of the part's edge."""
WALK = 200
FACING = 0.3
CANDIDATES = (50, 500, 5000)
"""How many of the nearest triangles are tried for one that faces the same way, step by step."""

WIDEN = "Widen --region until its edge runs where base and target are the same."


@dataclass(frozen=True)
class Pins:
    """Spots of a part, as corner vertices and weights, and where on the target each belongs."""

    corners: Index
    weights: NDArray[np.float64]
    targets: Points


class Ground:
    """The target, prepared once for all the parts laid on it."""

    def __init__(self, surface: Surface) -> None:
        self.surface = surface
        self.triangles, source = split_fans(surface.mesh.triangles)
        self.points = surface.mesh.points[source]
        links = np.concatenate([self.triangles[:, [0, 1]], self.triangles[:, [1, 2]]])
        size = len(self.points)
        graph = sp.coo_matrix((np.ones(len(links)), (links[:, 0], links[:, 1])), (size, size))
        _, label = connected_components(graph, directed=False)
        self.shell = label[self.triangles[:, 0]]

    def under(self, points: Points, normals: Points) -> Hits:
        """The closest points that face the same way, all on the shell most of them lie on."""
        hits = _facing_hits(self.surface, points, normals)
        near = np.isfinite(hits.distances)
        if not near.any():
            return hits
        shell = np.bincount(self.shell[hits.triangles[near]]).argmax()
        if (self.shell[hits.triangles[near]] == shell).all():
            return hits
        own = np.flatnonzero(self.shell == shell)
        alone = Surface(Mesh(self.surface.mesh.points, self.surface.mesh.triangles[own]))
        hits = _facing_hits(alone, points, normals)
        return replace(hits, triangles=own[hits.triangles])

    def cut(
        self, loop: Points, triangles: Index, normals: Points, near: NDArray[np.bool_]
    ) -> Piece:
        """The target inside the loop as a disc, small holes bridged."""
        own = np.flatnonzero(self.shell == self.shell[triangles[near][0]])
        slot = np.full(len(self.triangles), -1, dtype=np.int64)
        slot[own] = np.arange(len(own))
        try:
            cut = cut_out(self.points, self.triangles[own], loop, slot[triangles], normals, near)
        except CutError as exc:
            raise ChartError(str(exc), WIDEN) from exc

        points, faces = cut.points, cut.triangles
        around = _loop_length(points[cut.border])
        inner = [hole for hole in border_loops(faces) if not np.isin(hole, cut.border).all()]
        for hole in inner:
            if _loop_length(points[hole]) > HOLE * around:
                raise ChartError(
                    "the target has a large hole inside the part",
                    "Close the hole on the target, or leave it out of --region.",
                )
            middle = len(points)
            points = np.vstack([points, points[hole].mean(axis=0)])
            fan = np.stack([np.roll(hole, -1), hole, np.full(len(hole), middle)], axis=1)
            faces = np.vstack([faces, fan])
        if euler(faces) != 1:
            raise ChartError(
                "inside the part the target is no simple patch of skin: something is grown "
                "together there, like an arm with the belly",
                "Separate it on the target, or name a smaller --region.",
            )
        return Piece(Mesh(points, faces), cut.border, cut.place)


def _facing_hits(surface: Surface, points: Points, normals: Points) -> Hits:
    """The closest points that face the same way, infinitely far where there are none."""
    count = len(points)
    out = Hits(
        np.zeros_like(points),
        np.zeros(count, dtype=np.int64),
        np.full(count, np.inf),
        np.zeros(count, dtype=np.int8),
    )
    for candidates in CANDIDATES:
        todo = np.flatnonzero(np.isinf(out.distances))
        if not len(todo):
            break
        hits = surface.closest(points[todo], candidates, facing=normals[todo], least=FACING)
        out.points[todo], out.triangles[todo] = hits.points, hits.triangles
        out.distances[todo], out.regions[todo] = hits.distances, hits.regions
    return out


@dataclass(frozen=True)
class Piece:
    """The piece of the target that belongs to a part, a disc like the part."""

    mesh: Mesh
    border: Index
    place: NDArray[np.float64]
    """Where each border vertex lies on the part's loop: 3.5 is halfway from vertex 3 to 4."""

    def growth(self, part: Part) -> float:
        return float(face_areas(self.mesh).sum() / face_areas(part.mesh).sum())


def piece_under(part: Part, ground: Ground, unit: float) -> Piece:
    """The piece of the target inside the part's border. `unit` is the base's diagonal."""
    loop = part.loop
    hits = ground.under(part.mesh.points[loop], part.normals[loop])
    off = hits.distances
    near = off <= EDGE_OFF * unit
    if near.mean() < 1 - EDGE_SHARE:
        worst = int(np.argmax(off))
        raise ChartError(_off_text(int(part.source[loop[worst]]), float(off[worst]) / unit), WIDEN)
    return ground.cut(hits.points, hits.triangles, part.normals[loop], near)


def lay(part: Part, piece: Piece, unit: float, feather: float, pins: Pins | None = None) -> Points:
    """The part's vertices spread evenly over its piece of the target.

    The border stays exactly where it is. Where it stands off the target the skin leaves it
    smoothly and lies on the target from `feather` along the surface on.
    """
    rest = part.mesh.points
    turn = _turns(rest[part.loop], unit)
    rim = _on_circle(np.interp(piece.place, np.arange(len(turn)), turn))
    pairs = edges(part.mesh)
    edge = float(np.median(np.linalg.norm(rest[pairs[:, 0]] - rest[pairs[:, 1]], axis=1)))
    flat = _Flat(piece.mesh, _flatten(piece.mesh, piece.border, rim), BEND * edge)

    held = np.concatenate([part.loop, part.still])
    spots = _on_circle(turn[:-1])
    if len(part.still):
        inside, off = flat.under(rest[part.still], part.normals[part.still])
        worst = int(np.argmax(off))
        if off[worst] > EDGE_OFF * unit:
            vertex = int(part.source[part.still[worst]])
            raise ChartError(
                f"vertex {vertex} is held inside the part, but the target is not there",
                "Take it out of --hold, or into --region.",
            )
        spots = np.vstack([spots, inside])
    net = _Net(part.mesh, held, spots, pins)
    goals = None if pins is None else flat.places(pins.targets, POINT_OFF * unit)
    points = _spread(net, flat, goals, STILL * edge)

    off_target = net.even_out(rest[held] - points[held])
    lengths = adjacency(part.mesh, weighted=True)
    away = dijkstra(lengths, directed=False, indices=held, min_only=True)
    t = np.clip(away / max(feather, 1e-9 * unit), 0.0, 1.0)
    points += (1 - t * t * (3 - 2 * t))[:, None] * off_target
    points[held] = rest[held]
    return points


def _spread(net: _Net, flat: _Flat, goals: Points | None, still: float) -> Points:
    """Let the net settle: every round the edges the surface stretches most pull harder."""
    at = net.settle(net.stiffness, None)
    triangles = flat.find(at)
    lifted = flat.lift(at, triangles)
    led = net.spots(at)
    pull = np.log(net.stiffness)
    for done in range(1, ROUNDS + 1):
        length = np.maximum(net.across(lifted), 1e-6 * net.lengths)
        ahead = np.maximum(net.across(at), 1e-12)
        want = np.log(net.stiffness * length / ahead) + (POWER - 2) * np.log(length / net.lengths)
        pull = want if done == 1 else pull + DAMPING * (want - pull)

        goal = None
        if goals is not None:
            goal = led + min(done / LEAD, 1.0) * (goals - led)
        at = net.settle(np.exp(pull - pull.max()), goal)
        triangles = flat.find(at, triangles)
        before, lifted = lifted, flat.lift(at, triangles)
        step = np.linalg.norm(lifted[:, :3] - before[:, :3], axis=1).max()
        if step < still and (goals is None or done >= LEAD):
            break
    return lifted[:, :3]


class _Net:
    """The part's edges as springs in the disc, `held` vertices fixed at their `spots`."""

    def __init__(self, mesh: Mesh, held: Index, spots: Points, pins: Pins | None) -> None:
        count = len(mesh.points)
        pairs, stiffness = _stiffness(mesh)
        self.start = np.concatenate([pairs[:, 0], pairs[:, 1]])
        self.end = np.concatenate([pairs[:, 1], pairs[:, 0]])
        self.stiffness = np.concatenate([stiffness, stiffness])
        self.lengths = self.across(mesh.points)
        self._held, self._fixed = held, spots
        self._free = np.setdiff1d(np.arange(count), held)
        self._spots = sp.csr_matrix((0, count))
        self._pushes = np.zeros((0, count))
        if pins is not None:
            rows = np.repeat(np.arange(len(pins.targets)), pins.corners.shape[1])
            self._spots = sp.csr_matrix(
                (pins.weights.ravel(), (rows, pins.corners.ravel())),
                shape=(len(pins.targets), count),
            )
            self._pushes = _pushes(mesh, held, pins)

    def across(self, points: Points) -> NDArray[np.float64]:
        return np.asarray(np.linalg.norm(points[self.end] - points[self.start], axis=1))

    def spots(self, at: Points) -> Points:
        return np.asarray(self._spots @ at)

    def even_out(self, values: Points) -> Points:
        """Values given at the held vertices, carried smoothly over the whole part."""
        system = self._system(self.stiffness)
        free, held = self._free, self._held
        out = np.empty((len(free) + len(held), values.shape[1]))
        out[held] = values
        out[free] = spla.splu(system[:, free].tocsc()).solve(-(system[:, held] @ values))
        return out

    def settle(self, pull: NDArray[np.float64], goal: Points | None) -> Points:
        """Every vertex in the weighted middle of its neighbours, the spots at their goals."""
        free, held = self._free, self._held
        system = self._system(pull)
        matrix, right = system[:, free], -(system[:, held] @ self._fixed)
        if goal is not None:
            spots = self._spots
            push = sp.csr_matrix(float(np.median(pull)) * self._pushes[:, free].T)
            matrix = sp.bmat([[matrix, push], [spots[:, free], None]])
            right = np.vstack([right, goal - spots[:, held] @ self._fixed])
        solved = spla.splu(sp.csc_matrix(matrix)).solve(np.asarray(right))
        at = np.empty((len(free) + len(held), 2))
        at[held] = self._fixed
        at[free] = solved[: len(free)]
        return at

    def _system(self, pull: NDArray[np.float64]) -> sp.csr_matrix:
        """Per free vertex, its pulls against those of its neighbours."""
        count = len(self._free) + len(self._held)
        links = sp.csr_matrix((pull, (self.start, self.end)), shape=(count, count))
        total = np.asarray(links.sum(axis=1)).ravel()
        return (sp.diags(total) - links).tocsr()[self._free]


class _Flat:
    """The target's piece on the disc: which triangle holds a point, and the surface above it."""

    def __init__(self, mesh: Mesh, at: Points, bend: float) -> None:
        self._mesh = mesh
        self._above = np.hstack([mesh.points, bend * vertex_normals(mesh)])
        faces = mesh.triangles
        self._at = at
        self._first = at[faces[:, 0]]
        sides = np.stack([at[faces[:, 1]] - self._first, at[faces[:, 2]] - self._first], axis=2)
        double = sides[:, 0, 0] * sides[:, 1, 1] - sides[:, 0, 1] * sides[:, 1, 0]
        # a face without area on the target has none here either; no point ever falls into it
        double = np.maximum(double, 1e-30)
        turned = np.stack(
            [sides[:, 1, 1], -sides[:, 0, 1], -sides[:, 1, 0], sides[:, 0, 0]], axis=1
        )
        self._inverse = turned.reshape(-1, 2, 2) / double[:, None, None]

        size = len(mesh.points)
        order = np.arange(len(faces)) + 1
        owner = sp.csr_matrix(
            (np.tile(order, 3), (faces.T.ravel(), np.roll(faces, -1, axis=1).T.ravel())),
            shape=(size, size),
        )
        opposite = [owner[faces[:, (k + 2) % 3], faces[:, (k + 1) % 3]] for k in range(3)]
        self._next = np.stack([np.asarray(row).ravel() for row in opposite], axis=1) - 1
        self._tree = cKDTree(at[faces].mean(axis=1))

    def find(self, at: Points, start: Index | None = None) -> Index:
        """The triangle that holds each point; the nearest one for a point on the rim."""
        found = self._tree.query(at)[1].astype(np.int64) if start is None else start.copy()
        todo = np.arange(len(at))
        for _ in range(WALK):
            shares = self._shares(at[todo], found[todo])
            lowest = shares.argmin(axis=1)
            onward = self._next[found[todo], lowest]
            go = (shares[np.arange(len(todo)), lowest] < -1e-9) & (onward >= 0)
            todo = todo[go]
            if not len(todo):
                return found
            found[todo] = onward[go]
        # a walk may go in circles on long thin triangles
        everywhere = np.arange(len(self._first))
        for i in todo:
            shares = self._shares(np.broadcast_to(at[i], (len(everywhere), 2)), everywhere)
            found[i] = shares.min(axis=1).argmax()
        return found

    def lift(self, at: Points, triangles: Index) -> Points:
        """The surface over the points: the place, then the direction it faces, `bend` long."""
        shares = np.clip(self._shares(at, triangles), 0.0, None)
        shares /= shares.sum(axis=1, keepdims=True)
        corners = self._above[self._mesh.triangles[triangles]]
        return np.asarray(np.einsum("nc,ncd->nd", shares, corners))

    def places(self, targets: Points, most: float) -> Points:
        """Where on the disc the points set by hand belong."""
        spots, off = self._places(self._surface.closest(targets))
        far = int((off > most).sum())
        if far:
            raise ChartError(
                f"{far} of the set points belong outside the part on the target",
                "Widen --region so it holds these points, or set them only inside it.",
            )
        return spots

    def under(self, points: Points, normals: Points) -> tuple[Points, NDArray[np.float64]]:
        """Where on the disc the closest surface facing the same way is, and how far off."""
        return self._places(_facing_hits(self._surface, points, normals))

    def _places(self, hits: Hits) -> tuple[Points, NDArray[np.float64]]:
        corners = self._mesh.triangles[hits.triangles]
        shares = _shares_in(hits.points, self._mesh.points[corners])
        return np.einsum("nc,ncd->nd", shares, self._at[corners]), hits.distances

    @cached_property
    def _surface(self) -> Surface:
        return Surface(self._mesh)

    def _shares(self, at: Points, triangles: Index) -> NDArray[np.float64]:
        two = np.einsum("nij,nj->ni", self._inverse[triangles], at - self._first[triangles])
        return np.column_stack([1.0 - two.sum(axis=1), two])


def _flatten(mesh: Mesh, border: Index, rim: Points) -> Points:
    """The surface on the disc by mean value weights: they are positive, so no face turns over."""
    faces, points = mesh.triangles, mesh.points
    rows, cols, values = [], [], []
    for k in range(3):
        here, after, before = (faces[:, (k + i) % 3] for i in range(3))
        u, v = points[after] - points[here], points[before] - points[here]
        long_u, long_v = np.linalg.norm(u, axis=1), np.linalg.norm(v, axis=1)
        sine = np.linalg.norm(np.cross(u, v), axis=1)
        cosine = np.einsum("ij,ij->i", u, v)
        scale = long_u * long_v
        half = np.clip(sine / np.maximum(scale + cosine, 1e-6 * scale + 1e-300), 1e-6, 1e6)
        rows += [here, here]
        cols += [after, before]
        values += [half / np.maximum(long_u, 1e-300), half / np.maximum(long_v, 1e-300)]
    size = len(points)
    links = sp.csr_matrix(
        (np.concatenate(values), (np.concatenate(rows), np.concatenate(cols))), shape=(size, size)
    )
    middles = sp.diags(1 / np.asarray(links.sum(axis=1)).ravel()) @ links
    free = np.setdiff1d(np.arange(size), border)
    system = (sp.identity(size, format="csr") - middles)[free]
    at = np.empty((size, 2))
    at[border] = rim
    at[free] = spla.splu(system[:, free].tocsc()).solve(-(system[:, border] @ rim))
    return at


def _pushes(mesh: Mesh, held: Index, pins: Pins) -> NDArray[np.float64]:
    """Per pin, how the push that leads it is shared out over the part.

    A push on the pin alone would draw a spike out of the net. This one fades from the pin to
    the held vertices and to the other pins, so the skin around a pin comes along with it.
    """
    lengths = adjacency(mesh, weighted=True)
    fixed = dijkstra(lengths, directed=False, indices=held, min_only=True)
    spots = [ids[weights > 0] for ids, weights in zip(pins.corners, pins.weights, strict=True)]
    away = np.stack(
        [dijkstra(lengths, directed=False, indices=ids, min_only=True) for ids in spots]
    )
    area = np.bincount(mesh.triangles.ravel(), np.repeat(face_areas(mesh) / 3, 3), len(mesh.points))
    out = np.empty_like(away)
    for k in range(len(away)):
        others = np.vstack([fixed, np.delete(away, k, axis=0)]).min(axis=0)
        t = others / np.maximum(others + away[k], 1e-300)
        out[k] = t * t * (3 - 2 * t) * area
        out[k] /= out[k].max()
    return out


def _stiffness(mesh: Mesh) -> tuple[Index, NDArray[np.float64]]:
    """Each edge of the part and how hard it pulls unstretched: 1 for the side of a square."""
    faces, points = mesh.triangles, mesh.points
    pairs = edges(mesh)
    size = len(points)
    pull = np.zeros(len(pairs))
    order = pairs[:, 0] * size + pairs[:, 1]
    for k in range(3):
        a, b, c = (faces[:, (k + i) % 3] for i in range(3))
        u, v = points[a] - points[c], points[b] - points[c]
        sine = np.linalg.norm(np.cross(u, v), axis=1)
        cotangent = np.einsum("ij,ij->i", u, v) / np.maximum(sine, 1e-300)
        edge = np.searchsorted(order, np.minimum(a, b) * size + np.maximum(a, b))
        np.add.at(pull, edge, 0.5 * np.clip(cotangent, -10.0, 10.0))
    return pairs, np.maximum(pull, LEAST_PULL)


def _shares_in(points: Points, corners: Points) -> NDArray[np.float64]:
    """Barycentric weights of points in the planes of their triangles."""
    u, v = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    p = points - corners[:, 0]
    uu, uv, vv = (np.einsum("ij,ij->i", *pair) for pair in ((u, u), (u, v), (v, v)))
    pu, pv = np.einsum("ij,ij->i", p, u), np.einsum("ij,ij->i", p, v)
    size = np.maximum(uu * vv - uv * uv, 1e-300)
    b, c = (vv * pu - uv * pv) / size, (uu * pv - uv * pu) / size
    return np.column_stack([1.0 - b - c, b, c])


def _turns(border: Points, unit: float) -> NDArray[np.float64]:
    """The angle of each border vertex on the circle, and the full turn at the end.

    A border that follows a grid goes in steps, longer than the line it stands for by an amount
    that hangs on how the quads there are split. So the lengths are taken between the middles of
    neighbouring steps.
    """
    smooth = (np.roll(border, 1, axis=0) + 2 * border + np.roll(border, -1, axis=0)) / 4
    steps = np.linalg.norm(np.roll(smooth, -1, axis=0) - smooth, axis=1)
    length = np.concatenate([[0.0], np.cumsum(np.maximum(steps, 1e-9 * unit))])
    return length * 2 * np.pi / length[-1]


def _on_circle(turn: NDArray[np.float64]) -> Points:
    return np.column_stack([np.cos(turn), np.sin(turn)])


def _loop_length(points: Points) -> float:
    return float(np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1).sum())


def _off_text(vertex: int, off: float) -> str:
    if np.isinf(off):
        return (
            f"there is no target under the edge of the part, at vertex {vertex}, that faces the "
            "same way"
        )
    return (
        "the edge of the part does not lie on the target: at vertex "
        f"{vertex} it is off by {100 * off:.1f}% of the base's size"
    )
