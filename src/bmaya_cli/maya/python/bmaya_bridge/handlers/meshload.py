"""`bmaya file import FILE.json`: meshes made from a data file, or `--onto` one that exists."""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from typing import Any

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import meshfile, undoable
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _material, meshsave, transfer
from bmaya_bridge.handlers._common import (
    dag_path,
    display_name,
    leaf,
    listing,
    rnd,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._skin import run_undoable
from bmaya_bridge.handlers._uvwrite import (
    SAME,
    Rewrite,
    base_of,
    faces_of,
    refuse_unfit,
    write_layouts,
)
from bmaya_bridge.handlers.mesh import corner_uvs, single_mesh, transform_of
from bmaya_bridge.skeleton import CM_PER_UNIT

LISTED = 50
STILL_CM = 1e-6
# Rows are the images of x, y and z, as in the matrices of the file.
TURNS = {
    ("y", "z"): (1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1),
    ("z", "y"): (1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1),
}


def points_cm(mesh: dict[str, Any], unit: str) -> list[list[float]]:
    scale = CM_PER_UNIT[unit]
    return [[value * scale for value in point] for point in mesh["points"]]


def placement(mesh: dict[str, Any], unit: str, up: str) -> list[float]:
    """The world matrix in this scene: turned to its up axis, the translation in centimetres,
    which `xform -matrix` takes whatever the scene unit is."""
    matrix = list(mesh["matrix"])
    for place in (12, 13, 14):
        matrix[place] *= CM_PER_UNIT[unit]
    turn = TURNS.get((up, cmds.upAxis(query=True, axis=True)))
    if turn:
        matrix = list(om.MMatrix(matrix) * om.MMatrix(turn))
    return matrix


def build(transform: str, mesh: dict[str, Any], points: list) -> om.MObject:
    """A new shape under `transform` with the geometry, UVs and edges of the file."""
    parent = om.MSelectionList().add(transform).getDependNode(0)
    counts = [len(face) for face in mesh["faces"]]
    connects = [vertex for face in mesh["faces"] for vertex in face]
    made = om.MFnMesh()
    node = made.create([om.MPoint(*point) for point in points], counts, connects, parent=parent)
    om.MDGModifier().renameNode(node, leaf(transform) + "Shape").doIt()
    target = om.MFnMesh(om.MDagPath.getAPathTo(node))
    for at, entry in enumerate(mesh["uv_sets"]):
        name = entry["name"]
        names = target.getUVSetNames()
        if at == 0 and names and names[0] != name:
            target.renameUVSet(names[0], name)
        elif name not in names:
            target.createUVSet(name)
        if not entry["uvs"]:
            continue
        us = [uv[0] for uv in entry["uvs"]]
        vs = [uv[1] for uv in entry["uvs"]]
        target.setUVs(us, vs, name)
        target.assignUVs(
            [len(ids) for ids in entry["faces"]],
            [uv for ids in entry["faces"] for uv in ids],
            name,
        )
    if mesh["uv_sets"]:
        target.setCurrentUVSetName(mesh["uv_current"])
    hard = {frozenset(pair) for pair in mesh["hard_edges"]}
    for edge in range(target.numEdges):
        target.setEdgeSmoothing(edge, frozenset(target.getEdgeVertices(edge)) not in hard)
    target.cleanupEdgeSmoothing()
    target.updateSurface()
    return node


def building(transform: str, mesh: dict[str, Any], points: list) -> None:
    """`build` as one undo step. Redo brings the same node back: the commands recorded after
    it, the material and the blend shapes, hold on to that node and crash on a new one."""
    removal = om.MDGModifier()
    made = []

    def make() -> None:
        if made:
            removal.undoIt()
        else:
            made.append(build(transform, mesh, points))
            removal.deleteNode(made[0])

    run_undoable(undoable.Step(do=make, undo=removal.doIt))


def shading_group(entry: dict[str, Any], made: list[str], notes: list[str]) -> str:
    """The shading group of the material `entry` names, the material made when the scene has
    none of that name."""
    name = entry["name"]
    shaders = cmds.ls(name, materials=True)
    if not shaders and cmds.ls(name, type="shadingEngine"):
        return name
    if shaders:
        groups = cmds.listConnections(shaders[0], type="shadingEngine") or []
        groups = [group for group in groups if group != "initialParticleSE"]
        if groups:
            return groups[0]
        shader = shaders[0]
    else:
        shader = cmds.shadingNode("lambert", asShader=True, name=name)
        made.append(shader)
        color_material(shader, entry, made, notes)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=shader + "SG")
    made.append(group)
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    return group


def color_material(shader: str, entry: dict[str, Any], made: list[str], notes: list[str]) -> None:
    texture = entry.get("texture", "")
    if texture and os.path.isfile(texture):
        node = cmds.shadingNode("file", asTexture=True, isColorManaged=True)
        made.append(node)
        cmds.setAttr(node + ".fileTextureName", texture, type="string")
        cmds.connectAttr(node + ".outColor", shader + ".color")
    elif "color" in entry:
        space = _material.rendering_space()
        stored = _material.colorspace.to_stored(tuple(entry["color"]), space)
        cmds.setAttr(shader + ".color", *stored, type="double3")
    elif texture:
        notes.append(f"{entry['name']}: {texture} is not on disk, so the material is grey")


def assign(shape: str, mesh: dict[str, Any], made: list[str], notes: list[str]) -> None:
    faces: dict[int, list[int]] = {}
    for face, place in enumerate(mesh["face_materials"]):
        faces.setdefault(place, []).append(face)
    for place, ids in faces.items():
        if place < 0:
            continue
        group = shading_group(mesh["materials"][place], made, notes)
        parts = [f"{shape}.f[{span[4:-1]}]" for span in transfer.ranges(ids)]
        cmds.sets(parts, edit=True, forceElement=group)


def add_targets(transform: str, shape: str, mesh: dict[str, Any], unit: str) -> None:
    scale = CM_PER_UNIT[unit]
    for node in mesh["blend_shapes"]:
        blend = cmds.blendShape(transform, frontOfChain=True, name=node["node"])[0]
        for index, target in enumerate(node["targets"]):
            plug = transfer.item_plug(blend, index)
            values = [(*(value * scale for value in offset), 1.0) for offset in target["offsets"]]
            spans = transfer.ranges(sorted(target["verts"]))
            ordered = [value for _, value in sorted(zip(target["verts"], values, strict=True))]
            cmds.setAttr(plug + ".inputPointsTarget", len(ordered), *ordered, type="pointArray")
            cmds.setAttr(plug + ".inputComponentsTarget", len(spans), *spans, type="componentList")
            cmds.setAttr(f"{blend}.weight[{index}]", target["weight"])
            cmds.aliasAttr(target["name"], f"{blend}.weight[{index}]")


def create(data: dict[str, Any]) -> dict[str, Any]:
    notes: list[str] = []
    made: list[str] = []
    named = {entry["name"] for mesh in data["meshes"] for entry in mesh["materials"]}
    reused = sorted(name for name in named if cmds.ls(name, materials=True))
    entries = []
    try:
        for mesh in data["meshes"]:
            transform = cmds.createNode("transform", name=mesh["name"], skipSelect=True)
            transform = cmds.ls(transform, long=True)[0]
            made.append(transform)
            cmds.xform(transform, matrix=placement(mesh, data["unit"], data["up"]))
            building(transform, mesh, points_cm(mesh, data["unit"]))
            shape = cmds.listRelatives(transform, shapes=True, fullPath=True)[0]
            found = om.MFnMesh(dag_path(shape))
            if found.numVertices != len(mesh["points"]) or faces_of(found) != mesh["faces"]:
                raise BridgeError(
                    f"Maya built '{mesh['name']}' with other faces or vertices than the file has.",
                    hint="Look for faces that share all their vertices or an edge of 3 faces.",
                )
            assign(shape, mesh, made, notes)
            add_targets(transform, shape, mesh, data["unit"])
            entries.append(
                {
                    "name": display_name(transform),
                    "verts": len(mesh["points"]),
                    "faces": len(mesh["faces"]),
                    "targets": sum(len(node["targets"]) for node in mesh["blend_shapes"]),
                }
            )
    except Exception:
        for node in reversed(made):
            if cmds.objExists(node):
                cmds.delete(node)
        raise
    if reused:
        notes.append("materials of the scene were used as they are: " + ", ".join(reused))
    result: dict[str, Any] = {
        "imported": listing([entry["name"] for entry in entries], LISTED),
        "meshes": listing(entries, LISTED),
        "issues": notes,
    }
    result["next"] = f"bmaya views {entries[0]['name']} -o imported.png"
    return result


def pick(data: dict[str, Any], name: str) -> dict[str, Any]:
    meshes = data["meshes"]
    if len(meshes) == 1:
        return meshes[0]
    named = [mesh for mesh in meshes if mesh["name"] == name]
    if len(named) == 1:
        return named[0]
    listed = ", ".join(mesh["name"] for mesh in meshes[:10])
    raise BridgeError(
        f"The file holds {len(meshes)} meshes and none is named '{name}': {listed}.",
        hint="Rename the mesh to the file's name, or save that mesh alone.",
    )


def same_topology(shape: str, mesh: dict[str, Any], name: str) -> None:
    found = om.MFnMesh(dag_path(shape))
    faces = faces_of(found)
    wanted = mesh["faces"]
    difference = ""
    if found.numVertices != len(mesh["points"]):
        difference = f"it has {found.numVertices} vertices, the file {len(mesh['points'])}"
    elif len(faces) != len(wanted):
        difference = f"it has {len(faces)} faces, the file {len(wanted)}"
    else:
        for at, (own, other) in enumerate(zip(faces, wanted, strict=True)):
            if own != other:
                difference = f"face {at} is {own} there and {other} in the file"
                break
    if difference:
        raise BridgeError(
            f"'{name}' has another topology than the file: {difference}.",
            hint="--onto updates points and UVs only. `bmaya file import FILE.json` makes the "
            "file's mesh as a new one.",
        )


def layout_writes(shape: str, mesh: dict[str, Any]) -> list[Rewrite]:
    """A rewrite for every UV set of the file that the mesh shows otherwise."""
    found = om.MFnMesh(dag_path(shape))
    writes = []
    for entry in mesh["uv_sets"]:
        uvs = [(u, v) for u, v in entry["uvs"]]
        wanted = []
        for face, ids in enumerate(entry["faces"]):
            wanted += [uvs[uv] for uv in ids] or [None] * len(mesh["faces"][face])
        names = found.getUVSetNames()
        shown = corner_uvs(found, entry["name"]) if entry["name"] in names else []
        same = len(shown) == len(wanted) and all(
            own == to or (own and to and math.dist(own, to) < SAME)
            for own, to in zip(shown, wanted, strict=True)
        )
        if not same and (uvs or any(shown)):
            base = base_of(shape, entry["name"])
            writes.append(Rewrite(shape, base, entry["name"], uvs, entry["faces"]))
    return writes


def point_moves(
    base: str, mesh: dict[str, Any], unit: str
) -> tuple[Callable[[], None], int, float]:
    """The edit that puts the base shape's points where the file has them, the number of
    vertices it moves and the longest way in centimetres."""
    current = om.MFnMesh(dag_path(base)).getPoints(om.MSpace.kObject)
    ways = [
        [to[axis] - point[axis] for axis in range(3)]
        for point, to in zip(current, points_cm(mesh, unit), strict=True)
    ]
    lengths = [math.hypot(*way) for way in ways]
    moved = sum(length > STILL_CM for length in lengths)

    def move() -> None:
        span = f"{base}.pnts[0:{len(ways) - 1}]"
        scale = unit_per_cm()
        old = cmds.getAttr(span)
        flat = []
        for was, way in zip(old, ways, strict=True):
            flat.extend(was[axis] + way[axis] * scale for axis in range(3))
        cmds.setAttr(span, *flat)

    return move, moved, max(lengths, default=0.0)


def update(data: dict[str, Any], name: str) -> dict[str, Any]:
    shape = single_mesh(name)
    shown = display_name(transform_of(shape))
    mesh = pick(data, leaf(transform_of(shape)))
    same_topology(shape, mesh, shown)
    base = meshsave.rest_shape(shape)
    move, moved, longest = point_moves(base, mesh, data["unit"])
    writes = layout_writes(shape, mesh)
    if writes:
        refuse_unfit(shape, shown)
        write_layouts(writes)
    if moved:
        move()
    notes = []
    if data["up"] != cmds.upAxis(query=True, axis=True):
        notes.append(f"the file is {data['up']}-up: its points were taken as they are, not turned")
    result: dict[str, Any] = {
        "onto": shown,
        "moved": moved,
        "max_move": rnd(longest * unit_per_cm()),
        "uv_sets": [write.uv_set for write in writes],
        "rest": base != shape,
        "note": "points and UVs only: materials, hard edges and blend shapes stay the mesh's own",
        "issues": notes,
        "next": f"bmaya views {shown} -o updated.png",
    }
    return result


def import_mesh(params: dict[str, Any]) -> dict[str, Any]:
    data = meshfile.load(text_param(params, "path"))
    onto = text_param(params, "onto")
    result = update(data, onto) if onto else create(data)
    result["scene"] = cmds.file(query=True, sceneName=True)
    result["unit"] = cmds.currentUnit(query=True, linear=True)
    result["up"] = cmds.upAxis(query=True, axis=True)
    return result
