"""Smooth fields over the base: a coarse step moves a few control nodes and every vertex follows
the nodes near it along the surface."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.net import Net, farthest

SPREAD = 2.0
"""How far a node is felt, in distances between nodes."""
AT_ONCE = 128


def fields(net: Net, movable: NDArray[np.bool_], count: int, area: float) -> sp.csr_matrix:
    """Weights (vertices, nodes) of `count` nodes over the movable part, whose area is `area`.

    They add up to 1 and fade to nothing toward the vertices that may not move.
    """
    points, lengths, n = net.points, net.lengths, len(net.points)
    ids = np.flatnonzero(movable)
    chosen = ids[farthest(points[ids], count)]
    _, label = connected_components(lengths, directed=False)
    without = np.setdiff1d(label[ids], label[chosen])
    chosen = np.concatenate([chosen, [ids[label[ids] == shell][0] for shell in without]])
    chosen = chosen.astype(np.int64)

    apart = float(np.sqrt(area / count))
    rows, columns, values = [], [], []
    for low in range(0, len(chosen), AT_ONCE):
        nodes = chosen[low : low + AT_ONCE]
        away = dijkstra(lengths, directed=False, indices=nodes, limit=SPREAD * apart)
        node, vertex = np.nonzero(np.isfinite(away))
        rows.append(vertex)
        columns.append(node + low)
        values.append((1.0 - (away[node, vertex] / (SPREAD * apart)) ** 2) ** 2)

    felt = np.zeros(n, dtype=bool)
    felt[np.concatenate(rows)[np.concatenate(values) > 1e-9]] = True
    lonely = np.flatnonzero(movable & ~felt)
    if len(lonely):
        _, near = cKDTree(points[chosen]).query(points[lonely])
        rows.append(lonely)
        columns.append(near)
        values.append(np.ones(len(lonely)))
    entries = (np.concatenate(values), (np.concatenate(rows), np.concatenate(columns)))
    basis = sp.csr_matrix(entries, (n, len(chosen)))
    total = np.asarray(basis.sum(axis=1)).ravel()
    scale = np.where(movable, 1.0 / np.maximum(total, 1e-12), 0.0)
    kept = np.flatnonzero(~movable)
    if len(kept):
        away = dijkstra(lengths, directed=False, indices=kept, min_only=True, limit=apart)
        t = np.clip(np.asarray(away) / apart, 0.0, 1.0)
        scale *= t * t * (3.0 - 2.0 * t)
    return (sp.diags(scale) @ basis).tocsr()
