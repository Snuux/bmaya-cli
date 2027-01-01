"""What the eye sees and the volume does not: how sharp the outline of a folded limb is, and how
bumpy its skin. Both compare a skin with helper joints with the same skin without them."""

from __future__ import annotations

import numpy as np
from bmaya_bridge import bendcheck, helperjoints
from bmaya_bridge.bodyroles import SIDES, unit
from scipy.spatial import ConvexHull

from skinning.stand_score import Case, Points, Weights, moved

WINDOW = 0.25
"""A corner is what the outline turns within this many radii of the limb."""
REACH = 3.0
"""The outline is that of the skin this many radii round the joint."""
INSIDE = -0.6
"""Farther in than this, in radii from the joint, the outline is no longer that of the bend."""
FOLDED = {"elbow_140": "elbow", "knee_140": "knee"}
ABOVE = {"elbow": "arm", "knee": "thigh"}
SHARPER = 1.0
"""Degrees that do not show."""
ROLLED = ("forearm_roll_in", "forearm_roll_out", "arm_roll_in", "arm_roll_out")
ROUGHER = 0.003
FLAT = 1e-3
MOVED = 1e-3


def spoiled(case: Case, weights: Weights, more: Case, with_helpers: Weights) -> list[str]:
    """Where helper joints make the skin look worse than it did."""
    out = []
    still = bumps(case, case.points)
    for (pose, moves), (_, more_moves) in zip(case.poses, more.poses, strict=True):
        if pose.name not in FOLDED and pose.name not in ROLLED:
            continue
        before = moved(case.points, weights, moves)
        after = moved(case.points, with_helpers, more_moves)
        if kind := FOLDED.get(pose.name):
            for side in SIDES:
                was = corner(case, before, moves, kind, side)
                now = corner(case, after, moves, kind, side)
                if was and now > was + SHARPER:
                    out.append(f"{kind}_{side} corner {was:.0f} -> {now:.0f} in {pose.name}")
        changed = np.linalg.norm(after - before, axis=1) > MOVED
        limb = np.isin(case.skin.home, np.unique(case.skin.home[changed]))
        was, now = (rough(bumps(case, posed) - still, limb) for posed in (before, after))
        if now > was + ROUGHER:
            out.append(f"rough {was:.3f} -> {now:.3f} in {pose.name}")
    return out


def corner(case: Case, posed: Points, moves: Points, kind: str, side: str) -> float:
    """The sharpest corner on the outer side of a bend, in degrees, seen along its hinge; 0 where
    the mesh has no outer side, like one of the hands alone."""
    role, beyond = helperjoints.BENDS[kind]
    names = (ABOVE[kind], role, beyond)
    over, joint, end = (case.body.roles[f"{name}_{side}"] for name in names)
    radius = case.skin.radius[f"{kind}_{side}"]
    upper = unit((case.at[over] - case.at[joint]) @ moves[over, :3, :3])
    lower = unit((case.at[end] - case.at[joint]) @ moves[joint, :3, :3])
    outer = -unit(upper + lower)
    across = unit(np.cross(np.cross(upper, lower), outer))
    middle = (np.append(case.at[joint], 1.0) @ moves[joint])[:3]

    near = np.linalg.norm(case.points - case.at[joint], axis=1) < REACH * radius
    flat = (posed[near] - middle) @ np.stack([across, outer], axis=1) / radius
    if np.linalg.matrix_rank(flat - flat.mean(axis=0), tol=FLAT) < 2:
        return 0.0
    ring = flat[ConvexHull(flat).vertices]
    into, away = ring - np.roll(ring, 1, axis=0), np.roll(ring, -1, axis=0) - ring
    turns = np.arctan2(
        into[:, 0] * away[:, 1] - into[:, 1] * away[:, 0], np.einsum("ni,ni->n", into, away)
    )
    outside = ring[:, 1] > INSIDE
    if not outside.any():
        return 0.0
    ring, turns = ring[outside], turns[outside]
    apart = np.linalg.norm(ring[:, None] - ring[None], axis=2)
    # Of the corners round one point only those that lie to one side of it: a window, not two.
    ahead = np.sign(ring[:, None, 0] - ring[None, :, 0]) <= 0
    return float(np.degrees(((apart < WINDOW) & ahead) @ turns).max())


def bumps(case: Case, points: Points) -> Points:
    """How far each vertex stands out from the middle of its neighbours, in edges at rest."""
    skin = case.skin
    one, two = skin.edges.T
    count = len(points)
    many = np.bincount(skin.edges.ravel(), minlength=count).clip(1)
    long = np.bincount(skin.edges.ravel(), np.repeat(skin.lengths, 2), minlength=count) / many
    middle = np.zeros_like(points)
    np.add.at(middle, one, points[two])
    np.add.at(middle, two, points[one])
    normals, areas = bendcheck.normals_of(points, skin.triangles)
    up = np.zeros_like(points)
    np.add.at(up, skin.triangles.ravel(), np.repeat(normals * areas[:, None], 3, axis=0))
    up /= np.linalg.norm(up, axis=1, keepdims=True).clip(1e-12)
    return np.einsum("ni,ni->n", points - middle / many[:, None], up) / long.clip(1e-9)


def rough(change: Points, limb: Points) -> float:
    return float(np.sqrt(np.mean(change[limb] ** 2))) if limb.any() else 0.0
