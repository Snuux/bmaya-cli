"""Small separate parts of the base: eyeballs, brows, teeth.

Pulled to the closest skin they crumple, so they stay out of the solve of the skin and ride along
with what is next to them, keeping their shape. A target that is the same head with another face
has such parts of its own: then each goes onto its counterpart, and the skin does not see that one.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment, nnls
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    components,
    face_areas,
    mirror_twins,
    weld,
)
from bmaya_bridge.wrapping.surface import Surface

SMALL = 0.1
"""A part may ride when its area is under this share of the biggest part's."""
NEAR = 0.6
"""And when none of it is farther from the skin than this share of its own size: a hand made as a
separate part reaches 0.8 away from the wrist, an eyeball 0.45."""
EXTRAS = 0.25
"""Parts that make up more of the mesh than this are the model itself: locks of hair."""
ALIKE_SIZE = 1.25
"""A counterpart is at most so many times bigger or smaller."""
ALIKE_PLACE = 0.6
"""And its middle at most this share of its size away: an open jaw takes the teeth 0.45 along."""
SOLID = 0.25
"""A part is solid when it reaches farther from the skin than this share of its size."""
SOFTNESS = 3.0
"""Skin so many times farther than the part itself stands off still has a say. At 1 an eyeball
followed a closing lid."""
MOST_AROUND = 512
TOUCH = 0.1
"""A part is attached where it comes this close to the rest of its mesh, as a share of its size."""
TWIN_NEAR = 0.1
"""The twin of an attached part lies within this share of its size at the place it is attached.
Pairs are taken while each is the nearest left for the other: two rows of locks stand 0.02 apart,
so one that is nearest for two parts goes to the one that has nothing nearer."""
TWIN_SIZE = 3.0
"""A twin is at most so many times bigger or smaller."""
NEIGHBOURS = 32
ROUND = 0.07
"""A solid part is an eyeball when it is off a ball by less than this share of its radius on
average: eyes have 0.01, the inside of a mouth 0.13."""
CLOSE = 0.12
"""The lids are the skin that lies within this share of an eyeball's size of its front."""
CLEAR = 0.01
"""They stay in front of it by this share of its size, or by as little as they were."""
SEAT_ROUNDS = 6
ON_TRIANGLE = np.concatenate([np.eye(3), 0.5 * (1.0 - np.eye(3)), np.full((1, 3), 1.0 / 3.0)])
"""Places of a triangle of the skin that are watched: a lid is a few big polygons."""


def riders(mesh: Mesh) -> list[Index]:
    """The vertices of every part that is to ride along."""
    welded, place = weld(mesh, 1e-6 * mesh.diagonal)
    label = components(welded)[place]
    part = label[mesh.triangles[:, 0]]
    area = np.bincount(part, weights=face_areas(mesh), minlength=label.max() + 1)
    small = area < SMALL * area.max()
    if not small.any():
        return []
    skin = Surface(Mesh(mesh.points, mesh.triangles[~small[part]]))
    found = []
    for name in np.flatnonzero(small & (area > 0)):
        own = np.flatnonzero(label == name)
        size = np.linalg.norm(np.ptp(mesh.points[own], axis=0))
        if skin.closest(mesh.points[own]).distances.max() < NEAR * size:
            found.append(own)
    together = area[[label[own[0]] for own in found]].sum()
    return found if together < EXTRAS * area.sum() else []


def mirrored(mesh: Mesh) -> tuple[Index, NDArray[np.bool_]]:
    """`mirror_twins`, where a small separate part without twins does not count as missing them: a
    highlight on the same side of both eyes keeps its own move."""
    twin, found = mirror_twins(mesh)
    for part in riders(mesh):
        found[part] = True
    return twin, found


def counterparts(mesh: Mesh, parts: list[Index], target: Mesh) -> list[Index | None]:
    """The triangles of the target's own part for each of `parts`, None where it has none."""
    welded, place = weld(target, 1e-6 * target.diagonal)
    label = components(welded)[place][target.triangles[:, 0]]
    area = np.bincount(label, weights=face_areas(target))
    names = np.flatnonzero((area > 0) & (area < SMALL * area.max()))
    owned = [np.flatnonzero(label == name) for name in names]
    if not parts or not owned:
        return [None] * len(parts)
    middle, size = _boxes([mesh.points[part] for part in parts])
    own_middle, own_size = _boxes([target.points[target.triangles[own].ravel()] for own in owned])
    apart = cdist(middle, own_middle)
    ratio = np.maximum(size[:, None] / own_size, own_size / size[:, None])
    fits = (ratio <= ALIKE_SIZE) & (apart <= ALIKE_PLACE * size[:, None])
    rows, columns = linear_sum_assignment(np.where(fits, apart, 1e3))
    out: list[Index | None] = [None] * len(parts)
    for row, column in zip(rows, columns):  # noqa: B905
        if fits[row, column]:
            out[row] = owned[column]
    return out


def loose(mesh: Mesh) -> list[Index]:
    """The vertices of every separate part but the biggest."""
    welded, place = weld(mesh, 1e-6 * mesh.diagonal)
    label = components(welded)[place]
    area = np.bincount(label[mesh.triangles[:, 0]], weights=face_areas(mesh))
    return [np.flatnonzero(label == name) for name in np.argsort(-area)[1:] if area[name] > 0]


def twins(mesh: Mesh, parts: list[Index], target: Mesh) -> list[Index | None]:
    """The triangles of the target's own shell for each of `parts`, None where none is clearly it.

    A part is told by where it is attached to the rest of its mesh: there its twin begins too.
    The shell that the rest of the base lies on is nobody's twin.
    """
    out: list[Index | None] = [None] * len(parts)
    welded, place = weld(target, 1e-6 * target.diagonal)
    label = components(welded)[place]
    shell = label[target.triangles[:, 0]]
    if not parts or label.max() == 0:
        return out
    used = np.unique(target.triangles)
    tree = cKDTree(target.points[used])
    apart = np.concatenate(parts)
    rest = np.setdiff1d(np.arange(len(mesh.points)), apart)
    under = label[used[tree.query(mesh.points[rest])[1]]]
    main = np.bincount(under, minlength=label.max() + 1).argmax()

    names = np.setdiff1d(np.unique(shell), [main])
    column = np.full(label.max() + 1, -1, dtype=np.int64)
    column[names] = np.arange(len(names))
    low = np.full((label.max() + 1, 3), np.inf)
    high = np.full((label.max() + 1, 3), -np.inf)
    np.minimum.at(low, label[used], target.points[used])
    np.maximum.at(high, label[used], target.points[used])
    shell_size = np.linalg.norm(high - low, axis=1)[names]

    body = cKDTree(mesh.points[rest]) if len(rest) else None
    cost = np.full((len(parts), len(names)), np.inf)
    for row, part in enumerate(parts):
        points = mesh.points[part]
        size = np.linalg.norm(np.ptp(points, axis=0))
        if body is not None:
            joined = body.query(points)[0] <= TOUCH * size
            points = points[joined] if joined.sum() >= 3 else points
        _, near = tree.query(points, min(NEIGHBOURS, len(used)))
        for name in np.unique(column[label[used[near]]]):
            ratio = max(size, shell_size[name]) / max(min(size, shell_size[name]), 1e-30)
            if name >= 0 and ratio <= TWIN_SIZE:
                there = Surface(Mesh(target.points, target.triangles[shell == names[name]]))
                cost[row, name] = there.closest(points).distances.mean() / size

    cost[cost > TWIN_NEAR] = np.inf
    while np.isfinite(cost).any():
        best = cost.argmin(axis=1)
        rows = np.flatnonzero(np.isfinite(cost.min(axis=1)))
        mutual = rows[cost[:, best[rows]].argmin(axis=0) == rows]
        for row in mutual:
            out[row] = np.flatnonzero(shell == names[best[row]])
        cost[mutual] = np.inf
        cost[:, best[mutual]] = np.inf
    return out


def _boxes(clouds: list[Points]) -> tuple[Points, Points]:
    low = np.array([cloud.min(axis=0) for cloud in clouds])
    high = np.array([cloud.max(axis=0) for cloud in clouds])
    return 0.5 * (low + high), np.linalg.norm(high - low, axis=1)


def carry(mesh: Mesh, laid: Points, part: Index, skin: Index) -> Points:
    """Where the vertices of `part` go when the skin around moves from the mesh to `laid`.

    It takes the turn, size and shift of that skin. A part that hugs the skin follows its bends, a
    brow; a solid one goes as one piece, an eyeball.
    """
    points = mesh.points[part]
    reach = cKDTree(mesh.points[skin]).query(points)[0].max()
    softness = SOFTNESS * reach
    close = cKDTree(points).query(mesh.points[skin])[0] <= softness
    around = skin[close]
    around = around[:: 1 + len(around) // MOST_AROUND]
    before, after = mesh.points[around], laid[around]

    weight = 1.0 / (cdist(points, before, "sqeuclidean") + softness**2) ** 2
    corners = np.repeat(face_areas(mesh), 3)
    weight *= np.bincount(mesh.triangles.ravel(), corners, minlength=len(mesh.points))[around]
    weight /= weight.sum(axis=1, keepdims=True)
    if _is_solid(points, reach):
        weight = np.broadcast_to(weight.mean(axis=0), weight.shape)
    middle, goal = weight @ before, weight @ after
    turned = np.einsum("vs,si,sj->vij", weight, after, before, optimize=True)
    turned -= goal[:, :, None] * middle[:, None, :]
    left, stretch, right = np.linalg.svd(turned)
    mirrored = np.linalg.det(left @ right) < 0
    left[mirrored, :, 2] *= -1.0
    stretch[mirrored, 2] *= -1.0
    spread = weight @ (before**2).sum(axis=1) - (middle**2).sum(axis=1)
    size = stretch.sum(axis=1) / spread
    moved = np.einsum("vij,vj->vi", left @ right, points - middle)
    return np.asarray(goal + size[:, None] * moved)


def _is_solid(points: Points, reach: float) -> bool:
    return bool(reach > SOLID * np.linalg.norm(np.ptp(points, axis=0)))


def host(mesh: Mesh, part: Index, others: list[Index], skin: Index) -> Index:
    """The vertices `part` rides on: the skin, or a much bigger part that is nearer to it than the
    skin is, the eyeball under a highlight."""
    area = np.bincount(
        mesh.triangles.ravel(), np.repeat(face_areas(mesh), 3), minlength=len(mesh.points)
    )
    bigger = [other for other in others if area[part].sum() < SMALL * area[other].sum()]
    near = [cKDTree(mesh.points[on]).query(mesh.points[part])[0].max() for on in [skin, *bigger]]
    return [skin, *bigger][int(np.argmin(near))]


def seated(mesh: Mesh, laid: Points, part: Index, skin: NDArray[np.bool_]) -> Points:
    """`laid[part]`, and an eyeball there moved and shrunk as little as keeps its front behind the
    lids: laid onto flatter ones, they end up behind it."""
    points, now = mesh.points[part], laid[part]
    size = np.linalg.norm(np.ptp(points, axis=0))
    middle, radius, off = _ball(points)
    reach = cKDTree(mesh.points[skin]).query(points)[0].max()
    if off > ROUND or not _is_solid(points, reach):
        return now

    covers = mesh.triangles[skin[mesh.triangles[:, 0]]]
    places = np.einsum("kc,tcd->tkd", ON_TRIANGLE, mesh.points[covers]).reshape(-1, 3)
    before = np.linalg.norm(places - middle, axis=1) - radius
    lids = np.abs(before) < CLOSE * size
    lids &= cKDTree(points).query(places)[0] < 2.0 * CLOSE * size
    if not lids.any():
        return now
    after = np.einsum("kc,tcd->tkd", ON_TRIANGLE, laid[covers]).reshape(-1, 3)[lids]
    least = np.minimum(before[lids], CLEAR * size)
    grown = np.linalg.norm(np.ptp(now, axis=0)) / size
    middle, radius, _ = _ball(now)

    for _ in range(SEAT_ROUNDS):
        away = after - middle
        distance = np.linalg.norm(away, axis=1)
        missing = grown * least - (distance - radius)
        if missing.max() < 1e-3 * radius:
            break
        ways = np.column_stack([away / distance[:, None], np.ones(len(away))])
        step = _least_step(-ways, missing)
        now = middle + step[:3] + (1.0 + step[3] / radius) * (now - middle)
        middle, radius = middle + step[:3], radius + step[3]
    return now


def _ball(points: Points) -> tuple[Points, float, float]:
    """The ball nearest to the points: its middle, its radius, and how far they are off it on
    average, as a share of the radius."""
    start, size = points.mean(axis=0), np.linalg.norm(np.ptp(points, axis=0))
    seen = (points - start) / size
    rows = np.column_stack([2.0 * seen, np.ones(len(seen))])
    found, *_ = np.linalg.lstsq(rows, (seen**2).sum(axis=1), rcond=None)
    radius = float(np.sqrt(found[3] + found[:3] @ found[:3]))
    off = np.abs(np.linalg.norm(seen - found[:3], axis=1) / radius - 1.0).mean()
    return start + size * found[:3], radius * size, float(off)


def _least_step(ways: Points, least: NDArray[np.float64]) -> NDArray[np.float64]:
    """The shortest x with `ways @ x >= least` (Lawson and Hanson's least distance programming)."""
    goal = np.zeros(ways.shape[1] + 1)
    goal[-1] = 1.0
    unit = max(float(np.abs(least).max()), 1e-30)
    matrix = np.vstack([ways.T, least / unit])
    share, _ = nnls(matrix, goal)
    off = matrix @ share - goal
    assert off[-1] < 0, "a smaller ball farther back always keeps its distance"
    return np.asarray(-off[:-1] / off[-1] * unit)


def apart(
    mesh: Mesh, target: Mesh, asked: NDArray[np.bool_]
) -> tuple[list[Index], list[Index | None]]:
    """The parts that leave the solve of the skin, and the triangles of the target each has for
    itself: not the ones with a vertex in `asked`, which the caller holds or has put marks on.

    Small parts beside the skin go onto their counterpart or ride with the skin. Any other part,
    and a small one without a counterpart, is laid onto its twin on the target alone; when most
    have one, the target is made of the same parts, and those without a twin ride instead of
    looking for a place on it.
    """
    hanging = [part for part in loose(mesh) if not asked[part].any()]
    small = [part for part in riders(mesh) if not asked[part].any()]
    owned = dict(zip([part[0] for part in small], counterparts(mesh, small, target)))  # noqa: B905
    taken = {own[0] for own in owned.values() if own is not None}
    alone = [part for part in hanging if owned.get(part[0]) is None]
    theirs = dict(zip([part[0] for part in alone], twins(mesh, alone, target)))  # noqa: B905
    theirs = {first: own for first, own in theirs.items() if own is not None}
    theirs = {first: own for first, own in theirs.items() if own[0] not in taken}

    parts, own_of = [], []
    for part in hanging:
        own = owned.get(part[0])
        own = theirs.get(part[0]) if own is None else own
        if own is not None or part[0] in owned or 2 * len(theirs) > len(alone):
            parts.append(part)
            own_of.append(own)
    return parts, own_of
