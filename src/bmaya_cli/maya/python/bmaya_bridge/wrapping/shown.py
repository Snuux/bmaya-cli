"""What shows through the skin of a face: an eyeball between its lids, teeth and a tongue between
the lips.

Such a part is its own piece of the mesh and lies inside the head: seen from the front, the skin
hides some of it. A brow, lashes, hair and glasses lie in front of the skin and hide nothing of
themselves. Where a part from inside shows, the skin has an opening, whatever the skin does
behind it: a socket closed by a sheet behind the eyeball has no other rim to find.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from bmaya_bridge.wrapping.folds import Fold, Opening, Rim
from bmaya_bridge.wrapping.frame import CELL, Frame
from bmaya_bridge.wrapping.mesh import Index, Mesh, components
from bmaya_bridge.wrapping.relief import Relief, View, relief

HIDDEN = 0.15
"""A part lies inside the head when the skin hides this share of it or more: the lids hide more
than half of an eyeball, and a seventh still of the eye of a doll."""

SEEN = (0.4, (-0.55, 0.5))
"""The face is drawn from the front this far to each side of the nose and between these
heights."""
THIN = 3
"""What shows through a gap narrower than so many cells is left out: a tooth that pokes through
a cheek, the strand that would join it to the mouth."""
RIM = 3
"""The rim of an opening that shows a part from inside is the skin within so many cells of it."""


def showing(mesh: Mesh, skin: Index, others: Index, view: View) -> tuple[Relief, NDArray[np.bool_]]:
    """The skin as the view sees it, and the cells where a part from inside the head shows."""
    outer = relief(mesh, view, skin)
    shows = np.zeros(outer.height.shape, dtype=bool)
    piece = components(mesh)[mesh.triangles[others][:, 0]]
    for each in np.unique(piece):
        part = relief(mesh, view, others[piece == each])
        there = np.isfinite(part.height)
        front = there & ~(outer.height >= part.height)
        if there.any() and front.sum() <= (1.0 - HIDDEN) * there.sum():
            shows |= front
    return outer, shows


class Through:
    """The openings of a face that show a part from inside the head, seen from the front."""

    def __init__(self, mesh: Mesh, frame: Frame, skin: Index, others: Index) -> None:
        self.mesh = mesh
        self.frame = frame
        self.outer: Relief | None = None
        if not len(others):
            return
        wide, (low, high) = SEEN
        columns = 2 * int(round(wide / CELL)) + 1
        rows = int(round((high - low) / CELL))
        middle = frame.world(np.array([0.0, 0.5 * (low + high), 0.0]))
        view = View(middle, frame.left, frame.up, frame.front, CELL * frame.unit, columns, rows)
        self.outer, self.shows = showing(mesh, skin, others, view)
        self.aside = (np.arange(columns) - columns // 2) * CELL
        self.up = 0.5 * (low + high) + (np.arange(rows) + 0.5 - 0.5 * rows) * CELL

    def opening(
        self, side: float, aside: tuple[float, float], heights: tuple[float, float]
    ) -> Opening | None:
        """The biggest opening between two distances to one side of the nose (1 left, -1 right)
        and two heights, from its end nearer the nose on."""
        if self.outer is None:
            return None
        there = (side * self.aside >= aside[0]) & (side * self.aside <= aside[1])
        window = (self.up[:, None] > heights[0]) & (self.up[:, None] < heights[1]) & there[None]
        wide = ndimage.binary_opening(self.shows, np.ones((THIN, THIN), dtype=bool))
        blobs, count = ndimage.label(wide & window)
        if not count:
            return None
        sizes = ndimage.sum(np.ones_like(blobs), blobs, np.arange(1, count + 1))
        blob = blobs == 1 + int(np.argmax(sizes))

        found = []
        for column in np.flatnonzero(blob.any(axis=0)):
            rows = np.flatnonzero(blob[:, column])
            top = self._rim(column, int(rows.max()), 1)
            bottom = self._rim(column, int(rows.min()), -1)
            if top is not None and bottom is not None:
                found.append((float(side * self.aside[column]), Fold(top, bottom)))
        if len(found) < 2:
            return None
        found.sort(key=lambda each: each[0])
        return Opening(np.array([at for at, _ in found]), [fold for _, fold in found])

    def _rim(self, column: int, row: int, upward: int) -> Rim | None:
        """The skin next to the last cell of an opening in a column."""
        assert self.outer is not None
        for step in range(1, RIM + 1):
            at = row + upward * step
            if 0 <= at < len(self.up) and self.outer.triangle[at, column] >= 0:
                corners = self.mesh.triangles[self.outer.triangle[at, column]]
                return Rim(self.outer.point(column, at), corners)
        return None
