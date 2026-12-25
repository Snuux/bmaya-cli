"""Lids and lips of the base led onto those of the target: rim on rim.

A row of vertices along the rim of an opening is asked to lie on the rim of the same opening of
the target, and its two ends on the ends of that rim. Along the rim the rest of the row is free:
the shape of the net spreads it between the corners.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp

from bmaya_bridge.wrapping.face import LINES, Face, opening_of, rows
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points
from bmaya_bridge.wrapping.pulls import Wishes


@dataclass(frozen=True)
class Row:
    vertices: Index
    """Vertices of the base along a lid or a lip, from one corner to the other."""
    onto: Points
    """The rim of the target they belong on, as a row of points from the same corner on."""


@dataclass(frozen=True)
class Rows:
    rows: list[Row]

    def moved(self, offset: Points, scale: float) -> Rows:
        return Rows([Row(row.vertices, (row.onto - offset) * scale) for row in self.rows])

    def within(self, place: Index) -> Rows:
        """The rows of a part of the base: `place` has the new number of every vertex, -1 for one
        that is left out, and a row with such a vertex is left out too."""
        inside = [row for row in self.rows if (place[row.vertices] >= 0).all()]
        return Rows([Row(place[row.vertices], row.onto) for row in inside])

    @property
    def vertices(self) -> Index:
        return np.concatenate([np.empty(0, dtype=np.int64), *(row.vertices for row in self.rows)])

    def wishes(self, x: Points) -> Wishes:
        """One wish per vertex of every row: a corner to the end of its rim, any other vertex
        onto the nearest stretch of the rim, wherever along it."""
        to, axes, along, across = (
            [np.zeros((0, 3))],
            [np.zeros((0, 3))],
            [np.zeros(0)],
            [np.zeros(0)],
        )
        for row in self.rows:
            here = x[row.vertices]
            start, step = row.onto[:-1], np.diff(row.onto, axis=0)
            long = np.maximum(np.einsum("ij,ij->i", step, step), 1e-30)
            share = np.einsum("psd,sd->ps", here[:, None] - start[None], step) / long
            places = start[None] + np.clip(share, 0.0, 1.0)[..., None] * step[None]
            nearest = np.linalg.norm(places - here[:, None], axis=2).argmin(axis=1)
            ends = np.zeros(len(here))
            ends[[0, -1]] = 1.0
            last = share[np.arange(len(here)), nearest]
            beside = np.where((last < 0.0) | (last > 1.0), 0.0, 1.0)
            beside[[0, -1]] = 1.0
            goal = places[np.arange(len(here)), nearest]
            goal[[0, -1]] = row.onto[[0, -1]]

            to.append(goal)
            axes.append(step[nearest] / np.sqrt(long[nearest])[:, None])
            along.append(ends)
            across.append(beside)
        count = len(self.vertices)
        pick = sp.csr_matrix((np.ones(count), (np.arange(count), self.vertices)), (count, len(x)))
        return Wishes(
            pick,
            np.concatenate(to),
            np.concatenate(axes),
            np.concatenate(along),
            np.concatenate(across),
        )


def rows_onto(here: Face, there: Face, mesh: Mesh, landings: dict[str, Points]) -> dict[str, Row]:
    """The lids and lips of the face of `mesh` that can be led onto those of the other face, by
    name: of an opening both faces show in the same state, with every rim of it read on both, a
    row of edges along each on the mesh and both corners among the sure `landings`."""
    mine = rows(here, mesh)
    out = {}
    for opening in ("mouth", "eye_l", "eye_r"):
        lines = [name for name, through in LINES.items() if opening_of(through[0]) == opening]
        ends = {end for name in lines for end in (LINES[name][0], LINES[name][2])}
        read = all(name in mine and name in there.rims for name in lines)
        if not read or here.read[opening] != there.read[opening] or not ends <= set(landings):
            continue

        for name in lines:
            rim, first = there.rims[name], landings[LINES[name][0]]
            if np.linalg.norm(rim[-1] - first) < np.linalg.norm(rim[0] - first):
                rim = rim[::-1]
            out[name] = Row(mine[name], rim)
    return out
