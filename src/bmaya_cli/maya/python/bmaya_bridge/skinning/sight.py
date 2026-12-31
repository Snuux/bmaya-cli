"""Whether a place on a surface can be seen from outside: along some way nothing is before it."""

from __future__ import annotations

from itertools import product

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, Points

SLANT = 0.15
"""Ways closer to the surface than this do not show it: the cosine with its normal."""
BIG = 2.5
"""Triangles this many times wider than the usual one are looked through one by one."""
MOST = 150
"""Of more places only so many are looked at; the rest go by the nearest of those."""
WAYS = np.array([way for way in product((-1.0, 0.0, 1.0), repeat=3) if any(way)])
WAYS /= np.linalg.norm(WAYS, axis=1, keepdims=True)


class Sight:
    """Everything that may stand before a place: the body in a pose and all that it wears."""

    def __init__(self, points: Points, triangles: Index) -> None:
        self.corners = points[triangles]
        self.middles = self.corners.mean(axis=1)
        reach = np.linalg.norm(self.corners - self.middles[:, None], axis=2).max(axis=1)
        big = reach > BIG * np.median(reach)
        self.sizes = [
            (np.flatnonzero(own), float(reach[own].max())) for own in (~big, big) if own.any()
        ]

    def of(self, places: Points, normals: Points) -> NDArray[np.bool_]:
        """Which places can be seen. They have to lie a little off the surface, else they hide
        themselves."""
        if len(places) > MOST:
            picked = np.linspace(0, len(places) - 1, MOST).astype(int)
            nearest = cKDTree(places[picked]).query(places)[1]
            return self.of(places[picked], normals[picked])[nearest]
        seen = np.zeros(len(places), bool)
        facing = normals @ WAYS.T
        for number in range(len(WAYS)):
            asked = np.flatnonzero(~seen & (facing[:, number] > SLANT))
            if len(asked):
                seen[asked] = ~self.covered(places[asked], WAYS[number])
        return seen

    def covered(self, places: Points, way: Points) -> NDArray[np.bool_]:
        """Whether a triangle is before each place on the way from it."""
        side = np.cross(way, np.eye(3)[np.abs(way).argmin()])
        side /= np.linalg.norm(side)
        frame = np.stack([side, np.cross(way, side), way], axis=1)
        here, middles = places @ frame, self.middles @ frame
        out = np.zeros(len(places), bool)
        for own, reach in self.sizes:
            ahead = own[middles[own, 2] + reach > here[:, 2].min()]
            near = ahead[beside(middles[ahead, :2], here[:, :2], reach)]
            if not len(near):
                continue
            found = cKDTree(middles[near, :2]).query_ball_point(here[:, :2], reach)
            place = np.repeat(np.arange(len(places)), [len(some) for some in found])
            if len(place):
                triangle = near[np.concatenate(found).astype(np.int64)]
                out[place[before(here[place], self.corners[triangle] @ frame)]] = True
        return out


def beside(points: Points, places: Points, reach: float) -> NDArray[np.bool_]:
    """The points in the square cells round the places: a quick first look at a great many."""
    low = places.min(axis=0) - 2.0 * reach
    shape = np.ceil((places.max(axis=0) + 2.0 * reach - low) / reach).astype(int) + 1
    cells = np.zeros(shape, bool)
    at = ((places - low) / reach).astype(int)
    for step in product((-1, 0, 1), repeat=2):
        cells[tuple((at + step).T)] = True
    spots = np.floor((points - low) / reach).astype(int)
    inside = ((spots >= 0) & (spots < shape)).all(axis=1)
    out = np.zeros(len(points), bool)
    out[inside] = cells[tuple(spots[inside].T)]
    return out


def before(places: Points, corners: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Seen along z: whether the triangle beside each place is over it and in front of it."""
    first = corners[:, 0]
    one, two, to = corners[:, 1] - first, corners[:, 2] - first, places - first
    size = one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]
    safe = np.where(np.abs(size) > 1e-15, size, np.inf)
    u = (to[:, 0] * two[:, 1] - to[:, 1] * two[:, 0]) / safe
    v = (one[:, 0] * to[:, 1] - one[:, 1] * to[:, 0]) / safe
    height = first[:, 2] + u * one[:, 2] + v * two[:, 2]
    inside = np.isfinite(safe) & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0)
    return inside & (height > places[:, 2])
