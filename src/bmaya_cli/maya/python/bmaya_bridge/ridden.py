"""Helper joints that a rig brought along: which of its driven joints takes half of a bend, which
share of a roll, told by how they turn when the bones turn and not by their names. No maya import.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from bmaya_bridge.bodyposes import angle_of_turn, quaternion, turned
from bmaya_bridge.bodyroles import SIDES, Body, unit
from bmaya_bridge.helperjoints import (
    HALF,
    ON_BONE,
    PALM,
    ROLLS,
    SAME_PLACE,
    TWIST,
    Bend,
    Helper,
    bends_of,
    shared_turn,
)

TRIED = 40.0
"""Degrees a bone is turned by, about each axis of the world, to see who follows."""
OFF = 4.0
"""Degrees a joint may differ from the half of a turn, or from an even share of a roll."""
AT_JOINT = 0.01
"""How far from a joint its half joint may stand, as a share of the bone."""
ASIDE = 0.05
"""How far a helper may leave its place in a trial: some rigs push one out of the fold a little."""
LEAST_SHARE = 0.04


def leaders(body: Body) -> list[int]:
    """The joints to turn in a trial: those that bend and those that roll."""
    rolling = [body.roles.get(f"{bone}_{side}") for bone in ROLLS for side in SIDES]
    found = {bend.joint for bend in bends_of(body).values()}
    return sorted(found | {joint for joint in rolling if joint is not None})


def known(body: Body, trials: list[np.ndarray], own: Iterable[int] = ()) -> list[Helper]:
    """The joints of the rig that do what a helper made here would do. A trial holds what the
    scene did to the space round every joint while all the `leaders` were turned, a 4x4 matrix
    each. `own` are the joints made here."""
    watch = _Watch(body, trials, own)
    found = [
        helper for place, bend in bends_of(body).items() for helper in watch.halves(place, bend)[:1]
    ]
    for bone, end in ROLLS.items():
        for side in SIDES:
            found += watch.rolls(bone, end, side)
    return found


class _Watch:
    def __init__(self, body: Body, trials: list[np.ndarray], own: Iterable[int]) -> None:
        self.body = body
        self.trials = trials
        self.at = np.array([joint.at for joint in body.joints])
        ours = set(own)
        self.riders = [
            index for index, joint in enumerate(body.joints) if joint.rides and index not in ours
        ]

    def holder(self, joint: int) -> int:
        """The nearest joint above that does not ride on others, or -1."""
        up = self.body.joints[joint].parent
        while up >= 0 and self.body.joints[up].rides:
            up = self.body.joints[up].parent
        return up

    def turns(self, joint: int, base: int) -> list[np.ndarray]:
        """How the joint turned against another one in every trial, for row vectors."""
        return [moves[joint][:3, :3] @ np.linalg.inv(moves[base][:3, :3]) for moves in self.trials]

    def stays(self, joint: int, base: int, length: float) -> bool:
        spot = np.r_[self.at[joint], 1.0]
        gaps = [np.linalg.norm(spot @ moves[joint] - spot @ moves[base]) for moves in self.trials]
        return max(gaps) < ASIDE * length

    def halves(self, place: str, bend: Bend) -> list[Helper]:
        over = self.holder(bend.joint)
        if over < 0:
            return []
        whole = self.turns(bend.joint, over)
        rolls = [roll_of(turn, bend.lower) for turn in whole]
        halves = [half_of(roll.T @ turn) for turn, roll in zip(whole, rolls, strict=True)]
        ways = [[half_of(turn) for turn in whole], halves]
        if bend.kind == PALM:
            ways = [[roll @ half for roll, half in zip(rolls, halves, strict=True)]]
        found = []
        for joint in self.riders:
            apart = np.linalg.norm(self.at[joint] - self.at[bend.joint])
            if apart > AT_JOINT * bend.length or self.holder(joint) != over:
                continue
            own = self.turns(joint, over)
            if min(off(own, way) for way in ways) > OFF or not self.stays(joint, over, bend.length):
                continue
            found.append(
                Helper(
                    place=place,
                    name=self.body.joints[joint].name,
                    kind=bend.kind,
                    side=bend.side,
                    parent=over,
                    leader=bend.joint,
                    base=over,
                    end=bend.joint,
                    station=1.0,
                    at=self.at[bend.joint],
                    share=HALF,
                    axis=None,
                    bones=(over, bend.joint),
                    stands=joint,
                )
            )
        return found

    def rolls(self, bone: str, end_role: str, side: str) -> list[Helper]:
        start, end = (self.body.roles.get(f"{role}_{side}") for role in (bone, end_role))
        if start is None or end is None:
            return []
        still = bone == "forearm"
        base = start if still else self.holder(start)
        if base < 0:
            return []
        leader = end if still else start
        line = self.at[end] - self.at[start]
        length = float(np.linalg.norm(line))
        axis = line / length
        angles = [angle_about(turn, axis) for turn in self.turns(leader, base)]
        most = int(np.argmax(np.abs(angles)))
        found = []
        for joint in self.riders:
            offset = self.at[joint] - self.at[start]
            station = float(offset @ axis) / length
            beside = float(np.linalg.norm(offset - (offset @ axis) * axis))
            on_bone = -SAME_PLACE < station < 1.0 + SAME_PLACE and beside < ON_BONE * length
            if not on_bone or self.holder(joint) != start or not self.stays(joint, start, length):
                continue
            own = self.turns(joint, start)
            share = angle_about(own[most], axis) / angles[most]
            goals = [turned(axis, share * angle) for angle in angles]
            if abs(share) < LEAST_SHARE or abs(share) > 1.0 + LEAST_SHARE:
                continue
            if (share > 0) != still or off(own, goals) > OFF:
                continue
            found.append(
                Helper(
                    place="",
                    name=self.body.joints[joint].name,
                    kind=TWIST,
                    side=side,
                    parent=start,
                    leader=leader,
                    base=base,
                    end=end,
                    station=station,
                    at=self.at[joint],
                    share=float(np.clip(share, -1.0, 1.0)),
                    axis=axis,
                    bones=(start, start),
                    stands=joint,
                )
            )
        found.sort(key=lambda helper: helper.share)
        apart = [
            helper
            for index, helper in enumerate(found)
            if not index or helper.share - found[index - 1].share > LEAST_SHARE
        ]
        return [
            helper._replace(place=f"{TWIST}_{bone}_{side}_{number}")
            for number, helper in enumerate(apart, 1)
        ]


def half_of(turn: np.ndarray) -> np.ndarray:
    x, y, z, w = quaternion(turn)
    return shared_turn(np.array([x, y, z]), w, HALF)


def angle_about(turn: np.ndarray, axis: np.ndarray) -> float:
    """Degrees of the roll in a turn about an axis."""
    x, y, z, w = quaternion(turn)
    return float(np.degrees(2.0 * np.arctan2(np.array([x, y, z]) @ axis, w)))


def roll_of(turn: np.ndarray, axis: np.ndarray) -> np.ndarray:
    return turned(unit(axis), angle_about(turn, axis))


def off(turns: list[np.ndarray], goals: list[np.ndarray]) -> float:
    """The most degrees one differs from its goal by."""
    return max(angle_of_turn(turn.T @ goal) for turn, goal in zip(turns, goals, strict=True))
