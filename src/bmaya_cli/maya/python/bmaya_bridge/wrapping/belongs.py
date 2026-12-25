"""What of the target belongs to a base that is itself only a part of a model.

A hand cut from its arm ends where the target goes on: the arm, and behind the arm a thigh that
lies nearer to the palm than the fingers do. The target is cut where the base ends, and what the cut
sets free from the base's own piece is left out.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components

from bmaya_bridge.wrapping.facing import Facing
from bmaya_bridge.wrapping.mesh import Index, Mesh, face_areas, vertex_normals
from bmaya_bridge.wrapping.surface import Surface

Mask = NDArray[np.bool_]

STRIP = 0.1
"""Past the end of the base so much of the target stays, in base diagonals: the last row of the
base has to lie on something."""
FOUND = 0.05
"""A piece is the base's own when this share of the base looks at it from nearby."""
NEXT_TO = 0.05
"""Or when most of it lies this close to the base, in its diagonals: a nail made as a shell."""


def own_part(base: Mesh, ends: Index, target: Surface, reach: float) -> Mask:
    """The triangles of the target that the base is to lie on, all of them for a base without
    `ends`, the vertices of its open borders that have no counterpart on the target."""
    triangles = target.mesh.triangles
    everything = np.ones(len(triangles), dtype=bool)
    if not len(ends):
        return everything
    over = Surface(base)
    middles = target.corner_a + (target.edge_ab + target.edge_ac) / 3.0
    hits = over.closest(middles)
    corner = base.triangles[hits.triangles]
    past = over.on_open_border(hits) & np.isin(corner, ends).any(axis=1)
    piece = _pieces(target.mesh, ~past)
    if piece.max() == 0:
        return everything

    seen = Facing(target, reach).closest(base.points, vertex_normals(base), reach)
    looked_at = piece[seen.triangles[np.isfinite(seen.distances)]]
    votes = np.bincount(looked_at[looked_at >= 0], minlength=piece.max() + 1)
    area = np.where(past, 0.0, face_areas(target.mesh))
    beside = hits.distances < NEXT_TO * base.diagonal
    inside = np.maximum(piece, 0)
    total = np.bincount(inside, weights=area)
    near = np.bincount(inside, weights=area * beside)
    own = (votes > FOUND * len(base.points)) | (near > 0.5 * total)
    if not own.any():
        return everything
    return np.where(past, hits.distances < STRIP * base.diagonal, own[inside])


def _pieces(mesh: Mesh, use: Mask) -> Index:
    """The connected piece of every triangle in `use`, numbered from 0; -1 for the others."""
    out = np.full(len(use), -1, dtype=np.int64)
    corners = mesh.triangles[use]
    n = len(mesh.points)
    ends = (corners.ravel(), np.roll(corners, 1, axis=1).ravel())
    graph = sp.coo_matrix((np.ones(corners.size), ends), (n, n))
    _, label = connected_components(graph, directed=False)
    _, out[use] = np.unique(label[corners[:, 0]], return_inverse=True)
    return out
