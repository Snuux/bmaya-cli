"""Point pairs that pin a spot on the base to a spot on the target, and how to pick them.

Everything here works in the base's frame: the base where it is, the target
placed beside it (turned, sized and stood on the same floor). A spot on a mesh
is a triangle and three weights, so it stays put on the base's topology.

Points are picked through views. An overview frames a whole mesh from one side
with a grid from 0 to 1 (u left to right, v top to bottom); a crop frames a
small square around one point. `front:0.5,0.2` is a pick on the front overview,
`crop:0.4,0.6` a pick on the crop of the point being moved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    adjacency,
    edges,
    face_normals,
    mirror_twins,
    vertex_normals,
)
from bmaya_bridge.wrapping.surface import Surface

# right, up and look direction of each straight view, Y up, the base facing +Z
VIEWS: dict[str, tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]] = {
    "front": ((1, 0, 0), (0, 1, 0), (0, 0, -1)),
    "back": ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "right": ((0, 0, -1), (0, 1, 0), (-1, 0, 0)),
    "left": ((0, 0, 1), (0, 1, 0), (1, 0, 0)),
    "top": ((1, 0, 0), (0, 0, -1), (0, -1, 0)),
    "bottom": ((1, 0, 0), (0, 0, 1), (0, 1, 0)),
}

CROP = 0.12
"""Side of a crop, in base diagonals: about 23 cm on a human body."""

CHECK_BELOW = 0.6
"""A proposed target point with less confidence than this is marked for checking."""

SNAP = 0.03
"""A ray that misses by up to this share of the picture moves onto the nearest surface."""

SPEC_HELP = (
    "VIEW:U,V on an overview grid (front, back, left, right, top, bottom; "
    "u 0-1 left to right, v 0-1 top to bottom), crop:U,V on the point's own crop, "
    "vtx:ID for a vertex of the mesh the point is on, or X,Y,Z in the base's frame"
)


@dataclass(frozen=True)
class Spot:
    """A place on a mesh surface: a triangle and the weights of its three corners."""

    triangle: int
    weights: NDArray[np.float64]

    def on(self, mesh: Mesh) -> NDArray[np.float64]:
        corners = mesh.points[mesh.triangles[self.triangle]]
        return np.asarray(self.weights @ corners)

    def vertices(self, mesh: Mesh) -> Index:
        return np.asarray(mesh.triangles[self.triangle])

    def corner(self, mesh: Mesh) -> int:
        """The vertex it is nearest to."""
        return int(self.vertices(mesh)[self.weights.argmax()])

    def at_corner(self) -> Spot:
        return Spot(self.triangle, np.eye(3)[self.weights.argmax()])


@dataclass(frozen=True)
class Frame:
    """A straight view onto part of a mesh: the plane through `center` the camera looks at."""

    view: str
    center: NDArray[np.float64]
    width: float
    height: float

    @property
    def right(self) -> NDArray[np.float64]:
        return np.asarray(VIEWS[self.view][0], dtype=np.float64)

    @property
    def up(self) -> NDArray[np.float64]:
        return np.asarray(VIEWS[self.view][1], dtype=np.float64)

    @property
    def look(self) -> NDArray[np.float64]:
        return np.asarray(VIEWS[self.view][2], dtype=np.float64)

    def at(self, u: float, v: float) -> NDArray[np.float64]:
        """The point of the frame's plane at grid position (u, v)."""
        return np.asarray(
            self.center + self.right * (u - 0.5) * self.width + self.up * (0.5 - v) * self.height
        )

    def uv(self, point: NDArray[np.float64]) -> tuple[float, float]:
        offset = point - self.center
        return (
            float(offset @ self.right / self.width + 0.5),
            float(0.5 - offset @ self.up / self.height),
        )


@dataclass(frozen=True)
class Spec:
    """Where to put a point, as written on the command line."""

    kind: str  # "view", "crop", "vertex" or "point"
    view: str = ""
    uv: tuple[float, float] = (0.0, 0.0)
    vertex: int = -1
    point: tuple[float, float, float] = (0.0, 0.0, 0.0)


def parse_spec(text: str) -> Spec:
    raw = text.strip().lower()
    numbers = r"(-?[\d.]+(?:e[-+]?\d+)?)"
    found = re.fullmatch(rf"(\w+):{numbers},{numbers}", raw)
    if found:
        name = found.group(1)
        if name != "crop" and name not in VIEWS:
            raise ValueError(f"'{text}': no view '{name}'; use {SPEC_HELP}.")
        uv = (float(found.group(2)), float(found.group(3)))
        return Spec("crop" if name == "crop" else "view", view=name, uv=uv)
    found = re.fullmatch(r"vtx:(\d+)", raw)
    if found:
        return Spec("vertex", vertex=int(found.group(1)))
    found = re.fullmatch(rf"{numbers},{numbers},{numbers}", raw)
    if found:
        x, y, z = (float(found.group(i)) for i in (1, 2, 3))
        return Spec("point", point=(x, y, z))
    raise ValueError(f"'{text}' is not a place; use {SPEC_HELP}.")


def overview(points: Points, view: str) -> Frame:
    """The frame that holds the whole of `points` seen from `view`."""
    right, up, look = (np.asarray(a, dtype=np.float64) for a in VIEWS[view])
    low = points.min(axis=0)
    high = points.max(axis=0)
    middle = 0.5 * (low + high)
    width = float(np.ptp(points @ right))
    height = float(np.ptp(points @ up))
    across = 0.5 * (points @ right).max() + 0.5 * (points @ right).min()
    along = 0.5 * (points @ up).max() + 0.5 * (points @ up).min()
    center = right * across + up * along + look * float(middle @ look)
    return Frame(view, center, max(width, 1e-9), max(height, 1e-9))


def crop(point: NDArray[np.float64], view: str, size: float) -> Frame:
    return Frame(view, np.asarray(point, dtype=np.float64), size, size)


def facing_view(normal: NDArray[np.float64]) -> str:
    """The straight view that looks most squarely at a surface with this normal."""
    return min(VIEWS, key=lambda name: float(np.dot(VIEWS[name][2], normal)))


def ray_cast(
    mesh: Mesh, origin: NDArray[np.float64], direction: NDArray[np.float64]
) -> tuple[Spot, float] | None:
    """The first triangle the ray meets past its origin, either face (Moller-Trumbore)."""
    p = mesh.points
    t = mesh.triangles
    a = p[t[:, 0]]
    ab = p[t[:, 1]] - a
    ac = p[t[:, 2]] - a
    h = np.cross(direction, ac)
    det = np.einsum("ij,ij->i", ab, h)
    ok = np.abs(det) > 1e-14
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = origin - a
    u = inv * np.einsum("ij,ij->i", s, h)
    q = np.cross(s, ab)
    v = inv * (q @ direction)
    dist = inv * np.einsum("ij,ij->i", ac, q)
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (dist > 0)
    if not hit.any():
        return None
    index = np.flatnonzero(hit)
    first = int(index[np.argmin(dist[index])])
    weights = np.array([1.0 - u[first] - v[first], u[first], v[first]])
    return Spot(first, weights), float(dist[first])


def spot_at(mesh: Mesh, point: NDArray[np.float64]) -> Spot:
    """The closest place on the mesh surface to a point."""
    hits = Surface(mesh).closest(np.asarray(point, dtype=np.float64).reshape(1, 3))
    triangle = int(hits.triangles[0])
    return Spot(triangle, barycentric(mesh, triangle, hits.points[0]))


def barycentric(mesh: Mesh, triangle: int, point: NDArray[np.float64]) -> NDArray[np.float64]:
    a, b, c = mesh.points[mesh.triangles[triangle]]
    v0, v1, v2 = b - a, c - a, point - a
    d00, d01, d11 = v0 @ v0, v0 @ v1, v1 @ v1
    d20, d21 = v2 @ v0, v2 @ v1
    denom = d00 * d11 - d01 * d01
    if abs(denom) < 1e-30:
        return np.array([1.0, 0.0, 0.0])
    v = (d11 * d20 - d01 * d21) / denom
    w = (d00 * d21 - d01 * d20) / denom
    weights = np.clip(np.array([1.0 - v - w, v, w]), 0.0, 1.0)
    return np.asarray(weights / weights.sum())


def resolve(
    spec: Spec, mesh: Mesh, here: Frame | None, depth: float, notes: list[str] | None = None
) -> Spot:
    """The spot a spec names on `mesh`.

    `here` is the crop of the point being moved, for `crop:` specs. Rays start
    `depth` in front of the frame's plane, so a crop sees what its picture shows.
    A ray that passes just beside a thin part (a finger, a wrist) moves onto it;
    `notes` then says so.
    """
    if spec.kind == "vertex":
        if not 0 <= spec.vertex < len(mesh.points):
            raise ValueError(f"vtx:{spec.vertex} is not a vertex; the mesh has {len(mesh.points)}.")
        rows, cols = np.nonzero(mesh.triangles == spec.vertex)
        if not len(rows):
            raise ValueError(f"vtx:{spec.vertex} is on no face.")
        weights = np.zeros(3)
        weights[cols[0]] = 1.0
        return Spot(int(rows[0]), weights)
    if spec.kind == "point":
        return spot_at(mesh, np.asarray(spec.point))
    if spec.kind == "crop":
        if here is None:
            raise ValueError("crop:U,V moves a point that already has a place; use VIEW:U,V first.")
        frame = here
    else:
        frame = overview(mesh.points, spec.view)
        depth = float(np.ptp(mesh.points @ frame.look)) + depth
    origin = frame.at(*spec.uv) - frame.look * depth
    found = ray_cast(mesh, origin, frame.look)
    if found is None:
        offset = mesh.points - origin
        side = offset - np.outer(offset @ frame.look, frame.look)
        gap = np.linalg.norm(side, axis=1)
        nearest = int(np.argmin(gap))
        if gap[nearest] <= SNAP * max(frame.width, frame.height):
            found = ray_cast(mesh, origin + side[nearest], frame.look)
            if found is not None and notes is not None:
                share = gap[nearest] / max(frame.width, frame.height)
                notes.append(
                    f"{spec.view}:{spec.uv[0]:g},{spec.uv[1]:g} missed by {share:.3f} of the "
                    "picture and moved onto the nearest surface."
                )
    if found is None:
        raise ValueError(
            f"{spec.view}:{spec.uv[0]:g},{spec.uv[1]:g} misses the mesh; "
            "pick a spot that the sheet shows covered."
        )
    return found[0]


SIDES = {"_l": "_r", "_L": "_R", "left": "right", "Left": "Right"}


def mirrored_name(name: str) -> str | None:
    """The other side's name: eye_l -> eye_r, left_knee -> right_knee; None without a side."""
    swaps = {**SIDES, **{b: a for a, b in SIDES.items()}}
    for one, other in swaps.items():
        if one.startswith("_") and name.endswith(one):
            return name[: -len(one)] + other
        if not one.startswith("_") and name.startswith(one):
            return other + name[len(one) :]
    return None


def mirror_spot(mesh: Mesh, spot: Spot, axis: int = 0) -> Spot:
    """The spot across the middle: on the same corners by their twins, else the nearest place. The
    nearest vertex to a corner of a shut lower lip may be one of the upper lip."""
    twins, found = mirror_twins(mesh, axis)
    used = spot.weights > 0
    corners = spot.vertices(mesh)[used]
    if found[corners].all():
        same = np.isin(mesh.triangles, twins[corners])
        whole = np.flatnonzero(same.sum(axis=1) == used.sum())
        if len(whole):
            share = dict(zip(twins[corners].tolist(), spot.weights[used]))  # noqa: B905
            triangle = int(whole[0])
            weights = [share.get(int(corner), 0.0) for corner in mesh.triangles[triangle]]
            return Spot(triangle, np.array(weights))
    flip = spot.on(mesh)
    flip[axis] = -flip[axis]
    return spot_at(mesh, flip)


def propose(
    base: Mesh, result: Points, target: Surface, spots: list[Spot]
) -> tuple[Points, NDArray[np.float64]]:
    """Where each base spot landed on the target after a wrap, and how much to trust it.

    Confidence (0 to 1) drops when the landing spot is off the surface, when
    the wrap stretched or squeezed the mesh around the spot, or when the
    surfaces face apart there.
    """
    if not spots:
        return np.zeros((0, 3)), np.zeros(0)
    wrapped = Mesh(result, base.triangles)
    unit = base.diagonal
    where = np.array([s.on(wrapped) for s in spots])
    hits = target.closest(where)
    distance = hits.distances / unit * 100

    graph = adjacency(base)
    pairs = edges(base)
    rest = np.linalg.norm(base.points[pairs[:, 1]] - base.points[pairs[:, 0]], axis=1)
    now = np.linalg.norm(result[pairs[:, 1]] - result[pairs[:, 0]], axis=1)
    keep = rest > 0.2 * float(np.median(rest))  # any move changes a sliver's edges by a large ratio
    change = np.zeros(len(pairs))
    change[keep] = np.abs(np.log(np.maximum(now[keep], 1e-12) / rest[keep]))
    worst_at = np.zeros(len(base.points))
    np.maximum.at(worst_at, pairs[:, 0], change)
    np.maximum.at(worst_at, pairs[:, 1], change)
    normals = vertex_normals(wrapped)
    flat = face_normals(base)
    areas = np.linalg.norm(face_normals(base, unit=False), axis=1)
    turned = np.einsum("ij,ij->i", flat, face_normals(wrapped)) < 0
    turned &= areas > 0.05 * float(np.median(areas))
    flipped_at = np.zeros(len(base.points), dtype=bool)
    flipped_at[base.triangles[turned].ravel()] = True

    confidence = np.ones(len(spots))
    for k, spot in enumerate(spots):
        ring = np.zeros(len(base.points), dtype=bool)
        ring[spot.vertices(base)] = True
        for _ in range(2):
            ring |= (graph @ ring.astype(float)) > 0
        stretch = float(worst_at[ring].max())
        around = spot.weights @ normals[spot.vertices(base)]
        around = around / max(float(np.linalg.norm(around)), 1e-12)
        facing = float(around @ target.normals[hits.triangles[k]])
        score = np.clip(1.0 - distance[k] / 1.0, 0.0, 1.0)
        score *= np.clip(1.0 - (stretch - 0.5), 0.0, 1.0)
        score *= np.clip(facing / 0.7, 0.0, 1.0)
        if flipped_at[ring].any():
            score *= 0.5
        confidence[k] = score
    return np.asarray(hits.points), confidence
