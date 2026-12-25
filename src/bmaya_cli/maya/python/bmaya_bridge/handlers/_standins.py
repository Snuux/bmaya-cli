"""Doubles of joints that are not in a skin: rigs often skin a helper that stands in the
shoulder and follows it, not the shoulder itself. Which helper follows, and where the joint
stood when the skin was made.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Iterator

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge.handlers.bones import carried_along, joint_parent, world_matrix

TURN = 45.0


@contextlib.contextmanager
def free_to_turn(joint: str) -> Iterator[list[om.MPlug]]:
    """The joint's rotateX, Y and Z without keys, controls, IK and locks, all of it back after
    the `with`. Through the API, so nothing gets into the undo queue or becomes a key."""
    node = om.MSelectionList().add(joint).getDependNode(0)
    rotate = om.MFnDependencyNode(node).findPlug("rotate", False)
    axes = [rotate.child(axis) for axis in range(3)]
    plugs = [rotate, *axes]
    locked = [plug for plug in plugs if plug.isLocked]
    solving = cmds.ikSystem(query=True, solve=True)
    links = om.MDGModifier()
    try:
        cmds.ikSystem(edit=True, solve=False)
        for plug in locked:
            plug.isLocked = False
        for plug in plugs:
            if plug.isDestination:
                links.disconnect(plug.source(), plug)
        links.doIt()
        yield axes
    finally:
        links.undoIt()
        for plug in locked:
            plug.isLocked = True
        cmds.ikSystem(edit=True, solve=solving)


def closest_follower(joint: str, doubles: list[str]) -> str:
    """The double that turns most like the joint when the joint is turned."""
    if len(doubles) == 1:
        return doubles[0]
    nodes = [joint, *doubles]
    off = np.zeros(len(doubles))
    with free_to_turn(joint) as axes:
        back = [world_matrix(node).inverse() for node in nodes]
        for axis in axes:
            turn = om.MDGModifier()
            turn.newPlugValueMAngle(axis, om.MAngle(axis.asDouble() + math.radians(TURN)))
            turn.doIt()
            moves = np.array(
                [list(was * world_matrix(node)) for was, node in zip(back, nodes, strict=True)]
            )
            turn.undoIt()
            off += np.linalg.norm(moves[1:] - moves[0], axis=1)
    return doubles[int(np.argmin(off.round(3)))]


def rest_matrices(
    joints: list[str], own: dict[str, om.MMatrix], doubles: dict[str, str]
) -> dict[str, om.MMatrix]:
    """World matrices of the joints when the skin was made. `own` holds those the skin knows;
    a joint with a double moves with it, a top joint with the first one below it."""
    known = dict(own)
    for joint in joints:
        guide = doubles.get(joint, "")
        if joint not in own and not guide and joint_parent(joint) not in joints:
            below = [other for other in own if other.startswith(joint + "|")]
            guide = min(below, key=lambda path: (path.count("|"), path), default="")
        if guide in own:
            known[joint] = world_matrix(joint) * world_matrix(guide).inverse() * own[guide]
    return carried_along(joints, known)
