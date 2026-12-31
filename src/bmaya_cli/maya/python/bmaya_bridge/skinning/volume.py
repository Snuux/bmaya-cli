"""The inside of a mesh as cubes joined by springs: heat and bending travel through it.

Small cubes find out where the inside is. A place many cubes thick is then joined into larger
blocks, so a finger keeps small cubes and a chest does not slow the solve. Two neighbours are
joined only when no skin runs between their centres: an arm that lies against the ribs stays
apart from them even where the gap is thinner than a cube. A piece worn over another one, as
clothes over a body, holds no flesh: the room under it only follows the flesh it is nearest to.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy import ndimage
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Mesh, components, face_normals, vertex_normals, weld

Points = NDArray[np.float64]
Values = NDArray[np.float64]
Index = NDArray[np.int64]
Mask = NDArray[np.bool_]

LONGEST = 400
"""Small cubes along the longest side of the mesh."""
MOST_INSIDE = 1_500_000
MOST_IN_BOX = 24_000_000
BLOCKS = (4, 2)
"""Block sizes in small cubes, largest first."""
WELD_SHARE = 1e-5
OPEN_SHARE = 0.2
"""A piece whose faces point one way by this share of its area is a sheet, not a body."""
VOTES_NEEDED = 4
"""Of the six ways to look out of a cube, how many must say that it is inside."""
COVERED = 0.3
"""A piece with this share of its room taken by others is worn by them: a loose shirt."""
CROSSING = 0.2
"""Pieces of one body reach into each other with more of their skin than this."""
NEAR = 8
REACH = 3.0
"""How many small cubes away from the skin its flesh is looked for."""


class NoInside(ValueError):
    """The mesh holds no space: a flat sheet, or walls too thin to see."""


@dataclass(frozen=True)
class Grid:
    origin: Points
    size: float
    shape: tuple[int, int, int]

    def centre(self, cells: Index) -> Points:
        return self.origin + cells * self.size


@dataclass(frozen=True)
class Hits:
    """Where the lines through the cube centres along one axis meet the skin."""

    axis: int
    line: Index
    """(n, 2) cube numbers on the other two axes, in rising order of axis."""
    before: Index
    """The first cube along the axis whose centre lies behind the hit."""
    triangle: Index


def signed_volume(points: Points, triangles: Index) -> float:
    corners = points[triangles] - points.min(0)
    return float(np.einsum("ni,ni->", corners[:, 0], np.cross(corners[:, 1], corners[:, 2]))) / 6


def facing_out(mesh: Mesh) -> Mesh:
    # a mesh mirrored by a negative scale is inside out in world space
    if signed_volume(mesh.points, mesh.triangles) >= 0:
        return mesh
    return Mesh(mesh.points, mesh.triangles[:, ::-1])


def grid_for(points: Points, triangles: Index, longest: int) -> Grid:
    low, high = points.min(0), points.max(0)
    span = high - low
    volume = abs(signed_volume(points, triangles))
    size = max(
        span.max() / longest,
        (volume / MOST_INSIDE) ** (1 / 3),
        (float(np.prod(span.clip(span.max() / longest))) / MOST_IN_BOX) ** (1 / 3),
    )

    # The largest blocks meet in the middle of the box, so both halves of a body get the same
    # cubes. An odd shift keeps the lines off the vertices of a mesh built on round numbers.
    blocks = np.ceil((span / 2 / size + 2) / BLOCKS[0]).astype(int)
    shape = 2 * BLOCKS[0] * blocks
    origin = (low + high) / 2 - size * (shape / 2 - 0.5 + np.array([0.0037, 0.0071, 0.0053]))
    return Grid(origin, float(size), (int(shape[0]), int(shape[1]), int(shape[2])))


def hits_along(points: Points, triangles: Index, grid: Grid, axis: int) -> Hits:
    a, b = (k for k in range(3) if k != axis)
    place = (points - grid.origin) / grid.size
    corners = place[triangles]
    low = np.ceil(corners.min(1)[:, [a, b]]).astype(np.int64)
    wide = np.floor(corners.max(1)[:, [a, b]]).astype(np.int64) - low + 1
    count = np.where((wide > 0).all(1), wide[:, 0] * wide[:, 1], 0)

    owner = np.repeat(np.arange(len(triangles)), count)
    turn = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
    line = low[owner] + np.stack([turn // wide[owner, 1], turn % wide[owner, 1]], 1)

    # both triangles of an edge ask it the same question, so no line slips between them
    inside = np.zeros(len(owner), bool)
    for k in range(3):
        ends = np.sort(triangles[:, [k, (k + 1) % 3]], axis=1)[owner]
        one, two = place[ends[:, 0]], place[ends[:, 1]]
        spans = (one[:, b] > line[:, 1]) != (two[:, b] > line[:, 1])
        rise = np.where(spans, two[:, b] - one[:, b], 1.0)
        at = one[:, a] + (line[:, 1] - one[:, b]) / rise * (two[:, a] - one[:, a])
        inside ^= spans & (line[:, 0] < at)
    owner, line = owner[inside], line[inside]

    first = corners[owner, 0]
    normal = np.cross(corners[owner, 1] - first, corners[owner, 2] - first)
    slope = normal[:, a] * (line[:, 0] - first[:, a]) + normal[:, b] * (line[:, 1] - first[:, b])
    facing = np.where(normal[:, axis] == 0, 1.0, normal[:, axis])
    along = (first[:, axis] - slope / facing).clip(
        corners[owner, :, axis].min(1), corners[owner, :, axis].max(1)
    )
    return Hits(axis, line, np.ceil(along).astype(np.int64), owner)


def layers(mesh: Mesh) -> tuple[list[Index], list[Index]]:
    """The triangles of each closed piece, and of each open sheet. Sheets may say only together
    what is inside."""
    piece = components(mesh)[mesh.triangles[:, 0]]
    order = np.argsort(piece, kind="stable")
    pieces = np.split(order, np.flatnonzero(np.diff(piece[order])) + 1)

    normals = face_normals(mesh, unit=False)
    closed, sheets = [], []
    for part in pieces:
        area = np.linalg.norm(normals[part], axis=1).sum()
        leans = np.linalg.norm(normals[part].sum(0))
        (sheets if leans > OPEN_SHARE * area else closed).append(part)
    return closed, sheets


@dataclass(frozen=True)
class Room:
    """What one layer of the mesh holds: a window of the grid."""

    window: tuple[slice, slice, slice]
    inside: Mask
    ahead: list[Mask]
    """Per axis the cubes joined with the next one."""
    round_it: Index
    """The cube on the outer side of every place where a line meets the skin."""


def rooms_of(mesh: Mesh, grid: Grid, parts: list[Index]) -> list[Room | None]:
    """Which cubes are inside each layer, and which of them are joined with the next one.

    A cube counts what its three lines cross on the way out, both ways along each. An odd
    number says inside, so a hole in the skin spoils one or two of the six answers, not all.
    A piece that passes through itself has an even count there and is left hollow.
    """
    rays = [hits_along(mesh.points, mesh.triangles, grid, axis) for axis in range(3)]
    layer_of = np.full(len(mesh.triangles), len(parts), np.int64)
    for number, part in enumerate(parts):
        layer_of[part] = number
    orders = [np.argsort(layer_of[ray.triangle], kind="stable") for ray in rays]
    cuts = [
        np.searchsorted(layer_of[ray.triangle][order], np.arange(len(parts) + 1))
        for ray, order in zip(rays, orders, strict=True)
    ]

    rooms: list[Room | None] = []
    for number, part in enumerate(parts):
        corners = (mesh.points[mesh.triangles[part]] - grid.origin) / grid.size
        low = np.floor(corners.min((0, 1))).astype(np.int64)
        shape = np.ceil(corners.max((0, 1))).astype(np.int64) - low + 1
        if (shape < 3).any():
            rooms.append(None)
            continue
        crossed, met = [], []
        votes = np.zeros(shape, np.int8)
        for ray, order, cut in zip(rays, orders, cuts, strict=True):
            mine = order[cut[number] : cut[number + 1]]
            met.append(cubes_at(ray, mine, low, shape))
            counted = np.bincount(met[-1], minlength=int(np.prod(shape))).reshape(shape)
            passed = np.cumsum(counted, axis=ray.axis, dtype=np.int32)
            total = np.take(passed, [-1], axis=ray.axis)
            votes += (passed % 2 == 1).astype(np.int8) + ((total - passed) % 2 == 1)
            crossed.append(counted)

        here = votes >= VOTES_NEEDED
        joined = []
        for axis in range(3):
            ahead = np.roll(here, -1, axis=axis) & (np.roll(crossed[axis], -1, axis=axis) == 0)
            np.moveaxis(ahead, axis, 0)[-1] = False
            joined.append(here & ahead)
        window = tuple(slice(low[k], low[k] + shape[k]) for k in range(3))
        rooms.append(Room(window, here, joined, outer_side(here, met) + low))
    return rooms


def poured(rooms: list[Room], shape: tuple[int, int, int]) -> tuple[Mask, list[Mask]]:
    """The cubes inside any of the rooms, and their joints: parts that cross share theirs."""
    inside = np.zeros(shape, bool)
    joined = [np.zeros(shape, bool) for _ in range(3)]
    for room in rooms:
        inside[room.window] |= room.inside
        for axis in range(3):
            joined[axis][room.window] |= room.ahead[axis]
    return inside, joined


@dataclass(frozen=True)
class Flood:
    inside: Mask
    """The flesh, without the room between a body and its clothes."""
    joined: list[Mask]
    """Per axis the cubes joined with the next one."""
    room: Mask
    """The room under clothes."""
    way: list[Mask]
    """Per axis the joints in that room, and between it and the flesh."""


def flood(mesh: Mesh, grid: Grid) -> Flood:
    """The inside of the mesh. Skin under clothes stays a wall: clothes hold a room of their
    own round the body, and never join what the body keeps apart."""
    closed, sheets = layers(mesh)
    parts = closed + sheets
    rooms = rooms_of(mesh, grid, parts)
    over = covers(rooms)
    bare = [k for k in range(len(parts)) if k not in over]
    flesh = [rooms[k] for k in bare]
    if sum(k >= len(closed) for k in bare) > 1:
        flesh = [rooms[k] for k in bare if k < len(closed)]
        flesh += rooms_of(mesh, grid, [np.concatenate([parts[k] for k in bare[len(flesh) :]])])

    inside, joined = poured([room for room in flesh if room], grid.shape)
    if not over:
        return Flood(inside, joined, np.zeros(grid.shape, bool), [])
    wide, way = poured([rooms[k] for k in over], grid.shape)
    for axis in range(3):
        way[axis] &= ~(inside & np.roll(inside, -1, axis=axis))
    return Flood(inside, joined, wide & ~inside, way)


def covers(rooms: list[Room | None]) -> set[int]:
    """The layers that lie over others: much of their room is flesh of those, next to none of
    their own skin is inside them, and more of the others' skin is inside theirs."""
    filled = {k: room for k, room in enumerate(rooms) if room and room.inside.any()}
    found = set()
    for outer, room in filled.items():
        taken = 0
        for inner, body in filled.items():
            both = shared(room, body) if inner != outer else 0
            if both:
                own = within(body, room.round_it).mean()
                if own < CROSSING and own < within(room, body.round_it).mean():
                    taken += both
        if taken > COVERED * room.inside.sum():
            found.add(outer)
    return found


def shared(one: Room, two: Room) -> int:
    """How many cubes are inside both rooms."""
    low = [max(a.start, b.start) for a, b in zip(one.window, two.window, strict=True)]
    high = [min(a.stop, b.stop) for a, b in zip(one.window, two.window, strict=True)]
    if any(a >= b for a, b in zip(low, high, strict=True)):
        return 0
    first, second = (
        room.inside[tuple(slice(low[k] - side.start, high[k] - side.start) for k, side in sides)]
        for room, sides in ((room, enumerate(room.window)) for room in (one, two))
    )
    return int((first & second).sum())


def within(room: Room, cells: Index) -> Mask:
    """Which of the cubes are inside the room."""
    place = cells - [side.start for side in room.window]
    there = ((place >= 0) & (place < room.inside.shape)).all(1)
    out = np.zeros(len(cells), bool)
    out[there] = room.inside[tuple(place[there].T)]
    return out


def cubes_at(ray: Hits, mine: Index, low: Index, shape: Index) -> Index:
    """The flat number, in a window of the grid, of the cube behind each hit."""
    a, b = (k for k in range(3) if k != ray.axis)
    where = [np.empty(0, np.int64)] * 3
    where[a] = ray.line[mine, 0] - low[a]
    where[b] = ray.line[mine, 1] - low[b]
    where[ray.axis] = (ray.before[mine] - low[ray.axis]).clip(0, shape[ray.axis] - 1)
    return np.ravel_multi_index(tuple(where), tuple(shape))


def outer_side(inside: Mask, met: list[Index]) -> Index:
    """Of the two cubes at each hit the one that is not inside."""
    found = []
    for axis, flat in enumerate(met):
        behind = np.stack(np.unravel_index(flat, inside.shape), 1)
        ahead = behind.copy()
        ahead[:, axis] = (ahead[:, axis] - 1).clip(0)
        enters = inside[tuple(behind.T)]
        leaves = inside[tuple(ahead.T)]
        found += [ahead[enters & ~leaves], behind[leaves & ~enters]]
    return np.concatenate(found)


def pairs_of(joined: list[Mask], number: Index) -> tuple[Index, Index]:
    """The numbers of the cubes on both sides of every joint."""
    first, second = [], []
    for axis in range(3):
        first.append(number[joined[axis]])
        second.append(number[np.roll(joined[axis], 1, axis=axis)])
    return np.concatenate(first), np.concatenate(second)


def block_sizes(inside: Mask, joined: list[Mask]) -> NDArray[np.int8]:
    """How many small cubes a side each cube's block has: large where the body is thick."""
    shape = np.array(inside.shape)
    whole = np.ones(inside.shape, np.int8)
    settled = np.zeros(inside.shape, bool)
    solid = inside.copy()
    for axis in range(3):
        solid &= joined[axis] | ~np.roll(inside, -1, axis=axis)
    for size in BLOCKS:
        padded = tuple(int(n) for n in np.ceil(shape / size).astype(int) * size)
        full = np.zeros(padded, bool)
        full[tuple(slice(0, n) for n in shape)] = solid
        full = full.reshape(padded[0] // size, size, padded[1] // size, size, -1, size)
        blocks = full.all((1, 3, 5))

        # two blocks a side that are all flesh, and what lies close to them
        pair = ndimage.binary_erosion(blocks, np.ones((2, 2, 2)))
        thick = ndimage.binary_dilation(pair, np.ones((5, 5, 5)))
        wide = thick
        for axis in range(3):
            wide = np.repeat(wide, size, axis=axis)
        wide = wide[tuple(slice(0, n) for n in shape)] & ~settled
        whole[wide] = size
        settled |= wide
    return whole


class Volume:
    """`at` (n, 3) are the middles of the blocks, `a`, `b` the joined pairs and `pull` how
    strongly each pair holds together. `onto_skin` brings values of the blocks to the vertices."""

    def __init__(self, mesh: Mesh, longest: int = LONGEST) -> None:
        extent = np.ptp(mesh.points, axis=0).max()
        welded, self.welded = weld(mesh, WELD_SHARE * float(extent))
        self.skin = facing_out(welded)
        self.grid = grid_for(self.skin.points, self.skin.triangles, longest)
        found = flood(self.skin, self.grid)
        inside, joined = found.inside, found.joined
        if not inside.any():
            raise NoInside
        self.cells: Index = np.argwhere(inside)
        """Small cubes of the inside, (m, 3)."""
        number = np.full(inside.shape, -1, np.int32)
        number[inside] = np.arange(len(self.cells))
        self.number = number
        """The small cube at each place of the grid, -1 outside."""

        one, two = pairs_of(joined, number)
        links = np.bincount(one, minlength=len(self.cells)) + np.bincount(
            two, minlength=len(self.cells)
        )
        self.rim: Mask = links < 6
        """Small cubes with skin next to them."""

        self.block = self._blocks(block_sizes(inside, joined)[inside], one, two)
        """The block of each small cube."""
        count = int(self.block.max()) + 1
        self.size: Values = np.bincount(self.block, minlength=count).astype(float)
        """How many small cubes each block holds."""
        middles = self.grid.centre(self.cells)
        self.at = np.stack(
            [np.bincount(self.block, middles[:, k], count) / self.size for k in range(3)], 1
        )
        self._join(one, two, count)
        self.room, self.room_block = self._room(found)
        """Cubes of the room under clothes, and the block of the flesh each of them follows."""

    def _blocks(self, size: NDArray[np.int8], one: Index, two: Index) -> Index:
        corner = self.cells // size[:, None] * size[:, None]
        shape = tuple(int(n) for n in np.array(self.grid.shape))
        own = np.ravel_multi_index(tuple(corner.T), shape)
        inner = (own[one] == own[two]) & (size[one] == size[two])
        n = len(self.cells)
        graph = sp.coo_matrix((np.ones(inner.sum(), bool), (one[inner], two[inner])), (n, n))
        return connected_components(graph, directed=False)[1].astype(np.int64)

    def _join(self, one: Index, two: Index, count: int) -> None:
        a, b = self.block[one], self.block[two]
        between = a != b
        low, high = np.minimum(a, b)[between], np.maximum(a, b)[between]
        pairs, faces = np.unique(low * count + high, return_counts=True)
        self.a: Index = pairs // count
        self.b: Index = pairs % count
        apart = np.linalg.norm(self.at[self.a] - self.at[self.b], axis=1) / self.grid.size
        self.pull: Values = faces / apart.clip(0.5)

    def _room(self, found: Flood) -> tuple[Index, Index]:
        """The shortest way through the room to the flesh tells what a place in it follows: a
        sleeve goes with its arm and never with the ribs beside it."""
        room = np.argwhere(found.room)
        if not len(room):
            return room, np.empty(0, np.int64)
        flesh = len(self.cells)
        number = self.number.copy()
        number[found.room] = flesh + np.arange(len(room))
        one, two = pairs_of(found.way, number)
        n = flesh + len(room)
        graph = sp.csr_matrix((np.ones(len(one)), (one, two)), (n, n))
        skin = np.unique(np.r_[one[one < flesh], two[two < flesh]])
        nearest = dijkstra(
            graph, False, skin, return_predecessors=True, unweighted=True, min_only=True
        )[2][flesh:]
        led = nearest >= 0
        return room[led], self.block[nearest[led]]

    @property
    def laplacian(self) -> sp.csc_matrix:
        n = len(self.at)
        half = sp.coo_matrix((self.pull, (self.a, self.b)), (n, n))
        graph = (half + half.T).tocsr()
        return (sp.diags(np.asarray(graph.sum(1)).ravel()) - graph).tocsc()

    def spread(self, held: Mask, values: Values) -> tuple[Values, Mask]:
        """Values of the held blocks settled like heat over the others, and which blocks they
        reached: a part of the body with no held block has nothing to settle from."""
        n = len(self.at)
        graph = sp.coo_matrix((self.pull, (self.a, self.b)), (n, n))
        part = connected_components(graph, directed=False)[1]
        reached = np.isin(part, part[held])
        out = np.zeros((n, values.shape[1]))
        out[held] = values
        free = reached & ~held
        if free.any():
            whole = self.laplacian
            rows = whole[free]
            solver = splu(
                rows[:, free],
                permc_spec="MMD_AT_PLUS_A",
                diag_pivot_thresh=0.0,
                options={"SymmetricMode": True},
            )
            out[free] = solver.solve(-(rows[:, held] @ values))
        return out, reached

    def cube_at(self, points: Points) -> Index:
        """The small cube each point is in, -1 outside."""
        place = np.round((points - self.grid.origin) / self.grid.size).astype(np.int64)
        shape = np.array(self.grid.shape)
        there = ((place >= 0) & (place < shape)).all(1)
        out = np.full(len(points), -1, np.int64)
        out[there] = self.number[tuple(place[there].T)]
        return out

    def under_skin(self, reached: Mask) -> tuple[sp.csr_matrix, Mask]:
        """Shares of the blocks in each vertex, and the vertices that have flesh under them.

        A vertex asks the small cubes on its inner side only: across a thin gap the nearest
        cube belongs to another part of the body.
        """
        points, size = self.skin.points, self.grid.size
        usable = self.rim & reached[self.block]
        led = reached[self.room_block]
        cells = np.concatenate([self.cells[usable], self.room[led]])
        blocks = np.r_[self.block[usable], self.room_block[led]]
        count = min(4 * NEAR, len(cells))
        shape = (len(points), len(self.at))
        if not count:
            return sp.csr_matrix(shape), np.zeros(len(points), bool)
        middles = self.grid.centre(cells)
        away, near = cKDTree(middles).query(
            points, count, distance_upper_bound=REACH * size, workers=-1
        )
        away, near = away.reshape(len(points), -1), near.reshape(len(points), -1)
        there = np.isfinite(away)
        near = np.where(there, near, 0)
        outward = np.einsum(
            "nki,ni->nk", middles[near] - points[:, None], vertex_normals(self.skin)
        )
        there &= outward < 0.1 * size
        there &= np.cumsum(there, axis=1) <= NEAR

        share = np.where(there, 1 / (np.where(there, away, 1.0) ** 2 + (0.3 * size) ** 2), 0.0)
        total = share.sum(1, keepdims=True)
        share = np.divide(share, total, out=share, where=total > 0)
        row = np.repeat(np.arange(len(points)), near.shape[1])
        spots = blocks[near.ravel()]
        return sp.csr_matrix((share.ravel(), (row, spots)), shape), total[:, 0] > 0
