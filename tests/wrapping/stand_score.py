"""One job for the wrap, the numbers its result gets, and the limits those numbers have to keep.

Lengths are in percent of the base's bounding-box diagonal unless a name says otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.borders import NEAR, rims
from bmaya_bridge.wrapping.evenness import spread_of
from bmaya_bridge.wrapping.layers import thickness, through
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    face_areas,
    face_normals,
    mirror_twins,
    sample_surface,
    triangulate_polygons,
)
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.partplace import CUT
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.surface import Surface
from numpy.typing import NDArray
from scipy.spatial import cKDTree

Mask = NDArray[np.bool_]

COVER_SAMPLES = 40000
FOLD_DOT = -0.8
"""Two neighbouring triangles whose normals are over 143 degrees apart lie on each other."""
TINY_EDGE = 0.2
"""Shorter edges count as this share of the median one: growing to a normal length is no spike."""


@dataclass(frozen=True)
class Case:
    """A base, a target already in its frame, and what is known about the right result."""

    name: str
    job: str
    points: Points
    counts: Index
    indices: Index
    target: Mesh
    answer: Points | None = None
    exact: bool = True
    """False: `answer` is one good layout out of many, so neither the distance from it nor how
    even it is itself says anything about the result."""
    keep: Mask | None = None
    loose: Mask | None = None
    """Vertices the target has nothing for (the inside of a mouth); nothing is measured there."""
    bag: Mask | None = None
    """Those of them that belong under the skin of the target: the bag of a mouth."""
    part: Mask | None = None
    """Target triangles the result has to cover, when there is no answer to tell them by."""
    marks: Marks | None = None
    spots: Index | None = None
    """Vertices with one right place: the corners of an eye, a fingertip. The skin between them may
    slide over a smooth skull or along an arm, so with them only they are held to `answer`."""
    ends_short: bool = False
    """The target ends before the base does: what comes to lie past its end is not measured."""
    unfit: tuple[str, ...] = ()
    """The problems the reply has to name, for a target that this base cannot take on: folds finer
    than its polygons. Such a case is judged by that answer, its numbers only against the saved."""
    symmetric: bool = False
    mirror: bool = False
    morph: bool = False

    @property
    def base(self) -> Mesh:
        return Mesh.of(self.points, triangulate_polygons(self.counts, self.indices))

    @property
    def sides(self) -> Index:
        """The edges of the polygons (e, 2), without the diagonals of the triangulation."""
        ends = np.cumsum(self.counts)
        following = np.arange(1, len(self.indices) + 1)
        following[ends - 1] = ends - self.counts
        pairs = np.stack([self.indices, self.indices[following]], axis=1)
        return np.unique(np.sort(pairs, axis=1), axis=0)

    @property
    def changing(self) -> Mask:
        """The vertices the job is about."""
        if self.keep is not None:
            mask = ~self.keep
        elif self.answer is not None:
            mask = np.linalg.norm(self.answer - self.points, axis=1) > 1e-4 * self.base.diagonal
        else:
            mask = np.ones(len(self.points), dtype=bool)
        return mask if self.loose is None else mask & ~self.loose

    @property
    def cut_end(self) -> Points | None:
        """Where the base was cut off a model that goes on in the target, if it was."""
        ends = _open_ends(self.base)
        if self.answer is None or not ends:
            return None
        long, end = max(ends, key=lambda found: found[0])
        theirs = [their_end for _, their_end in _open_ends(self.target)]
        if long < CUT * self.base.diagonal:
            return None
        if theirs:
            away, _ = cKDTree(self.target.points[np.concatenate(theirs)]).query(self.answer[end])
            if away.mean() < NEAR * long:
                return None
        return np.asarray(self.points[end])

    @property
    def told(self) -> Mask:
        """The vertices whose place the target tells: farther from a cut end than it is wide.

        Along a neck or an arm nothing says how far the skin slides, so near the cut the answer is
        one of many. What happens at the end of a tube is felt about one width along it.
        """
        end = self.cut_end
        if end is None:
            return np.ones(len(self.points), dtype=bool)
        wide = 2.0 * np.linalg.norm(end - end.mean(axis=0), axis=1).mean()
        away, _ = cKDTree(end).query(self.points)
        return np.asarray(away > wide)


def _open_ends(mesh: Mesh) -> list[tuple[float, Index]]:
    """The open borders of a mesh, each as its length and its vertices."""
    out = []
    for rim in rims(Surface(mesh)):
        sides = mesh.points[rim[:, 1]] - mesh.points[rim[:, 0]]
        out.append((float(np.linalg.norm(sides, axis=1).sum()), np.unique(rim[:, :2])))
    return out


GAP = 1.0
"""The target is bare where the result is farther away than this: 2 cm on a body, 2 mm on a hand."""

COMMON = {
    "dist95": 0.4,  # 7 mm on a body, 1.4 mm on a head: the shape reads as the target's
    "dist_max": 1.0,  # one vertex as far off as this already shows as a dent
    "out": 1.0,  # and the bag of a mouth does not come out through the skin either
    "bare": 1.0,  # a hundredth of the shape left out is a fingertip or a crease, not a part
    "turned": 0.5,  # a right answer on a real head has 0.4; more than this is a crumpled spot
    "folds": 0.2,  # a few edges in thousands, where the mesh doubles back and the target does not
    "rest": 0.3,  # what the job leaves alone may slide by half a centimeter on a body
    "held": 0.0,  # a held vertex does not move at all
    "asym": 10.0,  # in percent of the result's median edge; the target's triangles alone give 3
    "grow99": 2.0,  # at twice its length an edge shows as a facet and the texture smears
    "grow_max": 5.0,  # a single edge this long is a spike
    "uneven": 3.0,  # past this the loose and the crowded skin differ at a glance
    "shear95": 2.0,  # a square twice as long as wide is a brick; the answers have 1.1 to 1.8
    "shear99": 3.0,  # one in a hundred may be a strip, in an armpit or behind an ear
    "jump95": 1.25,  # neighbours differ in size by a quarter: more reads as patches
    "bend95": 15.0,  # degrees; a real body answer has 10, past 15 the light breaks in the quad
    "spot": 1.0,  # in median edges of the base: past one the feature sits on the next vertex
}
LIMITS: dict[str, dict[str, float]] = {
    "volume": COMMON
    | {
        "seconds": 10.0,  # a body part; an even layout by a script of its own takes 1.4
        "turned": 1.0,  # the crease under a hanging sac: the hand-made layout has 0.5
        "folds": 1.0,  # the same crease: the hand-made layout has 0.5
        "shear95": 2.5,  # at the foot of a ball the rows have to stretch along it
        "shear99": 3.5,
        "jump95": 1.3,
        "bend95": 35.0,  # a big quad on a small ball bends with it; hand-made layouts have 31-33
        "err": 25.0,  # nothing says how skin slides round a ball; more moves its tip off the top
        "err95": 35.0,  # the same at the worst spots, an edge and a half of the stretched mesh
    },
    "body": COMMON
    | {
        "seconds": 40.0,  # with 10 000 vertices; an agent's call waits 100 s in all
        "err": 20.0,  # an elbow stays at the elbow: a fifth of 12 cm longer legs is one edge
        "err95": 35.0,  # a hand may not slide up its arm
    },
    "piece": COMMON
    | {
        "seconds": 15.0,  # a part has a few thousand vertices
        "err": 25.0,  # the cut end may slide along the neck or the wrist, features may not
        "err95": 40.0,
    },
    "head": COMMON
    | {
        "seconds": 30.0,  # with 9 000 vertices
        "err": 20.0,  # 2 mm on a face: lids and lips stay on the lids and lips of the target
        "err95": 35.0,
    },
    "hands": COMMON
    | {
        "seconds": 15.0,
        "err": 15.0,  # 3 mm: a third of a finger's radius, a knuckle stays a knuckle
        "err95": 25.0,  # past this a fingertip sits in the middle of the finger
    },
    "hair": COMMON
    | {
        "seconds": 20.0,
        "turned": 1.0,  # locks are thin, the nearest spot is often on the lock behind
        "shear95": 2.5,  # a lock grows along itself: the answer has 2.2
        "err": 25.0,  # a lock stays on its own lock
        "err95": 40.0,
    },
    "clothes": COMMON
    | {
        "seconds": 20.0,
        "turned": 1.0,  # the same between the two sides of one cloth
        "thick": 50.0,  # percent: half as thick again still reads as that cloth
        "through": 0.0,  # and its lining never shows through
        "err": 25.0,  # the hem stays at the hem, cloth may slide sideways by half a pleat
        "err95": 40.0,
    },
}
OVER_ANSWER = {"grow99": 1.25, "grow_max": 1.5, "uneven": 1.25}
"""A big new volume has to stretch the mesh: these may always go so many times over the answer's."""


EVEN = ("shear95", "shear99", "jump95", "bend95")


def limits_of(case: Case, own: dict[str, float] | None) -> dict[str, float]:
    """The limits of the case's job; `own` are the numbers of its right answer, if it has one."""
    limits = dict(LIMITS[case.job])
    if own is None:
        return limits
    for name, times in OVER_ANSWER.items():
        limits[name] = max(limits[name], times * own[name])
    if case.exact:
        for name in EVEN:
            limits[name] = max(limits[name], own[name])
    return limits


def answer_failures(case: Case, own: dict[str, float]) -> list[str]:
    """What the right answer itself breaks: such a limit asks for something nobody can do."""
    judged = own if case.exact else {name: own[name] for name in own if name not in EVEN}
    return failures(judged, limits_of(case, own))


def unsaid(case: Case, result: Points) -> list[str]:
    """The problems of an unfit target that the reply does not name."""
    net = Net.of(case.points, case.counts, case.indices)
    told = measure(net, result, Surface(case.target), case.marks, case.changing).problems
    kinds = {problem["kind"] for problem in told}
    return [f"the reply does not say {kind}" for kind in case.unfit if kind not in kinds]


def score(case: Case, result: Points) -> dict[str, float]:
    base = case.base
    unit = base.diagonal / 100.0
    surface = Surface(case.target)
    changing = case.changing
    if case.ends_short:
        changing &= ~surface.on_open_border(surface.closest(result))
    wrapped = base.moved(result)
    out: dict[str, float] = {}

    distance = surface.closest(result[changing]).distances / unit
    out["dist95"] = float(np.quantile(distance, 0.95))
    out["dist_max"] = float(distance.max())
    out["bare"] = _bare(case, wrapped, unit)

    if case.bag is not None:
        out["out"] = _sticking_out(surface, result[case.bag]) / unit

    mine = changing[base.triangles].any(axis=1)
    if case.loose is not None:
        mine &= ~case.loose[base.triangles].any(axis=1)
    normals = face_normals(wrapped)
    astray = _astray(case.target, wrapped, normals, mine)
    out["turned"] = 100.0 * float(astray[mine].mean())
    out["folds"] = 100.0 * _folds(base, normals, mine, astray)

    sides = case.sides
    sides = sides[changing[sides].all(axis=1)]
    rest = np.linalg.norm(case.points[sides[:, 0]] - case.points[sides[:, 1]], axis=1)
    now = np.linalg.norm(result[sides[:, 0]] - result[sides[:, 1]], axis=1)
    tiny = TINY_EDGE * np.median(rest)
    growth = np.maximum(now, tiny) / np.maximum(rest, tiny)
    low, high = np.quantile(growth, [0.05, 0.95])
    out["grow99"] = float(np.quantile(growth, 0.99))
    out["grow_max"] = float(growth.max())
    out["uneven"] = float(high / max(low, 1e-3))

    spread = spread_of(case.points, result, case.counts, case.indices)
    out |= spread.numbers(changing)

    if case.loose is not None and case.job == "clothes":
        out |= _cloth(case, result)

    if case.answer is not None and case.spots is not None:
        off = np.linalg.norm(result - case.answer, axis=1)[case.spots]
        out["spot"] = float(off.max() / np.median(rest))
    cut = case.cut_end is not None
    if case.answer is not None and case.exact and (cut or case.spots is None):
        moved = np.linalg.norm(case.answer - case.points, axis=1)
        off = np.linalg.norm(result - case.answer, axis=1)
        if cut:
            out["slide"] = 100.0 * float(off[changing].mean() / moved[changing].mean())
        far = changing & case.told
        out["err"] = 100.0 * float(off[far].mean() / moved[far].mean())
        out["err95"] = 100.0 * float(np.quantile(off[far], 0.95) / np.quantile(moved[far], 0.95))
        still = ~changing if case.loose is None else ~changing & ~case.loose
        if case.keep is None and case.spots is None and still.any():
            out["rest"] = float(np.quantile(off[still], 0.95) / unit)
    if case.keep is not None:
        out["held"] = float(np.abs(result - case.points)[case.keep].max() / unit)
    if case.symmetric:
        twin, found = mirror_twins(base)
        move = result - case.points
        apart = np.linalg.norm(move[twin] * [-1.0, 1.0, 1.0] - move, axis=1)
        out["asym"] = 100.0 * float(np.quantile(apart[found & changing], 0.95) / np.median(now))
    return out


def _cloth(case: Case, result: Points) -> dict[str, float]:
    """What the side of thin cloth that the target has nothing for did to its thickness: by how
    many percent it changed, and at how many percent of the vertices it came out of the other."""
    net = Net.of(case.points, case.counts, case.indices)
    pairs = through(net)
    pairs = np.concatenate([pairs, pairs[:, ::-1]])
    pairs = pairs[case.loose[pairs[:, 1]] & ~case.loose[pairs[:, 0]]]
    if not len(pairs):
        return {}
    now = thickness(net, result, pairs)
    off = np.abs(now / thickness(net, case.points, pairs) - 1.0)
    return {
        "thick": 100.0 * float(np.quantile(off, 0.95)),
        "through": 100.0 * float((now <= 0).mean()),
    }


def _sticking_out(surface: Surface, points: Points) -> float:
    """How far the farthest of the points stands outside the surface."""
    near = surface.closest(points)
    normals = surface.normals[near.triangles]
    return max(0.0, float(np.einsum("ij,ij->i", points - near.points, normals).max()))


def _bare(case: Case, wrapped: Mesh, unit: float) -> float:
    """Percent of the target the result has to cover that is farther than GAP from it."""
    gap = GAP * unit
    samples, _, owner = sample_surface(case.target, COVER_SAMPLES)
    if case.part is not None:
        wanted = case.part[owner]
    else:
        model = wrapped if case.answer is None else wrapped.moved(case.answer)
        over = Surface(model)
        near = over.closest(samples)
        wanted = case.changing[model.triangles[near.triangles]].all(axis=1)
        wanted &= ~over.on_open_border(near)
        if case.answer is not None:
            wanted &= near.distances < 0.5 * gap
    assert wanted.any(), f"{case.name}: no part of the target is asked for"
    away = Surface(wrapped).closest(samples[wanted]).distances
    return 100.0 * float((away > gap).mean())


def _astray(target: Mesh, wrapped: Mesh, normals: Points, mine: Mask) -> Mask:
    """The faces out of `mine` that look into the target.

    A face counts only when nothing of the target around it looks its way: in a deep crease the
    nearest spot may belong to the other side.
    """
    middles = wrapped.points[wrapped.triangles[mine]].mean(axis=1)
    areas = face_areas(wrapped)[mine]
    under = face_normals(target)[Surface(target).closest(middles).triangles]
    samples, facing, _ = sample_surface(target, COVER_SAMPLES)
    away, near = cKDTree(samples).query(middles, 32, workers=-1)
    around = away <= away[:, :1] + 0.5 * np.sqrt(areas)[:, None]
    along = np.einsum("ikj,ij->ik", facing[near], normals[mine]) > 0
    out = np.zeros(len(mine), dtype=bool)
    out[mine] = np.einsum("ij,ij->i", under, normals[mine]) <= 0
    out[mine] &= ~(along & around).any(axis=1)
    return out


def _folds(base: Mesh, normals: Points, mine: Mask, astray: Mask) -> float:
    """Share of the inner edges over which the result doubles back and nobody asked it to.

    The base may have the crease already, or the target: then both faces look its way.
    """
    t = base.triangles
    pairs = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(len(t)), 3)
    order = np.lexsort((pairs[:, 1], pairs[:, 0]))
    pairs, owner = pairs[order], owner[order]
    same = (pairs[1:] == pairs[:-1]).all(axis=1)
    first, second = owner[:-1][same], owner[1:][same]
    both = mine[first] & mine[second]
    first, second = first[both], second[both]
    rest = face_normals(base)
    turn = np.einsum("ij,ij->i", normals[first], normals[second])
    turn_before = np.einsum("ij,ij->i", rest[first], rest[second])
    doubled = (turn < FOLD_DOT) & (turn_before >= FOLD_DOT)
    return float((doubled & (astray[first] | astray[second])).mean())


def failures(numbers: dict[str, float], limits: dict[str, float]) -> list[str]:
    """The numbers above their limits, each with its limit."""
    over = {name for name, value in numbers.items() if value > limits.get(name, np.inf)}
    return [f"{name} > {limits[name]:.3g}" for name in numbers if name in over]
