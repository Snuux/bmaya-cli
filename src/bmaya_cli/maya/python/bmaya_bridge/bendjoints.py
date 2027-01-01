"""Which two bones meet at a joint that bends, which way it folds, and which bones are beside it,
for a body whose roles are known. No maya import.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge import bodyposes, bodyroles
from bmaya_bridge.bendcheck import off_line
from bmaya_bridge.bodyroles import SIDES, Body, unit
from bmaya_bridge.foldwidth import Limb, Segment

TIP = 0.8
"""Past the last joint of a finger its skin goes on about this share of the bone before it."""
TRIED_TURN = 60.0
BESIDE = 0.2
"""How far from the line of a bone, as a share of its length, a twist joint of it may stand."""
SAME_PLACE = 3e-4
"""Joints closer than this share of the skeleton's size stand in one place."""


class Bend(NamedTuple):
    """`after` are the joints that the lower bone goes to: a hand has several. `sided` says that
    `turn` comes from a pose of the body, so that it tells the inside from the outside."""

    joint: int
    over: int
    end: np.ndarray
    after: list[int]
    turn: np.ndarray
    sided: bool


class Bones:
    def __init__(self, body: Body) -> None:
        self.body = body
        self.at = np.array([joint.at for joint in body.joints])
        self.same_place = SAME_PLACE * float(np.ptp(self.at, axis=0).max())
        self.poses = bodyposes.poses_of(body)
        self.digits = {
            joint: side
            for side in SIDES
            for chain in (*body.fingers.get(side, []), body.thumbs.get(side, []))
            for joint in chain
        }
        self.known = {*body.roles.values(), *body.spine, *body.neck, *self.digits}

    def gap(self, one: int, other: int) -> float:
        return float(np.linalg.norm(self.at[one] - self.at[other]))

    def is_bone(self, joint: int, index: int) -> bool:
        """Whether `index` is a joint in its own right for the bend at `joint`, not a twist or
        helper joint. A skeleton that is no body tells it by the names alone."""
        if joint in self.known:
            return index in self.known
        one = self.body.joints[index]
        return not one.rides and not bodyroles.HELPER.search(bodyroles.words(one.name))

    def bone_over(self, joint: int, index: int) -> int:
        """The next joint above `index` that is a bone for the bend at `joint`, or -1."""
        over = self.body.joints[index].parent
        while over >= 0 and not self.is_bone(joint, over):
            over = self.body.joints[over].parent
        return over

    def below(self, joint: int, start: int) -> list[int]:
        found = []
        for index, one in enumerate(self.body.joints):
            if one.parent != start or one.rides:
                continue
            found += [index] if self.is_bone(joint, index) else self.below(joint, index)
        return found

    def bend(self, joint: int) -> Bend | None:
        """None when no bone comes to the joint."""
        over = self.bone_over(joint, joint)
        if over < 0 or self.gap(over, joint) <= self.same_place:
            return None
        here = self.at[joint]
        after = [index for index in self.below(joint, joint) if self.gap(index, joint) > 0.0]
        thumbs = {index for chain in self.body.thumbs.values() for index in chain}
        main = [index for index in after if index not in thumbs] or after
        end = self.at[main].mean(axis=0) if main else here + TIP * (here - self.at[over])

        turns = [
            pose.turns[joint]
            for pose in self.poses
            if joint in pose.turns and pose.name not in bodyposes.ROLLS
        ]
        if turns:
            return Bend(joint, over, end, after, min(turns, key=np.trace), True)
        aside = np.cross(end - here, np.eye(3)[int(np.argmin(np.abs(end - here)))])
        return Bend(joint, over, end, after, bodyposes.turned(aside, TRIED_TURN), False)

    def limb(self, bend: Bend) -> Limb:
        joint, over, end = bend.joint, bend.over, bend.end
        start, at = self.at[over], self.at[joint]
        return Limb(
            start,
            at,
            end,
            unit(end - at) @ (bend.turn - bend.turn.T) if bend.sided else None,
            [(start, at)],
            [(at, self.at[index]) for index in bend.after] or [(at, end)],
            self.others({over, joint}, joint),
        )

    def others(self, starts: set[int], joint: int) -> list[Segment]:
        """The bones beside the limb: skin that is nearer to them is not of this bend."""
        return [
            (self.at[one.parent], self.at[index])
            for index, one in enumerate(self.body.joints)
            if one.parent >= 0
            and index != joint
            and one.parent not in starts
            and self.is_bone(joint, index)
            and self.bone_over(joint, index) not in starts
            and self.gap(index, one.parent) > self.same_place
        ]

    def along(self, bend: Bend, main: int) -> list[int]:
        """The joints of one of the two bones: `main`, which it starts at, and the twist joints
        beside its line. The nearest to the bend comes first, of those in one place the bone."""
        joint = bend.joint
        start, end = (self.at[bend.over], self.at[joint])
        if main == joint:
            start, end = (self.at[joint], bend.end)
        long = float(np.linalg.norm(end - start))
        gaps = np.linalg.norm(off_line(self.at, start, end)[0], axis=1)
        found = [
            index
            for index in np.flatnonzero(gaps < BESIDE * long).tolist()
            if index == main or not self.is_bone(joint, index)
        ]
        steps = np.rint(np.linalg.norm(self.at - self.at[joint], axis=1) / self.same_place)
        return sorted(found, key=lambda index: (steps[index], index != main))
