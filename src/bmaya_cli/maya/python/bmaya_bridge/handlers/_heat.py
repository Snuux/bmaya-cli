"""Meshes in clay with a value at every point, drawn from grey over blue to red. No maya import."""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from bmaya_bridge import skinweights, softrender, surfacegap
from bmaya_bridge.handlers import _clay, _finish, _pixels
from bmaya_bridge.projection import View

FADED = 0.2
"""The smallest values go over into the clay, so the form shows where nothing is off."""


def color_at(root: float) -> tuple[int, int, int]:
    """The color of a value by the square root of its share."""
    clay = tuple(int(each) for each in _clay.CLAY)
    return softrender.mix(clay, skinweights.heat(max(root, FADED)), min(root / FADED, 1.0))


RAMP = np.array([color_at(each / 255.0) for each in range(256)], dtype=np.float64)


class Painted(NamedTuple):
    """A mesh in centimeters. `shares` are the values at its points as shares of the largest one,
    None for plain clay. A `tone` under 1 makes it darker than the other meshes."""

    points: np.ndarray
    triangles: np.ndarray
    shares: np.ndarray | None = None
    tone: float = 1.0


def draw(meshes: list[Painted], view: View, size: int, scale: int) -> softrender.Canvas:
    """The square roots of the shares take the colors, so a small value shows beside a big one."""
    parts = [
        softrender.Part(mesh.points.tolist(), mesh.triangles.ravel().tolist(), [], (0, 0, 0))
        for mesh in meshes
    ]
    spots, kept = _pixels.in_front(parts, view, size)
    flat = spots[:, :, :2]
    shown = ((flat.max(axis=1) >= 0.0) & (flat.min(axis=1) <= size)).all(axis=1)
    spots = spots[shown]
    corners = [mesh.triangles.ravel() for mesh in meshes]
    normals = [surfacegap.point_normals(surfacegap.Mesh(*mesh[:2])) for mesh in meshes]
    turned = _pixels.by_triangle(normals, corners)[kept][shown] @ _pixels.rotation(view)
    values = np.concatenate([corner_values(mesh) for mesh in meshes])[kept][shown]
    dark = np.concatenate([np.full(len(mesh.triangles), mesh.tone) for mesh in meshes])
    dark = dark[kept][shown]

    canvas = _pixels.nearest(spots, size)
    covered = _pixels.covered(canvas)
    tones = np.empty((size * size, 3))
    for seen in _pixels.seen(canvas, spots, view):
        light = _clay.lit(seen, turned[seen.triangles], view, size)
        total = seen.shares.sum(axis=1)
        share = (seen.shares * values[seen.triangles]).sum(axis=1) / total
        plain = np.isnan(share)
        root = np.sqrt(np.clip(np.where(plain, 0.0, share), 0.0, 1.0))
        color = RAMP[np.rint(root * 255.0).astype(np.int64)]
        color[plain] = _clay.CLAY
        tones[seen.pixels] = color * (light * dark[seen.triangles])[:, None]
    np.frombuffer(canvas.pixels, dtype=np.uint32)[covered] = _pixels.packed(tones[covered])
    _finish.finish(canvas, view, scale)
    return canvas


def corner_values(mesh: Painted) -> np.ndarray:
    if mesh.shares is None:
        return np.full((len(mesh.triangles), 3), math.nan)
    return mesh.shares[mesh.triangles]
