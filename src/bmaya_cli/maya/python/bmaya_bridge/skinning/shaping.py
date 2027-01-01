"""From where elastic flesh would put the skin round a joint to a shape for it: the way there
smoothed over the surface, faded at its border, and as an offset of the skin before it is bent."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra
from scipy.sparse.linalg import splu

from bmaya_bridge.skinning.fill import SAME_POINT
from bmaya_bridge.wrapping.mesh import Mesh, Points, adjacency, face_areas, vertex_normals, weld

CORE = 1.2
"""The skin this near to the joint, in radii of the limb, is what the shape is for."""
FEWEST = 12
FLAT = 0.8
END = 2.4
"""Radii along the surface from the core: the shape is whole up to the one, gone at the other."""
EVEN = 0.15
LEAST_COTANGENT = 0.02
MOST_COTANGENT = 5.0
ROUNDS = 6
KEEP = 20.0
AGAIN = 2
"""Fairing pulls a bend flat: what it took off is added to its goal this many times."""
LEAST_SCALE = 0.3
"""Skin that the weights flatten more than this takes a smaller offset, not an endless one."""


class Recipe(NamedTuple):
    """How the way to the elastic form becomes a shape, both in radii of the limb: `soft` is how
    wide it is smoothed, `fair` how wide the surface is evened out after that, 0 for not."""

    soft: float
    fair: float


RECIPES = (
    Recipe(0.12, 0.0),
    Recipe(0.2, 0.0),
    Recipe(0.35, 0.0),
    Recipe(0.12, 0.4),
    Recipe(0.12, 0.6),
)


class Patch:
    """The skin round one joint. `fade` is 1 where the shape is whole and 0 where it ends."""

    def __init__(self, mesh: Mesh, own: np.ndarray, at: Points, radius: float) -> None:
        self.radius = radius
        self.welded, self.spot = weld(mesh, SAME_POINT * mesh.diagonal)
        self.first = np.zeros(len(self.welded.points), np.int64)
        self.first[self.spot[::-1]] = np.arange(len(self.spot))[::-1]
        self.areas = self.areas_of(self.welded)
        self.bonds = self.cotangents(self.welded)
        self.stiff = sp.diags(np.asarray(self.bonds.sum(axis=1)).ravel()) - self.bonds
        self.bend = self.stiff @ sp.diags(1.0 / self.areas) @ self.stiff
        self.around = self.faded(np.unique(self.spot[own]), at)
        self.free = np.flatnonzero(self.around > 0.0)
        self.fixed = np.flatnonzero(self.around <= 0.0)
        self.turning = np.flatnonzero(self.around + self.bonds @ self.around > 0.0)
        ways = self.bonds[self.turning].tocoo()
        self.ways = (ways.row, ways.col, ways.data)

    @property
    def fade(self) -> np.ndarray:
        return self.around[self.spot]

    @staticmethod
    def areas_of(mesh: Mesh) -> np.ndarray:
        share = np.repeat(face_areas(mesh) / 3.0, 3)
        areas = np.bincount(mesh.triangles.ravel(), share, minlength=len(mesh.points))
        return areas.clip(1e-6 * areas.mean())

    @staticmethod
    def cotangents(mesh: Mesh) -> sp.csr_matrix:
        points, triangles = mesh.points, mesh.triangles
        rows, columns, values = [], [], []
        for corner in range(3):
            here, a, b = (triangles[:, (corner + step) % 3] for step in range(3))
            one, other = points[a] - points[here], points[b] - points[here]
            across = np.linalg.norm(np.cross(one, other), axis=1).clip(1e-12)
            bond = 0.5 * (one * other).sum(axis=1) / across
            bond = bond.clip(LEAST_COTANGENT, MOST_COTANGENT)
            rows += [a, b]
            columns += [b, a]
            values += [bond, bond]
        where = (np.concatenate(rows), np.concatenate(columns))
        return sp.csr_matrix((np.concatenate(values), where), (len(points),) * 2)

    def faded(self, own: np.ndarray, at: Points) -> np.ndarray:
        radius = self.radius
        gaps = np.linalg.norm(self.welded.points[own] - at, axis=1)
        nearest = np.sort(gaps)[: FEWEST + 1].max()
        core = own[gaps <= max(CORE * radius, nearest)]
        ways = adjacency(self.welded, weighted=True)
        far = dijkstra(ways, indices=core, min_only=True, limit=1.5 * END * radius) / radius
        part = ((far - FLAT) / (END - FLAT)).clip(0.0, 1.0)
        fade = 1.0 - part * part * (3.0 - 2.0 * part)
        # Ways go along edges: their kinks would show at the border.
        even = splu((sp.diags(self.areas) + (EVEN * radius) ** 2 * self.stiff).tocsc())
        evened = ((even.solve(self.areas * fade) - 0.02) / 0.96).clip(0.0, 1.0)
        return np.where(fade > 0.0, evened, 0.0)

    def way(self, posed: Points, goal: Points, recipe: Recipe) -> Points:
        """How far to move every vertex of the posed skin. The goal is NaN where it is not
        known."""
        posed, goal = posed[self.first], goal[self.first]
        known = np.isfinite(goal).all(axis=1)
        way = self.smoothed(np.where(known[:, None], goal - posed, 0.0), known, recipe.soft)
        if recipe.fair:
            way = self.faired(posed, posed + way, recipe.fair) - posed
        return way[self.spot]

    def outward(self, posed: Points) -> Points:
        """The way out of the body at every vertex, a unit long where the shape is whole."""
        normals = vertex_normals(self.welded.moved(posed[self.first]))
        return (self.around[:, None] * normals)[self.spot]

    def smoothed(self, way: Points, known: np.ndarray, width: float) -> Points:
        free, wide = self.free, (width * self.radius) ** 2
        pull = self.areas * self.around * known
        whole = sp.diags(pull + 1e-9 * self.areas) + wide * self.stiff + wide**2 * self.bend
        out = np.zeros_like(way)
        solver = splu(whole.tocsr()[free][:, free].tocsc())
        out[free] = solver.solve(pull[free, None] * way[free])
        return out

    def faired(self, posed: Points, wanted: Points, width: float) -> Points:
        """The surface near the wanted one that curves the way it does at rest."""
        free, fixed = self.free, self.fixed
        wide = (width * self.radius) ** 4
        pull = self.areas * self.around
        keep = self.areas * (KEEP * (1.0 - self.around) ** 2 + 1e-6)
        whole = (wide * self.bend + sp.diags(pull + keep)).tocsr()
        solver = splu(whole[free][:, free].tocsc())
        beside = whole[free][:, fixed]
        curves = self.curves(self.welded.points)
        goal, now = wanted.copy(), wanted.copy()
        for attempt in range(1 + AGAIN):
            if attempt:
                goal += wanted - now
            for _ in range(ROUNDS):
                turned = np.einsum("ni,nik->nk", curves, self.turns(now))
                right = wide * (self.stiff @ turned) + pull[:, None] * goal + keep[:, None] * posed
                now[free] = solver.solve(right[free] - beside @ now[fixed])
        return now

    def curves(self, points: Points) -> Points:
        """How the surface bends at every vertex, as a vector."""
        return (self.stiff @ points) / self.areas[:, None]

    def uneven(self, posed: Points) -> float:
        """How much more it bends in the pose than at rest, on average."""
        now = posed[self.first]
        rest = np.einsum("ni,nik->nk", self.curves(self.welded.points), self.turns(now))
        off = ((self.curves(now) - rest) ** 2).sum(axis=1)
        share = self.areas * self.around
        return float(np.sqrt((share * off).sum() / share.sum())) * self.radius

    def turns(self, now: Points) -> Points:
        """How the skin round every vertex of the patch is turned against its rest."""
        rest, turning = self.welded.points, self.turning
        row, b, bond = self.ways
        a = turning[row]
        one, other = bond[:, None] * (rest[a] - rest[b]), now[a] - now[b]
        each = (one[:, i] * other[:, k] for i in range(3) for k in range(3))
        both = np.stack([np.bincount(row, part, len(turning)) for part in each], axis=1)
        u, _, vt = np.linalg.svd(both.reshape(-1, 3, 3))
        u[np.linalg.det(u @ vt) < 0, :, 2] *= -1
        out = np.tile(np.eye(3), (len(rest), 1, 1))
        out[turning] = u @ vt
        return out


def blended(weights: np.ndarray, moves: np.ndarray) -> np.ndarray:
    """What a linear skin does to a small offset at every vertex, a 3x3 matrix for row vectors."""
    return (weights @ moves[:, :3, :3].reshape(len(moves), 9)).reshape(-1, 3, 3)


def before_skin(way: Points, blend: np.ndarray) -> Points:
    """The offset that the skin turns into the given one."""
    moved = np.flatnonzero(np.abs(way).max(axis=1) > 0.0)
    u, sizes, vt = np.linalg.svd(blend[moved])
    back = sizes / np.maximum(sizes, LEAST_SCALE) ** 2
    out = np.zeros_like(way)
    out[moved] = np.einsum("ni,nki,nk,njk->nj", way[moved], vt, back, u)
    return out
