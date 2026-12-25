"""The turned-in end of a sleeve: the strip of cloth that goes from its edge back inside.

Two sleeves meet where their outer sides end, whether or not either is turned in there. Taken by
their open borders, a plain sleeve stuffed its last rows into the strip of the other.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.borders import rims
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, face_normals
from bmaya_bridge.wrapping.still import round_holes
from bmaya_bridge.wrapping.surface import Surface

OUTSIDE = 0.4
"""A face is on the outer side of a sleeve when it looks away from the axis of the sleeve by this
cosine. The flat ring at the end of a cuff has 0, the inner side -1."""
DEEP = 1.0
"""A strip that goes farther than this many times the width of the hole is no turned-in end: a hole
in a flat sheet has all of it round it."""


def turned_in(surface: Surface) -> Index:
    """The triangles of every turned-in end."""
    mesh = surface.mesh
    borders = rims(surface)
    # an eye hole has the thickness of the lid there: that is laid onto the lid of the target
    holes = round_holes(mesh, borders)
    borders = [rim for rim, hole in zip(borders, holes) if not len(hole)]  # noqa: B905
    if not borders:
        return np.empty(0, dtype=np.int64)
    centers = cKDTree(mesh.points[mesh.triangles].mean(axis=1))
    found = [_strip(mesh, rim, centers) for rim in borders]
    return np.unique(np.concatenate(found))


def outer(surface: Surface) -> Surface:
    """The surface without its turned-in ends."""
    turned = turned_in(surface)
    if not len(turned):
        return surface
    mesh = surface.mesh
    return Surface(Mesh(mesh.points, np.delete(mesh.triangles, turned, axis=0)))


def _strip(mesh: Mesh, rim: Index, centers: cKDTree) -> Index:
    """The triangles from a border, given as its edges, to where the outer side begins."""
    none = np.empty(0, dtype=np.int64)
    start, end = mesh.points[rim[:, 0]], mesh.points[rim[:, 1]]
    middle = 0.5 * (start + end).mean(axis=0)
    axis = np.cross(start - middle, end - middle).sum(axis=0)
    axis /= max(float(np.linalg.norm(axis)), 1e-30)
    width = 2.0 * float(np.linalg.norm(start - middle, axis=1).max())

    def from_axis(places: Points) -> Points:
        off = places - middle
        return np.asarray(off - np.outer(off @ axis, axis))

    def is_inside(triangles: Index) -> NDArray[np.bool_]:
        off = from_axis(mesh.points[triangles].mean(axis=1))
        looks = np.einsum("ij,ij->i", face_normals(Mesh(mesh.points, triangles)), off)
        return np.asarray(looks < OUTSIDE * np.linalg.norm(off, axis=1))

    if not is_inside(rim).all():
        return none
    near = np.sort(centers.query_ball_point(middle, 2.0 * DEEP * width)).astype(np.int64)
    inside = near[is_inside(mesh.triangles[near])]
    piece = _joined(mesh.triangles[inside])
    at_rim = np.isin(mesh.triangles[inside], rim[:, :2]).sum(axis=1) >= 2
    strip = inside[piece == piece[at_rim][0]]
    if len(np.unique(piece[at_rim])) > 1:
        return none
    if np.linalg.norm(centers.data[strip] - middle, axis=1).max() > DEEP * width:
        return none

    def far(vertices: Index) -> float:
        return float(np.linalg.norm(from_axis(mesh.points[vertices]), axis=1).mean())

    # the outside goes round the strip; past the flat hem of a skirt the cloth goes on inwards
    others = np.delete(mesh.triangles, strip, axis=0)
    last = np.setdiff1d(np.intersect1d(mesh.triangles[strip], others), rim[:, :2])
    if not len(last) or far(last) <= far(rim[:, 0]):
        return none
    return strip


def _joined(triangles: Index) -> Index:
    """Which piece each triangle is of; pieces that meet in a corner alone are two."""
    sides = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    _, edge = np.unique(np.sort(sides, axis=1), axis=0, return_inverse=True)
    n = len(triangles)
    owner = np.tile(np.arange(n), 3)
    graph = sp.coo_matrix((np.ones(3 * n), (owner, n + edge.ravel())), (4 * n, 4 * n))
    _, label = connected_components(graph, directed=False)
    return np.asarray(label[:n], dtype=np.int64)
