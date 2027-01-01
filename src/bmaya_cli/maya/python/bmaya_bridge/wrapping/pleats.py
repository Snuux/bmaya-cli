"""Folds of the target that are finer than the polygons of the base: how wide they are, how wide
the polygons across them, and how much more surface they hold than the base has there."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray

from bmaya_bridge.wrapping.mesh import Mesh, Points, adjacency, on_open_edges
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Hits, Surface

SMOOTHED = (10, 40, 160, 640)
"""Rounds of the mean of the neighbours: the vertices of the base lie on ridges and in hollows by
chance, and their mean runs through the middle of the folds."""
FAR_ENOUGH = 1.2
"""The first number of rounds that takes the mean over so many folds to each side is enough: the
polygons of a fine base lie in the folds, and a few rounds leave them there."""
PER_FOLD = 5
"""So many polygons from ridge to ridge lie down in folds."""
REACH = 0.1
"""The folds of a spot lie within this share of the base's diagonal of it."""


@dataclass(frozen=True)
class Pleats:
    width: float
    """From one ridge to the next, along the surface that runs through their middle."""
    polygon: float
    """How wide the polygons of the base are across the folds."""
    surface: float
    """How many times more surface the target has there than the one through the middle."""

    def lie_down(self) -> bool:
        """Whether the polygons are narrow enough to lie in the folds as they are."""
        return PER_FOLD * self.polygon <= self.width

    def summary(self) -> dict[str, float | int]:
        """`times` is how many times the polygons have to be cut across the folds."""
        times = max(2, math.ceil(PER_FOLD * self.polygon / self.width))
        return {
            "width": float(f"{self.width:.3g}"),
            "polygon": float(f"{self.polygon:.3g}"),
            "surface": round(self.surface, 2),
            "times": times,
        }


def pleats_at(base: Net, result: Points, target: Mesh, spots: NDArray[np.bool_]) -> Pleats | None:
    """The folds of `target` around the vertices `spots` of the wrapped base."""
    found = None
    for rounds in SMOOTHED:
        found = _read(base, result, target, spots, rounds)
        if found is None:
            return None
        if found.polygon * math.sqrt(rounds / 2) > FAR_ENOUGH * found.width:
            break
    return found


def _read(
    base: Net, result: Points, target: Mesh, spots: NDArray[np.bool_], rounds: int
) -> Pleats | None:
    mesh = base.mesh
    evened = _evening(mesh, rounds)
    middle = Surface(mesh.moved(evened(result)))
    at = middle.closest(target.points)
    height = ((target.points - at.points) * middle.normals[at.triangles]).sum(axis=1)
    height -= _level(mesh, at, height, evened)

    here = spots[mesh.triangles].any(axis=1)
    near = here[at.triangles] & ~middle.on_open_border(at) & (at.distances < REACH * mesh.diagonal)
    triangles = target.triangles[near[target.triangles].all(axis=1)]
    level = _areas(middle.mesh.points[mesh.triangles[here]]).sum()
    if not len(triangles) or level <= 0:
        return None

    low, high = _crossings(target.points[triangles], height[triangles])
    along = high - low
    long = np.linalg.norm(along, axis=1)
    if long.sum() <= 0:
        return None
    under = middle.closest((low + high) / 2)
    across = np.cross(middle.normals[under.triangles], along)
    across /= np.maximum(np.linalg.norm(across, axis=1, keepdims=True), 1e-30)
    polygon = _polygon_of(base)[under.triangles]
    wide = _chord(base, middle.mesh.points, polygon, across, along)
    return Pleats(
        width=float(2.0 * level / long.sum()),
        polygon=_middle(wide, long),
        surface=float(_areas(target.points[triangles]).sum() / level),
    )


def _evening(mesh: Mesh, rounds: int) -> Callable[[Points], Points]:
    """A mean of the neighbours, round after round, of what every vertex has. An open border
    is evened along itself, or the mesh would draw back from it."""
    border = on_open_edges(mesh)
    beside = adjacency(mesh)
    beside = beside - sp.diags(border.astype(float)) @ beside @ sp.diags((~border).astype(float))
    beside = beside + sp.identity(len(mesh.points), format="csr")
    mean = sp.diags(1.0 / np.asarray(beside.sum(axis=1)).ravel()) @ beside

    def evened(values: Points) -> Points:
        for _ in range(rounds):
            values = mean @ values
        return np.asarray(values)

    return evened


def _level(
    mesh: Mesh, at: Hits, height: NDArray[np.float64], evened: Callable[[Points], Points]
) -> NDArray[np.float64]:
    """How high the folds stand on the average around every point: evened, the base draws in a
    little and no longer runs through their middle."""
    corners = mesh.triangles[at.triangles]
    sums = np.zeros((len(mesh.points), 2))
    each = np.stack([height, np.ones(len(height))], axis=1)
    np.add.at(sums, corners, each[:, None])
    total, count = evened(sums).T
    mean = total / np.maximum(count, 1e-30)
    return np.asarray(mean[corners].mean(axis=1))


def _middle(values: NDArray[np.float64], weights: NDArray[np.float64]) -> float:
    """The weighted median: where the base tore, its polygons lie in every direction."""
    order = np.argsort(values)
    passed = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(passed, passed[-1] / 2)])


def _areas(corners: NDArray[np.float64]) -> NDArray[np.float64]:
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    return np.asarray(np.linalg.norm(normal, axis=1) / 2.0)


def _crossings(corners: NDArray[np.float64], height: NDArray[np.float64]) -> tuple[Points, Points]:
    """Both ends of the piece of every triangle where it passes through height 0."""
    above = height > 0
    lone = above.sum(axis=1) == 1
    cut = np.flatnonzero(above.any(axis=1) & ~above.all(axis=1))
    apart = np.where(lone[cut, None], above[cut], ~above[cut]).argmax(axis=1)
    ends = []
    for step in (1, 2):
        other = (apart + step) % 3
        here, there = height[cut, apart], height[cut, other]
        share = (here / (here - there))[:, None]
        ends.append(corners[cut, apart] * (1 - share) + corners[cut, other] * share)
    return ends[0], ends[1]


def _polygon_of(base: Net) -> NDArray[np.int64]:
    """The polygon every triangle was cut from."""
    return np.repeat(np.arange(len(base.counts)), base.counts - 2)


def _chord(
    base: Net, points: Points, polygon: NDArray[np.int64], across: Points, along: Points
) -> NDArray[np.float64]:
    """How long the line through the middle of each of these polygons is between its edges, in the
    direction `across`; `along` is square to it. Not how far the polygon reaches that way: a long
    narrow one that stands a little aslant reaches several times its width."""
    first = (np.cumsum(base.counts) - base.counts)[polygon]
    sides = base.counts[polygon]
    owner = np.repeat(np.arange(len(base.counts)), base.counts)
    middle = np.zeros((len(base.counts), 3))
    np.add.at(middle, owner, points[base.indices])
    middle /= base.counts[:, None]

    def at(corner: int) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        off = points[base.indices[first + corner % sides]] - middle[polygon]
        return (off * across).sum(axis=1), (off * along).sum(axis=1)

    low, high = np.zeros(len(polygon)), np.zeros(len(polygon))
    for corner in range(int(base.counts.max())):
        here, over = at(corner)
        there, under = at(corner + 1)
        cut = (corner < sides) & ((over > 0) != (under > 0))
        share = over / np.where(cut, over - under, 1.0)
        meets = np.where(cut, here + (there - here) * share, 0.0)
        low, high = np.minimum(low, meets), np.maximum(high, meets)
    return high - low
