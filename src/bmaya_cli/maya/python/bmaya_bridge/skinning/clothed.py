"""Weights for a mesh that has clothes in it: the body is bound without them, then they take
their weights from it, as clothes in a mesh of their own do."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from scipy.spatial import cKDTree

from bmaya_bridge.skinning import binding, worn
from bmaya_bridge.skinning.binding import Bound
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.skinning.volume import (
    WELD_SHARE,
    Index,
    Mask,
    covers,
    facing_out,
    grid_for,
    layers,
    rooms_of,
)
from bmaya_bridge.wrapping.mesh import Mesh, weld

LONGEST = 160
"""Small cubes along the mesh are enough to tell a shirt from a body."""


class Clothed(NamedTuple):
    bound: Bound
    cloth: Index
    """The vertices of the clothes."""
    hard: int
    """How many of their pieces move as one."""


def bind(mesh: Mesh, skeleton: Skeleton, most: int) -> Clothed:
    cloth = clothes_in(mesh)
    if not cloth.any():
        return Clothed(binding.bind(mesh, skeleton, most), np.empty(0, np.int64), 0)
    body, own = part(mesh, ~cloth)
    found = binding.bind(body, skeleton, most)
    over, others = part(mesh, cloth)
    weights = np.zeros((len(mesh.points), found.weights.shape[1]))
    weights[own] = found.weights
    dressed = worn.dress(body, found.weights, over, most)
    weights[others] = dressed.weights
    bound = Bound(weights, own[found.unreached], found.holding)
    return Clothed(bound, others, len(dressed.hard))


def clothes_in(mesh: Mesh) -> Mask:
    """The vertices of the pieces worn over others, with the small ones fastened to them."""
    extent = float(np.ptp(mesh.points, axis=0).max())
    welded, spot = weld(mesh, WELD_SHARE * extent)
    skin = facing_out(welded)
    parts = [part for side in layers(skin) for part in side]
    if len(parts) < 2:
        return np.zeros(len(mesh.points), bool)
    over = covers(rooms_of(skin, grid_for(skin.points, skin.triangles, LONGEST), parts))
    out = np.zeros(len(skin.points), bool)
    for number in over:
        out[skin.triangles[parts[number]]] = True
    if over:
        fasten(skin, out)
    return out[spot]


def fasten(skin: Mesh, cloth: Mask) -> None:
    """Adds the buckles and buttons that lie on the clothes, and not nearer to the skin."""
    bare = ~cloth
    small = worn.small_shells(skin, skin.diagonal)
    for verts in small:
        bare[verts] = False
    if not bare.any():
        return
    on_cloth, on_skin = (cKDTree(skin.points[own]) for own in (cloth, bare))
    for verts in small:
        points = skin.points[verts]
        cloth[verts] = on_cloth.query(points)[0].min() < on_skin.query(points)[0].min()


def part(mesh: Mesh, verts: Mask) -> tuple[Mesh, Index]:
    """The triangles on these vertices alone, and the number each vertex had."""
    own = np.flatnonzero(verts)
    place = np.full(len(verts), -1)
    place[own] = np.arange(len(own))
    kept = mesh.triangles[verts[mesh.triangles].all(axis=1)]
    return Mesh(mesh.points[own], place[kept]), own
