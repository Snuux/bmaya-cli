"""A place found on two meshes, made one: the skin around it on one mesh is laid, as it is, on the
skin around it on the other.

Each mesh shows the end of a finger within a link or two of its own net, so the two finds are two
guesses at one place. The skin around a fingertip is the same on both, whatever the pose: laid on
the other, it says where the vertex of the one lies on the other, and how well the two fit.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bmaya_bridge.wrapping.mesh import Points
from bmaya_bridge.wrapping.surface import Surface

TURNS = 30
"""The skin is laid again at most so many times; on the stand it is still after about ten."""
STILL = 1e-3
"""It is still once the place moves by less than this share of the patch in a turn."""
FACING = 0.5
"""Skin goes only onto skin that looks within 60 degrees of its own way: the side of the next
finger looks the other way."""
NEAR = 0.5
"""And not onto skin farther off than this share of the patch."""


@dataclass(frozen=True)
class Patch:
    """The skin around a place: the place first, then the vertices around it, with their normals,
    and how far the patch reaches."""

    points: Points
    normals: Points
    reach: float


@dataclass(frozen=True)
class Laid:
    at: Points
    """Where the place of the patch lies on the other mesh."""
    off: float
    """How far the patch stays from that mesh, in shares of its reach: the root of the mean
    square."""


def lay_patch(patch: Patch, surface: Surface, at: Points, normal: Points) -> Laid:
    """Lay the patch on `surface`, starting with its place on `at` and looking along `normal`."""
    turn = _turn_onto(patch.normals[0], normal)
    shift = at - turn @ patch.points[0]
    near = NEAR * patch.reach
    off = 1.0
    for _ in range(TURNS):
        moved = patch.points @ turn.T + shift
        hits = surface.closest(moved, facing=patch.normals @ turn.T, least=FACING)
        held = hits.distances < near
        if held.sum() < 4:
            break
        off = float(np.sqrt(np.mean(hits.distances[held] ** 2))) / patch.reach
        turn, shift = _rigid(patch.points[held], hits.points[held])
        step = np.linalg.norm(turn @ patch.points[0] + shift - moved[0])
        if step < STILL * patch.reach:
            break
    landed = surface.closest((turn @ patch.points[0] + shift)[None]).points[0]
    return Laid(landed, off)


def _rigid(here: Points, there: Points) -> tuple[Points, Points]:
    """The turn and the shift that bring `here` nearest to `there`."""
    middle, goal = here.mean(axis=0), there.mean(axis=0)
    u, _, vt = np.linalg.svd((there - goal).T @ (here - middle))
    flip = np.sign(np.linalg.det(u @ vt))
    turn = u @ np.diag([1.0, 1.0, flip]) @ vt
    return turn, goal - turn @ middle


def _turn_onto(one: Points, other: Points) -> Points:
    """The smallest turn that takes the direction `one` to `other`."""
    one, other = one / np.linalg.norm(one), other / np.linalg.norm(other)
    axis = np.cross(one, other)
    sine, cosine = float(np.linalg.norm(axis)), float(one @ other)
    if sine < 1e-9:
        if cosine > 0:
            return np.eye(3)
        side = np.cross(one, np.eye(3)[int(np.argmin(np.abs(one)))])
        side /= np.linalg.norm(side)
        return 2.0 * np.outer(side, side) - np.eye(3)
    k = axis / sine
    cross = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    return np.asarray(np.eye(3) + sine * cross + (1.0 - cosine) * cross @ cross)
