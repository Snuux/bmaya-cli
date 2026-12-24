from __future__ import annotations

import math
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import skeleton
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    cm_per_unit,
    dag_path,
    display_name,
    listing,
    rnd,
    text_param,
)
from bmaya_bridge.handlers._skin import (
    AXES,
    bind_pose,
    new_bind_pose,
    skin_fn,
)
from bmaya_bridge.handlers.bones import (
    NAMES_SHOWN,
    ZERO,
    axes_of,
    bind_matrices,
    bind_pre_matrices,
    blocked,
    in_scene_unit,
    joint_children_of,
    joint_parent,
    joints_below,
    pick_joints,
    point_of,
    world_matrix,
)

ORIENT_ATTRS = ("translate", "rotate", "rotateAxis", "jointOrient")


ORIENT_HINT = (
    "--orient world gives every joint the world's axes; keep leaves the axes and moves the "
    "rest pose out of rotate into jointOrient. Otherwise name the axis that points "
    "at the child and the one that points toward --up: xy (+x at the child, +y up), yz, "
    "or with a minus written after an = sign: --orient=-zy. --up takes x, y or z, or "
    "--up=-y (default y)."
)


class Orient(NamedTuple):
    """`world`, or which of the joint's axes points at its child and which toward `up`."""

    world: bool
    aim: int
    aim_sign: float
    side: int
    side_sign: float
    up: skeleton.Vec
    keep: bool = False


def signed_axis(text: str) -> tuple[int, float, str]:
    sign = -1.0 if text.startswith("-") else 1.0
    letter = text.lstrip("+-")[:1]
    if not letter or letter not in AXES:
        return -1, sign, text
    return AXES.index(letter), sign, text[len(text) - len(text.lstrip("+-")) + 1 :]


def parse_orient(raw: str, up_raw: str) -> Orient:
    text = raw.strip().lower().replace(" ", "")
    up_text = (up_raw or "+y").strip().lower()
    up_axis, up_sign, rest = signed_axis(up_text)
    if up_axis < 0 or rest:
        raise BridgeError(f"Bad --up '{up_raw}'.", hint=ORIENT_HINT)
    up = [0.0, 0.0, 0.0]
    up[up_axis] = up_sign
    if text == "world":
        return Orient(True, 0, 1.0, 1, 1.0, (up[0], up[1], up[2]))
    if text == "keep":
        return Orient(False, 0, 1.0, 1, 1.0, (up[0], up[1], up[2]), keep=True)
    aim, aim_sign, rest = signed_axis(text)
    side, side_sign, rest = signed_axis(rest)
    if aim < 0 or side < 0 or aim == side or rest not in ("", AXES[3 - aim - side]):
        raise BridgeError(f"Bad --orient '{raw}'.", hint=ORIENT_HINT)
    return Orient(False, aim, aim_sign, side, side_sign, (up[0], up[1], up[2]))


def normalized(vector: skeleton.Vec) -> skeleton.Vec:
    size = skeleton.length(vector) or 1.0
    return (vector[0] / size, vector[1] / size, vector[2] / size)


def cross(a: skeleton.Vec, b: skeleton.Vec) -> skeleton.Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def aimed_axes(direction: skeleton.Vec, orient: Orient) -> skeleton.Axes:
    """Axes with `orient.aim` along `direction` and `orient.side` as near `orient.up` as it goes."""
    first = normalized(direction)
    first = (first[0] * orient.aim_sign, first[1] * orient.aim_sign, first[2] * orient.aim_sign)
    along = skeleton.dot(orient.up, first)
    flat = skeleton.sub(orient.up, (first[0] * along, first[1] * along, first[2] * along))
    if skeleton.length(flat) < 1e-6:
        spare = (orient.up[1], orient.up[2], orient.up[0])
        along = skeleton.dot(spare, first)
        flat = skeleton.sub(spare, (first[0] * along, first[1] * along, first[2] * along))
    unit = normalized(flat)
    sign = orient.side_sign
    second = (unit[0] * sign, unit[1] * sign, unit[2] * sign)
    axes: list[skeleton.Vec] = [(0.0, 0.0, 0.0)] * 3
    axes[orient.aim] = first
    axes[orient.side] = second
    third = 3 - orient.aim - orient.side
    if (orient.side - orient.aim) % 3 == 1:
        axes[third] = cross(first, second)
    else:
        axes[third] = cross(second, first)
    return (axes[0], axes[1], axes[2])


def aim_child(joint: str, at: skeleton.Vec, old: dict[str, om.MMatrix]) -> str:
    """The first child joint that stood away from the joint, as Maya's orientJoint takes it."""
    for child in joint_children_of(joint):
        if child in old and skeleton.length(skeleton.sub(point_of(old[child]), at)) > ZERO:
            return child
    return ""


def axes_matrix(axes: skeleton.Axes, at: skeleton.Vec) -> om.MMatrix:
    return om.MMatrix([*axes[0], 0.0, *axes[1], 0.0, *axes[2], 0.0, *at, 1.0])


def keyed_turns(joints: list[str]) -> list[str]:
    found = []
    for joint in joints:
        for attr in ("rotate", "jointOrient", "rotateAxis"):
            plugs = [attr] + [attr + axis for axis in "XYZ"]
            if any(
                cmds.listConnections(f"{joint}.{plug}", source=True, destination=False)
                for plug in plugs
            ):
                found.append(display_name(joint))
                break
    return found


def skinned_points(clusters: list[str]) -> dict[str, list[om.MPoint]]:
    out = {}
    for cluster in clusters:
        for shape in cmds.ls(cmds.skinCluster(cluster, query=True, geometry=True) or [], long=True):
            if cmds.nodeType(shape) == "mesh":
                points = om.MFnMesh(dag_path(shape)).getPoints()
                out[shape] = [om.MPoint(point) for point in points]
    return out


def orient_joints(params: dict[str, Any]) -> dict[str, Any]:
    orient = parse_orient(text_param(params, "orient"), text_param(params, "up"))
    picked, source = pick_joints(text_param(params, "names"))
    joints = sorted({below for joint in picked for below in joints_below(joint)})
    held = keyed_turns(joints)
    if held:
        raise BridgeError(
            f"{len(held)} joints have keys or inputs on their rotations: "
            + skeleton.some(held)
            + ". New axes would change what those keys mean.",
            hint="Orient a skeleton before animating it, or cut its rotation keys first.",
        )
    for joint in joints:
        why = blocked(joint, ORIENT_ATTRS)
        if why:
            raise BridgeError(
                f"'{display_name(joint)}' cannot take new axes: {why}.",
                hint="Unlock it or remove what drives it, then orient again.",
            )
    _, clusters = bind_matrices(joints)
    at_bind_before = [cluster for cluster in clusters if not bind_pose(cluster)]
    before_points = skinned_points(clusters)
    old = {joint: world_matrix(joint) for joint in joints}
    others: dict[str, dict[str, om.MMatrix]] = {}
    for joint in joints:
        children = cmds.listRelatives(joint, children=True, type="transform", fullPath=True)
        for child in children or []:
            if cmds.nodeType(child) == "transform":
                others.setdefault(joint, {})[child] = world_matrix(child)
    new_axes: dict[str, skeleton.Axes] = {}
    aimed = []
    for joint in sorted(joints):
        at = point_of(old[joint])
        parent = (cmds.listRelatives(joint, parent=True, fullPath=True) or [""])[0]
        if orient.world:
            axes: skeleton.Axes = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        elif orient.keep:
            axes = axes_of(old[joint])
        else:
            child = aim_child(joint, at, old)
            if child:
                axes = aimed_axes(skeleton.sub(point_of(old[child]), at), orient)
                if len(joint_children_of(joint)) > 1:
                    aimed.append({"name": display_name(joint), "at": display_name(child)})
            elif joint_parent(joint) in new_axes:
                axes = new_axes[joint_parent(joint)]
            else:
                axes = axes_of(old[joint])
        new_axes[joint] = axes
        target = axes_matrix(axes, at)
        parent_now = world_matrix(parent) if parent else om.MMatrix()
        local = om.MTransformationMatrix(target * parent_now.inverse())
        turn = local.rotation()
        cmds.setAttr(joint + ".rotate", 0.0, 0.0, 0.0)
        cmds.setAttr(joint + ".rotateAxis", 0.0, 0.0, 0.0)
        cmds.setAttr(
            joint + ".jointOrient",
            math.degrees(turn.x),
            math.degrees(turn.y),
            math.degrees(turn.z),
        )
        cmds.xform(joint, worldSpace=True, translation=in_scene_unit(at))
        for child, matrix in others.get(joint, {}).items():
            cmds.xform(child, worldSpace=True, matrix=list(matrix))
    for cluster in clusters:
        for full, index, pre in bind_pre_matrices(cluster):
            if full not in old:
                continue
            fixed = pre * old[full] * world_matrix(full).inverse()
            cmds.setAttr(f"{cluster}.bindPreMatrix[{index}]", list(fixed), type="matrix")
    for cluster in at_bind_before:
        new_bind_pose(
            cluster, [path.fullPathName() for path in skin_fn(cluster).influenceObjects()]
        )
    worst = 0.0
    for shape, points in skinned_points(clusters).items():
        for index, point in enumerate(points):
            worst = max(worst, point.distanceTo(before_points[shape][index]))
    turned = [
        display_name(joint)
        for joint in joints
        if skeleton.angle_between(axes_of(old[joint]), axes_of(world_matrix(joint)))
        > skeleton.TURN_TOLERANCE
    ]
    result: dict[str, Any] = {
        "source": source,
        "orient": "world"
        if orient.world
        else "keep"
        if orient.keep
        else text_param(params, "orient"),
        "joints": len(joints),
        "turned": listing(turned, NAMES_SHOWN),
    }
    if aimed:
        result["aimed"] = listing(aimed, NAMES_SHOWN)
    if clusters:
        result["skins"] = len(clusters)
        result["mesh_moved"] = rnd(worst / cm_per_unit())
        posed = len(clusters) - len(at_bind_before)
        if posed:
            result["note"] = (
                f"{posed} skins were away from their bind pose: their bind pose nodes keep the "
                "old axes, so Maya's Go to Bind Pose is off for them; `bmaya bones ROOT --bind` "
                "still works"
            )
    result["next"] = "`bmaya bones ROOT --axes` shows the new axes, `bmaya undo` takes them back"
    return result
