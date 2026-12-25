"""The plane a mesh mirrors itself in, and the lines where that plane cuts it.

A head is alike on both sides whatever way it is turned: the plane is looked for among every
direction, then set exactly by the distance between the surface and its own reflection.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, sample_surface
from bmaya_bridge.wrapping.surface import Surface

TRIES = 300
"""So many directions are tried: they lie 7 degrees apart, and the exact search finds the plane
from 15 degrees off."""
CLOUD = 3000
PROBES = 400
"""Each direction reflects so many places of the surface onto a cloud of it."""
EXACT = 1000
"""And the exact search so many, onto the surface itself."""
BEST = 3
"""The exact search starts from the best few directions: the roughly best one may be the plane
through the ears of a round skull."""
FAR = 0.02
"""A place farther from its reflection than this share of the diagonal counts as this far: hair
combed to one side must not turn the plane."""
TURN = 0.1
SHIFT = 0.02
"""The first steps of the exact search: 6 degrees and this share of the diagonal."""


@dataclass(frozen=True)
class Plane:
    """The points x with `normal @ x == offset`."""

    normal: Points
    offset: float

    def side(self, points: Points) -> Points:
        """How far each point is from the plane, positive where the normal looks."""
        return np.asarray(points @ self.normal - self.offset)

    def mirrored(self, points: Points) -> Points:
        return np.asarray(points - 2.0 * self.side(points)[:, None] * self.normal)


@dataclass(frozen=True)
class Mirror:
    plane: Plane
    off: float
    """How far the surface is from its reflection, as a share of the diagonal: the mean, where
    nothing counts as farther than FAR."""


def mirror_plane(surface: Surface, seed: Plane | None = None) -> Mirror:
    """The plane the surface mirrors itself in best: near `seed`, or among all directions."""
    mesh = surface.mesh
    size = mesh.diagonal
    points, _, _ = sample_surface(mesh, CLOUD)
    middle = points.mean(axis=0)
    fine = points[:EXACT]

    def off(plane: Plane) -> float:
        far = surface.closest(plane.mirrored(fine), candidates=6).distances
        return float(np.mean(np.minimum(far, FAR * size))) / size

    if seed is None:
        tree = cKDTree(points)
        some = points[:PROBES]
        normals = _half_sphere(TRIES)
        rough = [
            np.mean(tree.query(Plane(normal, float(middle @ normal)).mirrored(some))[0])
            for normal in normals
        ]
        seeds = [Plane(normals[k], float(middle @ normals[k])) for k in np.argsort(rough)[:BEST]]
    else:
        seeds = [seed]

    best = None
    for start in seeds:
        across = np.linalg.svd(start.normal[None])[2][1:]
        pivot = middle - start.side(middle[None])[0] * start.normal

        def plane(
            x: Points, start: Plane = start, across: Points = across, pivot: Points = pivot
        ) -> Plane:
            normal = start.normal + TURN * (x[0] * across[0] + x[1] * across[1])
            normal = normal / np.linalg.norm(normal)
            return Plane(normal, float(normal @ pivot) + SHIFT * size * float(x[2]))

        found = minimize(
            lambda x: off(plane(x)),
            np.zeros(3),
            method="Nelder-Mead",
            options={"initial_simplex": np.eye(4, 3, k=-1), "xatol": 1e-3, "fatol": 1e-7},
        )
        if best is None or found.fun < best.off:
            best = Mirror(plane(found.x), float(found.fun))
    assert best is not None
    return best


def _half_sphere(count: int) -> Points:
    """Directions spread evenly over half of the sphere."""
    k = np.arange(count) + 0.5
    high = k / count
    around = k * np.pi * (3.0 - np.sqrt(5.0))
    wide = np.sqrt(1.0 - high**2)
    return np.stack([wide * np.cos(around), wide * np.sin(around), high], axis=1)


@dataclass(frozen=True)
class Chain:
    """One line of a section: its points in order; a closed one does not repeat its first."""

    points: Points
    closed: bool
    edges: Index
    """The two vertices of the edge of the mesh each point lies on."""


def section(mesh: Mesh, plane: Plane) -> list[Chain]:
    """The lines where the plane cuts the mesh. A vertex on the plane counts as in front of it."""
    side = plane.side(mesh.points)
    front = side >= 0
    corners = mesh.triangles
    cut = corners[front[corners].any(axis=1) & ~front[corners].all(axis=1)]
    count = len(mesh.points)
    following = np.roll(cut, -1, axis=1)
    low, high = np.minimum(cut, following), np.maximum(cut, following)
    crossed = front[cut] != front[following]
    keys = (low * count + high)[crossed].reshape(-1, 2)

    links: dict[int, list[int]] = {}
    for one, other in keys.tolist():
        links.setdefault(one, []).append(other)
        links.setdefault(other, []).append(one)
    ends = [key for key, joined in links.items() if len(joined) == 1]
    seen: set[int] = set()
    chains = []
    for start in [*ends, *links]:
        if start in seen:
            continue
        row = [start]
        seen.add(start)
        while True:
            onward = [key for key in links[row[-1]] if key not in seen]
            if not onward:
                break
            row.append(onward[0])
            seen.add(onward[0])
        closed = len(row) > 2 and row[0] in links[row[-1]]
        edge = np.array(row, dtype=np.int64)
        first, second = edge // count, edge % count
        share = side[first] / (side[first] - side[second])
        points = mesh.points[first] + share[:, None] * (mesh.points[second] - mesh.points[first])
        chains.append(Chain(points, closed, np.stack([first, second], axis=1)))
    return chains
