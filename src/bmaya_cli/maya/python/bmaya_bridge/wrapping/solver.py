"""Non-rigid wrap: bend the base onto the target surface, coarse to fine.

Coarse stages move a graph of control nodes laid out over the base surface.
Every node carries an affine transform, every vertex follows a blend of the
nearby nodes, and neighboring transforms are kept alike (Amberg et al. 2007,
on a node graph as in Sumner et al. 2007). Nodes are joined along the surface,
not through the air, so two fingers or two legs never drag each other. The
node count grows each stage, so the big proportions settle first and the
detail last. A final stage moves each vertex on its own, keeping the shape of
its neighborhood, and the last step sets vertices onto the surface.

All lengths here are in units of the base's bounding-box diagonal.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    adjacency,
    edges,
    laplacian,
    vertex_normals,
)
from bmaya_bridge.wrapping.surface import Surface, damp_folds

Settled = tuple[Points, NDArray[np.float64]]
"""Rest-pose target points of the base vertices and how surely each vertex already lies there."""

Progress = Callable[[str, float, Points | None], bool]
"""Called after every solve with the stage name, the share done and the current points.

Return False to stop the wrap; it then raises Cancelled.
"""


class Cancelled(Exception):  # noqa: N818 - reads as "the wrap was cancelled"
    """The progress callback asked to stop."""


@dataclass(frozen=True)
class Stage:
    """One coarse stage: node count and the stiffness steps it walks through."""

    nodes: int
    stiffness: tuple[float, ...]


@dataclass(frozen=True)
class Preset:
    stages: tuple[Stage, ...]
    iterations: int
    detail: tuple[float, ...]
    reverse_pull: float = 0.5


REACH_FIRST = 0.15
"""How far, in base diagonals, the first coarse stage looks for its target point; halves per stage.

Wide early, so a belly or a shoulder that sticks out well past the base is
still pulled; narrow late, so the detail stages ignore wrong far guesses.
"""
REACH_LAST = 0.02
"""The reach, in base diagonals, that later stages do not go below."""
SIDEWAYS = 0.7
"""A closest point is off to the side when it lies over ~45 degrees from the normal."""

SNAP_REACH = 0.01
"""How far, in base diagonals, the last step reaches to set a vertex onto the surface.

Close to the surface any closest point will do; farther out only one straight along the
vertex normal, since a long sideways move drags the vertex into a crease."""

MARK_PULL = 10.0
"""How hard a mark pulls in the coarse stages, against all the surface pulls together."""

POSE_NODES = 256
POSE_ROUNDS = 30
POSE_MARK = 10.0
"""How hard a mark pulls in the pose pass, against 1 for keeping a node's links rigid."""
POSE_STAY = 0.1
"""How hard every node stays where it was in the pose pass, so unmarked parts keep still."""

SETTLED = 0.1
"""A vertex already lies on the target when its rest position is within this share of the
base's median edge length; it eases out by twice that."""

FEATHER = 0.03
"""How far a held part blends into the wrapped part, along the surface, in base diagonals
(about 6 cm on a body)."""

PRESETS: dict[str, Preset] = {
    "fast": Preset((Stage(64, (30.0, 8.0)), Stage(256, (8.0, 2.0))), 1, (2.0, 0.5)),
    "normal": Preset(
        (Stage(64, (30.0, 10.0)), Stage(256, (10.0, 3.0)), Stage(1024, (3.0, 1.0))),
        3,
        (2.0, 0.5),
    ),
    "fine": Preset(
        (
            Stage(64, (30.0, 10.0)),
            Stage(256, (10.0, 3.0)),
            Stage(1024, (3.0, 1.0)),
            Stage(4096, (1.0, 0.5)),
        ),
        3,
        (1.0, 0.3),
    ),
}


@dataclass(frozen=True)
class Marks:
    """Point pairs: a spot on the base (corner vertices and weights) and where it must land."""

    corners: Index
    weights: NDArray[np.float64]
    targets: Points

    @classmethod
    def at_vertices(cls, vertices: object, targets: object) -> Marks:
        ids = np.asarray(vertices, dtype=np.int64).reshape(-1, 1)
        return cls(ids, np.ones((len(ids), 1)), np.asarray(targets, dtype=np.float64))

    def on(self, points: Points) -> Points:
        return np.asarray(np.einsum("kc,kcd->kd", self.weights, points[self.corners]))

    def __len__(self) -> int:
        return len(self.targets)


@dataclass(frozen=True)
class Masks:
    """Per-vertex roles. Free vertices are not pulled to the target; kept ones do not move.

    Past the kept vertices the wrap fades in over `feather` base diagonals along the surface.
    `mirror` gives each vertex's twin across the plane where coordinate `mirror_axis` is 0; the
    pulls and the change from the base are then exactly symmetric, so the base should be too.
    """

    free: NDArray[np.bool_] | None = None
    keep: NDArray[np.bool_] | None = None
    feather: float = FEATHER
    mirror: Index | None = None
    mirror_axis: int = 0

    def __post_init__(self) -> None:
        for name in ("keep", "free"):
            named = getattr(self, name)
            if self.mirror is not None and named is not None:
                assert np.array_equal(named, named[self.mirror]), (
                    f"mirror needs {name} to name both twins"
                )


@dataclass
class Report:
    """What `wrap` found out on the way, filled in when the caller passes one."""

    pockets: NDArray[np.bool_] | None = None
    """Base vertices found inside pockets (mouth, eye sockets) and left unpulled."""


def wrap(
    base: Mesh,
    surface: Surface,
    marks: Marks | None = None,
    masks: Masks | None = None,
    preset: Preset | str = "normal",
    progress: Progress | None = None,
    report: Report | None = None,
    morph: bool = False,
) -> Points:
    """New positions for the base vertices, lying on the target surface.

    `base` and `surface` must already share a frame (see align.fit). The base
    keeps its vertex order; only positions change. `morph` says the target is
    the base with some parts changed (a sculpted expression, a fuller chest):
    then the vertices that already lie on it stay exactly where they are.
    """
    chosen = PRESETS[preset] if isinstance(preset, str) else preset
    masks = masks or Masks()
    n = len(base.points)
    center = 0.5 * (base.points.min(axis=0) + base.points.max(axis=0))
    unit = base.diagonal
    if unit <= 0:
        raise ValueError("the base mesh has no size")

    rest = (base.points - center) / unit
    work = Mesh(rest, base.triangles)
    target = Surface(surface.mesh.moved((surface.mesh.points - center) / unit))
    goal = (
        None
        if marks is None
        else Marks(marks.corners, marks.weights, (marks.targets - center) / unit)
    )
    pockets = cavities(work)
    if report is not None:
        report.pockets = pockets
    pulled = ~pockets
    if masks.free is not None:
        pulled &= ~masks.free
    keep = masks.keep if masks.keep is not None and masks.keep.any() else None
    # marks may slide the skin along an unchanged surface, so with marks nothing is held in place
    settled = where_settled(work, target) if morph and (goal is None or not len(goal)) else None

    steps = sum(len(s.stiffness) for s in chosen.stages) * chosen.iterations + len(chosen.detail)
    steps += int(goal is not None and len(goal) > 0)
    done = 0

    def tick(stage: str, points: Points) -> None:
        nonlocal done
        done += 1
        if progress is not None and not progress(
            stage, min(done / max(steps, 1), 1.0), points * unit + center
        ):
            raise Cancelled

    x = rest.copy()
    adjacency_lengths = adjacency(work, weighted=True)
    if goal is not None and len(goal):
        # One solve on the data first, so a fuller body is roughly filled before posing:
        # posing from the bare base would shove the torso toward a mark on the belly.
        first = chosen.stages[0]
        rough = _NodeGraph(work, adjacency_lengths, min(first.nodes, n)).solve(
            work,
            target,
            None,
            pulled,
            keep,
            rest,
            masks,
            first.stiffness[0],
            chosen.reverse_pull,
            REACH_FIRST,
            settled,
        )
        # no fold damping here: a finger turned 150 degrees would read as folded over
        x = _pose(work.moved(rough), adjacency_lengths, goal, keep)
        tick("pose", x)
    for level, stage in enumerate(chosen.stages):
        graph = _NodeGraph(work, adjacency_lengths, min(stage.nodes, n))
        reach = max(REACH_LAST, REACH_FIRST / 2**level)
        for stiffness in stage.stiffness:
            for _ in range(chosen.iterations):
                before = x
                x = graph.solve(
                    work.moved(x),
                    target,
                    goal,
                    pulled,
                    keep,
                    rest,
                    masks,
                    stiffness,
                    chosen.reverse_pull,
                    reach,
                    settled,
                )
                x = damp_folds(before, x, base.triangles)
                tick(f"{graph.count} nodes", x)

    lap = laplacian(work)
    for stiffness in chosen.detail:
        before = x
        x = _detail_step(
            work.moved(x), lap, target, goal, pulled, keep, rest, masks, stiffness, settled
        )
        x = damp_folds(before, x, base.triangles)
        tick("detail", x)

    movable = np.ones(n, dtype=bool) if keep is None else ~keep
    if masks.free is not None:
        movable &= ~masks.free
    held_still = None if settled is None else (settled[0], settled[1] * movable)
    snapped = _snap(work.moved(x), target, pulled & movable, held_still)
    x = damp_folds(x, snapped, base.triangles)
    result = x * unit + center
    if keep is not None:
        hold = held(base, masks)[:, None]
        result = hold * base.points + (1 - hold) * result
    if masks.mirror is not None:
        result = mirrored_moves(base.points, result, masks)
    return np.asarray(result)


def mirrored_moves(before: Points, after: Points, masks: Masks) -> Points:
    """Both twins of every pair moved by the mean of their two moves."""
    flip = np.ones(3)
    flip[masks.mirror_axis] = -1.0
    move = after - before
    return np.asarray(before + 0.5 * (move + move[masks.mirror] * flip))


def held(base: Mesh, masks: Masks) -> NDArray[np.float64]:
    """Per vertex, how much it stays at the base: 1 on kept vertices, easing to 0 at
    `masks.feather` along the surface (smoothstep, so the blend has no crease at either end)."""
    out = np.zeros(len(base.points))
    if masks.keep is None or not masks.keep.any():
        return out
    lengths = adjacency(base, weighted=True) / base.diagonal
    reach = dijkstra(
        lengths,
        directed=False,
        indices=np.flatnonzero(masks.keep),
        min_only=True,
        limit=masks.feather,
    )
    t = np.clip(np.asarray(reach) / max(masks.feather, 1e-12), 0.0, 1.0)
    out = 1.0 - t * t * (3.0 - 2.0 * t)
    out[masks.keep] = 1.0
    return np.asarray(out)


class _NodeGraph:
    """Control nodes spread over the base, each vertex weighted to a few of them."""

    neighbors_per_vertex = 4

    def __init__(self, mesh: Mesh, lengths: sp.csr_matrix, count: int) -> None:
        points = mesh.points
        nodes = _farthest_points(points, count)
        self.nodes = nodes
        self.count = len(nodes)
        _, _, source = dijkstra(
            lengths, directed=False, indices=nodes, min_only=True, return_predecessors=True
        )
        owner_of_vertex = np.full(len(points), -1, dtype=np.int64)
        lookup = np.full(len(points), -1, dtype=np.int64)
        lookup[nodes] = np.arange(len(nodes))
        reached = source >= 0
        owner_of_vertex[reached] = lookup[source[reached]]
        if (~reached).any():
            _, near = cKDTree(points[nodes]).query(points[~reached])
            owner_of_vertex[~reached] = near

        edge = sp.triu(lengths).tocoo()
        a = owner_of_vertex[edge.row]
        b = owner_of_vertex[edge.col]
        cross = a != b
        pairs = np.unique(np.sort(np.stack([a[cross], b[cross]], axis=1), axis=1), axis=0)
        pairs = _join_islands(pairs, points[nodes])
        self.pairs = pairs

        neighbors = [[k] for k in range(len(nodes))]
        for k, m in pairs:
            neighbors[k].append(int(m))
            neighbors[m].append(int(k))
        width = max(len(row) for row in neighbors)
        table = np.full((len(nodes), width), -1, dtype=np.int64)
        for k, row in enumerate(neighbors):
            table[k, : len(row)] = row

        candidates = table[owner_of_vertex]
        valid = candidates >= 0
        safe = np.where(valid, candidates, 0)
        d = np.linalg.norm(points[:, None, :] - points[nodes][safe], axis=2)
        spacing = np.sqrt(_surface_area(mesh) / max(len(nodes), 1))
        weight = np.where(valid, np.exp(-((d / spacing) ** 2)), 0.0)
        top = np.argsort(-weight, axis=1)[:, : self.neighbors_per_vertex]
        rows = np.arange(len(points))[:, None]
        self.node_of = safe[rows, top]
        w = weight[rows, top]
        self.weight_of = w / np.maximum(w.sum(axis=1, keepdims=True), 1e-12)

    def blend(self, at: Points) -> sp.csr_matrix:
        """Matrix B with B @ X = positions, X stacking each node's 4x3 affine transform."""
        n, k = self.node_of.shape
        homogeneous = np.concatenate([at, np.ones((n, 1))], axis=1)
        rows = np.repeat(np.arange(n), 4 * k)
        cols = (4 * self.node_of[:, :, None] + np.arange(4)).reshape(n, -1).ravel()
        values = (self.weight_of[:, :, None] * homogeneous[:, None, :]).reshape(-1)
        return sp.csr_matrix((values, (rows, cols)), shape=(n, 4 * self.count))

    def stiffness_rows(self) -> sp.csr_matrix:
        e = len(self.pairs)
        rows = np.repeat(np.arange(4 * e), 2)
        a = 4 * self.pairs[:, 0][:, None] + np.arange(4)
        b = 4 * self.pairs[:, 1][:, None] + np.arange(4)
        cols = np.stack([a.ravel(), b.ravel()], axis=1).ravel()
        values = np.tile([1.0, -1.0], 4 * e)
        return sp.csr_matrix((values, (rows, cols)), shape=(4 * e, 4 * self.count))

    def solve(
        self,
        mesh: Mesh,
        target: Surface,
        goal: Marks | None,
        pulled: NDArray[np.bool_],
        keep: NDArray[np.bool_] | None,
        rest: Points,
        masks: Masks,
        stiffness: float,
        reverse_pull: float,
        reach: float,
        settled: Settled | None = None,
    ) -> Points:
        blend = self.blend(mesh.points)
        found, found_w = _correspondences(
            mesh, target, pulled, masks, reverse_pull, reach, rays=True, settled=settled
        )

        blocks: list[sp.spmatrix] = []
        rhs: list[Points] = []
        idx = np.flatnonzero(found_w > 0)
        w = np.sqrt(found_w[idx])[:, None]
        blocks.append(sp.diags(w.ravel()) @ blend[idx])
        rhs.append(w * found[idx])

        scale = stiffness * np.sqrt(max(len(idx), 1) / max(len(self.pairs), 1))
        blocks.append(scale * self.stiffness_rows())
        rhs.append(np.zeros((4 * len(self.pairs), 3)))

        if goal is not None and len(goal):
            rows = _mark_rows(goal, blend)
            mark_w = MARK_PULL * np.sqrt(max(len(idx), 1) / len(goal))
            blocks.append(mark_w * rows)
            rhs.append(mark_w * goal.targets)
        if keep is not None:
            kept = np.flatnonzero(keep)
            blocks.append(100.0 * blend[kept])
            rhs.append(100.0 * rest[kept])

        identity = np.tile(np.vstack([np.eye(3), np.zeros((1, 3))]), (self.count, 1))
        blocks.append(1e-3 * sp.identity(4 * self.count, format="csr"))
        rhs.append(1e-3 * identity)

        a = sp.vstack(blocks).tocsc()
        b = np.vstack(rhs)
        transforms = _least_squares(a, b)
        return np.asarray(blend @ transforms)


def _pose(
    mesh: Mesh, lengths: sp.csr_matrix, goal: Marks, keep: NDArray[np.bool_] | None = None
) -> Points:
    """Bend the base so its marks reach their targets, each piece as rigid as it can stay.

    A big pose change (arms down, a fist) is rotations at the joints. The
    coarse stages blend affine transforms and answer it with shear, dragging
    the torso along. Here graph nodes rotate as rigidly as possible (Sorkine
    and Alexa 2007, on the node graph of Sumner et al. 2007) and every node is
    weakly held in place, so the parts without marks stay where they were.
    Kept vertices pull as hard as marks toward where they are.
    """
    graph = _NodeGraph(mesh, lengths, min(POSE_NODES, len(mesh.points)))
    p = mesh.points
    n, per = graph.node_of.shape
    k = graph.count
    g = p[graph.nodes]
    a, b = graph.pairs[:, 0], graph.pairs[:, 1]
    e = len(a)
    diff = sp.csr_matrix(
        (np.tile([1.0, -1.0], e), (np.repeat(np.arange(e), 2), graph.pairs.ravel())), shape=(e, k)
    )
    skin = sp.csr_matrix(
        (graph.weight_of.ravel(), (np.repeat(np.arange(n), per), graph.node_of.ravel())),
        shape=(n, k),
    )
    c = goal.corners.shape[1]
    picker = sp.csr_matrix(
        (goal.weights.ravel(), (np.repeat(np.arange(len(goal)), c), goal.corners.ravel())),
        shape=(len(goal), n),
    )
    marks = (picker @ skin).tocsr()
    held = np.flatnonzero(keep) if keep is not None else np.zeros(0, dtype=np.int64)
    holds = skin[held]
    lhs = (
        diff.T @ diff
        + POSE_MARK**2 * (marks.T @ marks + holds.T @ holds)
        + POSE_STAY**2 * sp.identity(k)
    )
    factor = spla.splu(sp.csc_matrix(lhs))

    rest_edge = g[a] - g[b]
    # a node with one or two links cannot tell its twist; lean it toward no turn
    lean = 1e-2 * float(np.mean(np.sum(rest_edge**2, axis=1))) * np.eye(3)
    local = p[:, None, :] - g[graph.node_of]
    rotations = np.tile(np.eye(3), (k, 1, 1))

    def turned() -> Points:
        spun = np.einsum("vkij,vkj->vki", rotations[graph.node_of], local)
        return np.asarray(np.einsum("vk,vki->vi", graph.weight_of, spun))

    moved = g
    for _ in range(POSE_ROUNDS):
        edge = 0.5 * np.einsum("eij,ej->ei", rotations[a] + rotations[b], rest_edge)
        rhs = (
            diff.T @ edge
            + POSE_MARK**2 * (marks.T @ (goal.targets - picker @ turned()))
            + POSE_MARK**2 * (holds.T @ (p[held] - turned()[held]))
            + POSE_STAY**2 * g
        )
        moved = factor.solve(np.asarray(rhs))
        outer = np.einsum("ei,ej->eij", rest_edge, moved[a] - moved[b])
        cov = np.broadcast_to(lean, (k, 3, 3)).copy()
        np.add.at(cov, a, outer)
        np.add.at(cov, b, outer)
        u, _, vt = np.linalg.svd(cov)
        flip = np.linalg.det(u @ vt) < 0
        vt[flip, 2] *= -1
        rotations = np.transpose(u @ vt, (0, 2, 1))
    return np.asarray(skin @ moved + turned())


def _least_squares(a: sp.csc_matrix, b: Points) -> Points:
    normal = (a.T @ a).tocsc()
    factor = spla.splu(normal)
    return np.asarray(factor.solve(np.asarray(a.T @ b)))


def _mark_rows(goal: Marks, blend: sp.csr_matrix) -> sp.csr_matrix:
    k, c = goal.corners.shape
    picker = sp.csr_matrix(
        (goal.weights.ravel(), (np.repeat(np.arange(k), c), goal.corners.ravel())),
        shape=(k, blend.shape[0]),
    )
    rows: sp.csr_matrix = (picker @ blend).tocsr()
    return rows


def _correspondences(
    mesh: Mesh,
    target: Surface,
    pulled: NDArray[np.bool_],
    masks: Masks,
    reverse_pull: float,
    reach: float = REACH_LAST,
    rays: bool = False,
    settled: Settled | None = None,
) -> tuple[Points, NDArray[np.float64]]:
    """Where each base vertex should go and how hard it is pulled (0 = not at all).

    Pairs farther apart than `reach` (or three median distances, if larger)
    are dropped as wrong guesses.
    """
    n = len(mesh.points)
    normals = vertex_normals(mesh)
    match = target.match(mesh.points, normals, distance_floor=reach)
    goal = np.zeros((n, 3))
    weight = np.zeros(n)
    goal[match.index] = match.points
    weight[match.index] = 1.0
    if rays:
        _along_normals(mesh.points, normals, target, reach, goal, weight)

    if reverse_pull > 0:
        samples = target.mesh.points
        sample_normals = target.vertex_normals
        if len(samples) > 30000:
            pick = np.random.default_rng(0).choice(len(samples), 30000, replace=False)
            samples = samples[pick]
            sample_normals = sample_normals[pick]
        found = cKDTree(mesh.points).query(samples, workers=-1)
        dist = np.asarray(found[0], dtype=np.float64)
        nearest = np.asarray(found[1], dtype=np.int64)
        facing = np.einsum("ij,ij->i", normals[nearest], sample_normals) > 0.5
        typical = float(np.median(dist))
        ok = facing & (dist <= max(reach, 3.0 * typical))
        total = np.zeros((n, 3))
        np.add.at(total, nearest[ok], samples[ok])
        hits = np.bincount(nearest[ok], minlength=n).astype(float)
        has = hits > 0
        mean = np.zeros((n, 3))
        mean[has] = total[has] / hits[has, None]
        extra = has & (weight == 0)
        goal[extra] = mean[extra]
        weight[extra] = reverse_pull
        both = has & (weight > 0) & ~extra
        mix = reverse_pull / (1.0 + reverse_pull)
        goal[both] = (1 - mix) * goal[both] + mix * mean[both]

    weight[~pulled] = 0.0
    if settled is not None:
        # a pocket that already lies on the target is part of it (a morph keeps the mouth bag)
        anchor, sure = settled
        if masks.free is not None:
            sure = np.where(masks.free, 0.0, sure)
        goal = sure[:, None] * anchor + (1 - sure[:, None]) * goal
        weight = np.maximum(weight, sure)
    if masks.mirror is not None:
        goal, weight = _symmetric(goal, weight, masks.mirror, masks.mirror_axis)
    return goal, weight


def cavities(mesh: Mesh, depth: float = 0.03, enclosed: int = 5) -> NDArray[np.bool_]:
    """Vertices inside a pocket of the base: a mouth bag, eye sockets, a nostril.

    Seven rays leave each vertex (along the normal and tilted 50 degrees
    around it); a vertex is in a pocket when `enclosed` of them hit the base
    itself within `depth` diagonals. The target usually has nothing to match it, so
    these vertices are not pulled and follow their neighbors. `mesh` must
    be in diagonal units.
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
    for direction in directions:
        found, _, _ = own.along(
            mesh.points + start * direction, direction, depth, steps=12, both_ways=False
        )
        hits += found
    pocket: NDArray[np.bool_] = hits >= enclosed
    return pocket


def _along_normals(
    points: Points,
    normals: Points,
    target: Surface,
    reach: float,
    goal: Points,
    weight: NDArray[np.float64],
) -> None:
    """Send far vertices whose closest point lies to the side along their normal instead.

    A base deep inside a much fuller target (a belly) finds its closest point
    sideways, at a fold, and creeps outward a little per stage; the surface
    straight ahead or behind is where it belongs. Near vertices keep the
    closest point, so fingers do not jump to a neighbor.
    """
    offset = goal - points
    distance = np.linalg.norm(offset, axis=1)
    straight = np.abs(np.einsum("ij,ij->i", offset, normals)) / np.maximum(distance, 1e-12)
    ask = np.flatnonzero((weight > 0) & (distance > REACH_LAST) & (straight < SIDEWAYS))
    if not len(ask):
        return
    found, hit, tri = target.along(points[ask], normals[ask], reach)
    facing = np.einsum("ij,ij->i", target.normals[tri], normals[ask]) >= 0.5
    use = ask[found & facing]
    goal[use] = hit[found & facing]
    weight[use] = 1.0


def _symmetric(
    goal: Points, weight: NDArray[np.float64], mirror: Index, axis: int
) -> tuple[Points, NDArray[np.float64]]:
    """Average each pull with its mirror twin's, so both sides move as one."""
    flip = np.ones(3)
    flip[axis] = -1
    twin = mirror
    both = (weight > 0) & (weight[twin] > 0)
    out = goal.copy()
    out[both] = 0.5 * (goal[both] + goal[twin[both]] * flip)
    w = np.where(both, np.minimum(weight, weight[twin]), 0.0)
    return out, w


def _detail_step(
    mesh: Mesh,
    lap: sp.csr_matrix,
    target: Surface,
    goal: Marks | None,
    pulled: NDArray[np.bool_],
    keep: NDArray[np.bool_] | None,
    rest: Points,
    masks: Masks,
    stiffness: float,
    settled: Settled | None = None,
) -> Points:
    """Move each vertex on its own: toward the surface, keeping the shape of its neighborhood."""
    x = mesh.points
    n = len(x)
    found, found_w = _correspondences(
        mesh, target, pulled, masks, reverse_pull=0.0, settled=settled
    )
    idx = np.flatnonzero(found_w > 0)
    w = np.sqrt(found_w[idx])
    pick = sp.csr_matrix((w, (np.arange(len(idx)), idx)), shape=(len(idx), n))
    # the weak hold keeps loose vertices (no neighbors, no pull) where they are
    hold = 1e-3
    blocks: list[sp.spmatrix] = [stiffness * lap, pick, hold * sp.identity(n, format="csr")]
    rhs = [stiffness * (lap @ x), w[:, None] * found[idx], hold * x]
    if goal is not None and len(goal):
        k, c = goal.corners.shape
        rows = sp.csr_matrix(
            (goal.weights.ravel(), (np.repeat(np.arange(k), c), goal.corners.ravel())),
            shape=(k, n),
        )
        blocks.append(3.0 * rows)
        rhs.append(3.0 * goal.targets)
    if keep is not None:
        kept = np.flatnonzero(keep)
        blocks.append(
            sp.csr_matrix(
                (np.full(len(kept), 100.0), (np.arange(len(kept)), kept)), shape=(len(kept), n)
            )
        )
        rhs.append(100.0 * rest[kept])
    return _least_squares(sp.vstack(blocks).tocsc(), np.vstack(rhs))


def _snap(
    mesh: Mesh, target: Surface, allowed: NDArray[np.bool_], settled: Settled | None = None
) -> Points:
    """Set vertices onto the surface where a trustworthy surface point lies under them."""
    normals = vertex_normals(mesh)
    match = target.match(mesh.points, normals, distance_floor=SNAP_REACH, spread=4.0)
    near = np.zeros(len(mesh.points), dtype=bool)
    near[target.match(mesh.points, normals, spread=4.0).index] = True
    out = mesh.points.copy()
    offset = match.points - mesh.points[match.index]
    length = np.linalg.norm(offset, axis=1)
    along = np.abs(np.einsum("ij,ij->i", offset, normals[match.index]))
    # near the surface any direction will do; farther out only straight along the normal
    ok = allowed[match.index] & (near[match.index] | (along >= 0.9 * length))
    out[match.index[ok]] = match.points[ok]
    if settled is not None:
        anchor, sure = settled
        # a blend of two surface points is off the surface, so only a fully settled vertex goes back
        out[sure >= 1.0] = anchor[sure >= 1.0]
    return out


def where_settled(mesh: Mesh, target: Surface) -> Settled:
    """Where each base vertex already lies on the target at rest, and how sure that is (0-1).

    A morph made from the base leaves most of it in place. Pinning those vertices
    to where they are keeps the coarse stages from sliding them along the skin,
    which would make the whole body swim when the morph is dialed in. A vertex
    counts only when its whole ring does: two different surfaces that cross
    touch along a line, not over a patch.
    """
    e = edges(mesh)
    length = float(np.median(np.linalg.norm(mesh.points[e[:, 0]] - mesh.points[e[:, 1]], axis=1)))
    hits = target.closest(mesh.points)
    facing = np.einsum("ij,ij->i", target.normals[hits.triangles], vertex_normals(mesh))
    sure = np.clip(2.0 - hits.distances / max(SETTLED * length, 1e-12), 0.0, 1.0)
    # a vertex on a corner may get any of the triangles around it, and one on the rim of a hole
    # is on the target too, so only a target that faces away is rejected
    sure[facing < np.cos(np.radians(60.0))] = 0.0
    ring = adjacency(mesh).tocsr()
    has = np.diff(ring.indptr) > 0
    worst = np.zeros_like(sure)
    worst[has] = np.minimum.reduceat(sure[ring.indices], ring.indptr[:-1][has])
    return hits.points, np.minimum(sure, worst)


def _farthest_points(points: Points, count: int) -> Index:
    chosen = np.empty(count, dtype=np.int64)
    center = points.mean(axis=0)
    chosen[0] = int(np.argmax(np.linalg.norm(points - center, axis=1)))
    nearest = np.linalg.norm(points - points[chosen[0]], axis=1)
    for i in range(1, count):
        chosen[i] = int(np.argmax(nearest))
        np.minimum(nearest, np.linalg.norm(points - points[chosen[i]], axis=1), out=nearest)
    return chosen


def _join_islands(pairs: Index, nodes: Points, links: int = 3) -> Index:
    """Tie node groups that touch no other group (eyes, teeth) to the nearest nodes of the rest."""
    count = len(nodes)
    graph = sp.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(count, count))
    islands, label = connected_components(graph, directed=False)
    if islands == 1:
        return pairs
    main = np.argmax(np.bincount(label))
    main_ids = np.flatnonzero(label == main)
    tree = cKDTree(nodes[main_ids])
    extra = []
    for node in np.flatnonzero(label != main):
        _, near = tree.query(nodes[node], k=min(links, len(main_ids)))
        for m in np.atleast_1d(near):
            extra.append((node, main_ids[m]))
    return np.concatenate([pairs, np.asarray(extra, dtype=np.int64).reshape(-1, 2)])


def _surface_area(mesh: Mesh) -> float:
    p = mesh.points
    t = mesh.triangles
    return float(
        0.5
        * np.linalg.norm(np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]), axis=1).sum()
    )
