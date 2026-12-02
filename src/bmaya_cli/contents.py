"""What a model file holds, the same shape for every format the CLI reads."""

from __future__ import annotations

from typing import NamedTuple

Vec = tuple[float, float, float]


MOST_PARTS = 8
STEP_TOLERANCE = 0.02
WEIGHT_EPSILON = 1e-6
FLAT_GAP = 1e-3


def usual_gap(gaps: dict[float, int]) -> float | None:
    """The spacing most keys have: baked curves end on a shorter gap at the clip's last frame."""
    if not gaps:
        return None
    return max(gaps, key=lambda gap: (gaps[gap], -gap))


def shared_gap(gaps: dict[float, int]) -> float | None:
    """The step every key sits on. Thinned keys are whole steps apart, a different number
    each time, so the usual gap would be several frames."""
    if not gaps:
        return None
    smallest = min(gaps)
    for parts in range(1, MOST_PARTS + 1):
        step = smallest / parts
        if all(abs(gap / step - round(gap / step)) < STEP_TOLERANCE for gap in gaps):
            return step
    return usual_gap(gaps)


def flat_triangles(sizes: list[int], normals: list[tuple[float, ...]]) -> int:
    """Triangles of the faces whose corners all share one normal, as hard edges shade them.
    `normals` holds a unit normal per corner, face after face. Comparing the corners with
    each other rather than with the face's own normal keeps the count the same however a
    non-planar face is cut into triangles."""
    flat = 0
    at = 0
    for size in sizes:
        x, y, z = normals[at][:3]
        if all(
            abs(n[0] - x) <= FLAT_GAP and abs(n[1] - y) <= FLAT_GAP and abs(n[2] - z) <= FLAT_GAP
            for n in normals[at + 1 : at + size]
        ):
            flat += max(size - 2, 0)
        at += size
    return flat


class ModelFileError(Exception):
    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class Mesh(NamedTuple):
    name: str
    verts: int
    polys: int
    tris: int
    uv_sets: list[str]
    materials: list[str]
    influences: int
    unweighted: int
    distinct: int
    flat: int | None
    color_sets: list[str]


class Joint(NamedTuple):
    name: str
    parent: str
    at: Vec
    axes: tuple[Vec, Vec, Vec]


class Take(NamedTuple):
    name: str
    seconds: tuple[float, float]
    curves: int
    animated: int
    keys: tuple[float, float] | None
    key_step: float | None


class Texture(NamedTuple):
    material: str
    slot: str
    path: str
    found: str


class Contents(NamedTuple):
    path: str
    format: str
    version: int | str
    size: int
    unit: str
    unit_scale: float
    up: str
    fps: float | None
    fps_from: str
    meshes: list[Mesh]
    joints: list[Joint]
    joints_from: str
    takes: list[Take]
    textures: list[Texture]


class Layout(NamedTuple):
    """One mesh's UV set: the UVs, and each face's UV indices corner by corner (an empty
    list for a face without UVs)."""

    mesh: str
    uvs: list[tuple[float, float]]
    faces: list[list[int]]
    uv_set: str = ""
