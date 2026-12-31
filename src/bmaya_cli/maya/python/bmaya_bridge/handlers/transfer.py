"""`bmaya transfer`: blend shape targets carried to a mesh of another topology."""

from __future__ import annotations

import re
from typing import Any

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import bool_param, dag_path, listing, rnd, text_param
from bmaya_bridge.handlers.mesh import single_mesh, transform_of

ITEM = 6000
SEARCH_SHARE = 0.05
STILL = 1e-7
TARGET_LIMIT = 60
COMPONENT = re.compile(r"vtx\[(\d+)(?::(\d+))?\]")


def first_blend_shape(shape: str) -> str:
    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    found = cmds.ls(history, type="blendShape") or []
    return found[0] if found else ""


def targets_of(node: str) -> list[tuple[int, str]]:
    aliases = cmds.aliasAttr(node, query=True) or []
    found = []
    for index in range(0, len(aliases), 2):
        match = re.fullmatch(r"weight\[(\d+)\]", aliases[index + 1])
        if match:
            found.append((int(match.group(1)), aliases[index]))
    return sorted(found)


def base_path(shape: str) -> om.MDagPath:
    """The mesh before its deformers: the Orig shape, or the shape itself."""
    found = (cmds.deformableShape(shape, originalGeometry=True) or [""])[0].split(".")[0]
    return dag_path(found or shape)


def item_plug(node: str, index: int, geometry: int = 0) -> str:
    return f"{node}.inputTarget[{geometry}].inputTargetGroup[{index}].inputTargetItem[{ITEM}]"


def component_ids(components: list[str]) -> list[int]:
    found = []
    for text in components or []:
        for first, last in COMPONENT.findall(text):
            found.extend(range(int(first), int(last or first) + 1))
    return found


def read_deltas(node: str, index: int, count: int, geometry: int = 0) -> list[om.MVector]:
    """Object-space offsets of one target, one per base vertex."""
    deltas = [om.MVector() for _ in range(count)]
    plug = item_plug(node, index, geometry)
    points = cmds.getAttr(plug + ".inputPointsTarget") or []
    ids = component_ids(cmds.getAttr(plug + ".inputComponentsTarget") or [])
    for position, vertex in enumerate(ids):
        if position < len(points) and vertex < count:
            deltas[vertex] = om.MVector(*points[position][:3])
    return deltas


def write_deltas(node: str, index: int, offsets: list[om.MVector], geometry: int = 0) -> int:
    """Sets one target from offsets, one per base vertex; returns how many are not zero."""
    moved = [vertex for vertex, offset in enumerate(offsets) if offset.length() > STILL]
    plug = item_plug(node, index, geometry)
    values = [(offsets[vertex].x, offsets[vertex].y, offsets[vertex].z, 1.0) for vertex in moved]
    cmds.setAttr(plug + ".inputPointsTarget", len(values), *values, type="pointArray")
    spans = ranges(moved)
    cmds.setAttr(plug + ".inputComponentsTarget", len(spans), *spans, type="componentList")
    return len(moved)


def next_target(node: str) -> int:
    used = cmds.getAttr(node + ".weight", multiIndices=True) or []
    return max(used) + 1 if used else 0


def in_betweens(node: str, index: int) -> int:
    group = f"{node}.inputTarget[0].inputTargetGroup[{index}].inputTargetItem"
    items = cmds.getAttr(group, multiIndices=True) or []
    return len([item for item in items if item != ITEM])


def ranges(ids: list[int]) -> list[str]:
    found = []
    start = previous = None
    for vertex in ids + [None]:
        if start is not None and (vertex is None or vertex != previous + 1):
            found.append(f"vtx[{start}]" if start == previous else f"vtx[{start}:{previous}]")
            start = None
        if vertex is not None and start is None:
            start = vertex
        previous = vertex
    return found


class Surface:
    """Closest points on a mesh's base surface in world space, blended across a triangle."""

    def __init__(self, path: om.MDagPath, world: om.MMatrix) -> None:
        self.mesh = om.MFnMesh(path)
        self.intersector = om.MMeshIntersector()
        self.intersector.create(path.node(), world)
        box = om.MBoundingBox()
        for point in self.mesh.getPoints():
            box.expand(point * world)
        self.radius = max(1e-6, SEARCH_SHARE * max(box.width, box.height, box.depth))
        self.local = world.inverse()
        self.far = 0

    def corners(self, point: om.MPoint) -> list[tuple[int, float]]:
        hit = self.intersector.getClosestPoint(point, self.radius)
        if hit is None:
            hit = self.intersector.getClosestPoint(point, 1e30)
            if (om.MPoint(hit.point) - point * self.local).length() > self.radius:
                self.far += 1
        first, second, third = self.mesh.getPolygonTriangleVertices(hit.face, hit.triangle)
        along, across = hit.barycentricCoords
        return [(first, along), (second, across), (third, 1.0 - along - across)]


def transfer_shapes(params: dict[str, Any]) -> dict[str, Any]:
    source = single_mesh(text_param(params, "name"))
    target = single_mesh(text_param(params, "to"))
    node = first_blend_shape(source)
    if not node:
        raise BridgeError(
            f"'{transform_of(source)}' has no blend shape to take targets from.",
            hint="`bmaya object NAME` lists a mesh's deformers.",
        )
    available = targets_of(node)
    wanted = [name.strip() for name in text_param(params, "targets").split(",") if name.strip()]
    missing = [name for name in wanted if name not in {alias for _, alias in available}]
    if missing:
        raise BridgeError(
            f"{node} has no target {', '.join(missing)}.",
            hint="Its targets: " + ", ".join(alias for _, alias in available[:30]),
        )
    chosen = [(index, alias) for index, alias in available if not wanted or alias in wanted]

    source_base = base_path(source)
    source_world = dag_path(source).inclusiveMatrix()
    surface = Surface(source_base, source_world)
    count = surface.mesh.numVertices
    target_path = dag_path(target)
    target_world = target_path.inclusiveMatrix()
    target_inverse = target_path.inclusiveMatrixInverse()
    points = om.MFnMesh(base_path(target)).getPoints()
    blends = [surface.corners(point * target_world) for point in points]

    made = ""
    receiver = first_blend_shape(target)
    if not receiver:
        receiver = cmds.blendShape(
            transform_of(target),
            frontOfChain=True,
            name=transform_of(target).split("|")[-1] + "_blendShape",
        )[0]
        made = receiver
    taken = {alias for _, alias in targets_of(receiver)}
    next_index = next_target(receiver)
    unit = om.MDistance(1.0, om.MDistance.kCentimeters).asUnits(om.MDistance.uiUnit())

    entries = []
    skipped = []
    for index, alias in chosen:
        if alias in taken:
            skipped.append(f"{alias}: {receiver} has a target of that name")
            continue
        deltas = read_deltas(node, index, count)
        offsets = []
        for corners in blends:
            world = om.MVector()
            for vertex, share in corners:
                world += deltas[vertex] * share
            offsets.append((world * source_world) * target_inverse)
        moved = write_deltas(receiver, next_index, offsets)
        weight = f"{receiver}.weight[{next_index}]"
        cmds.setAttr(weight, 0.0)
        cmds.aliasAttr(alias, weight)
        if bool_param(params, "follow"):
            cmds.connectAttr(f"{node}.{alias}", f"{receiver}.{alias}")
        entry: dict[str, Any] = {"target": alias, "verts": moved}
        if moved:
            entry["max_move"] = rnd(max(offset.length() for offset in offsets) * unit)
        between = in_betweens(node, index)
        if between:
            entry["in_betweens_left_out"] = between
        entries.append(entry)
        next_index += 1

    result: dict[str, Any] = {
        "source": node,
        "node": receiver,
        "targets": listing(entries, TARGET_LIMIT),
    }
    if made:
        result["made"] = made
    if bool_param(params, "follow"):
        result["follow"] = True
    if skipped:
        result["skipped"] = skipped
    if surface.far:
        result["far"] = surface.far
        result["note"] = (
            f"{surface.far} vertices of {transform_of(target)} are farther than "
            f"{rnd(surface.radius * unit)} from the source surface; they took the offsets of "
            "its nearest point anyway"
        )
    return result
