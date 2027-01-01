"""Weights for a mesh on a skeleton: through the volume, then softened."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from bmaya_bridge.helperjoints import limited
from bmaya_bridge.skinning.bones import Holding, Skeleton, held_values, hold
from bmaya_bridge.skinning.folds import opened
from bmaya_bridge.skinning.passages import arms, body_of, widened
from bmaya_bridge.skinning.soften import net_of, soften
from bmaya_bridge.skinning.volume import Index, Mask, Values, Volume
from bmaya_bridge.wrapping.mesh import Mesh, adjacency


@dataclass(frozen=True)
class Bound:
    weights: Values
    """(vertices, joints), each row adds up to 1."""
    unreached: Index
    """Vertices with no flesh under them: they follow their neighbours."""
    holding: Holding


class NoBones(ValueError):
    """No bone of the skeleton runs inside the mesh."""


def bind(mesh: Mesh, skeleton: Skeleton, most: int) -> Bound:
    volume = Volume(mesh)
    holding = hold(skeleton, volume)
    held, values = held_values(holding.owner, len(skeleton.names))
    if not held.any():
        raise NoBones
    settled, reached = volume.spread(held, values)
    under, found = volume.under_skin(reached)
    weights = filled(volume.skin, under @ settled, found)

    radius = weights @ holding.radius
    net = net_of(volume.skin)
    soft = soften(volume.skin, net, weights.argmax(1), skeleton.parents, skeleton.at, radius)
    body, order = body_of(skeleton)
    turning = arms(body, order)
    soft = widened(volume.skin.points, net.edge, skeleton, turning, soft, weights, radius)
    soft = opened(volume.skin, body, order, soft, most)
    return Bound(limited(soft, most)[volume.welded], np.flatnonzero(~found[volume.welded]), holding)


def filled(mesh: Mesh, weights: Values, found: Mask) -> Values:
    """Rows of the vertices the volume did not reach, settled between their neighbours. A piece
    with no reached vertex follows the nearest reached one."""
    if found.all():
        return weights
    graph = adjacency(mesh)
    piece = connected_components(graph, directed=False)[1]
    near = np.isin(piece, piece[found])
    out = weights.copy()

    free = near & ~found
    if free.any():
        degree = sp.diags(np.asarray(graph.sum(1)).ravel())
        rows = (degree - graph).tocsr()[free]
        solver = splu(rows[:, free].tocsc())
        out[free] = solver.solve(-(rows[:, found] @ weights[found]))
    alone = ~near
    if alone.any():
        known = np.flatnonzero(near)
        out[alone] = out[known[cKDTree(mesh.points[known]).query(mesh.points[alone])[1]]]
    return out
