"""The two sides of thin cloth: an outer and an inner layer joined at a hem.

A target often has the outer side only. The inner side then has nothing to lie on, and held by
the hem alone it drifts off. So every vertex is tied to the vertex right behind it on the other
side, and the cloth keeps its thickness wherever the target does not say otherwise.
"""

from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, vertex_normals
from bmaya_bridge.wrapping.net import Net

THIN = 1.0
"""Cloth is thin where the other side is nearer than this many edges of the vertex: the two sides
of an ear or a finger are farther apart than their polygons are wide."""
BEHIND = 0.7
"""The other side lies behind the vertex, as the cosine between the way to it and into the cloth."""
AWAY = -0.5
"""And looks the other way, as the cosine between the two normals."""
NEIGHBOURS = 12


def through(net: Net) -> Index:
    """Pairs (t, 2) of vertices that face each other through thin cloth."""
    points, n = net.points, len(net.points)
    first, second = net.sides.T
    long = np.linalg.norm(points[first] - points[second], axis=1)
    count = np.maximum(np.bincount(net.sides.ravel(), minlength=n), 1)
    edge = np.bincount(net.sides.ravel(), np.tile(long, 2).reshape(2, -1).T.ravel(), n) / count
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
