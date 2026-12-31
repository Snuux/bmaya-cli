"""A part of a model finds its place, turn and size on a target: a head on a whole figure, a hand
on another hand that is bigger, turned and cut elsewhere.

Guesses come from `pairvotes`. Each is checked roughly, the best are settled by small steps with
the size free, and the few that are left are measured on the meshes themselves: how far the base
is from the target, and how far the target's own part is from the base.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import cached_property

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.align import Fit, Matrix, Other, Similarity, spread_out, umeyama
from bmaya_bridge.wrapping.belongs import own_part
from bmaya_bridge.wrapping.borders import Borders, rims
from bmaya_bridge.wrapping.facing import Facing
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, face_areas, sample_surface
from bmaya_bridge.wrapping.pairvotes import LEVEL_STEP, Guess, Level, Pairs, guesses, thinned
from bmaya_bridge.wrapping.riding import riders
from bmaya_bridge.wrapping.surface import Surface, threads

Mask = NDArray[np.bool_]

POINTS = 256
"""The base is read at about this many points, whatever its size: a hand is its palm, its back and
its fingers, not its nails. Finer, and a scan's noise turns the normals; coarser, and a head is a
ball."""
SMALLEST = 64
"""A part is looked for down to this share of the target's surface, one in so many: a hand has a
thirtieth of a figure, an ear of a head a fortieth. The search takes twice as long for every
halving."""
BIGGEST = 2.0
"""And up to this many times the target's surface: a target cut shorter than the base."""
PER_CELL = 8
"""Samples of the target for each point of a level."""
FINER = 2
"""Levels below the one a guess came from, where its distances are measured: half the spacing."""
CAP = 0.1
"""No distance counts for more than this share of the base's diagonal: past it a spot is simply
not on the target, however far."""
LOOKS = 0.3
"""Two places are the same side of a surface when their normals are within 72 degrees."""
THREADS = 8
"""Guesses settled at once."""
ROUGHLY = 96
"""Points of the base that say whether a guess is worth settling."""
SETTLED = 40
"""Guesses that are settled, the best of the rough check."""
MEASURED = 4
"""Places measured on the meshes."""
SETTLED_WELL = 10
"""Of these the best go on at twice the detail."""
ROUNDS_FIRST = 12
ROUNDS = 24
STAGES = ((False, SETTLED_WELL, ROUNDS_FIRST), (True, MEASURED, ROUNDS), (True, MEASURED, ROUNDS))
"""How the guesses settle: at the detail of the search or twice as fine, how many go on, and the
rounds. The last stage starts where the one before ended, with the far reach again: a guess that
was a quarter off in size came 2 % short of its place in one go and 0.1 % in two."""
BACK = 4
"""Points of the target led to the base while a guess settles, for each point of the base: round
a hand on a figure lie ten times as many, most of them on the arm and the hip."""
REACH = (2.0, 0.5)
"""How far a point looks for its counterpart while a guess settles, first and last, in `CAP`s."""
SAME_PLACE = 0.15
"""Two places are one when the base's middle lies this close, in base diagonals,"""
SAME_TURN = float(np.radians(25.0))
"""it is turned alike,"""
SAME_SIZE = 1.2
"""and its size differs by less than this factor."""
BASE_SAMPLES = 4000
BORDER = 0.25
"""A spot of the base past an open border of the target costs this share of a spot that is off
it: a target cut shorter is no fault, but a base that hangs out of the target mostly is."""
ROOM = 0.15
"""The target counts within this many base diagonals of the base: past the strip that `belongs`
keeps beyond a cut end."""
CUT = 0.3
"""An open border of the base is a cut end when it is longer than this share of the diagonal: a
neck has 0.8, a wrist 0.5, an eye hole of a head 0.2, of a body 0.04."""
SNUG = 0.1
"""Two things that fit this well as they stand are left so, and so are two without a cut end,
however they fit: a body on its scan has 0.07 to 0.35."""
POOR = 0.25
"""And past this they are searched as a part and its target, though no cut end is left alone: a
hand with its wrist cut longer, sized by its height, has 0.29, an ear on the piece around the ear
of a head that lies on its back the same; clothes on other clothes 0.13 to 0.18."""
BETTER = 0.9
"""A part's own place is taken when it fits this much better than the target as it stands,"""
MUCH_BETTER = 0.5
"""and what looked like two whole figures is a part after all only when it fits this much better:
the same hand with a longer wrist goes from 0.29 to 0.03."""
ALIKE = 1.2
"""Two places are alike when the worse one is off by less than this many times the better: the
other hand of a figure is 1.8 times worse, the back of a head 1.5 times,"""
SAME_FIT = 0.01
"""or by this little: the same head meshed twice differs by 0.004."""
ONE_PLACE = float(np.radians(60.0))
"""Among the places found, one with the same middle and size turned less than this is the same
place settled worse, not another one: the back of a head is half a turn away."""
MARK_NEAR = 0.25
"""A place agrees with a mark that lands this close to it, in diagonals of the base there."""
TRIANGLES = 30000
"""A piece of the target with more than twice this many triangles is measured as about this many:
their edges are then about 1.5 % of the base's diagonal, a seventh of `CAP`."""
COVERED = 0.5
"""A target is no bigger thing than the base when this share of its surface has the base within
`CAP`: a figure sized to the height of a head stands inside it, far from its skin."""


@dataclass(frozen=True)
class Seat:
    """A place for the base on the target. `onto` takes the base there, in the frame the target
    came in; `misfit` is 0 where both lie on each other and 1 where nothing does."""

    onto: Similarity
    misfit: float


def _rim(mesh: Mesh, spacing: float) -> cKDTree | None:
    """Points along the open borders, no farther apart than `spacing`."""
    t = mesh.triangles
    sides = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    low, high = sides.min(axis=1), sides.max(axis=1)
    _, first, count = np.unique(
        low * len(mesh.points) + high, return_index=True, return_counts=True
    )
    ends = mesh.points[sides[first[count == 1]]]
    if not len(ends):
        return None
    long = np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1)
    pieces = np.maximum(np.ceil(long / spacing).astype(np.int64), 1)
    edge = np.repeat(np.arange(len(ends)), pieces)
    share = (np.arange(len(edge)) - np.repeat(np.cumsum(pieces) - pieces, pieces)) / pieces[edge]
    return cKDTree(ends[edge, 0] + share[:, None] * (ends[edge, 1] - ends[edge, 0]))


def placed(
    base: Mesh,
    target: Mesh,
    standing: Fit,
    up: int,
    scale: float,
    flip: bool,
    base_marks: Points | None,
    target_marks: Points | None,
) -> Fit:
    """`standing` when base and target are the same thing from end to end, else the base's own
    place on the target: by the marks when they span the base, by its shape otherwise, and then a
    mark or two choose among the places that are alike. The other facing of a part, half a turn
    about `up`, is only looked for when `flip` asks for it."""
    as_it_is = standing.transform.inverse()
    whole = Fitness(base)
    stands = target.moved(standing.transform.apply(target.points))
    stood = whole.measure(stands, face_areas(target) * standing.transform.scale**2)
    as_it_stands = replace(standing, misfit=stood.misfit)
    if stood.whole and (stood.misfit < SNUG or not whole.cuts.any()):
        return as_it_stands

    finder = Finder(base, target)
    diagonal = base.diagonal

    def agrees(onto: Similarity) -> bool:
        if base_marks is None or target_marks is None:
            return True
        apart = np.linalg.norm(onto.apply(base_marks) - target_marks, axis=1)
        return bool(apart.max() < MARK_NEAR * onto.scale * diagonal)

    how = "part"
    if base_marks is not None and target_marks is not None and spread_out(base_marks, base):
        if stood.whole:
            return as_it_stands
        marked = umeyama(base_marks, target_marks)
        settled = finder.seat_from(marked)
        found = [settled if agrees(settled.onto) else Seat(marked, finder.measure(marked).misfit)]
        how = "points"
    else:
        found = [finder.seat_from(as_it_is)] if stood.whole else []
        found = [seat for seat in found if agrees(seat.onto)]
        if not stood.whole or stood.misfit > POOR:
            found += finder.seats(agrees)
        found = finder.apart(sorted(found, key=lambda seat: seat.misfit))
    better = MUCH_BETTER if stood.whole else BETTER
    if not found or (how == "part" and found[0].misfit > better * stood.misfit):
        return as_it_stands

    best = found[0]
    middle = finder.middle
    grown = Similarity(scale, np.eye(3), middle - scale * middle)
    other_way = best
    if flip:
        half_turn = -np.eye(3)
        half_turn[up, up] = 1.0
        turned = Similarity(1.0, half_turn, middle - _turned(middle[None], half_turn)[0])
        other_way = finder.seat_from(best.onto.after(turned.inverse()))
    alike = [seat for seat in found[1:] if _alike(seat.misfit, best.misfit)]
    named = [best, *alike] if alike else []
    here = [same(seat.onto, best.onto, middle, diagonal, np.pi) for seat in alike]
    return Fit(
        grown.after(best.onto.inverse()),
        best.misfit,
        any(here),
        grown.after(other_way.onto.inverse()),
        how,
        best.misfit,
        found[1].misfit / max(best.misfit, 1e-9) if len(found) > 1 else None,
        tuple(
            Other(seat.onto.apply(middle[None])[0], seat.onto.scale, seat.misfit) for seat in named
        ),
    )


def same(one: Similarity, other: Similarity, middle: Points, diagonal: float, turn: float) -> bool:
    return different([one, other], middle, diagonal, 2, turn) == [0]


def _alike(misfit: float, best: float) -> bool:
    return misfit < max(ALIKE * best, best + SAME_FIT)


def onto_its_own(base: Mesh, own: Mesh, turns: list[Similarity]) -> Similarity:
    """Where `base` lies on `own`, the same small thing on the target, by small steps from the
    middle of it, with the size and the turn of the best of `turns`."""
    spacing = float(np.sqrt(face_areas(base).sum() / POINTS))
    one, other = (
        thinned(*sample_surface(mesh, POINTS * PER_CELL, seed=1)[:2], spacing)
        for mesh in (base, own)
    )
    ends = tuple(np.zeros(len(level.points), dtype=bool) for level in (one, other))
    middle, there = one.points.mean(axis=0), other.points.mean(axis=0)
    settled = []
    for turn in turns:
        start = replace(turn, offset=turn.offset + there - turn.apply(middle[None])[0])
        settled.append(_settle(start, one, other, ends, base.diagonal, ROUNDS))
    return min(settled, key=lambda found: found[1])[0]


class Finder:
    """A base and a target, read once for every question about how the one lies on the other."""

    def __init__(self, base: Mesh, target: Mesh) -> None:
        self.base = skin(base)
        self.target = target
        self.fitness = Fitness(self.base)
        self.middle = base.points.mean(axis=0)
        self._areas = face_areas(target)
        self._tree = cKDTree(target.points)

    @cached_property
    def _own(self) -> tuple[Level, Level, cKDTree | None]:
        """The base at the spacing of the search and at half of it, and its open borders."""
        spacing = float(np.sqrt(face_areas(self.base).sum() / POINTS))
        points, normals, _ = sample_surface(self.base, POINTS * 64, seed=1)
        rough, fine = thinned(points, normals, spacing), thinned(points, normals, spacing / 2)
        return rough, fine, _rim(self.base, spacing / 2)

    @cached_property
    def _theirs(self) -> tuple[list[Level], cKDTree | None]:
        """The target at every spacing a part may have, `FINER` finer ones first, and its open
        borders."""
        first = float(np.sqrt(self._areas.sum() / (POINTS * SMALLEST)))
        points, normals, _ = sample_surface(self.target, POINTS * SMALLEST * PER_CELL, seed=2)
        count = int(np.floor(np.log(np.sqrt(BIGGEST * SMALLEST)) / np.log(LEVEL_STEP))) + 1
        steps = range(-FINER, count)
        levels = []
        for step in steps:
            some = int(len(points) / max(LEVEL_STEP ** (2 * step), 1.0))
            levels.append(thinned(points[:some], normals[:some], first * LEVEL_STEP**step))
        return levels, _rim(self.target, first / 2)

    @cached_property
    def _ends(self) -> dict[tuple[bool, int], tuple[Mask, Mask]]:
        """Which points of the base and of the target lie at an open border, for the rough and
        the fine reading of every level of the search."""
        rough, fine, rim = self._own
        levels, their_rim = self._theirs
        ends = {}
        for at in range(FINER, len(levels)):
            ends[False, at] = _at_border(rim, rough), _at_border(their_rim, levels[at])
            ends[True, at] = _at_border(rim, fine), _at_border(their_rim, levels[at - FINER])
        return ends

    def measure(self, onto: Similarity) -> Measured:
        """How the base lies on the target when `onto` takes it there."""
        fitness = self.fitness
        brought = self.target.moved(onto.inverse().apply(self.target.points))
        around = self._tree.query_ball_point(
            onto.apply(fitness.middle[None])[0], onto.scale * fitness.radius
        )
        return fitness.measure(brought, self._areas / onto.scale**2, np.asarray(around))

    def seats(self, agrees: Callable[[Similarity], bool] | None = None) -> list[Seat]:
        """The places where the base fits the target, the best first; with `agrees`, only
        those it lets pass."""
        rough = self._own[0]
        levels = self._theirs[0]
        pairs = Pairs(rough)
        checked: list[tuple[float, Similarity, int]] = []
        for at in range(FINER, len(levels)):
            found = sorted(guesses(pairs, levels[at]), key=lambda guess: -guess.votes)
            found = found[: max(len(found) // 2, 1)]
            costs = _rough(rough, found, levels[at - FINER], self.base.diagonal)
            poses = [Similarity(guess.scale, guess.rotation, guess.offset) for guess in found]
            checked += [(cost, pose, at) for cost, pose in zip(costs, poses)]  # noqa: B905
        checked.sort(key=lambda entry: entry[0])

        poses = [(pose, at) for _, pose, at in checked if agrees is None or agrees(pose)]
        poses = self._apart(poses, SETTLED)
        assert self._ends, "read before the threads start"
        with ThreadPoolExecutor(THREADS) as pool:
            for fine, most, rounds in STAGES:

                def settle(
                    guess: tuple[Similarity, int], fine: bool = fine, rounds: int = rounds
                ) -> tuple[Similarity, float, int]:
                    return (*self._settle(guess[0], guess[1], fine, rounds), guess[1])

                settled = sorted(pool.map(settle, poses), key=lambda entry: entry[1])
                poses = self._apart([(pose, at) for pose, _, at in settled], most)
        # measured one after another: it calls code that multiplies big matrices, see `_turned`
        seats = [Seat(pose, self.measure(pose).misfit) for pose, _ in poses]
        return sorted(seats, key=lambda seat: seat.misfit)

    def seat_from(self, onto: Similarity) -> Seat:
        """The place nearest to a given one where base and target lie on each other."""
        rough = self._own[0]
        levels = self._theirs[0]
        spacings = np.array([level.spacing for level in levels[FINER:]])
        at = FINER + int(np.abs(np.log(spacings / (onto.scale * rough.spacing))).argmin())
        pose, _ = self._settle(onto, at, True, ROUNDS)
        pose, _ = self._settle(pose, at, True, ROUNDS)
        return Seat(pose, self.measure(pose).misfit)

    def _settle(
        self, pose: Similarity, at: int, fine: bool, rounds: int
    ) -> tuple[Similarity, float]:
        own = self._own[1 if fine else 0]
        level = self._theirs[0][at - FINER if fine else at]
        return _settle(pose, own, level, self._ends[fine, at], self.base.diagonal, rounds)

    def apart(self, seats: list[Seat]) -> list[Seat]:
        """The seats that are not one of those before them."""
        poses = [seat.onto for seat in seats]
        kept = different(poses, self.middle, self.base.diagonal, len(seats), ONE_PLACE)
        return [seats[k] for k in kept]

    def _apart(
        self, poses: list[tuple[Similarity, int]], most: int
    ) -> list[tuple[Similarity, int]]:
        """The first `most` of the poses that are not one of those before them."""
        places = [pose for pose, _ in poses]
        kept = different(places, self.middle, self.base.diagonal, most, SAME_TURN)
        return [poses[k] for k in kept]


def skin(base: Mesh) -> Mesh:
    """The base without the small parts inside it that a target seldom has: eyeballs and teeth.
    They would count as off the target at the right place as much as at a wrong one."""
    hidden = np.zeros(len(base.points), dtype=bool)
    for part in riders(base):
        hidden[part] = True
    seen = ~hidden[base.triangles].all(axis=1)
    return Mesh(base.points, base.triangles[seen]) if seen.any() else base


def _at_border(rim: cKDTree | None, level: Level) -> Mask:
    if rim is None:
        return np.zeros(len(level.points), dtype=bool)
    apart, _ = rim.query(level.points, workers=threads(len(level.points)))
    return np.asarray(apart < level.spacing)


def _rough(base: Level, found: list[Guess], level: Level, diagonal: float) -> NDArray[np.float64]:
    """How far the base is off the target at every guess, from 0 to 1, by its points alone."""
    if not found:
        return np.zeros(0)
    scale = np.array([guess.scale for guess in found])
    turn = np.stack([guess.rotation for guess in found])
    offset = np.stack([guess.offset for guess in found])
    some = np.random.default_rng(0).permutation(len(base.points))[:ROUGHLY]
    moved = scale[:, None, None] * np.einsum("gij,pj->gpi", turn, base.points[some])
    moved += offset[:, None]
    looks = np.einsum("gij,pj->gpi", turn, base.normals[some])
    apart, near = level.tree.query(moved.reshape(-1, 3), workers=threads(moved.size // 3))
    apart = apart.reshape(len(found), -1) / (scale[:, None] * diagonal)
    same_side = np.einsum("gpi,gpi->gp", looks, level.normals[near].reshape(looks.shape)) > LOOKS
    return np.asarray(np.where(same_side, np.minimum(apart, CAP), CAP).mean(axis=1) / CAP)


def different(
    poses: list[Similarity], middle: Points, diagonal: float, most: int, turn: float
) -> list[int]:
    """Which of the places for the base are not one of those before them, the first `most`: two
    are one when the base's middle and size are alike and one is turned less than `turn` from the
    other."""
    if not poses:
        return []
    size = np.array([pose.scale for pose in poses])
    turned = np.stack([pose.rotation for pose in poses])
    at = np.stack([pose.apply(middle[None])[0] for pose in poses])
    kept: list[int] = []
    for k in range(len(poses)):
        if len(kept) == most:
            break
        big = np.maximum(size[kept], size[k])
        near = np.linalg.norm(at[kept] - at[k], axis=1) < SAME_PLACE * big * diagonal
        cosine = np.clip((np.einsum("kij,ij->k", turned[kept], turned[k]) - 1.0) / 2.0, -1.0, 1.0)
        alike = big < SAME_SIZE * np.minimum(size[kept], size[k])
        if not (near & (cosine >= np.cos(turn)) & alike).any():
            kept.append(k)
    return kept


def _turned(points: Points, turn: Matrix) -> Points:
    """`points @ turn.T` without BLAS: its matrix products, called from several threads at once,
    crash or hang the numpy of Maya 2027 (2.3.5, OpenBLAS 0.3.30) on big arrays."""
    return np.asarray(np.einsum("ij,kj->ik", points, turn))


def _settle(
    pose: Similarity,
    base: Level,
    level: Level,
    ends: tuple[Mask, Mask],
    diagonal: float,
    rounds: int,
) -> tuple[Similarity, float]:
    """Small steps from a guess to where the points of base and target lie on each other, the size
    free. The base is led to the target and the target to the base: led one way only, a base
    shrinks onto any smooth spot. What ends at an open border of either (`ends`) has no
    counterpart. Returns the place and how far the two are off there, 0 to 1."""
    scale, turn, offset = pose.scale, pose.rotation, pose.offset
    rim, level_rim = ends
    cap = CAP * diagonal
    moved = scale * _turned(base.points, turn) + offset
    middle = moved.mean(axis=0)
    radius = np.linalg.norm(moved - middle, axis=1).max() + 2.0 * REACH[0] * cap * scale
    around = np.asarray(level.tree.query_ball_point(middle, radius), dtype=np.int64)
    if len(around) > BACK * len(base.points):
        around = np.random.default_rng(0).choice(around, BACK * len(base.points), replace=False)
    cost = 1.0
    for step in range(rounds):
        reach = cap * REACH[0] * (REACH[1] / REACH[0]) ** (step / (rounds - 1))
        moved = scale * _turned(base.points, turn) + offset
        apart, there = level.tree.query(moved, distance_upper_bound=max(reach, cap) * scale)
        there = np.minimum(there, len(level.points) - 1)
        looks = np.einsum("ij,ij->i", _turned(base.normals, turn), level.normals[there]) > LOOKS
        ended = level_rim[there]
        forth = looks & (apart < reach * scale) & ~ended

        brought = _turned(level.points[around] - offset, turn.T) / scale
        apart_back, here = base.tree.query(brought, distance_upper_bound=1.5 * cap)
        here = np.minimum(here, len(base.points) - 1)
        looks_back = (
            np.einsum("ij,ij->i", _turned(level.normals[around], turn.T), base.normals[here])
            > LOOKS
        )
        own = ~rim[here] & (apart_back < 1.5 * cap)
        back = looks_back & own & (apart_back < reach)

        off = np.where(looks, np.minimum(apart / scale, cap), cap)
        off_back = np.where(looks_back, np.minimum(apart_back, cap), cap)
        cost = 0.5 * (off[~ended].sum() / len(off) + (off_back[own].mean() if own.any() else cap))
        if min(forth.sum(), back.sum()) < 6:
            return Similarity(scale, turn, offset), 1.0

        source = np.concatenate([base.points[forth], base.points[here[back]]])
        goal = np.concatenate([level.points[there[forth]], level.points[around[back]]])
        each = [np.full(count, 1.0 / count) for count in (forth.sum(), back.sum())]
        found = umeyama(source, goal, weights=np.concatenate(each))
        scale, turn, offset = found.scale, found.rotation, found.offset
    return Similarity(scale, turn, offset), float(cost / cap)


def cut_ends(mesh: Mesh, borders: list[Index]) -> Mask:
    """Which open borders (`borders.rims`) are long enough to be where a part was cut off its
    model."""
    ends = [mesh.points[rim[:, :2]] for rim in borders]
    long = [np.linalg.norm(end[:, 1] - end[:, 0], axis=1).sum() for end in ends]
    return np.asarray(np.array(long) > CUT * mesh.diagonal, dtype=bool)


def coarse(mesh: Mesh, cell: float) -> Mesh:
    """The mesh with the vertices of every cell of a grid drawn into one, at their middle."""
    at = np.floor((mesh.points - mesh.points.min(axis=0)) / cell).astype(np.int64)
    assert at.max() < 1 << 21, "a grid this fine does not fit its key"
    _, cells = np.unique((at[:, 0] << 42) | (at[:, 1] << 21) | at[:, 2], return_inverse=True)
    cells = cells.reshape(-1)
    inside = np.bincount(cells)
    points = np.stack([np.bincount(cells, mesh.points[:, axis]) for axis in range(3)], axis=1)
    triangles = cells[mesh.triangles]
    a, b, c = triangles.T
    return Mesh(points / inside[:, None], triangles[(a != b) & (b != c) & (c != a)])


@dataclass(frozen=True)
class Measured:
    """How a base and a target in its frame lie on each other."""

    misfit: float
    """From 0 to 1: the mean distance of the base from the target and of the target's own part
    from the base, both ways half, where no distance counts past `CAP` base diagonals and a spot
    that looks the other way is as far."""
    cut: bool
    """The base ends in a cut where the target goes on, or ends elsewhere."""
    covered: float
    """The share of the target's surface that has the base nearby."""

    @property
    def whole(self) -> bool:
        """Both are the same thing from end to end: two figures, not a part and a figure."""
        return not self.cut and self.covered > COVERED


NOWHERE = Measured(1.0, True, 0.0)


class Fitness:
    """A base, ready to be measured against targets brought into its frame."""

    def __init__(self, base: Mesh) -> None:
        self.base = base
        self.reach = CAP * base.diagonal
        self.mine = Surface(base)
        self.facing = Facing(self.mine, self.reach)
        self.rims = rims(self.mine)
        self.cuts = cut_ends(base, self.rims)
        self.points, self.normals, _ = sample_surface(base, BASE_SAMPLES, seed=3)
        self.tree = cKDTree(self.points)
        self.middle = 0.5 * (base.points.min(axis=0) + base.points.max(axis=0))
        self.radius = (0.5 + ROOM) * base.diagonal
        """Nothing farther from the middle is within `ROOM` of the base."""

    def measure(
        self, target: Mesh, areas: NDArray[np.float64], around: Index | None = None
    ) -> Measured:
        """`areas` of the target's triangles as it lies; `around`, the only vertices of it that
        can be within `radius` of the middle."""
        base, reach = self.base, self.reach
        some = np.arange(len(target.points)) if around is None else around
        apart, _ = self.tree.query(
            target.points[some],
            distance_upper_bound=ROOM * base.diagonal,
            workers=threads(len(some)),
        )
        beside = np.zeros(len(target.points), dtype=bool)
        beside[some[np.isfinite(apart)]] = True
        near = beside[target.triangles].any(axis=1)
        if near.sum() < 4 or areas[near].sum() <= 0:
            return NOWHERE
        nearby = Mesh(target.points, target.triangles[near])
        cell = float(np.sqrt(2.0 * areas[near].sum() / TRIANGLES))
        theirs = Surface(coarse(nearby, cell) if near.sum() > 2 * TRIANGLES else nearby)

        hits = Facing(theirs, reach).closest(self.points, self.normals, reach)
        past = np.isfinite(hits.distances) & theirs.on_open_border(hits)
        there = np.where(past, BORDER * reach, np.minimum(hits.distances, reach))

        borders = Borders(self.rims, theirs)
        borders.pair(base.points)
        ends = borders.unpaired()
        alone = [bool(np.isin(rim[:, 0], ends).all()) for rim in self.rims]
        cut = bool((self.cuts & np.array(alone, dtype=bool)).any())

        own = own_part(base, ends, theirs, reach)
        part = Mesh(theirs.mesh.points, theirs.mesh.triangles[own])
        if face_areas(part).sum() <= 0:
            return NOWHERE
        points, normals, _ = sample_surface(part, BASE_SAMPLES, seed=4)
        hits = self.facing.closest(points, normals, reach)
        counted = ~(np.isfinite(hits.distances) & self.mine.on_open_border(hits))
        if not counted.any():
            return NOWHERE
        back = np.minimum(hits.distances[counted], reach)

        points, normals, _ = sample_surface(theirs.mesh, BASE_SAMPLES, seed=5)
        with_base = np.isfinite(self.facing.closest(points, normals, reach).distances).mean()
        covered = with_base * areas[near].sum() / areas.sum()
        return Measured(float(0.5 * (there.mean() + back.mean()) / reach), cut, float(covered))
