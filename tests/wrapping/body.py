"""A procedural body to test the wrap on, with a known answer.

The body is a smooth union of capsules (torso, head, limbs, three fingers and a
thumb per hand, eye sockets), meshed into quads with surface nets. A target is
the same body meshed finer and triangulated differently, then bent by a known
smooth warp. The warp applied to the base vertices is the answer a wrap
should find, up to the meshing error.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from bmaya_bridge.wrapping.mesh import Mesh, triangulate_polygons
from numpy.typing import NDArray

Points = NDArray[np.float64]
Sdf = Callable[[Points], Points]

# (start, end, radius, blend) in meters, Y up, facing +Z; mirrored across X where x != 0.
CAPSULES = [
    ((0, 0.98, 0), (0, 1.42, 0), 0.15, 0.06),
    ((-0.07, 0.95, 0), (0.07, 0.95, 0), 0.14, 0.06),
    ((0, 1.42, 0), (0, 1.6, 0), 0.055, 0.04),
    ((0, 1.66, 0.01), (0, 1.72, 0.0), 0.1, 0.05),
    ((0.09, 0.9, 0), (0.1, 0.5, 0), 0.075, 0.05),
    ((0.1, 0.5, 0), (0.1, 0.09, 0), 0.052, 0.03),
    ((0.1, 0.05, -0.02), (0.1, 0.04, 0.13), 0.042, 0.03),
    ((0.18, 1.4, 0), (0.4, 1.2, 0), 0.05, 0.04),
    ((0.4, 1.2, 0), (0.58, 1.0, 0), 0.04, 0.03),
    ((0.58, 1.0, 0), (0.64, 0.93, 0), 0.034, 0.02),
]
FINGERS = [
    ((0.64, 0.93, -0.028), (0.7, 0.85, -0.03)),
    ((0.645, 0.925, 0.0), (0.71, 0.84, 0.0)),
    ((0.64, 0.93, 0.028), (0.7, 0.85, 0.03)),
    ((0.6, 0.97, 0.03), (0.62, 0.92, 0.07)),
]
FINGER_RADIUS = 0.015
EYES = [((0.04, 1.71, 0.09), 0.026)]


def _capsule(p: Points, a: tuple[float, ...], b: tuple[float, ...], r: float) -> Points:
    a_ = np.asarray(a, dtype=np.float64)
    ab = np.asarray(b, dtype=np.float64) - a_
    t = np.clip(((p - a_) @ ab) / (ab @ ab), 0.0, 1.0)
    return np.asarray(np.linalg.norm(p - a_ - t[:, None] * ab, axis=1) - r)


def _smin(a: Points, b: Points, k: float) -> Points:
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return np.asarray(b * (1 - h) + a * h - k * h * (1 - h))


def _mirrored(a: tuple[float, ...]) -> tuple[float, ...]:
    return (-a[0], a[1], a[2])


def body_sdf(p: Points) -> Points:
    d = np.full(len(p), 10.0)
    for a, b, r, k in CAPSULES:
        d = _smin(d, _capsule(p, a, b, r), k)
        if a[0] != 0 or b[0] != 0:
            d = _smin(d, _capsule(p, _mirrored(a), _mirrored(b), r), k)
    for a, b in FINGERS:
        for side in (a, b), (_mirrored(a), _mirrored(b)):
            d = _smin(d, _capsule(p, side[0], side[1], FINGER_RADIUS), 0.006)
    for center, r in EYES:
        for c in center, _mirrored(center):
            hole = np.linalg.norm(p - np.asarray(c), axis=1) - r
            d = np.maximum(d, -hole)
    return d


BLOCK = 8


def _on_grid(sdf: Sdf, cell: float, low: Points, shape: NDArray[np.int64]) -> Points:
    """`sdf` on the nodes of a grid: exact near the surface, only the sign of it far away."""
    blocks = np.stack(np.meshgrid(*[np.arange(0, n, BLOCK) for n in shape], indexing="ij"), axis=-1)
    middle = low + cell * (blocks + 0.5 * (BLOCK - 1))
    coarse = sdf(middle.reshape(-1, 3)).reshape(blocks.shape[:3])
    whole = coarse
    for axis in range(3):
        whole = whole.repeat(BLOCK, axis=axis)
    f = whole[tuple(slice(n) for n in shape)].copy()
    corner = 0.5 * (BLOCK - 1) * np.sqrt(3)
    near = np.nonzero(np.abs(f) <= cell * (corner + 2))
    f[near] = sdf(low + cell * np.stack(near, axis=1))
    return f


def surface_nets(
    sdf: Sdf, cell: float, low: Points, high: Points
) -> tuple[Points, list[list[int]]]:
    """Quads over the zero level of `sdf`, one vertex per cell the surface crosses."""
    shape = np.ceil((high - low) / cell).astype(int) + 1
    f = _on_grid(sdf, cell, low, shape)

    corners = np.array(list(np.ndindex(2, 2, 2)))
    cells = np.indices(shape - 1).reshape(3, -1).T
    values = np.stack([f[tuple((cells + c).T)] for c in corners], axis=1)
    active = (values.min(axis=1) < 0) & (values.max(axis=1) >= 0)
    cells = cells[active]
    values = values[active]

    cube_edges = [
        (i, j)
        for i in range(8)
        for j in range(i + 1, 8)
        if np.abs(corners[i] - corners[j]).sum() == 1
    ]
    total = np.zeros((len(cells), 3))
    count = np.zeros(len(cells))
    for i, j in cube_edges:
        vi, vj = values[:, i], values[:, j]
        cross = (vi < 0) != (vj < 0)
        t = np.where(cross, vi / np.where(vi == vj, 1, vi - vj), 0)
        pos = corners[i] + t[:, None] * (corners[j] - corners[i])
        total += np.where(cross[:, None], pos, 0)
        count += cross
    points = low + cell * (cells + total / count[:, None])

    lookup = np.full(shape - 1, -1, dtype=np.int64)
    lookup[tuple(cells.T)] = np.arange(len(cells))
    quads: list[list[int]] = []
    for axis in range(3):
        u, v = [a for a in range(3) if a != axis]
        idx = np.indices(shape).reshape(3, -1).T
        ok = (idx[:, axis] < shape[axis] - 1) & (idx[:, u] > 0) & (idx[:, v] > 0)
        ok &= (idx[:, u] < shape[u] - 1) & (idx[:, v] < shape[v] - 1)
        idx = idx[ok]
        step = np.zeros(3, dtype=int)
        step[axis] = 1
        a_in = f[tuple(idx.T)] < 0
        b_in = f[tuple((idx + step).T)] < 0
        cross = a_in != b_in
        idx = idx[cross]
        outward = a_in[cross]
        du = np.zeros(3, dtype=int)
        du[u] = 1
        dv = np.zeros(3, dtype=int)
        dv[v] = 1
        ring = [idx - du - dv, idx - dv, idx, idx - du]
        ids = np.stack([lookup[tuple(r.T)] for r in ring], axis=1)
        ids[~outward] = ids[~outward][:, ::-1]
        quads.extend(ids.tolist())
    return points, quads


def orient_outward(sdf: Sdf, points: Points, quads: list[list[int]]) -> list[list[int]]:
    q = np.asarray(quads)
    center = points[q].mean(axis=1)
    normal = np.cross(points[q[:, 2]] - points[q[:, 0]], points[q[:, 3]] - points[q[:, 1]])
    eps = 1e-4
    grad = np.stack(
        [sdf(center + eps * np.eye(3)[i]) - sdf(center - eps * np.eye(3)[i]) for i in range(3)],
        axis=1,
    )
    flip = np.einsum("ij,ij->i", normal, grad) < 0
    q[flip] = q[flip][:, ::-1]
    return q.tolist()


def body_quads(cell: float) -> tuple[Points, list[list[int]]]:
    low = np.array([-0.85, -0.05, -0.2])
    high = np.array([0.85, 1.88, 0.25])
    points, quads = surface_nets(body_sdf, cell, low, high)
    return points, orient_outward(body_sdf, points, quads)


def quads_to_mesh(points: Points, quads: list[list[int]]) -> Mesh:
    flat = [i for q in quads for i in q]
    return Mesh.of(points, triangulate_polygons([4] * len(quads), flat))


def warp(p: Points, legs: float = 0.15, belly: float = 0.3, shoulders: float = 0.0) -> Points:
    """Smooth proportion change: longer legs, a fuller middle, wider shoulders."""
    x, y, z = p[:, 0].copy(), p[:, 1].copy(), p[:, 2].copy()
    middle = belly * np.exp(-(((y - 1.1) / 0.18) ** 2)) * np.exp(-((x / 0.22) ** 2))
    z = z * (1 + middle) + 0.04 * middle
    x = x * (1 + 0.6 * middle)
    upper = 1 / (1 + np.exp(-(y - 1.3) / 0.05))
    x = x * (1 + shoulders * upper)
    hip = 0.9
    lifted = hip - 0.04 * np.log1p(np.exp((hip - y) / 0.04))
    y = y + legs * np.maximum(lifted, 0)
    return np.stack([x, y, z], axis=1)


SHOULDER = np.array([0.18, 1.4, 0.0])


def _smooth(x: Points) -> Points:
    t = np.clip(x, 0.0, 1.0)
    return np.asarray(t * t * (3 - 2 * t))


def lower_arms(p: Points, degrees: float) -> Points:
    """Turn both arms, hands included, down about the shoulders by `degrees`.

    A point turns by the share it belongs to the arm: how far it lies along the
    arm past the shoulder and how close it is to the arm's line, both blended.
    """
    side = np.where(p[:, 0] < 0, -1.0, 1.0)
    local = p.copy()
    local[:, 0] = np.abs(p[:, 0])
    rel = local[:, :2] - SHOULDER[:2]
    axis = np.array([0.46, -0.47]) / np.hypot(0.46, 0.47)
    along = rel @ axis
    across = np.abs(rel[:, 0] * axis[1] - rel[:, 1] * axis[0])
    share = _smooth((along - 0.02) / 0.08) * _smooth((0.14 - across) / 0.03)
    angle = -np.radians(degrees) * share
    c, s = np.cos(angle), np.sin(angle)
    out = p.copy()
    out[:, 0] = side * (SHOULDER[0] + c * rel[:, 0] - s * rel[:, 1])
    out[:, 1] = SHOULDER[1] + s * rel[:, 0] + c * rel[:, 1]
    return out


KNUCKLE = np.array([0.645, 0.925])
FINGER_LENGTH = 0.107


def curl_fingers(p: Points, degrees: float) -> Points:
    """Bend the three fingers of both hands at the knuckles, `degrees` from root to tip.

    Each finger past the knuckle line rolls onto a circle (a bend deformer),
    toward the body; the thumb and the palm stay.
    """
    if not degrees:
        return p
    side = np.where(p[:, 0] < 0, -1.0, 1.0)
    rel = np.stack([np.abs(p[:, 0]) - KNUCKLE[0], p[:, 1] - KNUCKLE[1]], axis=1)
    along_dir = np.array([0.6, -0.8])
    bend_dir = np.array([-0.8, -0.6])
    s = rel @ along_dir
    h = rel @ bend_dir
    kappa = np.radians(degrees) / FINGER_LENGTH
    phi = kappa * np.clip(s, 0.0, None)
    radius = 1.0 / kappa - h
    center = KNUCKLE + bend_dir / kappa
    rolled = (
        center
        + radius[:, None] * np.sin(phi)[:, None] * along_dir
        - radius[:, None] * np.cos(phi)[:, None] * bend_dir
    )
    hand = (np.abs(p[:, 0]) > 0.6) & (s > 0)
    out = p.copy()
    out[hand, 0] = side[hand] * rolled[hand, 0]
    out[hand, 1] = rolled[hand, 1]
    return out


@dataclass(frozen=True)
class Case:
    base: Mesh
    base_quads: list[list[int]]
    target: Mesh
    answer: Points
    fingers: NDArray[np.bool_]


def make_case(
    cell: float = 0.012,
    target_cell: float = 0.008,
    legs: float = 0.15,
    belly: float = 0.3,
    seed: int = 0,
    arms_down: float = 0.0,
    curl: float = 0.0,
) -> Case:
    """A base, a re-meshed and warped target, and the exact answer for every base vertex."""
    points, quads = body_quads(cell)
    base = quads_to_mesh(points, quads)
    tp, tq = body_quads(target_cell)
    rng = np.random.default_rng(seed)
    q = np.asarray(tq)
    diagonal = rng.random(len(q)) < 0.5
    tris = np.concatenate(
        [
            q[diagonal][:, [0, 1, 2]],
            q[diagonal][:, [0, 2, 3]],
            q[~diagonal][:, [0, 1, 3]],
            q[~diagonal][:, [1, 2, 3]],
        ]
    )
    tris = tris[rng.permutation(len(tris))]

    def bend(p: Points) -> Points:
        curled = curl_fingers(p, curl)
        posed = lower_arms(curled, arms_down) if arms_down else curled
        return warp(posed, legs, belly)

    target = Mesh.of(bend(tp), tris)
    hand = np.abs(points[:, 0]) > 0.63
    return Case(base, quads, target, bend(points), hand)


def transformed(mesh: Mesh, scale: float, rotation: Points, offset: Points) -> Mesh:
    return mesh.moved(scale * mesh.points @ rotation.T + offset)


def unwelded(mesh: Mesh) -> Mesh:
    """Every triangle gets its own three vertices, the way some exporters write soups."""
    t = mesh.triangles
    return Mesh.of(mesh.points[t.ravel()], np.arange(3 * len(t)).reshape(-1, 3))
