"""Where a part could lie on a target whose size, turn and place are unknown.

Two points of a surface with their normals make three angles that no move, turn or size changes.
Every such pair of the target is looked up among the pairs of the base, and each match says which
point of the base lies here, how the base is turned about the normal and how big it is. A place
where many pairs say the same is a guess worth checking (point pair features, Drost 2010, with the
size as one more unknown).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, Points
from bmaya_bridge.wrapping.surface import threads

LEVEL_STEP = float(np.sqrt(2.0))
"""The target is read at spacings this many times apart, one for every size the part may have."""
SHELL = (4.0, 8.0)
"""A point of the target is paired with those this many spacings away: on a part of the right size
they lie a quarter to a half of its diagonal apart, so most of them are still on the part."""
ANGLE_BIN = np.radians(12.0)
"""Finer bins lose the pairs of a noisy scan, wider ones match everything smooth with everything."""
BINS = int(np.ceil(np.pi / ANGLE_BIN))
TURNS = 24
SIZE_STEP = float(np.log(LEVEL_STEP) / 4.0)
SIZES = 3
"""Bins of size on either side of the level's own, `SIZE_STEP` apart: past half a level."""
SIZE_BINS = 2 * SIZES + 1
LENGTHS = int(np.ceil(np.log(SHELL[1] / SHELL[0]) / SIZE_STEP))
"""Bins of distance between the two points of a pair of the target."""
PARTNERS = 48
"""Pairs counted per point of the target; more of them say the same again."""
REFS_SHARE = 48
"""One point in so many of a level asks where it lies on the base: a part of the level's size has
some 350 points, so seven of them ask."""
REFS_LEAST = 96
TALLEST = 8
"""Bins of an asking point that are looked at together with the bins beside them."""
GUESSES = 2
"""Places a point may name: the second one is the other side of a shape that is alike twice."""
AT_ONCE = 64
"""Asking points counted in one go, by one thread."""


@dataclass(frozen=True)
class Guess:
    """The target is the base made `scale` times bigger, turned by `rotation` and put at `offset`;
    `votes` pairs said so."""

    scale: float
    rotation: NDArray[np.float64]
    offset: NDArray[np.float64]
    votes: int


@dataclass(frozen=True)
class Level:
    """Points of a surface about `spacing` apart, each with the mean normal of its surroundings."""

    points: Points
    normals: Points
    spacing: float

    @cached_property
    def tree(self) -> cKDTree:
        return cKDTree(self.points)

    @cached_property
    def frames(self) -> NDArray[np.float64]:
        """For every point three unit rows: its normal and two directions across it."""
        normal = self.normals
        helper = np.zeros_like(normal)
        helper[np.arange(len(normal)), np.abs(normal).argmin(axis=1)] = 1.0
        second = np.cross(normal, helper)
        second /= np.linalg.norm(second, axis=1, keepdims=True)
        return np.stack([normal, second, np.cross(normal, second)], axis=1)


def thinned(points: Points, normals: Points, spacing: float) -> Level:
    """One point for every cell of a grid and every side of the surface in it: the two sides of a
    finger or of a sheet of cloth stay apart."""
    cell = np.floor((points - points.min(axis=0)) / spacing).astype(np.int64)
    axis = np.abs(normals).argmax(axis=1)
    side = 2 * axis + (normals[np.arange(len(normals)), axis] > 0)
    key = ((cell[:, 0] << 42) | (cell[:, 1] << 22) | (cell[:, 2] << 3)) | side
    _, inverse = np.unique(key, return_inverse=True)
    inverse = inverse.ravel()

    count = np.bincount(inverse)
    at = np.stack([np.bincount(inverse, weights=points[:, k]) for k in range(3)], axis=1)
    normal = np.stack([np.bincount(inverse, weights=normals[:, k]) for k in range(3)], axis=1)
    length = np.linalg.norm(normal, axis=1)
    kept = length > 0.5 * count
    return Level(at[kept] / count[kept, None], normal[kept] / length[kept, None], float(spacing))


def _features(
    level: Level, first: Index, second: Index
) -> tuple[Index, NDArray[np.float64], NDArray[np.float64]]:
    """Of every pair: the bin of its three angles, the turn of the second point about the normal
    of the first, and the logarithm of the distance in spacings."""
    step = level.points[second] - level.points[first]
    apart = np.maximum(np.linalg.norm(step, axis=1), 1e-30)
    toward = step / apart[:, None]
    frame = level.frames[first]
    along = np.einsum("pij,pj->pi", frame, toward)
    other = level.normals[second]
    cosines = np.stack(
        [
            along[:, 0],
            np.einsum("ij,ij->i", other, toward),
            np.einsum("ij,ij->i", frame[:, 0], other),
        ],
        axis=1,
    )
    angles = np.arccos(np.clip(cosines, -1.0, 1.0))
    bins = np.minimum((angles / ANGLE_BIN).astype(np.int64), BINS - 1)
    key = (bins[:, 0] * BINS + bins[:, 1]) * BINS + bins[:, 2]
    return key, np.arctan2(along[:, 2], along[:, 1]), np.log(apart / level.spacing)


class Pairs:
    """The pairs of points of the base, filed by their angles and their distance."""

    def __init__(self, level: Level) -> None:
        self.level = level
        near = SHELL[0] * np.exp(-SIZES * SIZE_STEP)
        self.lengths = LENGTHS + 2 * SIZES
        far = near * np.exp(self.lengths * SIZE_STEP) * level.spacing
        found = level.tree.query_pairs(far, output_type="ndarray")
        found = np.concatenate([found, found[:, ::-1]])
        angles, turn, size = _features(level, found[:, 0], found[:, 1])
        length = np.floor((size - np.log(near)) / SIZE_STEP).astype(np.int64)
        real = (length >= 0) & (length < self.lengths)

        key = angles[real] * self.lengths + length[real]
        order = np.argsort(key, kind="stable")
        count = np.bincount(key, minlength=BINS**3 * self.lengths)
        self.offset = np.concatenate([[0], np.cumsum(count)])
        """Where the pairs of every key start; a key is the bin of angles and then of distance."""
        where = found[real][order, 0] * (TURNS * SIZE_BINS) + 2 * SIZES - length[real][order]
        self.where = where.astype(np.int32)
        """The bin a pair votes for, but for the turn and the distance of the pair that asks."""
        self.turn = _fine_turn(turn[real][order])


def _fine_turn(turn: NDArray[np.float64]) -> NDArray[np.int32]:
    """In half bins, so that the difference of two is right to within one bin."""
    return np.asarray(np.floor(np.mod(turn, 2.0 * np.pi) * (TURNS / np.pi)), dtype=np.int32)


def guesses(base: Pairs, level: Level, seed: int = 0) -> list[Guess]:
    """Where the points of this level of the target say the base lies, if it is of this level's
    size: its points as far apart, in the target's lengths, as the level's, give or take half a
    level."""
    count = len(level.points)
    if count < 8:
        return []
    rng = np.random.default_rng(seed)
    asking = min(count, max(REFS_LEAST, count // REFS_SHARE))
    refs = np.sort(rng.choice(count, asking, replace=False))
    near, far = SHELL[0] * level.spacing, SHELL[1] * level.spacing
    around = level.tree.query_ball_point(level.points[refs], far, workers=threads(asking))
    lengths = np.fromiter((len(found) for found in around), dtype=np.int64, count=asking)
    second = np.fromiter((i for found in around for i in found), dtype=np.int64)
    first = np.repeat(np.arange(asking), lengths)

    apart = np.linalg.norm(level.points[second] - level.points[refs[first]], axis=1)
    use = apart >= near
    first, second = first[use], second[use]
    crowd = np.bincount(first, minlength=asking)[first]
    use = rng.random(len(first)) * crowd < PARTNERS
    first, second = first[use], second[use]

    step = AT_ONCE

    def some(low: int) -> list[Guess]:
        chunk = (first >= low) & (first < low + step)
        now = refs[low : low + step]
        return _peaks(
            base, level, now, *_votes(base, level, now, first[chunk] - low, second[chunk])
        )

    with ThreadPoolExecutor(threads(asking * PARTNERS * 64)) as pool:
        found = list(pool.map(some, range(0, asking, step)))
    return [guess for part in found for guess in part]


def _votes(
    base: Pairs, level: Level, asking: Index, first: Index, second: Index
) -> tuple[Index, Index]:
    """The bins that got votes, in rising order, and how many each: a bin is an asking point, the
    point of the base it lies on, the turn and the size."""
    room = len(base.level.points) * TURNS * SIZE_BINS
    angles, turn, size = _features(level, asking[first], second)
    length = np.floor((size - np.log(SHELL[0])) / SIZE_STEP).astype(np.int64)
    length = np.clip(length, 0, LENGTHS - 1)
    key = angles * base.lengths + length

    # the pairs of the base that are as long, or up to SIZES bins shorter or longer, lie in a row
    start = base.offset[key]
    matches = base.offset[key + SIZE_BINS] - start
    pair = np.repeat(np.arange(len(key), dtype=np.int32), matches)
    entry = np.arange(len(pair), dtype=np.int32) + np.repeat(
        (start - np.cumsum(matches) + matches).astype(np.int32), matches
    )
    turned = np.mod(_fine_turn(turn)[pair] - base.turn[entry], 2 * TURNS) // 2
    own = (first * room + length).astype(np.int32)
    bins, votes = np.unique(own[pair] + base.where[entry] + turned * SIZE_BINS, return_counts=True)
    return bins.astype(np.int64), votes


def _peaks(base: Pairs, level: Level, asking: Index, bins: Index, votes: Index) -> list[Guess]:
    """The best bins of every asking point, each on another point of the base. The votes of the
    bins beside one count for it: a true place seldom falls into the middle of a bin."""
    points_of_base = len(base.level.points)
    room = points_of_base * TURNS * SIZE_BINS
    row = bins // room
    order = np.lexsort((-votes, row))
    starts = np.flatnonzero(np.r_[True, row[order][1:] != row[order][:-1]])
    rank = np.arange(len(order)) - np.repeat(starts, np.diff(np.r_[starts, len(order)]))
    tall = order[rank < TALLEST]

    row = row[tall]
    point, turn, size = np.unravel_index(bins[tall] % room, (points_of_base, TURNS, SIZE_BINS))
    total, turned, grown = np.zeros(len(tall)), np.zeros(len(tall)), np.zeros(len(tall))
    for turn_by in (-1, 0, 1):
        for size_by in (-1, 0, 1):
            beside = (point * TURNS + (turn + turn_by) % TURNS) * SIZE_BINS + size + size_by
            at = np.minimum(np.searchsorted(bins, row * room + beside), len(bins) - 1)
            real = (bins[at] == row * room + beside) & (size + size_by >= 0)
            count = np.where(real & (size + size_by < SIZE_BINS), votes[at], 0)
            total += count
            turned += turn_by * count
            grown += size_by * count
    turn_at = (turn + 0.5 + turned / total) * 2.0 * np.pi / TURNS
    size_at = (size - SIZES + grown / total) * SIZE_STEP

    out = []
    left = np.ones(len(tall), dtype=bool)
    for _ in range(GUESSES):
        some = np.flatnonzero(left)
        some = some[np.lexsort((-total[some], row[some]))]
        best = some[np.r_[True, row[some][1:] != row[some][:-1]][: len(some)]]
        for k in best:
            found = _guess(base.level, level, point[k], asking[row[k]], turn_at[k], size_at[k])
            out.append(Guess(found.scale, found.rotation, found.offset, int(total[k])))
        taken = np.full(len(asking), -1, dtype=np.int64)
        taken[row[best]] = point[best]
        left &= point != taken[row]
    return out


def _guess(base: Level, level: Level, point: int, asking: int, turn: float, size: float) -> Guess:
    c, s = np.cos(turn), np.sin(turn)
    about_normal = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])
    rotation = np.einsum("ji,jk,kl->il", level.frames[asking], about_normal, base.frames[point])
    scale = level.spacing / base.spacing * float(np.exp(size))
    offset = level.points[asking] - scale * np.einsum("ij,j->i", rotation, base.points[point])
    return Guess(scale, rotation, offset, 0)
