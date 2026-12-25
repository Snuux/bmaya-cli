"""The procedural body of the wrap tests with its arms hung at its sides, and a skeleton for it."""

from __future__ import annotations

import functools

import numpy as np
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.wrapping.mesh import Mesh, Points
from numpy.typing import NDArray
from wrapping.body import Quads, body_quads, lower_arms, quads_to_mesh

CLOSE = 34.5
"""Degrees that leave 4 mm between each hand and the hip, less than one small cube."""
CROSSING = 36.5
"""Degrees that push the hands 1 cm into the hips."""

JOINTS = {
    "hips": ("", (0, 0.95, 0)),
    "spine": ("hips", (0, 1.15, 0)),
    "chest": ("spine", (0, 1.35, 0)),
    "neck": ("chest", (0, 1.48, 0)),
    "head": ("neck", (0, 1.6, 0)),
}
SIDE_JOINTS = {
    "clavicle": ("chest", (0.04, 1.42, 0)),
    "arm": ("clavicle", (0.18, 1.4, 0)),
    "forearm": ("arm", (0.4, 1.2, 0)),
    "hand": ("forearm", (0.58, 1.0, 0)),
    "front": ("hand", (0.64, 0.93, 0.028)),
    "middle": ("hand", (0.645, 0.925, 0.0)),
    "back": ("hand", (0.64, 0.93, -0.028)),
    "thumb": ("hand", (0.6, 0.97, 0.03)),
    "thigh": ("hips", (0.09, 0.9, 0)),
    "shin": ("thigh", (0.1, 0.5, 0)),
    "foot": ("shin", (0.1, 0.07, 0)),
    "toes": ("foot", (0.1, 0.04, 0.08)),
}


def skeleton(degrees: float) -> Skeleton:
    joints = dict(JOINTS)
    for side, sign in (("l", 1.0), ("r", -1.0)):
        for name, (parent, (x, y, z)) in SIDE_JOINTS.items():
            above = f"{parent}_{side}" if parent in SIDE_JOINTS else parent
            joints[f"{name}_{side}"] = (above, (sign * x, y, z))
    names = list(joints)
    parents = [names.index(parent) if parent else -1 for parent, _ in joints.values()]
    places = np.array([place for _, place in joints.values()], float)
    return Skeleton(names, np.array(parents), lower_arms(places, degrees))


@functools.lru_cache(maxsize=1)
def spread_body(cell: float) -> tuple[Points, Quads]:
    return body_quads(cell)


def figure(degrees: float, cell: float = 0.02) -> tuple[Mesh, Quads]:
    points, quads = spread_body(cell)
    return quads_to_mesh(lower_arms(points, degrees), quads), quads


def parts(cell: float = 0.02) -> dict[str, NDArray[np.bool_]]:
    """Vertices that belong to one part beyond doubt, told apart before the arms go down."""
    x, y, _ = spread_body(cell)[0].T
    return {
        "arm_l": (x > 0.3) & (y > 0.6),
        "arm_r": (x < -0.3) & (y > 0.6),
        "trunk": (abs(x) < 0.18) & (y > 0.95) & (y < 1.2),
        "leg_l": (x > 0) & (y < 0.65) & (y > 0.1),
        "leg_r": (x < 0) & (y < 0.65) & (y > 0.1),
    }
