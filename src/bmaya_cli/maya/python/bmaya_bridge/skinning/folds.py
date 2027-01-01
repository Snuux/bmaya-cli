"""Room for the skin that folds in: a wide passage on the inside of knees, elbows and fingers.

The softened weights pass from bone to bone within about 0.9 radii of the limb each way. That
holds the outside of a bend, but the skin inside goes into itself at a right angle.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge import foldwidth
from bmaya_bridge.bendjoints import Bend, Bones
from bmaya_bridge.bodyroles import SIDES, Body
from bmaya_bridge.foldwidth import INSIDE, MIXED, SAME_LIMB, Field, Limb
from bmaya_bridge.skinning.volume import Index, Mask, Values
from bmaya_bridge.wrapping.mesh import Mesh, vertex_normals

FOLDING = (0.35, 0.75)
"""Where round the limb the inside begins and is whole, as `Field.inner` counts it."""
WORTH = 0.25
"""A passage that would grow by less, both ends together and in radii, stays as it is: on the
short last bone of a thick thumb the new shape folded worse than the old one."""


class Hinge(NamedTuple):
    """`upper` and `lower` are columns of the weights, the nearest to the joint first; `verts`
    the skin round the two bones, which `field` tells about."""

    limb: Limb
    upper: list[int]
    lower: list[int]
    verts: Index
    field: Field


def opened(skin: Mesh, body: Body, columns: list[int], weights: Values, most: int) -> Values:
    """The weights with the insides of the bends widened. `columns` says where in the weights
    each joint of the body is."""
    bones = Bones(body)
    outward = vertex_normals(skin)
    out = weights.copy()
    for line in folding(body):
        hinges = []
        for joint in line:
            bend = bones.bend(joint)
            groups = groups_of(bones, bend, columns, weights) if bend else ([], [])
            if bend and all(groups):
                hinges.append(hinge_of(skin, outward, bones.limb(bend), groups, weights))
        for hinge, radius in zip(hinges, radii(hinges), strict=True):
            widen(out, hinge._replace(field=counted_in(radius, hinge.field)), most)
    return out


def folding(body: Body) -> list[list[int]]:
    """The joints that bend one way only, those of one finger together, from the palm on. Where
    a finger leaves the palm the skin does not go into itself, and a wide passage crumples the
    skin between the fingers; a thumb turns every way there."""
    found = [
        [body.roles[f"{role}_{side}"]]
        for role in ("forearm", "shin")
        for side in SIDES
        if f"{role}_{side}" in body.roles
    ]
    for side in SIDES:
        for chain in (*body.fingers.get(side, []), body.thumbs.get(side, [])):
            found.append(chain[1:][-2:])
    return found


def groups_of(
    bones: Bones, bend: Bend, columns: list[int], weights: Values
) -> tuple[list[int], list[int]]:
    """The columns of the joints that hold skin on the upper and on the lower bone."""
    used = weights.any(axis=0)
    upper, lower = (
        [
            columns[index]
            for index in bones.along(bend, main)
            if used[columns[index]] and main in (index, bones.bone_over(bend.joint, index))
        ]
        for main in (bend.over, bend.joint)
    )
    return upper, lower


def hinge_of(
    skin: Mesh, outward: Values, limb: Limb, groups: tuple[list[int], list[int]], weights: Values
) -> Hinge:
    upper, lower = groups
    verts, faces = around(skin.triangles, weights[:, upper + lower].sum(axis=1) > MIXED)
    field = foldwidth.field(limb, skin.points[verts], faces, outward[verts])
    return Hinge(limb, upper, lower, verts, field)


def around(triangles: Index, held: Mask) -> tuple[Index, Index]:
    """The vertices of the faces that touch the held ones, and those faces on them."""
    faces = triangles[held[triangles].any(axis=1)]
    verts, again = np.unique(faces, return_inverse=True)
    return verts, again.reshape(-1, 3)


def radii(hinges: list[Hinge]) -> list[float]:
    """How thick the limb is at each joint. Near the palm the outline of a finger may be
    that of the whole hand: there the next joint tells."""
    found: list[float] = []
    for hinge in reversed(hinges):
        radius = hinge.field.radius
        if found and radius > SAME_LIMB * found[-1]:
            radius = found[-1]
        found.append(radius)
    return found[::-1]


def counted_in(radius: float, field: Field) -> Field:
    return field._replace(radius=radius, along=field.along * field.radius / radius)


def widen(weights: Values, hinge: Hinge, most: int) -> None:
    """Writes the wide passage into the weights, no wider than the bones are long. What is that
    wide already stays."""
    field = hinge.field
    rows = weights[hinge.verts]
    upper, lower = (rows[:, group].sum(axis=1) for group in (hinge.upper, hinge.lower))
    folds = field.inner > 0.5
    there = Field(field.radius, *(values[folds] for values in field[1:]))
    now = foldwidth.read(there, upper[folds], lower[folds], hinge.limb, sided=False)
    if now is None:
        return

    longest = np.minimum(INSIDE, foldwidth.lengths(hinge.limb, field.radius))
    up, down, shift = now.inner
    present = np.array([up - shift, down + shift])
    wanted = np.maximum(longest, present)
    if (wanted - present).sum() < WORTH:
        return
    share = inside(field, lower / (upper + lower).clip(1e-12), wanted)
    laid = foldwidth.laid(rows, hinge.upper, hinge.lower, share, field.own, most)
    touched = (field.inner > FOLDING[0]) & (field.own > 0.0)
    weights[hinge.verts[touched]] = laid.weights[touched]


def inside(field: Field, now: Values, width: Values) -> Values:
    """The share of the lower bone with a passage that wide where the skin folds in."""
    first, last = FOLDING
    folds = foldwidth.eased((field.inner - first) / (last - first))
    up, down = (np.full(len(now), side) for side in width)
    return now + folds * (foldwidth.passage(field.along, up, down) - now)
