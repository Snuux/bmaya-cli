"""The joints of `bmaya skin MESH --fold`: which bones meet there, what else goes along with
each of them, and which way the limb folds. Everything stands in the world the mesh was bound in.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import bendcheck, bodyposes, bodyroles, skinweights
from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.bodyroles import SIDES, unit
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.foldwidth import Limb, Segment
from bmaya_bridge.handlers import _bend
from bmaya_bridge.handlers._common import few, split_names
from bmaya_bridge.handlers._fixzone import Subject

TIP = 0.8
"""Past the last joint of a finger its skin goes on about this share of the bone before it."""
TRIED_TURN = 60.0
BESIDE = 0.2
"""How far from the line of a bone, as a share of its length, a twist joint of it may stand."""
SAME_TURN = 1e-3
SAME_PLACE_CM = 0.05
JOINTS_SHOWN = 12
BALLS = {"clavicle": "shoulder", "arm": "shoulder", "thigh": "hip"}


class Fold(NamedTuple):
    """`upper` and `lower` are columns of the weights, the joint nearest to the bend first;
    `place` is the one of `--bend`, `inside` the way the skin that folds in faces; both are ""
    when nothing tells."""

    joint: int
    limb: Limb
    upper: list[int]
    lower: list[int]
    place: str
    inside: str


class Bend(NamedTuple):
    """`after` are the joints that the lower bone goes to: a hand has several. `sided` says that
    `turn` comes from a pose of the body, so that it tells the inside from the outside."""

    joint: int
    over: int
    end: np.ndarray
    after: list[int]
    turn: np.ndarray
    sided: bool


class Folds:
    def __init__(self, subject: Subject, given_roles: str) -> None:
        self.subject = subject
        self.rig = subject.rig
        self.body = body = _bend.find_body(subject.rig, given_roles)
        self.at = np.array([joint.at for joint in body.joints])
        self.poses = bodyposes.poses_of(body)
        self.digits = {
            joint: side
            for side in SIDES
            for chain in (*body.fingers.get(side, []), body.thumbs.get(side, []))
            for joint in chain
        }
        self.known = {*body.roles.values(), *body.spine, *body.neck, *self.digits}

    def name(self, index: int) -> str:
        return self.body.joints[index].name

    def gap(self, one: int, other: int) -> float:
        return float(np.linalg.norm(self.at[one] - self.at[other]))

    def named(self, text: str) -> list[int]:
        found = [self.joint_of(name) for name in split_names(text)]
        if not found:
            raise BridgeError("Say which joint bends.", hint="--fold knee_l, or --fold JOINT.")
        return sorted(set(found))

    def joint_of(self, name: str) -> int:
        """A joint by its name, or by the place of `--bend` that bends at it."""
        paths = [path for path in cmds.ls(name, long=True) or [] if path in self.rig.paths]
        place, _, side = name.rpartition("_")
        role = f"{bendcheck.JOINT_OF.get(place)}_{side}"
        if not paths and role in self.body.roles:
            return self.body.roles[role]
        if len(paths) != 1:
            many = f"names {len(paths)} joints" if paths else "is not a joint"
            joints = few([self.name(index) for index in self.subject.columns], JOINTS_SHOWN)
            raise BridgeError(
                f"'{name}' {many} of the skeleton of '{self.subject.name}'.",
                hint="Name the joint that bends, the shin for a knee, or a place of "
                f"`bmaya skin {self.subject.name} --bend`: knee_l, elbow_l, wrist_l. "
                f"Joints: {joints}.",
            )
        return self.rig.paths.index(paths[0])

    def twin_of(self, joint: int) -> int:
        other = skinweights.other_side(self.rig.paths[joint].rpartition("|")[2])
        found = [path for path in cmds.ls(other, long=True) or [] if path in self.rig.paths]
        if len(found) != 1 or found[0] == self.rig.paths[joint]:
            name = self.name(joint)
            raise BridgeError(
                f"'{name}' has no twin on the other side of the body.",
                hint="--mirror finds it by name, _l and _r or Left and Right. Name both joints "
                f"instead: --fold {name},OTHER.",
            )
        return self.rig.paths.index(found[0])

    def is_bone(self, joint: int, index: int) -> bool:
        """Whether `index` is a joint in its own right for the bend at `joint`, not a twist or
        helper joint. A skeleton that is no body tells it by the names alone."""
        if joint in self.known:
            return index in self.known
        one = self.body.joints[index]
        return not one.rides and not bodyroles.HELPER.search(bodyroles.words(one.name))

    def bone_over(self, joint: int, index: int) -> int:
        """The next joint above `index` that is a bone for the bend at `joint`, or -1."""
        over = self.rig.parents[index]
        while over >= 0 and not self.is_bone(joint, over):
            over = self.rig.parents[over]
        return over

    def over(self, joint: int) -> int:
        """The joint that the upper bone starts at."""
        over = self.bone_over(joint, joint)
        if over < 0 or self.gap(over, joint) < SAME_PLACE_CM:
            raise BridgeError(
                f"No bone comes to '{self.name(joint)}', so nothing bends there.",
                hint="Name the joint between the two bones: the shin for a knee, the forearm for "
                "an elbow, the hand for a wrist.",
            )
        return over

    def below(self, joint: int, start: int) -> list[int]:
        found = []
        for index, parent in enumerate(self.rig.parents):
            if parent != start or self.body.joints[index].rides:
                continue
            found += [index] if self.is_bone(joint, index) else self.below(joint, index)
        return found

    def refuse_ball(self, joint: int) -> None:
        for role, place in BALLS.items():
            for side in SIDES:
                if self.body.roles.get(f"{role}_{side}") == joint:
                    raise BridgeError(
                        f"'{self.name(joint)}' turns every way: its skin passes from one bone to "
                        "the other across no plane.",
                        hint=f"bmaya skin {self.subject.name} --fix {place}_{side} mends it. "
                        "--fold is for knees, elbows, wrists, ankles and fingers.",
                    )

    def bend(self, joint: int) -> Bend:
        self.refuse_ball(joint)
        over = self.over(joint)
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

    def read(self, joints: list[int]) -> list[Fold]:
        """The scene is posed for a moment, to see which helpers go along with which bone."""
        bends = [self.bend(joint) for joint in joints]
        poses = [Pose("fold", (), {bend.joint: bend.turn}) for bend in bends]
        subject = self.subject
        moved = []
        with _bend.staged(self.rig, self.body, poses, subject.cluster, subject.shape) as stage:
            still = stage.moves()
            for pose in poses:
                stage.take(pose)
                moved.append(stage.moves())
        return [self.fold(bend, still, moves) for bend, moves in zip(bends, moved, strict=True)]

    def fold(self, bend: Bend, still: np.ndarray, moved: np.ndarray) -> Fold:
        joint, over, end = bend.joint, bend.over, bend.end
        start, at = self.at[over], self.at[joint]
        keep = {
            over: self.going_along(moved, still),
            joint: self.going_along(moved, still @ moved[joint]),
        }
        groups = []
        for main, line in ((over, (start, at)), (joint, (at, end))):
            group = [
                index
                for index in self.subject.columns
                if index in keep[main]
                and (
                    index == main
                    or (not self.is_bone(joint, index) and beside(self.at[index], line))
                )
            ]
            group.sort(key=lambda i: (round(self.gap(i, joint), 1), i not in (over, joint)))
            groups.append([self.subject.columns.index(i) for i in self.free(joint, main, group)])

        limb = Limb(
            start,
            at,
            end,
            unit(end - at) @ (bend.turn - bend.turn.T) if bend.sided else None,
            [(start, at)],
            [(at, self.at[index]) for index in bend.after] or [(at, end)],
            self.others({over, joint}, joint),
        )
        return Fold(joint, limb, *groups, self.place_of(joint), self.facing(limb))

    def going_along(self, moved: np.ndarray, goal: np.ndarray) -> set[int]:
        off = moved - goal
        spots = np.concatenate([self.at, np.ones((len(self.at), 1))], axis=1)
        shifts = np.abs(np.einsum("ni,nik->nk", spots, off)).max(axis=1)
        turns = np.abs(off[:, :3, :3]).max(axis=(1, 2))
        return set(np.flatnonzero((turns < SAME_TURN) & (shifts < SAME_PLACE_CM)).tolist())

    def free(self, joint: int, main: int, group: list[int]) -> list[int]:
        """Those whose weights the scene does not lock."""
        if not group:
            raise BridgeError(
                f"The skin '{self.subject.cluster}' has no joint of the bone '{self.name(main)}', "
                f"so at '{self.name(joint)}' there is nothing to divide.",
                hint="Name a bend whose two bones both hold skin; "
                f"`bmaya skin {self.subject.name}` lists the joints that do.",
            )
        left = [index for index in group if not is_locked(self.rig.paths[index])]
        if not left:
            locked = ", ".join(self.name(index) for index in group)
            plug = f"{self.name(group[0])}.lockInfluenceWeights"
            raise BridgeError(
                f"The weights of {locked} are locked, and the bend at '{self.name(joint)}' "
                "takes from them.",
                hint=f"If they may change: bmaya exec \"cmds.setAttr('{plug}', 0)\"",
            )
        return left

    def others(self, starts: set[int], joint: int) -> list[Segment]:
        """The bones beside the limb: skin that is nearer to them is not of this bend."""
        return [
            (self.at[parent], self.at[index])
            for index, parent in enumerate(self.rig.parents)
            if parent >= 0
            and index != joint
            and parent not in starts
            and self.is_bone(joint, index)
            and self.bone_over(joint, index) not in starts
            and self.gap(index, parent) > SAME_PLACE_CM
        ]

    def place_of(self, joint: int) -> str:
        if joint in self.digits:
            return f"fingers_{self.digits[joint]}"
        for place, role in bendcheck.JOINT_OF.items():
            for side in SIDES:
                if self.body.roles.get(f"{role}_{side}") == joint:
                    return f"{place}_{side}"
        return ""

    def facing(self, limb: Limb) -> str:
        if limb.inward is None:
            return ""
        body = self.body
        left = np.cross(body.up, body.front)
        ways = {"front": body.front, "up": body.up, "left": left}
        ways |= {"back": -body.front, "down": -body.up, "right": -left}
        return max(ways, key=lambda way: float(ways[way] @ limb.toward))


def beside(spot: np.ndarray, line: Segment) -> bool:
    start, end = line
    long = float(np.linalg.norm(end - start))
    share = float((spot - start) @ (end - start)) / long**2
    off = np.linalg.norm(spot - start - min(max(share, 0.0), 1.0) * (end - start))
    return bool(off < BESIDE * long)


def is_locked(joint: str) -> bool:
    plug = f"{joint}.lockInfluenceWeights"
    return cmds.objExists(plug) and bool(cmds.getAttr(plug))
