"""Where an open border turns sharply: the front corners of a cape, the corners of a flag.

A border slides along the one it is led to, so without this a corner of the base stops beside the
corner of the target and cuts it off.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.mesh import Index, Points

SPAN = 0.04
"""A corner is seen in the directions of the border this share of its length to either side."""
SHARP = float(np.radians(55.0))
"""And it turns by more than this there. The rim of a neck made of eight edges turns by 45."""
SAME_WAY = 0.5
"""Two corners may be one and the same when they point the same way, as the cosine,"""
NEAR = 0.1
"""and lie this close to each other, against the length of the border."""


@dataclass(frozen=True)
class Corners:
    vertices: Index
    places: Points
    out: Points
    """Which way each one points."""
    length: float
    """Of the whole border."""


def corners(ends: Index, points: Points) -> Corners:
    """The corners of a border given as its edges, each as its two vertices (m, 2)."""
    loop = _loop(ends)
    p = points[loop]
    step = np.linalg.norm(np.roll(p, -1, axis=0) - p, axis=1)
    length = float(step.sum())
    at = np.cumsum(step) - step

    def along(places: NDArray[np.float64]) -> Points:
        return np.stack([np.interp(places, at, p[:, k], period=length) for k in range(3)], axis=1)

    if not len(loop) or length <= 0:
        return Corners(loop[:0], np.zeros((0, 3)), np.zeros((0, 3)), 0.0)
    span = SPAN * length
    came, goes = _unit(p - along(at - span)), _unit(along(at + span) - p)
    turn = np.arccos(np.clip(np.einsum("ij,ij->i", came, goes), -1.0, 1.0))
    apart = np.abs(at[:, None] - at)
    beside = np.minimum(apart, length - apart) < span
    sharp = np.flatnonzero((turn > SHARP) & (turn >= np.where(beside, turn, 0.0).max(axis=1)))
    return Corners(loop[sharp], p[sharp], _unit(came[sharp] - goes[sharp]), length)


def matched(mine: Corners, theirs: Corners) -> tuple[Index, Points]:
    """The corners of `mine` that are one of `theirs`: their vertices and the places there."""
    if not len(mine.vertices) or not len(theirs.vertices):
        return mine.vertices[:0], np.zeros((0, 3))
    apart = cdist(mine.places, theirs.places)
    fits = apart < NEAR * max(mine.length, theirs.length)
    fits &= np.einsum("ik,jk->ij", mine.out, theirs.out) > SAME_WAY
    rows, columns = linear_sum_assignment(np.where(fits, apart, 1e6))
    found = fits[rows, columns]
    return mine.vertices[rows[found]], theirs.places[columns[found]]


def _loop(ends: Index) -> Index:
    """The vertices of a border one after the other; none when it is not one closed line."""
    following = dict(zip(ends[:, 0].tolist(), ends[:, 1].tolist()))  # noqa: B905
    start = int(ends[0, 0])
    loop = [start]
    while (vertex := following.get(loop[-1])) is not None and vertex != start:
        if len(loop) > len(ends):
            break
        loop.append(vertex)
    closed = len(loop) == len(ends) == len(following)
    return np.array(loop if closed else [], dtype=np.int64)


def _unit(vectors: Points) -> Points:
    length = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.asarray(vectors / np.maximum(length, 1e-30))
