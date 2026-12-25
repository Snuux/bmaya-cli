"""The rest shape of the base, kept as cells that want to stay what they were.

A cell is a vertex with every vertex of the polygons around it. Turning is free. So is one size for
the whole cell, though neighbours share it smoothly. Anything else, stretching one way more than
the other, is allowed and has a price: without it a coarse net grows in patches, for free it
crumples. The rest shape is always the base's own, never the last step's, so nothing adds up.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from numpy.typing import NDArray

from bmaya_bridge.wrapping.layers import through
from bmaya_bridge.wrapping.mesh import Points
from bmaya_bridge.wrapping.net import Net

ACROSS_WEIGHT = 0.5
"""A diagonal of a polygon against its edges."""
SHEAR_COST = 0.25
"""What a cell pays for being more than turned and sized, against what its edges pay for not
following it, once every vertex is free. At 1 round volumes stay bare and a sweater keeps turned
faces; cheaper than this they spike."""
SMOOTH_SPAN = 0.005
SMOOTH_EDGES = 0.5
"""Sizes are alike over this many base diagonals, and over at least so many edges. Four and three
times wider, a part that has to grow beside one that does not was held back."""


class Cells:
    """`net` in units of the base's diagonal. The matrix of the elastic energy never changes, so
    one step is: `maps(x)`, what every cell became, then `pull(maps)`, the right-hand side.
    `shear_cost` is the price of a cell that is more than turned and sized."""

    def __init__(self, net: Net, shear_cost: float = SHEAR_COST) -> None:
        rest, n = net.points, len(net.points)
        pairs = np.concatenate([net.sides, net.across, net.ties(), through(net)])
        weight = np.ones(len(pairs))
        weight[len(net.sides) : len(net.sides) + len(net.across)] = ACROSS_WEIGHT

        start = np.concatenate([pairs[:, 0], pairs[:, 1]])
        end = np.concatenate([pairs[:, 1], pairs[:, 0]])
        spokes = len(start)
        row = np.arange(spokes)
        gather = sp.csr_matrix((np.ones(spokes), (start, row)), (n, spokes))
        signs = np.tile([-1.0, 1.0], spokes)
        ends = np.stack([start, end], axis=1).ravel()
        difference = sp.csr_matrix((signs, (np.repeat(row, 2), ends)), (spokes, n))

        spoke = rest[end] - rest[start]
        squared = np.einsum("ij,ij->i", spoke, spoke)
        both_ways = np.tile(weight, 2)
        spoke_weight = both_ways / (both_ways * squared).sum()
        self._own = np.maximum(gather @ (spoke_weight * squared), 1e-30)
        self.mass: NDArray[np.float64] = self._own / self._own.sum()
        self.matrix = (difference.T @ sp.diags(spoke_weight) @ difference).tocsr()
        # row k + axis * n: the edges of cell k now, against that axis of its edges at rest
        along = [gather @ sp.diags(spoke_weight * axis) @ difference for axis in spoke.T]
        self._against_rest = sp.vstack(along).tocsr()
        self._from_maps = self._against_rest.T.tocsr()

        moments = self._moments(rest)
        self._cost = shear_cost * np.trace(moments, axis1=1, axis2=2)[:, None, None] / 3
        self._solve = np.linalg.inv(moments + np.maximum(self._cost, 1e-30) * np.eye(3))
        self._smoother = spla.splu(self._smoothing(net))

    def _smoothing(self, net: Net) -> sp.csc_matrix:
        first, second = net.sides.T
        long = np.linalg.norm(net.points[first] - net.points[second], axis=1)
        reach = (SMOOTH_SPAN / np.maximum(long, 1e-12)) ** 2 + SMOOTH_EDGES**2
        alike = reach * (self.mass[first] + self.mass[second]) / 2
        half = sp.coo_matrix((alike, (first, second)), (len(net.points), len(net.points)))
        links = (half + half.T).tocsr()
        own = np.asarray(links.sum(axis=1)).ravel()
        return sp.csc_matrix(sp.diags(self.mass + own) - links)

    def _moments(self, x: Points) -> Points:
        return np.asarray(self._against_rest @ x).reshape(3, -1, 3).transpose(1, 2, 0)

    def maps(self, x: Points) -> Points:
        """Per cell the linear map (n, 3, 3) from its rest shape that the edges are held to."""
        moments = self._moments(x)
        u, values, vt = np.linalg.svd(moments)
        mirrored = np.linalg.det(u @ vt) < 0
        u[mirrored, :, 2] *= -1
        values[mirrored, 2] *= -1
        turn = u @ vt
        raw = np.log(np.maximum(values.sum(axis=1), 1e-30) / self._own)
        size = np.exp(self._smoother.solve(self.mass * raw))
        return np.asarray((moments + self._cost * size[:, None, None] * turn) @ self._solve)

    def pull(self, maps: Points) -> Points:
        return np.asarray(self._from_maps @ maps.transpose(2, 0, 1).reshape(-1, 3))
