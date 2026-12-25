"""A whole figure that carries the hand and the head of `heads_and_hands`, to look for a part on.

Meters, Y up, facing +Z. The hand of the +X arm is `palmed_hand_sdf` moved by `HAND_AT`; the
other one is its mirror image, which no turn of the first one gives.
"""

from __future__ import annotations

from functools import cache

import numpy as np
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.mesh import Mesh
from scipy.spatial.transform import Rotation

from wrapping.body import CAPSULES, Points, Sdf, capsule, quads_to_mesh, smin, surface_nets
from wrapping.heads_and_hands import hand_sdf, head_sdf
from wrapping.stand_shapes import HEAD

TRUNK = [CAPSULES[part] for part in (0, 1, 4, 5, 6)]
"""Torso, hips, thighs, shins and feet."""
SHOULDER, ELBOW, WRIST = (0.19, 1.42, 0.0), (0.38, 1.17, 0.0), (0.52, 0.94, 0.0)
PALM = 0.12
"""How far past the wrist the hand's own zero lies."""
HEAD_AT = Similarity(1.0, np.eye(3), np.array([0.0, 1.72, 0.0]))
LOW, HIGH = np.array([-0.75, -0.05, -0.25]), np.array([0.75, 1.9, 0.3])


def _hand_at() -> Similarity:
    """The fingers go on along the forearm, the palm looks forward."""
    along = np.subtract(WRIST, ELBOW)
    along /= np.linalg.norm(along)
    forward = np.array([0.0, 0.0, 1.0])
    turn = np.stack([np.cross(along, forward), along, forward], axis=1)
    return Similarity(1.0, turn, np.asarray(WRIST) + PALM * along)


HAND_AT = _hand_at()


def palmed_hand_sdf(p: Points) -> Points:
    """The hand with the ball of the thumb on its palm: without it the back and the palm are
    alike, and so are a hand and its mirror image."""
    return smin(hand_sdf(p), capsule(p, (0.028, -0.07, 0.012), (0.012, -0.045, 0.012), 0.014), 0.01)


def figure_sdf(p: Points) -> Points:
    side = np.array([-1.0, 1.0, 1.0])
    d = np.full(len(p), 10.0)
    for a, b, r, k in TRUNK:
        for way in (1.0, -1.0) if a[0] or b[0] else (1.0,):
            d = smin(d, capsule(p, (way * a[0], *a[1:]), (way * b[0], *b[1:]), r), k)
    for q in (p, p * side):
        d = smin(d, capsule(q, SHOULDER, ELBOW, 0.048), 0.04)
        d = smin(d, capsule(q, ELBOW, WRIST, 0.034), 0.03)
        d = smin(d, palmed_hand_sdf(HAND_AT.inverse().apply(q)), 0.02)
    return smin(d, head_sdf(HEAD_AT.inverse().apply(p)), 0.03)


def figure(cell: float) -> Mesh:
    points, quads = surface_nets(figure_sdf, cell, LOW, HIGH)
    return quads_to_mesh(points, quads)


def part(sdf: Sdf, box: tuple[object, object], cell: float) -> Mesh:
    """What of a surface lies in a box: cut open where it leaves it."""
    low, high = np.asarray(box)
    points, quads = surface_nets(sdf, cell, low, high)
    return quads_to_mesh(points, quads)


CELL = 0.012
"""The grid of the shapes below: coarse, for quick checks."""
TWIN = Similarity(1.0, Rotation.from_rotvec((0.0, 1.5708, 0.0)).as_matrix(), np.zeros(3))
LEFT, RIGHT = np.array([-0.25, 0.0, 0.0]), np.array([0.25, 0.0, 0.0])


@cache
def head() -> Mesh:
    return part(head_sdf, HEAD, CELL)


@cache
def whole_figure() -> Mesh:
    """A figure whose head lies on `head()`."""
    whole = figure(CELL)
    return whole.moved(HEAD_AT.inverse().apply(whole.points))


def two_heads_sdf(p: Points) -> Points:
    """The same head twice on one bar: at `LEFT` as it is, at `RIGHT` turned a quarter."""
    d = capsule(p, (-0.25, -0.3, -0.05), (0.25, -0.3, -0.05), 0.07)
    d = smin(d, head_sdf(p - LEFT), 0.03)
    return smin(d, head_sdf(TWIN.inverse().apply(p - RIGHT)), 0.03)


@cache
def two_heads() -> Mesh:
    return part(two_heads_sdf, ((-0.4, -0.4, -0.2), (0.4, 0.2, 0.2)), CELL)
