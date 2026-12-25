"""Triangle meshes as numpy arrays and the topology helpers the solver needs."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

Points = NDArray[np.float64]
Faces = NDArray[np.int64]
Index = NDArray[np.int64]

MIRROR_SHARE = 0.25
"""How far a vertex may lie from its twin's reflection, as a share of its own shortest edge."""


@dataclass(frozen=True)
class Mesh:
    """Vertices (n, 3) and triangles (m, 3).

    Polygons of a source mesh are split into triangles for the solve only;
    the vertex order is the caller's and is never changed here.
    """

    points: Points
    triangles: Faces

    def __post_init__(self) -> None:
        if self.points.ndim != 2 or self.points.shape[1] != 3:
            raise ValueError(f"points must be (n, 3), got {self.points.shape}")
        if self.triangles.ndim != 2 or self.triangles.shape[1] != 3:
            raise ValueError(f"triangles must be (m, 3), got {self.triangles.shape}")
        if len(self.triangles) and (
            self.triangles.min() < 0 or self.triangles.max() >= len(self.points)
        ):
            raise ValueError("triangles reference vertices that do not exist")

    @classmethod
    def of(cls, points: object, triangles: object) -> Mesh:
        return cls(
            np.ascontiguousarray(points, dtype=np.float64),
            np.ascontiguousarray(triangles, dtype=np.int64),
        )

    def moved(self, points: Points) -> Mesh:
        """The same triangles over new vertex positions."""
        return Mesh(np.ascontiguousarray(points, dtype=np.float64), self.triangles)

    @property
    def diagonal(self) -> float:
        return float(np.linalg.norm(np.ptp(self.points, axis=0)))


def triangulate_polygons(counts: object, indices: object) -> Faces:
    """Fan-split polygons given as per-face vertex counts and a flat index list.

    Matches how Maya hands out polygon data (MFnMesh.getVertices). Fans are
    fine here: the triangles only carry the surface for the solve.
    """
    counts_arr = np.asarray(counts, dtype=np.int64)
    flat = np.asarray(indices, dtype=np.int64)
    if counts_arr.sum() != len(flat):
        raise ValueError("polygon counts do not add up to the index list")
    if len(counts_arr) and counts_arr.min() < 3:
        raise ValueError("a polygon has fewer than three vertices")
    starts = np.concatenate([[0], np.cumsum(counts_arr)[:-1]])
    fans = counts_arr - 2
    face_of_tri = np.repeat(np.arange(len(counts_arr)), fans)
    corner = np.arange(fans.sum()) - np.repeat(np.cumsum(fans) - fans, fans)
    first = flat[starts[face_of_tri]]
    second = flat[starts[face_of_tri] + corner + 1]
    third = flat[starts[face_of_tri] + corner + 2]
    return np.stack([first, second, third], axis=1)


def face_normals(mesh: Mesh, unit: bool = True) -> Points:
    p = mesh.points
    t = mesh.triangles
    n = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    if not unit:
        return n
    length = np.linalg.norm(n, axis=1, keepdims=True)
    return np.divide(n, length, out=np.zeros_like(n), where=length > 0)


def face_areas(mesh: Mesh) -> NDArray[np.float64]:
    return 0.5 * np.linalg.norm(face_normals(mesh, unit=False), axis=1)


def vertex_normals(mesh: Mesh) -> Points:
    """Area-weighted vertex normals."""
    weighted = face_normals(mesh, unit=False)
    out = np.zeros_like(mesh.points)
    for corner in range(3):
        np.add.at(out, mesh.triangles[:, corner], weighted)
    length = np.linalg.norm(out, axis=1, keepdims=True)
    return np.divide(out, length, out=np.zeros_like(out), where=length > 0)


def edges(mesh: Mesh) -> Index:
    """Unique undirected edges (e, 2), smaller index first."""
    t = mesh.triangles
    pairs = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    n = len(mesh.points)
    # one number per edge: unique rows sort several times slower
    edge = np.unique(pairs[:, 0].astype(np.int64) * n + pairs[:, 1])
    return np.stack([edge // n, edge % n], axis=1)


def adjacency(mesh: Mesh, weighted: bool = False) -> sp.csr_matrix:
    """Symmetric vertex adjacency; with `weighted`, entries are edge lengths."""
    e = edges(mesh)
    n = len(mesh.points)
    if weighted:
        values = np.linalg.norm(mesh.points[e[:, 0]] - mesh.points[e[:, 1]], axis=1)
    else:
        values = np.ones(len(e))
    half = sp.coo_matrix((values, (e[:, 0], e[:, 1])), shape=(n, n))
    return (half + half.T).tocsr()


def components(mesh: Mesh) -> Index:
    """Connected component label per vertex."""
    _, labels = connected_components(adjacency(mesh), directed=False)
    return labels.astype(np.int64)


def on_open_edges(mesh: Mesh) -> NDArray[np.bool_]:
    """Which vertices end an edge that a single triangle has."""
    sides = np.sort(mesh.triangles[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    side, counts = np.unique(sides @ [len(mesh.points), 1], return_counts=True)
    out = np.zeros(len(mesh.points), dtype=bool)
    out[np.stack(np.divmod(side[counts == 1], len(mesh.points)))] = True
    return out


def weld(mesh: Mesh, tolerance: float) -> tuple[Mesh, Index]:
    """Merge vertices on open edges closer than `tolerance`, and drop degenerate or repeated
    triangles. Anywhere else a surface only touches: an eyeball its lid, a lip the other one.

    Returns the welded mesh and, for every input vertex, its welded index.
    """
    if tolerance <= 0:
        raise ValueError("tolerance must be positive")
    keys = np.zeros((len(mesh.points), 4), dtype=np.int64)
    keys[:, :3] = np.round(mesh.points / tolerance)
    whole = ~on_open_edges(mesh)
    keys[whole, 3] = 1 + np.flatnonzero(whole)
    _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.ravel()
    points = mesh.points[first]
    tris = inverse[mesh.triangles]
    distinct = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
    tris = tris[distinct]
    _, keep = np.unique(np.sort(tris, axis=1), axis=0, return_index=True)
    return Mesh(points, tris[np.sort(keep)]), inverse


def mirror_twins(mesh: Mesh, axis: int = 0) -> tuple[Index, NDArray[np.bool_]]:
    """Pair each vertex with a twin across the plane where coordinate `axis` is 0.

    A vertex may pair with any vertex within MIRROR_SHARE of its shortest edge from its
    reflection. Vertices are taken in index order and take the nearest twin not yet taken. Of
    coincident ones it is the one with the same neighbours: where the lips of a shut mouth touch,
    the twin of an upper vertex is an upper one. A vertex nearest to its own reflection (one on
    the plane) is its own twin.
    The second array says which vertices found a twin; the others are their own twin.
    """
    pts = mesh.points
    n = len(pts)
    reflected = pts.copy()
    reflected[:, axis] *= -1.0
    e = edges(mesh)
    length = np.linalg.norm(pts[e[:, 0]] - pts[e[:, 1]], axis=1)
    local = np.full(n, np.inf)
    np.minimum.at(local, e[:, 0], length)
    np.minimum.at(local, e[:, 1], length)
    local[~np.isfinite(local)] = np.median(length) if len(length) else 0.0
    radius = np.maximum(MIRROR_SHARE * local, 1e-9 * mesh.diagonal)
    near = cKDTree(pts).query_ball_point(reflected, radius)
    beside = adjacency(mesh)
    around = np.split(beside.indices, beside.indptr[1:-1])
    same = 1e-6 * mesh.diagonal

    def strangers(one: int, other: int) -> int:
        """How many neighbours of `one` have no twin among those of `other`."""
        apart = cdist(reflected[around[one]], pts[around[other]])
        return int((apart.min(axis=1, initial=np.inf) > radius[around[one]]).sum())

    twin = np.arange(n, dtype=np.int64)
    found = np.zeros(n, dtype=np.bool_)
    for i in range(n):
        left = [j for j in near[i] if j == i or not found[j]]
        if found[i] or not left:
            continue
        off = np.linalg.norm(pts[left] - reflected[i], axis=1)
        alike = [j for j, far in zip(left, off) if far <= off.min() + same]  # noqa: B905
        if len(alike) > 1:
            alike.sort(key=lambda j: (strangers(i, j), j != i, j))
        j = alike[0]
        twin[i], twin[j] = j, i
        found[i] = found[j] = True
    return twin, found


def sample_surface(
    mesh: Mesh, count: int, seed: int = 0
) -> tuple[Points, NDArray[np.float64], Index]:
    """Area-uniform random points on the surface: points, their face normals, face ids."""
    areas = face_areas(mesh)
    total = areas.sum()
    if total <= 0:
        raise ValueError("the mesh has no surface area")
    rng = np.random.default_rng(seed)
    faces = rng.choice(len(areas), size=count, p=areas / total)
    u = rng.random((count, 2))
    flip = u.sum(axis=1) > 1
    u[flip] = 1 - u[flip]
    t = mesh.triangles[faces]
    p = mesh.points
    points = (
        p[t[:, 0]] + u[:, :1] * (p[t[:, 1]] - p[t[:, 0]]) + u[:, 1:] * (p[t[:, 2]] - p[t[:, 0]])
    )
    return points, face_normals(mesh)[faces], faces
