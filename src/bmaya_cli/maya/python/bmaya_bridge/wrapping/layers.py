"""The two sides of thin cloth: an outer and an inner layer joined at a hem.

A target often has the outer side only. The inner side then has nothing to lie on, and held by
the hem alone it drifts off. So every vertex is tied to the vertex right behind it on the other
side while the net is laid. Ties are soft and grow with the cloth, so at the end the side the
target has nothing for is set behind the other one, as far as it was on the base.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, vertex_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

Mask = NDArray[np.bool_]
Values = NDArray[np.float64]

THIN = 1.0
"""Cloth is thin where the other side is nearer than this many edges of the vertex: the two sides
of an ear or a finger are farther apart than their polygons are wide."""
BEHIND = 0.7
"""The other side lies behind the vertex, as the cosine between the way to it and into the cloth."""
AWAY = -0.5
"""And looks the other way, as the cosine between the two normals."""
NEIGHBOURS = 12
FOUND = 0.25
"""A side has its own place on the target when it lies this near to one that faces its way, as a
share of the thickness."""
FACING = 0.3
MOSTLY = 0.5
"""One side is set behind the other when more than this share of it has no place of its own: a few
such vertices on a side that lies on the target are only noise."""
SIDE = 0.1
"""And when it is more than this share of the mesh: the lids and lips of a head are thin too, and
make 0.02 of it."""


def through(net: Net) -> Index:
    """Pairs (t, 2) of vertices that face each other through thin cloth."""
    points, n = net.points, len(net.points)
    first, second = net.sides.T
    long = np.linalg.norm(points[first] - points[second], axis=1)
    count = np.maximum(np.bincount(net.sides.ravel(), minlength=n), 1)
    edge = np.bincount(net.sides.ravel(), np.repeat(long, 2), n) / count
    normals = vertex_normals(net.mesh)

    k = min(NEIGHBOURS, n)
    apart, near = cKDTree(points).query(points, k)
    vertex = np.repeat(np.arange(n), k)
    apart, near = apart.ravel(), near.ravel()
    way = points[near] - points[vertex]
    behind = -np.einsum("ij,ij->i", way, normals[vertex]) > BEHIND * apart
    away = np.einsum("ij,ij->i", normals[near], normals[vertex]) < AWAY
    joined = np.asarray(net.lengths[vertex, near]).ravel() > 0
    fits = behind & away & ~joined & (apart > 0) & (apart < THIN * edge[vertex])

    cost = np.where(fits, apart, np.inf).reshape(n, k)
    best = cost.argmin(axis=1)
    found = np.flatnonzero(np.isfinite(cost[np.arange(n), best]))
    pairs = np.stack([found, near.reshape(n, k)[found, best[found]]], axis=1)
    return np.unique(np.sort(pairs, axis=1), axis=0).reshape(-1, 2)


def thickness(net: Net, points: Points, pairs: Index) -> Values:
    """How far the second of each pair lies behind the first at `points`, straight into the cloth;
    below 0 where it came through."""
    front, back = pairs.T
    normals = vertex_normals(net.mesh.moved(points))
    return -np.einsum("ij,ij->i", points[back] - points[front], normals[front])


def lone_side(net: Net, points: Points, target: Surface, pairs: Index) -> Mask:
    """The vertices of thin cloth that the target has nothing for while it has the other side."""
    mesh = net.mesh.moved(points)
    found = target.closest(points, facing=vertex_normals(mesh), least=FACING).distances
    front = np.concatenate([pairs[:, 0], pairs[:, 1]])
    back = np.concatenate([pairs[:, 1], pairs[:, 0]])
    thick = np.linalg.norm(net.points[front] - net.points[back], axis=1)
    lies = np.zeros(len(points), dtype=bool)
    lies[front[found[front] < FOUND * thick]] = True
    lone = np.zeros(len(points), dtype=bool)
    lone[back[lies[front] & ~lies[back]]] = True

    tied = np.unique(pairs)
    sides, label = connected_components(adjacency(mesh)[tied][:, tied], directed=False)
    share = np.bincount(label, lone[tied], sides) / np.bincount(label, minlength=sides)
    lone[tied] &= share[label] > MOSTLY
    if lone.sum() < SIDE * len(points):
        return np.zeros(len(points), dtype=bool)
    return lone | _beside(net, points, target, lone, tied)


def _beside(net: Net, points: Points, target: Surface, lone: Mask, tied: Index) -> Mask:
    """The last row of the `lone` side, at a hem that is a strip of faces: an edge joins it to the
    other side, so nothing is tied to it."""
    out = np.zeros(len(points), dtype=bool)
    around = adjacency(net.mesh) @ lone.astype(np.float64) > 0
    around[tied] = False
    row = np.flatnonzero(around)
    if not len(row):
        return out
    thick = _other_side(net, lone | around).closest(net.points[row]).distances
    out[row] = target.closest(points[row]).distances > FOUND * thick
    return out


def _other_side(net: Net, lone: Mask) -> Surface:
    triangles = net.mesh.triangles
    return Surface(Mesh(net.points, triangles[~lone[triangles].any(axis=1)]))


def set_behind(net: Net, points: Points, lone: Mask) -> Points:
    """`points` with the `lone` side as far behind the other one as it is on the base."""
    other = _other_side(net, lone)
    hits = other.closest(net.points[lone])
    corners = other.mesh.triangles[hits.triangles]
    weights = _weights(net.points[corners], hits.points)

    away = net.points[lone] - hits.points
    before = _frames(net.points, corners, weights, other.vertex_normals)
    after = _frames(points, corners, weights, other.moved(points).vertex_normals)
    out = points.copy()
    out[lone] = np.einsum("vc,vci->vi", weights, points[corners])
    out[lone] += np.einsum("vi,vai,vaj->vj", away, before, after)
    return out


def spoiled_side(net: Net, points: Points, target: Surface) -> Mask:
    """Where the side that the target has nothing for came through the other one, doubled or
    halved the thickness of the cloth, or turned over: a fold tighter than the cloth is thick."""
    pairs = through(net)
    spoiled = np.zeros(len(points), dtype=bool)
    lone = lone_side(net, points, target, pairs)
    if not lone.any():
        return spoiled
    pairs = np.concatenate([pairs, pairs[:, ::-1]])
    pairs = pairs[lone[pairs[:, 1]] & ~lone[pairs[:, 0]]]
    share = thickness(net, points, pairs) / thickness(net, net.points, pairs)
    normals = vertex_normals(net.mesh.moved(points))
    alike = np.einsum("ij,ij->i", normals[pairs[:, 0]], normals[pairs[:, 1]]) > 0
    spoiled[pairs[(share < 0.5) | (share > 2.0) | alike, 1]] = True
    return spoiled


def _weights(corners: Points, at: Points) -> Points:
    """The barycentric weights of a point in each triangle (n, 3, 3)."""
    one, two = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    normal = np.cross(one, two)
    area = np.maximum(np.einsum("ij,ij->i", normal, normal), 1e-30)
    from_first = at - corners[:, 0]
    second = np.einsum("ij,ij->i", np.cross(from_first, two), normal) / area
    third = np.einsum("ij,ij->i", np.cross(one, from_first), normal) / area
    return np.stack([1.0 - second - third, second, third], axis=1)


def _frames(points: Points, corners: Index, weights: Points, normals: Points) -> Points:
    """Three axes (n, 3, 3) at a place on each triangle: out of the surface, and two along it."""
    out = np.einsum("vc,vci->vi", weights, normals[corners])
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-30)
    along = points[corners[:, 1]] - points[corners[:, 0]]
    along -= np.einsum("vi,vi->v", along, out)[:, None] * out
    along /= np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-30)
    return np.stack([out, along, np.cross(out, along)], axis=1)
