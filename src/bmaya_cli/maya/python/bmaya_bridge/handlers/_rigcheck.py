"""What is wrong with a rig by the way it is connected, and what is left to do before it is handed
over, without moving it."""

from __future__ import annotations

from typing import Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge.handlers import _drivers
from bmaya_bridge.handlers._common import dag_path, display_name, few, listing, rnd_list
from bmaya_bridge.skeleton import pairs
from bmaya_bridge.skinweights import other_side

NAMES_SHOWN = 10
SIDES_SHOWN = 5
DRIVEN_KINDS = ("translate", "rotate", "scale", "poleVector", "twist")
IK = "ik"
STILL = 1e-4
CURVE_POINTS = 16
RAYS = ((0.37, 0.71, 0.6), (-0.53, 0.41, -0.74))
FAR = 1e6


class Driver(NamedTuple):
    """`names` are the nodes and plugs behind it, compared with those of the other side."""

    kind: str
    names: list[str]
    text: str


def drivers_of(node: str, chains: dict[str, str]) -> dict[str, Driver]:
    """What sets the channels of a joint or a handle; `chains` maps joints to their IK handles."""
    found = {}
    for kind in DRIVEN_KINDS:
        if kind == "rotate" and node in chains:
            found[kind] = Driver(IK, [chains[node]], f"the IK handle {chains[node]}")
            continue
        for plug in (f"{node}.{kind}", *(f"{node}.{kind}{axis}" for axis in "XYZ")):
            source = _drivers.describe(plug) if cmds.objExists(plug) else None
            if source and source["kind"] != "keys":
                behind = source.get("targets") or source.get("by") or source.get("from") or []
                names = [behind] if isinstance(behind, str) else list(behind)
                what = source.get("type") or source["kind"]
                found[kind] = Driver(what, names, _drivers.driver_of(node, kind))
                break
    return found


def alike(one: Driver | None, other: Driver | None) -> bool:
    if one is None or other is None:
        return one is other
    if one.kind != other.kind or len(one.names) != len(other.names):
        return False
    # Names without a side, like locator3, say nothing about which one it should be.
    sided = [name for name in one.names if other_side(name) != name]
    across = [name for name in other.names if other_side(name) != name]
    return sorted(other_side(name) for name in sided) == sorted(across)


def drives_text(found: dict[str, Driver], kinds: list[str]) -> str:
    grouped: dict[str, list[str]] = {}
    for kind in kinds:
        if kind in found:
            grouped.setdefault(found[kind].text, []).append(kind)
    said = [f"in {' and '.join(kinds)} by {text}" for text, kinds in grouped.items()]
    return ", ".join(said) or "by nothing"


def side_issues(nodes: list[str], controls: list[str], chains: dict[str, str]) -> list[str]:
    """Where left and right differ: in what drives the joints and the IK handles, then in what
    can be keyed on the controls."""
    issues = []
    path_of = {display_name(node): node for node in nodes}
    for left, right in pairs(list(path_of))[0]:
        one = drivers_of(path_of[left], chains)
        other = drivers_of(path_of[right], chains)
        kinds = [kind for kind in DRIVEN_KINDS if not alike(one.get(kind), other.get(kind))]
        if kinds:
            issues.append(
                f"{left} is driven {drives_text(one, kinds)}; {right} {drives_text(other, kinds)}"
            )

    path_of = {display_name(node): node for node in controls}
    for left, right in pairs(list(path_of))[0]:
        one, other = (
            set(cmds.listAttr(path_of[name], keyable=True, unlocked=True) or [])
            for name in (left, right)
        )
        for name, own, twin in ((left, one - other, right), (right, other - one, left)):
            if own:
                issues.append(f"{name} has {', '.join(sorted(own))} to key and {twin} has not")
    if len(issues) > SIDES_SHOWN:
        rest = [issue.split(" ", 1)[0] for issue in issues[SIDES_SHOWN:]]
        issues = [*issues[:SIDES_SHOWN], "left and right differ too at " + few(rest, NAMES_SHOWN)]
    return issues


def looped_ends(touched: set[str]) -> list[str]:
    """Ends of IK chains that a constraint moves: the handle turns the bones by where the end is,
    the constraint puts the end by where the bones are. Maya finds no cycle there and gives another
    pose each time. `touched` are the nodes that matter, all of them when it is empty."""
    found = []
    for handle in cmds.ls(type="ikHandle", long=True) or []:
        effector = cmds.ikHandle(handle, query=True, endEffector=True)
        ends = cmds.listConnections(effector + ".translateX", source=True, type="joint") or []
        for end in cmds.ls(ends[:1], long=True):
            chain = cmds.ls(cmds.ikHandle(handle, query=True, jointList=True) or [], long=True)
            if touched and touched.isdisjoint([handle, end, *chain]):
                continue
            driver = _drivers.describe(end + ".translateX")
            if not driver or driver["kind"] != "constraint":
                continue
            name = display_name(end)
            found.append(
                f"{name} is the end of the IK handle {display_name(handle)} and {driver['node']} "
                f"({driver['type']}) moves it as well: each waits for the other, so its pose "
                f"changes with every evaluation. Hold {name} with an orientConstraint"
            )
    return found


def controls_over(control: str, controls: set[str]) -> set[str]:
    """The controls that take this one along: over it, or driving a group over it."""
    found = set()
    path = control.rpartition("|")[0]
    while path:
        if path in controls:
            found.add(path)
        for kind in ("translate", "rotate"):
            source = _drivers.describe(f"{path}.{kind}X")
            if source and source["kind"] == "constraint":
                found.update(controls.intersection(cmds.ls(source["targets"], long=True)))
        path = path.rpartition("|")[0]
    return found


def top_controls(controls: list[str]) -> list[str]:
    """The controls that no other one takes along. A whole rig has one: the master."""
    known = set(controls)
    return [control for control in controls if not controls_over(control, known) - {control}]


def scaled(nodes: list[str]) -> list[dict[str, Any]]:
    found = []
    for node in nodes:
        scale = cmds.getAttr(node + ".scale")[0]
        if any(abs(value - 1.0) > STILL for value in scale):
            found.append({"name": display_name(node), "scale": rnd_list(scale)})
    return found


def dead_attributes(controls: list[str]) -> list[str]:
    """Attributes somebody added that lead nowhere."""
    found = []
    for control in controls:
        for attr in cmds.listAttr(control, userDefined=True, keyable=True, scalar=True) or []:
            plug = f"{control}.{attr}"
            if not cmds.listConnections(plug, source=False, destination=True):
                found.append(f"{display_name(control)}.{attr}")
    return found


def curve_points(control: str) -> list[om.MPoint]:
    points: list[om.MPoint] = []
    shapes = cmds.listRelatives(control, shapes=True, fullPath=True, type="nurbsCurve") or []
    for shape in shapes:
        # The points of the array are gone with the array, so each is copied.
        array = om.MFnNurbsCurve(dag_path(shape)).cvPositions(om.MSpace.kWorld)
        points += [om.MPoint(point) for point in array]
    return points[:: max(1, len(points) // CURVE_POINTS)]


def buried(controls: list[str], meshes: list[str]) -> list[str]:
    """Controls whose curve is inside a mesh all round: nobody can click them."""
    curves = {control: curve_points(control) for control in controls}
    found = []
    for mesh in meshes:
        shape = om.MFnMesh(dag_path(mesh))
        grid = shape.autoUniformGridParams()
        for control, points in curves.items():
            if not points or control in found:
                continue
            if all(is_inside(shape, om.MFloatPoint(point), grid) for point in points):
                found.append(control)
    return found


def is_inside(shape: om.MFnMesh, point: om.MFloatPoint, grid: om.MMeshIsectAccelParams) -> bool:
    """A ray from inside crosses the surface an odd number of times. Two ways are asked, for a
    mesh with holes."""
    for way in RAYS:
        hits = shape.allIntersections(
            point, om.MFloatVector(*way), om.MSpace.kWorld, FAR, False, accelParams=grid
        )
        if not hits or len(hits[0]) % 2 == 0:
            return False
    return True


def skinned_meshes(joints: list[str]) -> list[str]:
    known = set(joints)
    found = []
    for cluster in cmds.ls(type="skinCluster") or []:
        influences = cmds.ls(cmds.skinCluster(cluster, query=True, influence=True), long=True)
        if known.intersection(influences):
            shapes = cmds.skinCluster(cluster, query=True, geometry=True) or []
            found += cmds.ls(shapes, long=True, type="mesh")
    return found


def handover(
    controls: list[str], nodes: list[str], joints: list[str], unposed: list[str]
) -> dict[str, Any]:
    """What is left to do before an animator gets the rig; each field only when there is some.
    `unposed` are the controls without keys that do not stand at zero."""
    found: dict[str, Any] = {}
    tops = top_controls(controls)
    if len(tops) == 1:
        found["master"] = display_name(tops[0])
    elif tops:
        found["no_master"] = listing([display_name(control) for control in tops], NAMES_SHOWN)
    if unposed:
        found["not_at_zero"] = listing(unposed, NAMES_SHOWN)
    stray = scaled(nodes)
    if stray:
        found["scaled"] = listing(stray, NAMES_SHOWN)
    unlocked = {}
    for attr in ("scale", "visibility"):
        plugs = ("scaleX", "scaleY", "scaleZ") if attr == "scale" else (attr,)
        free = [
            control
            for control in controls
            if any(cmds.getAttr(f"{control}.{plug}", keyable=True) for plug in plugs)
            and not all(cmds.getAttr(f"{control}.{plug}", lock=True) for plug in plugs)
        ]
        if free:
            unlocked[attr] = len(free)
    if unlocked:
        found["unlocked"] = {**unlocked, "controls": len(controls)}
    dead = dead_attributes(controls)
    if dead:
        found["dead_attributes"] = listing(dead, NAMES_SHOWN)
    inside = [display_name(control) for control in buried(controls, skinned_meshes(joints))]
    if inside:
        found["inside_the_mesh"] = listing(inside, NAMES_SHOWN)
    return found
