"""The joints of `bmaya skin MESH --fold`: which bones meet there, what else goes along with
each of them, and which way the limb folds. Everything stands in the world the mesh was bound in.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import bendcheck, skinweights
from bmaya_bridge.bendjoints import Bend, Bones
from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.bodyroles import SIDES
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.foldwidth import Limb
from bmaya_bridge.handlers import _bend
from bmaya_bridge.handlers._common import few, split_names
from bmaya_bridge.handlers._fixzone import Subject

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


class Folds(Bones):
    def __init__(self, subject: Subject, given_roles: str) -> None:
        super().__init__(_bend.find_body(subject.rig, given_roles))
        self.subject = subject
        self.rig = subject.rig

    def name(self, index: int) -> str:
        return self.body.joints[index].name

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
        found = super().bend(joint)
        if found is None:
            raise BridgeError(
                f"No bone comes to '{self.name(joint)}', so nothing bends there.",
                hint="Name the joint between the two bones: the shin for a knee, the forearm for "
                "an elbow, the hand for a wrist.",
            )
        return found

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
        joint, over = bend.joint, bend.over
        keep = {
            over: self.going_along(moved, still),
            joint: self.going_along(moved, still @ moved[joint]),
        }
        groups = []
        for main in (over, joint):
            held = keep[main].intersection(self.subject.columns)
            group = self.free(joint, main, [i for i in self.along(bend, main) if i in held])
            groups.append([self.subject.columns.index(index) for index in group])

        limb = self.limb(bend)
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


def is_locked(joint: str) -> bool:
    plug = f"{joint}.lockInfluenceWeights"
    return cmds.objExists(plug) and bool(cmds.getAttr(plug))
