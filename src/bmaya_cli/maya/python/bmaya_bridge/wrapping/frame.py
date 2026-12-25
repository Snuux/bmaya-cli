"""Where a face is and how it is turned, and a named place on it."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points

CELL = 0.004
"""A head is drawn with cells of this share of its length: 1 mm."""
ALIKE = 0.25
"""The two eyes, the two halves of the mouth and the two ears differ by less than this share in
size, or they are doubted."""
RING = 0.7
"""The top and the bottom of a lid, the middle of a lip, the root of the nose and the chin lie on
a line with nothing sharp across it; alone they are never surer than this."""


@dataclass(frozen=True)
class Frame:
    """Where a face is and how it is turned: the tip of the nose, the way to its left, up and
    out of the face, and the length of the head."""

    origin: Points
    left: Points
    up: Points
    front: Points
    unit: float

    def local(self, points: Points) -> Points:
        """Points as (left, up, front) from the tip of the nose, in head lengths."""
        axes = np.stack([self.left, self.up, self.front], axis=1)
        return np.asarray((points - self.origin) @ axes / self.unit)

    def world(self, local: Points) -> Points:
        axes = np.stack([self.left, self.up, self.front])
        return np.asarray(self.origin + self.unit * local @ axes)


@dataclass(frozen=True)
class Seen:
    """A named place: where it is, the vertex of the mesh that stands for it, how sure."""

    point: Points
    vertex: int
    sure: float


def seen(mesh: Mesh, point: Points, sure: float, among: Index | None = None) -> Seen:
    """A place with the vertex nearest to it: of the mesh's triangles, or among some vertices."""
    vertices = np.unique(mesh.triangles) if among is None else among
    nearest = vertices[np.argmin(np.linalg.norm(mesh.points[vertices] - point, axis=1))]
    return Seen(np.asarray(point, dtype=np.float64), int(nearest), sure)


def alike(one: float, other: float) -> float:
    """1 when two sizes are the same, 0 when they differ by ALIKE of the bigger or more."""
    differ = abs(one - other) / max(one, other, 1e-30)
    return float(np.clip(1.0 - differ / ALIKE, 0.0, 1.0))
