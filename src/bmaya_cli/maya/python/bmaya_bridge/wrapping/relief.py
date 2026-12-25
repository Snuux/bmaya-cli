"""A picture of a surface seen along one direction: how high it stands at every cell of a grid.

It does not depend on how the surface is cut into polygons, so a lid of six edges and the lid of
a scan read the same way.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points

DENSE = 1.5
"""A triangle is sampled this many times per cell along its longest side, so no cell under it is
missed."""
MOST = 512
"""And at most so many times: a triangle wider than the picture."""
BATCH = 2_000_000
"""So many samples are held at once."""


@dataclass(frozen=True)
class View:
    """Where the picture looks from: its middle, the directions of its columns and rows and the
    direction towards the eye, and the size of a cell."""

    middle: Points
    right: Points
    high: Points
    out: Points
    cell: float
    columns: int
    rows: int

    def point(self, column: float, row: float, height: float) -> Points:
        """The place in space of the middle of a cell at a height."""
        across = (column + 0.5 - 0.5 * self.columns) * self.cell
        along = (row + 0.5 - 0.5 * self.rows) * self.cell
        return np.asarray(self.middle + across * self.right + along * self.high + height * self.out)


@dataclass(frozen=True)
class Relief:
    view: View
    height: NDArray[np.float64]
    """(rows, columns): how far towards the eye the nearest surface stands, nan where none is."""
    triangle: Index
    """The triangle seen in each cell, -1 where none is."""

    def point(self, column: int, row: int) -> Points:
        return self.view.point(column, row, float(self.height[row, column]))


def relief(mesh: Mesh, view: View, triangles: Index | None = None) -> Relief:
    """The picture of the mesh, or of some of its triangles."""
    chosen = np.arange(len(mesh.triangles)) if triangles is None else triangles
    corners = mesh.points[mesh.triangles[chosen]] - view.middle
    flat = np.stack([corners @ view.right, corners @ view.high], axis=-1) / view.cell
    half = 0.5 * np.array([view.columns, view.rows])
    seen = (flat.max(axis=1) > -half).all(axis=1) & (flat.min(axis=1) < half).all(axis=1)
    chosen, corners, flat = chosen[seen], corners[seen], flat[seen]

    sides = flat - np.roll(flat, -1, axis=1)
    longest = np.linalg.norm(sides, axis=2).max(axis=1)
    steps = np.clip(np.ceil(DENSE * longest), 1, MOST).astype(np.int64)

    height = np.full(view.rows * view.columns, -np.inf)
    triangle = np.full(view.rows * view.columns, -1, dtype=np.int64)
    for count in np.unique(steps):
        first, second = np.meshgrid(np.arange(count + 1), np.arange(count + 1), indexing="ij")
        inside = first + second <= count
        weights = np.stack([first[inside], second[inside]], axis=1) / count
        weights = np.concatenate([1.0 - weights.sum(axis=1, keepdims=True), weights], axis=1)
        same = np.flatnonzero(steps == count)
        most = max(BATCH // len(weights), 1)
        for start in range(0, len(same), most):
            mine = same[start : start + most]
            _splat(view, corners[mine], chosen[mine], weights, height, triangle)

    height[triangle < 0] = np.nan
    shape = (view.rows, view.columns)
    return Relief(view, height.reshape(shape), triangle.reshape(shape))


def _splat(
    view: View,
    corners: Points,
    owners: Index,
    weights: Points,
    height: NDArray[np.float64],
    triangle: Index,
) -> None:
    """Write the samples of some triangles into the picture where they stand higher."""
    points = np.einsum("sc,tcd->tsd", weights, corners)
    column = np.floor(points @ view.right / view.cell + 0.5 * view.columns).astype(np.int64)
    row = np.floor(points @ view.high / view.cell + 0.5 * view.rows).astype(np.int64)
    high = points @ view.out
    owner = np.repeat(owners[:, None], weights.shape[0], axis=1)
    kept = (column >= 0) & (column < view.columns) & (row >= 0) & (row < view.rows)
    cell = (row * view.columns + column)[kept]
    high, owner = high[kept], owner[kept]
    order = np.argsort(high)
    cell, high, owner = cell[order], high[order], owner[order]
    # the last write to a cell is its highest sample of this batch
    higher = high > height[cell]
    height[cell[higher]] = high[higher]
    triangle[cell[higher]] = owner[higher]
