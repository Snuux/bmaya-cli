"""Wider passages between two joints where the softened weights leave a narrow one: the shoulders
and the wrists.

An arm goes up by more than a right angle, and all the skin over the shoulder has to go into the
passage from the shoulder blade to the arm. On a coarse mesh that is one row of faces, and it
folds shut there. The volume weights spread the passage far over the trunk, so the top takes
them, the more the coarser the mesh. The same turn pulls the skin under the arm out, and a hand
that rolls twists the wrist: there some of the wide passage spreads the pull, and all of it would
lose volume.
"""

from __future__ import annotations

import numpy as np

from bmaya_bridge import bodyroles
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.skinning.soften import under_each
from bmaya_bridge.skinning.volume import Index, Points, Values

TOP = (-0.1, 0.4)
"""Where the top of a shoulder begins and is whole: how far up from the joint, 1 is over it."""
UNDER = (-0.2, -0.7)
"""The same for the armpit."""
PULLED = 0.4
"""How much of the wide passage the armpit and the wrist take."""
TOP_ENDS, PULLED_ENDS = 3.0, 4.0
"""How far from the joint the passage is widened, in radii of the limb. It fades over the last
radius."""
FINE, COARSE = 0.2, 0.7
"""Edges as a share of the arm's radius: a fine mesh folds softly by itself, a coarse one takes
the whole of the wide passage."""


def widened(
    points: Points,
    edge: Values,
    skeleton: Skeleton,
    turning: dict[str, int],
    soft: Values,
    wide: Values,
    radius: Values,
) -> Values:
    """The softened weights with some of the volume's laid over both shoulders and wrists. Only
    joints on the way through a joint count there: a hand on the hip takes nothing of the leg.
    `turning` are the `arms` of the skeleton."""
    under = under_each(skeleton.parents)
    for role, joint in turning.items():
        away = points - skeleton.at[joint]
        far = np.linalg.norm(away, axis=1)
        limb = radius[far.argmin()]
        share = PULLED * (PULLED_ENDS - far / limb).clip(0, 1)
        if role.startswith("arm"):
            up = away[:, skeleton.up] / far.clip(1e-9)
            share *= risen(up, UNDER)
            top = risen(up, TOP) * (TOP_ENDS - far / limb).clip(0, 1)
            if top.any():
                rows = np.median(edge[top > 0.5 * top.max()]) / limb
                share = np.maximum(share, top * np.clip((rows - FINE) / (COARSE - FINE), 0, 1))
        own = wide * (under[joint] | under[:, joint])
        full = own.sum(1)
        share = np.where(full > 0, share, 0)[:, None]
        soft = soft + share * (own / full.clip(1e-12)[:, None] - soft)
    return soft


def body_of(skeleton: Skeleton) -> tuple[bodyroles.Body, list[int]]:
    """The roles of the joints, and the number in the skeleton of each joint of the body."""
    order = from_the_root(skeleton.parents)
    place = {joint: number for number, joint in enumerate(order)}
    joints = [
        bodyroles.Joint(
            f"|{joint}",
            skeleton.names[joint],
            place.get(int(skeleton.parents[joint]), -1),
            tuple(skeleton.at[joint].tolist()),
            joint not in skeleton.skipped,
        )
        for joint in order
    ]
    return bodyroles.find_body(joints, skeleton.up), order


def arms(body: bodyroles.Body, order: list[int]) -> dict[str, int]:
    """The joints the arms and the hands turn on, by role; none for a skeleton without arms."""
    wanted = [f"{part}_{side}" for part in ("arm", "hand") for side in bodyroles.SIDES]
    return {role: order[body.roles[role]] for role in wanted if role in body.roles}


def from_the_root(parents: Index) -> list[int]:
    """The joints with every parent before its children: a joint that took the place of another
    one may stand after them."""
    depth = []
    for joint in range(len(parents)):
        steps = 0
        while (joint := int(parents[joint])) >= 0:
            steps += 1
        depth.append(steps)
    return np.argsort(depth, kind="stable").tolist()


def risen(values: Values, span: tuple[float, float]) -> Values:
    """A soft step from 0 at the first number of the span to 1 at the second."""
    held = ((values - span[0]) / (span[1] - span[0])).clip(0, 1)
    return held * held * (3 - 2 * held)
