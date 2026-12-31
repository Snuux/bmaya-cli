"""How far two surfaces lie from each other, whatever their topology, and the separate places where
they come apart most. In numpy, no maya import."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.nearest import Hits, Surface

# Shares of the diagonal of the first surface.
STEP = 1 / 64
CELL = 1 / 48
APART = 0.05
MOST_SAMPLES = 150_000
"""Middles of small triangles are looked at only while there are fewer points than this."""
MOST_STEPS = 32
SADDLE = 0.7
"""Two high places are two when the way between them goes below this share of the lower one."""
LEAST_SHARE = 0.1
HALF = 0.5


class Mesh(NamedTuple):
    points: np.ndarray
    triangles: np.ndarray


class Fine(NamedTuple):
    """A mesh whose big triangles are cut into a grid. The first points are those of the mesh;
    `steps` says in how many parts a side of each triangle is cut, `starts` where its grid
    begins, -1 for a triangle left whole."""

    points: np.ndarray
    triangles: np.ndarray
    steps: np.ndarray
    starts: np.ndarray


class Place(NamedTuple):
    """A place where a value is high: the number of its highest sample, and how far the samples
    over half of that reach. In `worst_places` only those the surface joins to it count."""

    sample: int
    value: float
    span: float


class Side(NamedTuple):
    """One surface seen from the other: its samples, their distances, and what they meet there.
    `lean` is the cosine between the way from there to the sample and the way the other surface
    faces: above 0 the sample lies in front of it, below behind it, near 0 past an open edge."""

    spots: np.ndarray
    distances: np.ndarray
    hits: Hits
    lean: np.ndarray


class Gap(NamedTuple):
    """`there` goes from the first mesh to the second, `back` from the second to the first;
    `paint` has the largest distance met at every point of `fine`, the first mesh. `cut` is the
    second mesh, where the samples of `back` are."""

    fine: Fine
    there: Side
    back: Side
    paint: np.ndarray
    cut: Fine


def diagonal(points: np.ndarray) -> float:
    return float(np.linalg.norm(np.ptp(points, axis=0))) if len(points) else 0.0


def longest_edges(mesh: Mesh) -> np.ndarray:
    corners = mesh.points[mesh.triangles]
    return np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2).max(axis=1)


def refined(mesh: Mesh, step: float) -> Fine:
    """Cuts every triangle with an edge longer than the step, so the middle of a big face is looked
    at too."""
    edges = longest_edges(mesh)
    steps = np.clip(np.ceil(edges / max(step, 1e-12)), 1, MOST_STEPS).astype(np.int64)
    points = [mesh.points]
    triangles = [mesh.triangles[steps == 1]]
    starts = np.full(len(steps), -1, dtype=np.int64)
    count = len(mesh.points)
    for size in np.unique(steps[steps > 1]).tolist():
        faces = np.flatnonzero(steps == size)
        shares, small = grid(size)
        corners = mesh.points[mesh.triangles[faces]]
        points.append(np.einsum("gk,fkx->fgx", shares, corners).reshape(-1, 3))
        starts[faces] = count + np.arange(len(faces)) * len(shares)
        triangles.append((starts[faces][:, None, None] + small[None]).reshape(-1, 3))
        count += len(faces) * len(shares)
    return Fine(np.concatenate(points), np.concatenate(triangles), steps, starts)


def grid(size: int) -> tuple[np.ndarray, np.ndarray]:
    """The corner shares of the points of a triangle cut into `size` parts a side, and its small
    triangles. Point `i, j` has the shares i / size and j / size of the second and third corner."""
    spots = [(i, j) for i in range(size + 1) for j in range(size + 1 - i)]
    number = {spot: index for index, spot in enumerate(spots)}
    small = []
    for i, j in spots:
        if i + j < size:
            small.append((number[i, j], number[i + 1, j], number[i, j + 1]))
        if i + j < size - 1:
            small.append((number[i + 1, j], number[i + 1, j + 1], number[i, j + 1]))
    shares = np.array([(size - i - j, i, j) for i, j in spots]) / size
    return shares, np.array(small, dtype=np.int64)


def point_normals(mesh: Mesh) -> np.ndarray:
    """The normal of every point from the faces around it, bigger faces counting more."""
    corners = mesh.points[mesh.triangles]
    across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    total = np.zeros_like(mesh.points)
    for corner in range(3):
        for axis in range(3):
            total[:, axis] += np.bincount(
                mesh.triangles[:, corner], weights=across[:, axis], minlength=len(total)
            )
    lengths = np.linalg.norm(total, axis=1, keepdims=True)
    return total / np.maximum(lengths, 1e-30)


def side_of(samples: np.ndarray, mesh: Mesh, surface: Surface) -> Side:
    hits = surface.closest(samples)
    normals = point_normals(mesh)[mesh.triangles[hits.triangles]]
    facing = np.einsum("nk,nkx->nx", hits.shares, normals)
    ahead = np.einsum("nx,nx->n", samples - hits.points, facing)
    lengths = hits.distances * np.linalg.norm(facing, axis=1)
    return Side(samples, hits.distances, hits, ahead / np.maximum(lengths, 1e-30))


def samples_of(fine: Fine) -> np.ndarray:
    """The points of a cut mesh, and the middles of its triangles when there is room for them."""
    if len(fine.points) + len(fine.triangles) > MOST_SAMPLES:
        return fine.points
    return np.concatenate([fine.points, fine.points[fine.triangles].mean(axis=1)])


def between(one: Mesh, other: Mesh) -> Gap:
    fine = refined(one, STEP * diagonal(one.points))
    there = side_of(samples_of(fine), other, Surface(*other))
    cut = refined(other, STEP * diagonal(other.points))
    back = side_of(samples_of(cut), one, Surface(*one))

    count = len(fine.points)
    paint = there.distances[:count].copy()
    middles = there.distances[count:]
    if len(middles):
        np.maximum.at(paint, fine.triangles.ravel(), np.repeat(middles, 3))
    np.maximum.at(paint, grid_points(fine, one, back.hits), back.distances)
    return Gap(fine, there, back, paint, cut)


def grid_points(fine: Fine, mesh: Mesh, hits: Hits) -> np.ndarray:
    """The point of the cut mesh nearest to each place met on the mesh itself."""
    faces = hits.triangles
    steps = fine.steps[faces]
    i = np.rint(hits.shares[:, 1] * steps).astype(np.int64)
    j = np.minimum(np.rint(hits.shares[:, 2] * steps).astype(np.int64), steps - i)
    in_grid = fine.starts[faces] + i * (steps + 1) - i * (i - 1) // 2 + j
    corner = mesh.triangles[faces, hits.shares.argmax(axis=1)]
    return np.where(fine.starts[faces] < 0, corner, in_grid)


def seen_from(eye: np.ndarray, mesh: Mesh, spots: np.ndarray) -> float:
    """The share of the spots that nothing of the mesh hides from far off in that direction."""
    side = np.cross(eye, np.eye(3)[int(np.abs(eye).argmin())])
    side = side / np.linalg.norm(side)
    turn = np.stack([side, np.cross(eye, side), eye])
    corners = (mesh.points @ turn.T)[mesh.triangles]
    low, high = corners.min(axis=1), corners.max(axis=1)
    lift = 1e-3 * diagonal(mesh.points)
    clear = 0
    for x, y, depth in spots @ turn.T:
        over = high[:, 2] > depth + lift
        over &= (low[:, 0] <= x) & (high[:, 0] >= x) & (low[:, 1] <= y) & (high[:, 1] >= y)
        clear += not covered(corners[over], (x, y), depth + lift)
    return clear / len(spots)


def covered(corners: np.ndarray, at: tuple[float, float], depth: float) -> bool:
    """True when one of the triangles lies over the point, deeper toward the eye than `depth`."""
    first, one, two = corners[:, 0], corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    x, y = at[0] - first[:, 0], at[1] - first[:, 1]
    area = one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]
    flat = np.abs(area) < 1e-12
    area = np.where(flat, 1.0, area)
    u = (x * two[:, 1] - y * two[:, 0]) / area
    v = (one[:, 0] * y - one[:, 1] * x) / area
    inside = ~flat & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0)
    return bool((inside & (first[:, 2] + u * one[:, 2] + v * two[:, 2] > depth)).any())


def usual(distances: np.ndarray) -> tuple[float, float, float]:
    """The middle distance, the one that 95 of 100 samples are under, and the largest."""
    if not len(distances):
        return 0.0, 0.0, 0.0
    middle, most = np.percentile(distances, (50, 95))
    return float(middle), float(most), float(distances.max())


def worst_places(gap: Gap, least: float, limit: int) -> list[tuple[Side, Place]]:
    """The separate places of both ways together, the largest distance first. What the second mesh
    has is placed where it is nearest on the first one, so a place seen both ways counts once."""
    spots = np.concatenate([gap.there.spots, gap.back.hits.points])
    values = np.concatenate([gap.there.distances, gap.back.distances])
    size = diagonal(gap.fine.points)
    found = []
    first = len(gap.there.spots)
    for place in places(spots, values, least, size, limit):
        side, fine, sample = gap.there, gap.fine, place.sample
        if sample >= first:
            side, fine, sample = gap.back, gap.cut, sample - first
        span = spot_size(fine, side.distances, sample, HALF * place.value)
        found.append((side, Place(sample, place.value, span)))
    return found


def spot_size(fine: Fine, distances: np.ndarray, sample: int, least: float) -> float:
    """How wide the spot of a sample is: the part of the surface around it that is `least` or
    further off and joined to it. What lies near in space but not on the surface does not count."""
    count = len(fine.points)
    if sample >= count:
        corners = fine.triangles[sample - count]
        sample = int(corners[distances[corners].argmax()])
        if distances[sample] < least:
            return diagonal(fine.points[corners])

    # A cut triangle has points of its own along its sides: those on one spot are one point.
    step = max(diagonal(fine.points) * 1e-7, 1e-12)
    _, first, welded = np.unique(
        np.round(fine.points / step), axis=0, return_index=True, return_inverse=True
    )
    welded = welded.ravel()
    over = distances[:count][first] >= least
    triangles = welded[fine.triangles]
    triangles = triangles[over[triangles].sum(axis=1) >= 2]

    reached = np.zeros(len(first), dtype=bool)
    reached[welded[sample]] = True
    while True:
        met = triangles[reached[triangles].any(axis=1)].ravel()
        new = met[over[met] & ~reached[met]]
        if not len(new):
            return diagonal(fine.points[first[reached]])
        reached[new] = True


def places(
    spots: np.ndarray, values: np.ndarray, least: float, size: float, limit: int, gap: float = 0.0
) -> list[Place]:
    """Separate high places of a value known at points of a surface `size` big: not the points
    around the same peak. `gap` is how far a point may be from the next one."""
    if not len(values):
        return []
    least = max(least, LEAST_SHARE * float(values.max()))
    high = np.flatnonzero(values >= least)
    if not len(high):
        return []
    cell = max(CELL * size, gap, 1e-12)
    keys = np.floor(spots[high] / cell).astype(np.int64)
    cells, member = np.unique(keys, axis=0, return_inverse=True)
    member = member.ravel()
    order = np.lexsort((-values[high], member))
    tops = high[order[np.r_[True, member[order][1:] != member[order][:-1]]]]

    peaks = climbed([tuple(each) for each in cells.tolist()], values[tops])
    found: list[Place] = []
    apart = max(APART * size, 2.0 * gap)
    for peak in sorted(set(peaks), key=lambda each: -values[tops[each]]):
        sample = int(tops[peak])
        near = [float(np.linalg.norm(spots[sample] - spots[each.sample])) for each in found]
        if near and min(near) < apart:
            continue
        own = high[np.array(peaks)[member] == peak]
        own = own[values[own] >= HALF * values[sample]]
        found.append(Place(sample, float(values[sample]), diagonal(spots[own])))
        if len(found) == limit:
            break
    return found


def climbed(cells: list[tuple[int, int, int]], values: np.ndarray) -> list[int]:
    """The peak every cell belongs to. The cells are taken from the highest down: one that touches
    no other yet is a new peak, and a peak met by a higher one over a shallow dip is part of it."""
    number = {cell: index for index, cell in enumerate(cells)}
    owner = [-1] * len(cells)
    over: dict[int, int] = {}

    def top(peak: int) -> int:
        while peak in over:
            peak = over[peak]
        return peak

    steps = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if x or y or z]
    for index in np.argsort(-values, kind="stable").tolist():
        x, y, z = cells[index]
        beside = [number.get((x + dx, y + dy, z + dz), -1) for dx, dy, dz in steps]
        met = {top(owner[each]) for each in beside if each >= 0 and owner[each] >= 0}
        if not met:
            owner[index] = index
            continue
        highest = max(met, key=lambda peak: float(values[peak]))
        owner[index] = highest
        for peak in met - {highest}:
            if values[index] >= SADDLE * values[peak]:
                over[peak] = highest
    return [top(each) for each in owner]
