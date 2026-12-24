"""One job for the wrap, the numbers its result gets, and the limits those numbers have to keep.

Lengths are in percent of the base's bounding-box diagonal unless a name says otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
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
from bmaya_bridge.wrapping.solver import Marks
from bmaya_bridge.wrapping.surface import Surface
from numpy.typing import NDArray
from scipy.spatial import cKDTree

Mask = NDArray[np.bool_]

COVER_SAMPLES = 40000
FOLD_DOT = -0.8
"""Two neighbouring triangles whose normals are over 143 degrees apart lie on each other."""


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
    """False: `answer` is one good layout out of many, so the distance from it is not judged."""
    keep: Mask | None = None
    loose: Mask | None = None
    """Vertices the target has nothing for (the inside of a mouth); nothing is measured there."""
    part: Mask | None = None
    """Target triangles the result has to cover, when there is no answer to tell them by."""
    marks: Marks | None = None
    symmetric: bool = False
    mirror: bool = False
    morph: bool = False
    preset: str = "normal"
    feather: float = 0.0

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


GAP = 1.0
"""The target is bare where the result is farther away than this: 2 cm on a body, 2 mm on a hand."""

COMMON = {
    "dist95": 0.4,
    "dist_max": 1.0,
    "bare": 1.0,
    "turned": 1.0,
    "folds": 1.0,
    "held": 0.0,
    "asym": 0.2,
}
LIMITS: dict[str, dict[str, float]] = {
    "volume": COMMON | {"seconds": 10.0, "err": 25.0, "err95": 35.0},
}
OVER_ANSWER = {"grow99": 1.25, "grow_max": 1.5, "uneven": 1.25}
"""How far a mesh has to stretch differs by case: these may go so many times over the answer's."""


def limits_of(case: Case) -> dict[str, float]:
    limits = dict(LIMITS[case.job])
    if case.answer is not None:
        own = score(case, case.answer)
        limits |= {name: own[name] * times for name, times in OVER_ANSWER.items()}
    return limits


def score(case: Case, result: Points) -> dict[str, float]:
    base = case.base
    unit = base.diagonal / 100.0
    surface = Surface(case.target)
    changing = case.changing
    wrapped = base.moved(result)
    out: dict[str, float] = {}

    distance = surface.closest(result[changing]).distances / unit
    out["dist95"] = float(np.quantile(distance, 0.95))
    out["dist_max"] = float(distance.max())
    out["bare"] = _bare(case, wrapped, unit)

    mine = changing[base.triangles].any(axis=1)
    if case.loose is not None:
        mine &= ~case.loose[base.triangles].any(axis=1)
    normals = face_normals(wrapped)
    out["turned"] = 100.0 * _turned(case.target, wrapped, normals, mine)
    out["folds"] = 100.0 * _folds(base, normals, mine)

    sides = case.sides
    sides = sides[changing[sides].all(axis=1)]
    rest = np.linalg.norm(case.points[sides[:, 0]] - case.points[sides[:, 1]], axis=1)
    now = np.linalg.norm(result[sides[:, 0]] - result[sides[:, 1]], axis=1)
    growth = now / np.maximum(rest, 1e-9 * base.diagonal)
    low, high = np.quantile(growth, [0.05, 0.95])
    out["grow99"] = float(np.quantile(growth, 0.99))
    out["grow_max"] = float(growth.max())
    out["uneven"] = float(high / max(low, 1e-3))

    if case.answer is not None and case.exact:
        moved = np.linalg.norm(case.answer - case.points, axis=1)[changing]
        off = np.linalg.norm(result - case.answer, axis=1)
        out["err"] = 100.0 * float(off[changing].mean() / moved.mean())
        out["err95"] = 100.0 * float(np.quantile(off[changing], 0.95) / np.quantile(moved, 0.95))
        still = ~changing if case.loose is None else ~changing & ~case.loose
        if case.keep is None and still.any():
            out["rest"] = float(np.quantile(off[still], 0.95) / unit)
    if case.keep is not None:
        out["held"] = float(np.abs(result - case.points)[case.keep].max() / unit)
    if case.symmetric:
        twin, found = mirror_twins(base)
        move = result - case.points
        apart = np.linalg.norm(move[twin] * [-1.0, 1.0, 1.0] - move, axis=1) / unit
        out["asym"] = float(np.quantile(apart[found & changing], 0.95))
    return out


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


def _turned(target: Mesh, wrapped: Mesh, normals: Points, mine: Mask) -> float:
    """Share of the faces that look into the target.

    A face counts only when nothing of the target around it looks its way: in a deep crease the
    nearest spot may belong to the other side.
    """
    samples, facing, _ = sample_surface(target, COVER_SAMPLES)
    middles = wrapped.points[wrapped.triangles[mine]].mean(axis=1)
    away, near = cKDTree(samples).query(middles, 32, workers=-1)
    around = away <= away[:, :1] + 0.5 * np.sqrt(face_areas(wrapped)[mine])[:, None]
    along = np.einsum("ikj,ij->ik", facing[near], normals[mine]) > 0
    return float((~(along & around).any(axis=1)).mean())


def _folds(base: Mesh, normals: Points, mine: Mask) -> float:
    """Share of the inner edges over which the result doubles back and the base does not."""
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
    return float(((turn < FOLD_DOT) & (turn_before >= FOLD_DOT)).mean())


def failures(numbers: dict[str, float], limits: dict[str, float]) -> list[str]:
    """The numbers above their limits, each with its limit."""
    over = {name for name, value in numbers.items() if value > limits.get(name, np.inf)}
    return [f"{name} > {limits[name]:.3g}" for name in numbers if name in over]
