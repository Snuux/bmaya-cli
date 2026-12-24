"""A ball that grows a big round bulge on one side: a small case of new volume."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.mesh import Mesh, Points, triangulate_polygons

EDGE = 0.75
"""The bulge starts this many radians from its axis; the ball beyond it does not change."""


def ball(rings: int) -> Mesh:
    """A unit ball of quads (a cube blown up), `rings` quads along each side of the cube."""
    side = np.tan(np.linspace(-np.pi / 4, np.pi / 4, rings + 1))
    ids: dict[tuple[float, ...], int] = {}
    points: list[Points] = []
    quads: list[list[int]] = []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            grid = np.empty((rings + 1, rings + 1), dtype=np.int64)
            for i, u in enumerate(side):
                for j, v in enumerate(side):
                    p = np.empty(3)
                    p[axis], p[(axis + 1) % 3], p[(axis + 2) % 3] = sign, u, v
                    key = tuple(np.round(p, 9))
                    if key not in ids:
                        ids[key] = len(points)
                        points.append(p / np.linalg.norm(p))
                    grid[i, j] = ids[key]
            for i in range(rings):
                for j in range(rings):
                    quad = [grid[i, j], grid[i + 1, j], grid[i + 1, j + 1], grid[i, j + 1]]
                    quads.append([int(v) for v in (quad if sign > 0 else quad[::-1])])
    counts = [4] * len(quads)
    return Mesh.of(np.array(points), triangulate_polygons(counts, np.concatenate(quads)))


def bulged(points: Points, size: float, edge: float = EDGE) -> Points:
    """The ball's points with a bulge along +Z: a second ball of radius `size` on a short neck.

    Wider than the hole it grows out of, so its foot hangs over like a full chest's.
    """
    angle = np.arccos(np.clip(points[:, 2], -1, 1))
    around = np.arctan2(points[:, 1], points[:, 0])
    share = np.clip(angle / edge, 0, 1)
    foot = np.pi - np.arcsin(np.sin(edge) / size)
    turn = foot * share
    height = np.cos(edge) - size * np.cos(foot)
    out = points.copy()
    inside = angle < edge
    radius = size * np.sin(turn)
    swollen = np.stack(
        [radius * np.cos(around), radius * np.sin(around), height + size * np.cos(turn)], axis=1
    )
    out[inside] = swollen[inside]
    return out
