"""Which pose a corrective shape is for, and how much of it every other pose gets.

The shape is read off one direction: where the bone of the bent joint points, seen from the bone
that carries the limb. It is whole there, fades with the angle to it, and is gone in the bind
pose. Rolls do not change it, nor does it matter what turns the joint. No maya import.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from bmaya_bridge import bodyposes
from bmaya_bridge.bendcheck import Skin
from bmaya_bridge.bodyposes import Pose, angle_of, turned
from bmaya_bridge.bodyroles import Body, unit

SHAPED = ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")
HINGES = {"elbow": "elbow_140", "knee": "knee_140", "wrist": "wrist_down", "ankle": "foot_up"}
"""The pose that bends the joint the positive way, for a pose given in degrees."""
FROM_STRAIGHT = {"elbow": 140.0, "knee": 140.0}
"""Degrees are counted from a straight limb here, elsewhere from the bind pose."""
LEAST_TURN = math.radians(15.0)
"""Less than this from the bind pose there is nothing to correct."""
MIDDLE = (0.5, 0.36)
MIDDLE_SLOPE = 1.1
"""Half way there the flesh of knees, elbows, hips and shoulders needs a third of the shape."""


class Cone(NamedTuple):
    """`along` is the way of the bone in the bind pose, `goal` that in the pose, both seen from
    the joint `parent`, -1 for the world. `top` is the topmost joint the pose turns, `opening`
    the angle between the two."""

    joint: int
    top: int
    parent: int
    along: np.ndarray
    goal: np.ndarray
    opening: float

    def away(self, moves: np.ndarray) -> float:
        """The angle between the bone in a pose and the goal."""
        return angle_of(seen(self.along, moves, self.joint, self.parent), self.goal)

    def share(self, moves: np.ndarray, reach: float) -> float:
        return eased(1.0 - self.away(moves) / (self.opening * reach))


def seen(along: np.ndarray, moves: np.ndarray, joint: int, parent: int) -> np.ndarray:
    way = along @ moves[joint, :3, :3]
    return way @ moves[parent, :3, :3].T if parent >= 0 else way


def eased(part: float) -> float:
    """0 to 1 without a corner at either end, the curve Maya draws through the same keys."""
    part = min(max(part, 0.0), 1.0)
    middle, height = MIDDLE
    if part < middle:
        t, low, high, start, end = part / middle, 0.0, height, 0.0, MIDDLE_SLOPE * middle
    else:
        width = 1.0 - middle
        t, low, high, start, end = (part - middle) / width, height, 1.0, MIDDLE_SLOPE * width, 0.0
    return (
        (2 * t**3 - 3 * t**2 + 1) * low
        + (t**3 - 2 * t**2 + t) * start
        + (3 * t**2 - 2 * t**3) * high
        + (t**3 - t**2) * end
    )


def of_side(body: Body, pose: Pose, side: str) -> Pose:
    """The pose with one side of the body in it."""
    own = {index for role, index in body.roles.items() if role.endswith(f"_{side}")}
    turns = {index: turn for index, turn in pose.turns.items() if index in own}
    return pose._replace(turns=turns)


def own_poses(poses: list[Pose], place: str) -> list[str]:
    """The poses that bend a place; a roll is no bend."""
    return [p.name for p in poses if place in p.places and p.name not in bodyposes.ROLLS]


def bent_by(poses: list[Pose], place: str, degrees: float) -> Pose | None:
    """The pose with the joint of a place at this many degrees; None when it has no hinge."""
    part = place.partition("_")[0]
    whole = next((pose for pose in poses if pose.name == HINGES.get(part)), None)
    if whole is None or place not in whole.places:
        return None
    turns = {}
    for index, turn in whole.turns.items():
        axis = np.array([turn[1, 2] - turn[2, 1], turn[2, 0] - turn[0, 2], turn[0, 1] - turn[1, 0]])
        full = math.degrees(math.atan2(float(np.linalg.norm(axis)), float(np.trace(turn)) - 1.0))
        rest = FROM_STRAIGHT[part] - full if part in FROM_STRAIGHT else 0.0
        turns[index] = turned(axis, degrees - rest)
    return Pose(f"{part}_{degrees:g}", whole.places, turns)


def cone_of(skin: Skin, place: str, pose: Pose) -> Cone:
    body = skin.body
    joint = skin.joint(place)
    assert joint is not None, place
    at = np.array(body.joints[joint].at)
    tips = [segment.tip for segment in skin.segments if segment.start == joint]
    before = np.array(body.joints[body.joints[joint].parent].at)
    along = unit(tips[0] - at if tips else at - before)

    top = joint
    above = body.joints[joint].parent
    while above >= 0:
        if above in pose.turns:
            top = above
        above = body.joints[above].parent
    parent = body.joints[top].parent
    goal = seen(along, bodyposes.carried(body, pose.turns), joint, parent)
    return Cone(joint, top, parent, along, goal, angle_of(along, goal))
