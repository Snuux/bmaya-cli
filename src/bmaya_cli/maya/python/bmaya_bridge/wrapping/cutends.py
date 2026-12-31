"""The ends a base and a target were cut off at, compared: they tell a target that only stands
elsewhere, and a place that a shape in another pose has spoiled.

A sculpt of the same hand keeps its wrist whatever the fingers do. Sized by its height it does not:
with the fingers curled it is lower, and grows.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.borders import rims
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.partplace import cut_ends
from bmaya_bridge.wrapping.surface import Surface

SAME_LONG = 0.02
"""Two ends are one when their lengths differ by no more than this share."""
SAME_TURN = 5.0
"""And their planes by no more than so many degrees."""
SAME_SHAPE = 0.01
"""And, laid on each other, they stay this close all round, in diagonals of the base."""


@dataclass(frozen=True)
class End:
    points: Points
    """The middles of its edges."""
    long: float
    middle: Points
    normal: Points
    """The way the surface ends there: out of the mesh."""


@dataclass(frozen=True)
class Differ:
    """How the end of the target differs from the end of the base it was brought to."""

    size: float
    turn: float
    """Degrees."""


def ends(mesh: Mesh) -> list[End]:
    """The open borders long enough to be where a part was cut off its model."""
    borders = rims(Surface(mesh))
    if not borders:
        return []
    long = np.flatnonzero(cut_ends(mesh, borders))
    return [_end(mesh, borders[k]) for k in long]


def _end(mesh: Mesh, rim: Points) -> End:
    first, second = mesh.points[rim[:, 0]], mesh.points[rim[:, 1]]
    long = np.linalg.norm(second - first, axis=1)
    points = 0.5 * (first + second)
    middle = long @ points / long.sum()
    _, _, axes = np.linalg.svd(points - middle, full_matrices=False)
    normal = axes[2]
    inward = mesh.points[rim[:, 2]].mean(axis=0) - middle
    return End(points, float(long.sum()), middle, -normal if normal @ inward > 0 else normal)


def _differ(one: End, other: End) -> Differ:
    cosine = float(np.clip(one.normal @ other.normal, -1.0, 1.0))
    return Differ(other.long / one.long, float(np.degrees(np.arccos(cosine))))


def only_aside(base: Mesh, target: Mesh) -> Similarity | None:
    """The move that lays an end of the target onto the same end of the base, when the two have
    one in the same size and turn. A target with more ends than the base holds more than the
    same part: two heads, a figure."""
    ours, theirs = ends(base), ends(target)
    if len(ours) != len(theirs):
        return None
    for mine in sorted(ours, key=lambda end: -end.long):
        for other in theirs:
            differ = _differ(mine, other)
            if abs(differ.size - 1.0) > SAME_LONG or differ.turn > SAME_TURN:
                continue
            move = mine.middle - other.middle
            apart, _ = cKDTree(other.points + move).query(mine.points)
            back, _ = cKDTree(mine.points).query(other.points + move)
            if max(apart.max(), back.max()) < SAME_SHAPE * base.diagonal:
                return Similarity(1.0, np.eye(3), move)
    return None


def differ(base: Mesh, placed: Mesh) -> Differ | None:
    """How the biggest end of the base differs from the end of the placed target beside it."""
    mine, theirs = ends(base), ends(placed)
    if not mine or not theirs:
        return None
    first = max(mine, key=lambda end: end.long)
    near = min(theirs, key=lambda end: float(np.linalg.norm(end.middle - first.middle)))
    return _differ(first, near)
