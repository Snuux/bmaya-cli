"""Helper joints in the scene: made, driven by nodes that every Maya has, found again, taken out.

A joint is driven from the world matrices of the skeleton, so it follows controls, IK and keys
alike. The node that turns it carries `MARK`: that is how a joint made here is known later.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bodyposes, helperjoints, ridden
from bmaya_bridge.bodyroles import Body
from bmaya_bridge.handlers import _bend
from bmaya_bridge.handlers._common import short_name, undo_off
from bmaya_bridge.helperjoints import Helper

MARK = "bmayaHelper"
BONES = ("bmayaOver", "bmayaUnder")
NODES = ("decomposeMatrix", "composeMatrix", "blendMatrix", "multMatrix")
AXES = "XYZ"
RADIUS = 0.5


class Made(NamedTuple):
    """A helper joint of ours and what it is: see `helperjoints.Helper.place`."""

    joint: str
    place: str
    bones: tuple[str, str]


def read(joint: str) -> Made | None:
    drivers = cmds.listConnections(joint + ".rotate", source=True, destination=False) or []
    for node in drivers:
        if not cmds.attributeQuery(MARK, node=node, exists=True):
            continue
        bones = [cmds.listConnections(f"{node}.{attr}", source=True) or [] for attr in BONES]
        if all(bones):
            over, under = (cmds.ls(found[0], long=True)[0] for found in bones)
            return Made(joint, cmds.getAttr(f"{node}.{MARK}"), (over, under))
    return None


def standing(helper: Helper, paths: Sequence[str]) -> str:
    """The joint made for this place before, whichever mesh it was made for."""
    kids = cmds.listRelatives(paths[helper.parent], children=True, type="joint", fullPath=True)
    for kid in kids or []:
        made = read(kid)
        if made and made.place == helper.place and made.bones[1] == paths[helper.bones[1]]:
            return kid
    return ""


def brought_along(rig: _bend.Rig, body: Body) -> list[Helper]:
    """The joints of the rig itself that do what helpers made here do. The scene is posed for a
    moment to see it."""
    own = [index for index, path in enumerate(rig.paths) if read(path)]
    if len(own) == len(rig.riders):
        return []
    turned = ridden.leaders(body)
    poses = [
        bodyposes.Pose("", (), dict.fromkeys(turned, bodyposes.turned(axis, ridden.TRIED)))
        for axis in np.eye(3)
    ]
    trials = []
    with undo_off(), _bend.staged(rig, body, poses) as stage:
        for pose in poses:
            stage.take(pose)
            trials.append(stage.moves())
    return ridden.known(body, trials, own)


def turned_only(matrix: om.MMatrix) -> om.MMatrix:
    """The matrix without its scale."""
    parts = om.MTransformationMatrix(matrix)
    out = om.MTransformationMatrix()
    out.setRotation(parts.rotation(asQuaternion=True))
    out.setTranslation(parts.translation(om.MSpace.kWorld), om.MSpace.kWorld)
    return out.asMatrix()


def axes_of(matrix: om.MMatrix) -> np.ndarray:
    return np.array(list(turned_only(matrix))).reshape(4, 4)[:3, :3]


def placed(axes: np.ndarray, at: np.ndarray) -> om.MMatrix:
    whole = np.eye(4)
    whole[:3, :3] = axes
    whole[3, :3] = at
    return om.MMatrix(whole.ravel().tolist())


def make(
    helper: Helper, paths: Sequence[str], rest: Sequence[om.MMatrix]
) -> tuple[str, om.MMatrix]:
    """Makes the joint and what drives it; returns it with its world matrix at the bind pose.
    `rest` holds the world matrices of the joints there: the skeleton may stand in any pose."""
    parent, end = paths[helper.parent], paths[helper.end]
    local, axis = own_axes(helper, rest)

    joint = cmds.createNode("joint", name=helper.name, parent=parent, skipSelect=True)
    joint = cmds.ls(joint, long=True)[0]
    cmds.setAttr(joint + ".radius", RADIUS * cmds.getAttr(end + ".radius"))
    angles = om.MTransformationMatrix(local).rotation()
    cmds.setAttr(
        joint + ".jointOrient", *(om.MAngle(a).asUnits(om.MAngle.uiUnit()) for a in angles)
    )
    compensates = cmds.getAttr(end + ".segmentScaleCompensate")
    cmds.setAttr(joint + ".segmentScaleCompensate", compensates)
    cmds.connectAttr(parent + ".scale", joint + ".inverseScale")

    net = _Net(short_name(joint).rpartition(":")[2])
    stand = net.product("place", f"{end}.worldMatrix[0]", f"{parent}.worldInverseMatrix[0]")
    if helper.station < 1.0:
        stand = net.shared("station", stand, helper.station)
    cmds.connectAttr(net.parts("at", stand) + ".outputTranslate", joint + ".translate")

    turning = net.product("turning", *turning_of(helper, paths, rest, local))
    if helper.axis is not None:
        turning = net.roll(turning, AXES[axis])
    out = net.parts("turned", net.shared("share", turning, abs(helper.share)))
    cmds.connectAttr(out + ".outputRotate", joint + ".rotate")
    mark(out, helper, paths)
    return joint, rest_of(joint, helper, paths, rest)


def own_axes(helper: Helper, rest: Sequence[om.MMatrix]) -> tuple[om.MMatrix, int]:
    """Where the joint stands under its parent in the bind pose, and which of its axes a roll is
    about."""
    if helper.axis is None:
        axes, axis = axes_of(rest[helper.leader]), 0
    else:
        axes, axis = helperjoints.frame_along(axes_of(rest[helper.parent]), helper.axis)
    return turned_only(placed(axes, helper.at) * rest[helper.parent].inverse()), axis


def rest_of(
    joint: str, helper: Helper, paths: Sequence[str], rest: Sequence[om.MMatrix]
) -> om.MMatrix:
    """The world matrix of the joint at the bind pose."""
    local, _ = own_axes(helper, rest)
    shrunk = np.eye(3)
    if cmds.getAttr(joint + ".segmentScaleCompensate"):
        shrunk /= np.array(cmds.getAttr(paths[helper.parent] + ".scale")[0])
    spot = np.array(list(local)).reshape(4, 4)[3, :3]
    return placed(axes_of(local) @ shrunk, spot) * rest[helper.parent]


def turning_of(
    helper: Helper, paths: Sequence[str], rest: Sequence[om.MMatrix], local: om.MMatrix
) -> list[str | om.MMatrix]:
    """Factors of how far the leader is from its bind pose, seen from the helper's own axes."""
    leader, base = paths[helper.leader], paths[helper.base]
    known = turned_only(rest[helper.leader] * rest[helper.base].inverse())
    if helper.axis is not None and helper.leader == helper.parent:
        # The joint rides on the bone that rolls, so it needs the roll the other way.
        ends = [f"{base}.worldMatrix[0]", f"{leader}.worldInverseMatrix[0]"]
        return [local * known, *ends, local.inverse()]
    ends = [f"{leader}.worldMatrix[0]", f"{base}.worldInverseMatrix[0]"]
    return [local * known.inverse(), *ends, local.inverse()]


def mark(node: str, helper: Helper, paths: Sequence[str]) -> None:
    cmds.addAttr(node, longName=MARK, dataType="string")
    cmds.setAttr(f"{node}.{MARK}", helper.place, type="string")
    for attr, bone in zip(BONES, helper.bones, strict=True):
        cmds.addAttr(node, longName=attr, attributeType="message")
        cmds.connectAttr(paths[bone] + ".message", f"{node}.{attr}")


class _Net:
    def __init__(self, joint: str) -> None:
        self.joint = joint

    def node(self, kind: str, what: str) -> str:
        return cmds.createNode(kind, name=f"{self.joint}_{what}", skipSelect=True)

    def product(self, what: str, *factors: str | om.MMatrix) -> str:
        node = self.node("multMatrix", what)
        for index, factor in enumerate(factors):
            plug = f"{node}.matrixIn[{index}]"
            if isinstance(factor, str):
                cmds.connectAttr(factor, plug)
            else:
                cmds.setAttr(plug, list(factor), type="matrix")
        return node + ".matrixSum"

    def shared(self, what: str, matrix: str, share: float) -> str:
        """That much of the way from standing still to the matrix, the turn by the short way."""
        node = self.node("blendMatrix", what)
        cmds.connectAttr(matrix, node + ".target[0].targetMatrix")
        cmds.setAttr(node + ".target[0].weight", share)
        return node + ".outputMatrix"

    def parts(self, what: str, matrix: str) -> str:
        node = self.node("decomposeMatrix", what)
        cmds.connectAttr(matrix, node + ".inputMatrix")
        return node

    def roll(self, matrix: str, axis: str) -> str:
        """The part of a turn about one axis: its quaternion without the other two."""
        turn = self.parts("quat", matrix)
        node = self.node("composeMatrix", "roll")
        cmds.setAttr(node + ".useEulerRotation", False)
        for part in (axis, "W"):
            cmds.connectAttr(f"{turn}.outputQuat{part}", f"{node}.inputQuat{part}")
        return node + ".outputMatrix"


def drivers_of(joint: str) -> list[str]:
    """The nodes made for this joint alone."""
    found: list[str] = []
    waiting = [joint]
    while waiting:
        node = waiting.pop()
        for kind in NODES:
            sources = cmds.listConnections(node, source=True, destination=False, type=kind) or []
            fresh = [source for source in dict.fromkeys(sources) if source not in found]
            found += fresh
            waiting += fresh
    return found


def used_by(joint: str) -> list[str]:
    plug = joint + ".worldMatrix"
    return cmds.listConnections(plug, source=False, destination=True, type="skinCluster") or []


def delete(joint: str) -> None:
    nodes = drivers_of(joint)
    cmds.delete(joint)
    left = [node for node in nodes if cmds.objExists(node)]
    if left:
        cmds.delete(left)
