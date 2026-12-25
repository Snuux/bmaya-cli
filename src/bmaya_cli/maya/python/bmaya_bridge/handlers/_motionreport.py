"""The motion report of a clip: the skeleton under the checked nodes, its rest pose, the file."""

from __future__ import annotations

import csv
import json
import math
import os
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import gait, motionreport
from bmaya_bridge.handlers._common import listing, rnd, unit_per_cm, written
from bmaya_bridge.handlers._sampling import pose_of
from bmaya_bridge.handlers.bones import bind_matrices, joints_below, world_matrix
from bmaya_bridge.jointmotion import (
    Node,
    Place,
    built_rest,
    default_joints,
    joint_angles,
    limb,
    read_rig,
    stands,
)
from bmaya_bridge.motioncheck import Setup, Track, Vec, reference_size
from bmaya_bridge.motionreport import Report
from bmaya_bridge.skeleton import length

SKELETON_LIMIT = 1000
JOINT_LIMIT = 20
BIND = "bind"
ZERO = "zero"
BUILT = "built"


class Group(NamedTuple):
    """One skeleton with the contacts that hang in it, or one loose node with its parent. `rest`
    holds the world matrix of each node at the rest pose, `source` says where that pose comes
    from."""

    parents: dict[str, str]
    rest: dict[str, om.MMatrix]
    source: str
    loose: bool


class Body(NamedTuple):
    """A skeleton or a loose node over the clip with its rest pose, the nodes measured in it and
    those that touch the ground."""

    nodes: dict[str, Node]
    rest: dict[str, Place]
    measured: list[str]
    contacts: list[str]


class Measured(NamedTuple):
    """`report` still lacks its issues; `picked` holds the paths of the joints it has the angles
    of, `slides` the issues of the contacts. `belt` is how the ground itself moves per frame,
    in cm."""

    report: Report
    picked: list[str]
    belt: Vec
    slides: list[dict[str, Any]]
    bodies: list[Body]


def dag_parent(node: str) -> str:
    return (cmds.listRelatives(node, parent=True, fullPath=True) or [""])[0]


def is_joint(node: str) -> bool:
    return cmds.nodeType(node) == "joint"


def top_joint(node: str) -> str:
    """The highest joint at or above the node, past plain transforms in between; "" for none."""
    top = ""
    while node:
        if is_joint(node):
            top = node
        node = dag_parent(node)
    return top


def turned_by_something(node: str) -> bool:
    plugs = [f"{node}.{attr}" for attr in ("rotate", "rotateX", "rotateY", "rotateZ")]
    return any(cmds.listConnections(plug, source=True, destination=False) for plug in plugs)


def unturned(node: str) -> om.MMatrix:
    """The node's own matrix with its rotate values at zero. A plain transform that nothing
    turns is an offset, so it keeps them."""
    own = om.MMatrix(cmds.getAttr(node + ".matrix"))
    attrs = ["rotateAxis"]
    if is_joint(node):
        attrs.append("jointOrient")
    elif not turned_by_something(node):
        return own
    turn = om.MQuaternion()
    for attr in attrs:
        angles = [math.radians(value) for value in cmds.getAttr(f"{node}.{attr}")[0]]
        turn = turn * om.MEulerRotation(*angles).asQuaternion()
    matrix = om.MTransformationMatrix(own)
    matrix.setRotation(turn)
    return matrix.asMatrix()


def bound_pose(joints: list[str]) -> dict[str, om.MMatrix]:
    """Where the joints stood when their skin was bound: by the skin, and by its bind pose node
    for the joints that carry no weights."""
    bound, _ = bind_matrices(joints)
    if not bound:
        return {}
    wanted = set(joints)
    for pose in cmds.dagPose(next(iter(bound)), query=True, bindPose=True) or []:
        for index in cmds.getAttr(pose + ".members", multiIndices=True) or []:
            member = cmds.listConnections(f"{pose}.members[{index}]", destination=False) or []
            path = (cmds.ls(member, long=True) or [""])[0]
            if path in wanted and path not in bound:
                bound[path] = om.MMatrix(cmds.getAttr(f"{pose}.worldMatrix[{index}]"))
    return bound


def skeleton_group(top: str, others: list[str]) -> Group:
    """The skeleton under its top joint, with other nodes that hang in it."""
    joints = joints_below(top)
    members = sorted({*joints, *others}, key=lambda path: (path.count("|"), path))
    parents: dict[str, str] = {}
    own: dict[str, om.MMatrix] = {}
    for member in members:
        matrix = unturned(member)
        above = dag_parent(member)
        while above and above not in parents:
            matrix = matrix * om.MMatrix(cmds.getAttr(above + ".matrix"))
            above = dag_parent(above)
        parents[member] = above
        own[member] = matrix

    rest = bound_pose(joints)
    source = BIND if rest else ZERO
    for member in reversed(members):
        parent = parents[member]
        if member in rest and parent and parent not in rest:
            rest[parent] = own[member].inverse() * rest[member]
    for member in members:
        if member not in rest:
            parent = parents[member]
            rest[member] = own[member] * rest[parent] if parent else own[member]
    return Group(parents, rest, source, False)


def loose_group(node: str) -> Group:
    parent = dag_parent(node)
    if not parent:
        return Group({node: ""}, {node: unturned(node)}, ZERO, True)
    above = world_matrix(parent)
    rest = {parent: above, node: unturned(node) * above}
    return Group({parent: "", node: parent}, rest, ZERO, True)


def groups_of(contacts: list[str], asked: list[str], more: list[str]) -> list[Group]:
    """The skeletons and the loose nodes behind the nodes; those behind `more` while they fit.

    Of the nodes that are not joints only a contact joins the skeleton it hangs in: a leg must
    not depend on what else was named."""
    skeletons: dict[str, list[str]] = {}
    loose = []
    for node in dict.fromkeys(contacts + asked + more):
        top = top_joint(node)
        if top and (is_joint(node) or node in contacts):
            skeletons.setdefault(top, []).append(node)
        else:
            loose.append(node)

    groups = []
    total = 0
    wanted = {*contacts, *asked}
    for top, nodes in skeletons.items():
        group = skeleton_group(top, nodes)
        total += len(group.parents)
        if total <= SKELETON_LIMIT or wanted.intersection(nodes):
            groups.append(group)
    for node in loose:
        groups.append(loose_group(node))
    return groups


def body_size(groups: list[Group], tracks: dict[str, Track], contacts: list[str]) -> float:
    """cm: the largest skeleton a contact belongs to, whatever nodes were named; 0 for none."""
    sizes = [
        reference_size([tracks[path].positions[0] for path in group.parents if is_joint(path)])
        for group in groups
        if group.parents.keys() & set(contacts)
    ]
    return max(sizes, default=0.0)


def measure(
    clip: str,
    groups: list[Group],
    tracks: dict[str, Track],
    asked: list[str],
    contacts: list[str],
    candidates: list[str],
    setup: Setup,
    loop: bool,
) -> Measured:
    skeleton: dict[str, Node] = {}
    legged: dict[str, Node] = {}
    rest: dict[str, Place] = {}
    sources = []
    parts = []
    for group in groups:
        nodes = {
            path: Node(path, tracks[path].name, parent, *tracks[path][2:])
            for path, parent in group.parents.items()
        }
        places = {path: Place(*pose_of(matrix)) for path, matrix in group.rest.items()}
        standing = [path for path in contacts if path in nodes]
        source = group.source
        if source == ZERO and len(nodes) > 2 and not stands(places, nodes, setup.up):
            places = built_rest(nodes, standing, setup)
            source = BUILT
        parts.append((nodes, places, standing))
        sources.append(source)
        for path in nodes:
            if path not in skeleton:
                skeleton[path] = nodes[path]
                rest[path] = places[path]
                # The parent of a loose node is no leg of it.
                legged[path] = nodes[path]._replace(parent="") if group.loose else nodes[path]

    picked = asked
    if not picked:
        rig = read_rig(legged, rest, setup.up, contacts)
        legs = [path for path in contacts if len(limb(rig, path)) > 1]
        known = [path for path in candidates if path in skeleton]
        picked = default_joints(skeleton, rig, legs, known)

    joints = []
    bodies = []
    counted_from: list[str] = []
    for (nodes, places, standing), source in zip(parts, sources, strict=True):
        here = [path for path in picked if path in nodes and skeleton[path] is nodes[path]]
        if not here:
            continue
        joints += joint_angles(nodes, places, here, standing, setup, loop)
        bodies.append(Body(nodes, places, here, standing))
        if source not in counted_from:
            counted_from.append(source)
    ground = gait.measure(legged, rest, contacts, setup, loop)

    scene = cmds.file(query=True, sceneName=True, shortName=True)
    unit = cmds.currentUnit(query=True, linear=True)
    up = "z" if setup.up == 2 else "y"
    report = Report(
        scene,
        clip,
        unit,
        up,
        setup.fps,
        setup.frames,
        loop,
        ", ".join(counted_from) or ZERO,
        joints,
        ground.contacts,
        ground.cycle,
        [],
    )
    return Measured(motionreport.settled(report), picked, ground.belt, ground.slides, bodies)


def summary(measured: Measured) -> dict[str, Any]:
    """What the reply says of the report: `joints`, `contacts` by name, `cycle`; each only when
    there is something to say."""
    report = measured.report
    digits = motionreport.entry_digits(report.unit)
    out: dict[str, Any] = {}
    if report.joints:
        entries = [motionreport.joint_entry(joint, report.frames) for joint in report.joints]
        out["joints"] = {**listing(entries, JOINT_LIMIT), "rest": report.rest}
    if report.contacts:
        out["contacts"] = {
            contact.name: {
                "lowest": rnd(min(contact.height), digits),
                **motionreport.contact_entry(contact, report.unit),
            }
            for contact in report.contacts
        }
        speed = length(measured.belt) * unit_per_cm() * report.fps
        out["contacts"]["treadmill_speed"] = rnd(speed, digits)
    if report.cycle:
        out["cycle"] = motionreport.cycle_entry(report.cycle, bool(report.contacts), report.unit)
    return out


def save(report: Report, path: str) -> dict[str, Any]:
    with written(path) as handle:
        if path.lower().endswith(".csv"):
            csv.writer(handle, lineterminator="\n").writerows(motionreport.table(report))
        else:
            json.dump(motionreport.to_dict(report), handle, separators=(",", ":"))
    return {"path": path, "size": os.path.getsize(path), "frames": len(report.frames)}
