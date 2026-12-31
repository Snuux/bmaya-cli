"""Plain weights that bend a body the way a smoothed surface bends.

Each vertex starts on one joint. The surface of that stiff body is smoothed in many poses and
its own detail is laid back on top, as Maya's Delta Mush does; then every vertex takes the
weights that come nearest to where it went. When one joint turns, a vertex only feels the sum
of the weights below that joint, so each joint asks for one number per vertex, and the weights
of the vertex are what fits those numbers best.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.linalg import splu
from scipy.spatial.transform import Rotation

from bmaya_bridge.skinning.volume import Index, Points, Values
from bmaya_bridge.wrapping.mesh import Mesh, edges, vertex_normals

TURN = 60.0
"""How far each joint turns, both ways about three axes, in degrees."""
WIDTH = 0.5
"""How far the surface is smoothed: this share of the limb's radius,"""
EDGES = 0.8
"""and this many edges, or a coarse mesh would bend in one row of faces."""
CANDIDATES = 8
BARELY = 2e-3
STAY = 1e-3
"""How strongly a weight that hardly moves its vertex keeps the smoothed value."""


@dataclass(frozen=True)
class Net:
    """The surface as springs: `a`, `b` the edges, `pull` their strength, `area` per vertex."""

    a: Index
    b: Index
    pull: Values
    area: Values
    edge: Values
    """How long the edges at each vertex are."""


def net_of(mesh: Mesh) -> Net:
    p, t = mesh.points, mesh.triangles
    n = len(p)
    area = np.zeros(n)
    faces = 0.5 * np.linalg.norm(np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]), axis=1)
    pull = sp.csr_matrix((n, n))
    for k in range(3):
        tip, one, two = t[:, k], t[:, (k + 1) % 3], t[:, (k + 2) % 3]
        np.add.at(area, tip, faces / 3)
        u, v = p[one] - p[tip], p[two] - p[tip]
        half = 0.5 * np.einsum("ni,ni->n", u, v) / (2 * faces).clip(1e-12)
        low, high = np.minimum(one, two), np.maximum(one, two)
        pull = pull + sp.csr_matrix((half, (low, high)), (n, n))
    e = edges(mesh)
    strength = np.asarray(pull[e[:, 0], e[:, 1]]).ravel()
    length = np.linalg.norm(p[e[:, 0]] - p[e[:, 1]], axis=1)
    ends = np.r_[e[:, 0], e[:, 1]]
    edge = np.bincount(ends, np.r_[length, length], n) / np.bincount(ends, minlength=n).clip(1)
    return Net(e[:, 0], e[:, 1], strength.clip(0.05, 5.0), area.clip(1e-12), edge)


def smoothed(net: Net, values: Values, width: Values) -> Values:
    """Values spread along the surface as far as `width` says at each vertex."""
    n = len(net.area)
    flow = net.pull * 0.5 * (width[net.a] ** 2 + width[net.b] ** 2) / 4
    half = sp.coo_matrix((flow, (net.a, net.b)), (n, n))
    graph = (half + half.T).tocsr()
    system = sp.diags(net.area + np.asarray(graph.sum(1)).ravel()) - graph
    solver = splu(
        system.tocsc(),
        permc_spec="MMD_AT_PLUS_A",
        diag_pivot_thresh=0.0,
        options={"SymmetricMode": True},
    )
    for _ in range(2):
        values = solver.solve(net.area[:, None] * values)
    return values


class Frames:
    """How the surface round each vertex turns, read from its neighbours."""

    def __init__(self, mesh: Mesh, net: Net, rest: Points) -> None:
        n = len(rest)
        normal = vertex_normals(Mesh(rest, mesh.triangles))
        first = np.cross(normal, np.where(abs(normal[:, :1]) < 0.7, [[1.0, 0, 0]], [[0, 1.0, 0]]))
        first /= np.linalg.norm(first, axis=1, keepdims=True).clip(1e-12)
        second = np.cross(normal, first)

        one, two = np.r_[net.a, net.b], np.r_[net.b, net.a]
        weight = np.r_[net.pull, net.pull]
        way = rest[two] - rest[one]
        x, y = np.einsum("ni,ni->n", way, first[one]), np.einsum("ni,ni->n", way, second[one])
        xx, xy, yy = (np.bincount(one, weight * v, n) for v in (x * x, x * y, y * y))
        grow = 1e-6 * (xx + yy) + 1e-18
        xx, yy = xx + grow, yy + grow
        size = xx * yy - xy * xy
        gx = weight * (yy[one] * x - xy[one] * y) / size[one]
        gy = weight * (xx[one] * y - xy[one] * x) / size[one]
        self.across = self._slope(gx, one, two, n)
        self.up = self._slope(gy, one, two, n)
        self.rest = np.stack([first, second, normal], 2)

    @staticmethod
    def _slope(values: Values, one: Index, two: Index, n: int) -> sp.csr_matrix:
        off = sp.csr_matrix((values, (one, two)), (n, n))
        return off - sp.diags(np.bincount(one, values, n))

    def turned(self, points: Points, some: Index) -> Points:
        """The turn of each of `some` vertices from the rest surface to `points`."""
        first, second = self.across[some] @ points, self.up[some] @ points
        first /= np.linalg.norm(first, axis=1, keepdims=True).clip(1e-12)
        second /= np.linalg.norm(second, axis=1, keepdims=True).clip(1e-12)
        normal = np.cross(first, second)
        normal /= np.linalg.norm(normal, axis=1, keepdims=True).clip(1e-12)
        middle = first + second
        middle /= np.linalg.norm(middle, axis=1, keepdims=True).clip(1e-12)
        side = np.cross(normal, middle)
        root = np.sqrt(0.5)
        now = np.stack([root * (middle - side), root * (middle + side), normal], 2)
        return np.einsum("nik,njk->nij", now, self.rest[some])


def soften(mesh: Mesh, net: Net, main: Index, parents: Index, at: Points, radius: Values) -> Values:
    """Weights (vertices, joints) from the one joint each vertex starts on."""
    n, joints = len(mesh.points), len(parents)
    used = np.unique(main)
    stiff = np.zeros((n, len(used), 4))
    stiff[np.arange(n), np.searchsorted(used, main)] = np.c_[mesh.points, np.ones(n)]
    width = WIDTH * radius + EDGES * net.edge
    parts = smoothed(net, stiff.reshape(n, -1), width).reshape(n, len(used), 4)
    share = parts[:, :, 3]
    rest = parts[:, :, :3].sum(1)
    detail = mesh.points - rest
    frames = Frames(mesh, net, rest)

    below = under_each(parents)
    moved = np.zeros((n, joints))
    asked = np.zeros((n, joints))
    seen: set[bytes] = set()
    turns = [
        Rotation.from_rotvec(np.radians(sign * TURN) * axis).as_matrix()
        for axis in np.eye(3)
        for sign in (-1, 1)
    ]
    for joint in range(joints):
        under = below[joint][used]
        if not under.any() or under.all() or under.tobytes() in seen:
            continue
        seen.add(under.tobytes())
        inside = share[:, under].sum(1)
        some = np.flatnonzero((inside > BARELY) & (inside < 1 - BARELY))
        turning = parts[:, under].sum(1)
        staying = rest - turning[:, :3]
        for turn in turns:
            place = at[joint] - turn @ at[joint]
            smooth = turning[:, :3] @ turn.T + turning[:, 3:] * place + staying
            goal = smooth[some] + np.einsum("nij,nj->ni", frames.turned(smooth, some), detail[some])
            way = mesh.points[some] @ turn.T + place - mesh.points[some]
            moved[some, joint] += np.einsum("ni,ni->n", way, way)
            asked[some, joint] += np.einsum("ni,ni->n", way, goal - mesh.points[some])
    wanted = np.divide(asked, moved, out=np.zeros_like(asked), where=moved > 0)
    return _fitted(share, used, below, moved, wanted)


def under_each(parents: Index) -> NDArray[np.bool_]:
    """Row j, column k: whether joint k is j or hangs under it."""
    count = len(parents)
    out = np.eye(count, dtype=bool)
    for joint in range(count):
        up = parents[joint]
        while up >= 0:
            out[up, joint] = True
            up = parents[up]
    return out


def _fitted(
    share: Values, used: Index, below: NDArray[np.bool_], moved: Values, wanted: Values
) -> Values:
    n = len(share)
    order = np.argsort(-share, axis=1, kind="stable")[:, :CANDIDATES]
    start = np.take_along_axis(share, order, 1)
    allowed = start > BARELY
    allowed[:, 0] = True
    who = used[order]

    # sums[v, joint, c]: whether candidate c of vertex v hangs under the joint
    scale = moved.sum(1).clip(1e-12)
    count = order.shape[1]
    square = np.zeros((n, count, count))
    right = np.zeros((n, count))
    for joint in np.flatnonzero(moved.any(0)):
        some = np.flatnonzero(moved[:, joint] > 0)
        sums = below[joint][who[some]].astype(float)
        weight = moved[some, joint] / scale[some]
        square[some] += weight[:, None, None] * sums[:, :, None] * sums[:, None, :]
        right[some] += (weight * wanted[some, joint])[:, None] * sums
    square += STAY * np.eye(count)
    right += STAY * start

    weights = _simplex_fit(square, right, allowed)
    out = np.zeros((n, below.shape[0]))
    np.put_along_axis(out, who, weights, 1)
    return out


def limited(weights: Values, most: int) -> Values:
    """The weights with at most so many joints a vertex. The strongest one that has to go pulls
    the others down with it, those nearest to it to almost nothing: where two neighbours keep
    different joints, no weight jumps, and the skin does not crumple along that line."""
    if weights.shape[1] <= most:
        return weights
    first_out = np.sort(weights, axis=1)[:, -most - 1, None]
    above = np.maximum(weights, first_out).clip(1e-12)
    kept = weights * (1 - (first_out / above) ** 4)
    return kept / kept.sum(1, keepdims=True)


def _simplex_fit(square: Values, right: Values, allowed: NDArray[np.bool_]) -> Values:
    """Per row the weights, none below 0 and 1 together, that fit the square form best."""
    n, count = right.shape
    active = allowed.copy()
    out = np.zeros((n, count))
    todo = np.arange(n)
    while len(todo):
        on = active[todo]
        system = np.zeros((len(todo), count + 1, count + 1))
        both = on[:, :, None] & on[:, None, :]
        system[:, :count, :count] = np.where(both, square[todo], 0) + np.eye(count) * ~on[:, None]
        system[:, :count, count] = system[:, count, :count] = on
        goal = np.c_[np.where(on, right[todo], 0), np.ones(len(todo))]
        found = np.linalg.solve(system, goal[:, :, None])[:, :count, 0]
        low = found.min(1)
        fine = low >= 0
        out[todo[fine]] = found[fine]
        worst = found[~fine].argmin(1)
        todo = todo[~fine]
        active[todo, worst] = False
    return out
