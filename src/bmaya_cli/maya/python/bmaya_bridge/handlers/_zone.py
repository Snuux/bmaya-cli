from __future__ import annotations

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _skin
from bmaya_bridge.handlers._common import dag_path, unit_per_cm
from bmaya_bridge.zonespec import Zone


def node_path(name: str) -> str:
    found = cmds.ls(name, long=True) or []
    if not found:
        raise BridgeError(f"No node named '{name}' in the zone.", hint=zonespec.ZONE_HINT)
    if len(found) > 1:
        raise BridgeError(
            f"'{name}' names {len(found)} nodes.", hint="Use the full path or a unique name."
        )
    return found[0]


def joint_vertices(shape: str, zone: Zone) -> set[int]:
    joint = node_path(zone.node)
    if cmds.nodeType(joint) != "joint":
        raise BridgeError(
            f"'{zone.node}' is not a joint, so it has no weights to make a zone.",
            hint=f"near:{zone.node}:RADIUS takes the vertices near it.",
        )
    clusters = _skin.clusters_of(shape)
    if not clusters:
        return set()
    below = cmds.listRelatives(joint, allDescendents=True, type="joint", fullPath=True) or []
    chain = set(cmds.ls([joint, *below]))
    rows = _skin.read_skin(clusters[0], shape).rows
    return {
        vertex
        for vertex, row in enumerate(rows)
        if sum(weight for name, weight in row.items() if name in chain) >= zone.share - 1e-9
    }


def center_of(node: str) -> list[float]:
    if "." not in node:
        return cmds.xform(node, query=True, worldSpace=True, rotatePivot=True)
    # rotatePivot of a component is the pivot of its transform.
    flat = cmds.xform(node, query=True, worldSpace=True, translation=True)
    return [sum(flat[axis::3]) / len(flat[axis::3]) for axis in range(3)]


def near_vertices(shape: str, zone: Zone) -> set[int]:
    node = node_path(zone.node)
    center = center_of(node)
    scale = unit_per_cm()
    points = om.MFnMesh(dag_path(shape)).getPoints(om.MSpace.kWorld)
    reach = zone.radius * zone.radius
    found = set()
    for vertex, point in enumerate(points):
        gap = [
            point.x * scale - center[0],
            point.y * scale - center[1],
            point.z * scale - center[2],
        ]
        if gap[0] * gap[0] + gap[1] * gap[1] + gap[2] * gap[2] <= reach:
            found.add(vertex)
    return found


def id_vertices(shape: str, zone: Zone) -> set[int]:
    count = om.MFnMesh(dag_path(shape)).numVertices
    if zone.ids and zone.ids[-1] >= count:
        raise BridgeError(
            f"Vertex {zone.ids[-1]} is past the last one of a {count}-vertex mesh.",
            hint=f"Vertex numbers run from 0 to {count - 1}.",
        )
    return set(zone.ids)


def vertices(shape: str, zones: list[Zone]) -> list[int]:
    """The vertices of a mesh shape in any of the zones, in order; empty when none is."""
    found: set[int] = set()
    for zone in zones:
        if zone.kind == "joint":
            found |= joint_vertices(shape, zone)
        elif zone.kind == "near":
            found |= near_vertices(shape, zone)
        else:
            found |= id_vertices(shape, zone)
    return sorted(found)


def required(shape: str, spec: str) -> list[int]:
    """The zone's vertices of one mesh; a zone that holds none of them is refused."""
    picked = vertices(shape, zonespec.parse(spec))
    if not picked:
        name = cmds.listRelatives(shape, parent=True)[0]
        raise BridgeError(
            f"The zone '{spec}' holds no vertex of '{name}'.",
            hint="A joint zone needs the mesh skinned to that joint; `bmaya skin NAME` lists "
            "its joints. A lower share (thigh_l=0.2) or a ball (near:thigh_l:10) takes more.",
        )
    return picked
