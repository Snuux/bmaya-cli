"""Ambient occlusion as data: ray directions, the points rays start from, one value per corner
kind. No maya import; the bridge casts the rays."""

from __future__ import annotations

import math
from typing import NamedTuple

Vec = tuple[float, float, float]

GOLDEN_ANGLE = math.pi * (3.0 - math.sqrt(5.0))
NORMAL_DIGITS = 4


class Samples(NamedTuple):
    """Where occlusion is computed: one sample per vertex and normal, so a smooth vertex is one
    sample and a vertex on a hard edge is one per side. `of_corner` maps face corners to them."""

    vertex: list[int]
    normal: list[Vec]
    of_corner: list[int]


def unit(vector: Vec) -> Vec:
    length = math.sqrt(sum(value * value for value in vector))
    if length < 1e-12:
        return (0.0, 0.0, 1.0)
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def hemisphere(count: int) -> list[Vec]:
    """Directions around +z spread by a golden spiral and weighted by the cosine, as ambient
    occlusion counts light: more rays near the normal than near the horizon."""
    found = []
    for k in range(count):
        z = math.sqrt(1.0 - (k + 0.5) / count)
        r = math.sqrt(max(0.0, 1.0 - z * z))
        angle = GOLDEN_ANGLE * k
        found.append((r * math.cos(angle), r * math.sin(angle), z))
    return found


def turned(directions: list[Vec], normal: Vec) -> list[Vec]:
    """The +z directions turned so +z becomes the normal."""
    n = unit(normal)
    helper = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    t = unit(cross(n, helper))
    b = cross(n, t)
    return [
        (
            x * t[0] + y * b[0] + z * n[0],
            x * t[1] + y * b[1] + z * n[1],
            x * t[2] + y * b[2] + z * n[2],
        )
        for x, y, z in directions
    ]


def samples(corner_vertex: list[int], corner_normal: list[Vec]) -> Samples:
    found: dict[tuple[int, Vec], int] = {}
    vertex: list[int] = []
    normal: list[Vec] = []
    of_corner = []
    for corner, at in enumerate(corner_vertex):
        direction = corner_normal[corner]
        key = (at, tuple(round(value, NORMAL_DIGITS) for value in direction))
        if key not in found:
            found[key] = len(vertex)
            vertex.append(at)
            normal.append(direction)
        of_corner.append(found[key])
    return Samples(vertex, normal, of_corner)


def origin(point: Vec, normal: Vec, vertex_normal: Vec, offset: float) -> Vec:
    """Rays start a little off the surface, between the sample's normal and the vertex's mean
    one: at a hard inner corner that lifts them off both faces, so neither face hides the
    other."""
    both = (
        normal[0] + vertex_normal[0],
        normal[1] + vertex_normal[1],
        normal[2] + vertex_normal[2],
    )
    away = unit(both if math.hypot(*both) > 1e-6 else normal)
    return (point[0] + away[0] * offset, point[1] + away[1] * offset, point[2] + away[2] * offset)


def longest_edge(points: list[Vec], faces: list[list[int]]) -> float:
    longest = 0.0
    for face in faces:
        for at, vertex in enumerate(face):
            longest = max(longest, math.dist(points[vertex], points[face[at - 1]]))
    return longest
