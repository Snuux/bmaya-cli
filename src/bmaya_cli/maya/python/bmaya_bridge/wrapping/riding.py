"""Small separate parts of the base: eyeballs, brows, teeth.

Pulled to the closest skin they crumple, so they stay out of the solve of the skin and ride along
with what is next to them, keeping their shape. A target that is the same head with another face
has such parts of its own: then each goes onto its counterpart, and the skin does not see that one.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, components, face_areas, weld
from bmaya_bridge.wrapping.surface import Surface

SMALL = 0.1
"""A part may ride when its area is under this share of the biggest part's."""
NEAR = 0.6
"""And when none of it is farther from the skin than this share of its own size: a hand made as a
separate part reaches 0.8 away from the wrist, an eyeball 0.45."""
EXTRAS = 0.25
"""Parts that make up more of the mesh than this are the model itself: locks of hair."""
ALIKE_SIZE = 1.25
"""A counterpart is at most so many times bigger or smaller."""
ALIKE_PLACE = 0.6
"""And its middle at most this share of its size away: an open jaw takes the teeth 0.45 along."""
SOLID = 0.25
"""A part is solid when it reaches farther from the skin than this share of its size."""
SOFTNESS = 3.0
"""Skin so many times farther than the part itself stands off still has a say. At 1 an eyeball
followed a closing lid."""
MOST_AROUND = 512


def riders(mesh: Mesh) -> list[Index]:
    """The vertices of every part that is to ride along."""
    welded, place = weld(mesh, 1e-6 * mesh.diagonal)
    label = components(welded)[place]
    part = label[mesh.triangles[:, 0]]
    area = np.bincount(part, weights=face_areas(mesh), minlength=label.max() + 1)
    small = area < SMALL * area.max()
    if not small.any():
        return []
    skin = Surface(Mesh(mesh.points, mesh.triangles[~small[part]]))
    found = []
    for name in np.flatnonzero(small & (area > 0)):
        own = np.flatnonzero(label == name)
        size = np.linalg.norm(np.ptp(mesh.points[own], axis=0))
        if skin.closest(mesh.points[own]).distances.max() < NEAR * size:
            found.append(own)
    together = area[[label[own[0]] for own in found]].sum()
    return found if together < EXTRAS * area.sum() else []


def counterparts(mesh: Mesh, parts: list[Index], target: Mesh) -> list[Index | None]:
    """The triangles of the target's own part for each of `parts`, None where it has none."""
    welded, place = weld(target, 1e-6 * target.diagonal)
    label = components(welded)[place][target.triangles[:, 0]]
    area = np.bincount(label, weights=face_areas(target))
    names = np.flatnonzero((area > 0) & (area < SMALL * area.max()))
    owned = [np.flatnonzero(label == name) for name in names]
    if not parts or not owned:
        return [None] * len(parts)
    middle, size = _boxes([mesh.points[part] for part in parts])
    own_middle, own_size = _boxes([target.points[target.triangles[own].ravel()] for own in owned])
    apart = cdist(middle, own_middle)
    ratio = np.maximum(size[:, None] / own_size, own_size / size[:, None])
    fits = (ratio <= ALIKE_SIZE) & (apart <= ALIKE_PLACE * size[:, None])
    rows, columns = linear_sum_assignment(np.where(fits, apart, 1e3))
    out: list[Index | None] = [None] * len(parts)
    for row, column in zip(rows, columns):  # noqa: B905
        if fits[row, column]:
            out[row] = owned[column]
    return out


def _boxes(clouds: list[Points]) -> tuple[Points, Points]:
    low = np.array([cloud.min(axis=0) for cloud in clouds])
    high = np.array([cloud.max(axis=0) for cloud in clouds])
    return 0.5 * (low + high), np.linalg.norm(high - low, axis=1)


def carry(mesh: Mesh, laid: Points, part: Index, skin: Index) -> Points:
    """Where the vertices of `part` go when the skin around moves from the mesh to `laid`.

    It takes the turn, size and shift of that skin. A part that hugs the skin follows its bends, a
    brow; a solid one goes as one piece, an eyeball.
    """
    points = mesh.points[part]
    reach = cKDTree(mesh.points[skin]).query(points)[0].max()
    softness = SOFTNESS * reach
    close = cKDTree(points).query(mesh.points[skin])[0] <= softness
    around = skin[close]
    around = around[:: 1 + len(around) // MOST_AROUND]
    before, after = mesh.points[around], laid[around]

    weight = 1.0 / (cdist(points, before, "sqeuclidean") + softness**2) ** 2
    corners = np.repeat(face_areas(mesh), 3)
    weight *= np.bincount(mesh.triangles.ravel(), corners, minlength=len(mesh.points))[around]
    weight /= weight.sum(axis=1, keepdims=True)
    if reach > SOLID * np.linalg.norm(np.ptp(points, axis=0)):
        weight = np.broadcast_to(weight.mean(axis=0), weight.shape)
    middle, goal = weight @ before, weight @ after
    turned = np.einsum("vs,si,sj->vij", weight, after, before, optimize=True)
    turned -= goal[:, :, None] * middle[:, None, :]
    left, stretch, right = np.linalg.svd(turned)
    mirrored = np.linalg.det(left @ right) < 0
    left[mirrored, :, 2] *= -1.0
    stretch[mirrored, 2] *= -1.0
    spread = weight @ (before**2).sum(axis=1) - (middle**2).sum(axis=1)
    size = stretch.sum(axis=1) / spread
    moved = np.einsum("vij,vj->vi", left @ right, points - middle)
    return np.asarray(goal + size[:, None] * moved)
