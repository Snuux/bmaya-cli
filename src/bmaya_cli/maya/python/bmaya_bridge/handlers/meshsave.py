"""`bmaya export FILE.json`: meshes written as data, the way `meshload.py` reads them back."""

from __future__ import annotations

import json
import os
from typing import Any

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import meshfile
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _material, transfer
from bmaya_bridge.handlers._common import (
    bool_param,
    dag_path,
    display_name,
    leaf,
    listing,
    split_by,
    text_param,
    unit_per_cm,
    written,
)
from bmaya_bridge.handlers._uvwrite import faces_of
from bmaya_bridge.handlers.mesh import target_meshes, transform_of

LISTED = 50


def rest_shape(shape: str) -> str:
    """The mesh under the deformers of `shape`; the shape itself when nothing deforms it."""
    found = (cmds.deformableShape(shape, originalGeometry=True) or [""])[0].split(".")[0]
    if not found:
        return shape
    rest = cmds.ls(found, long=True)[0]
    if faces_of(om.MFnMesh(dag_path(rest))) != faces_of(om.MFnMesh(dag_path(shape))):
        name = display_name(transform_of(shape))
        raise BridgeError(
            f"The faces of '{name}' changed after it was deformed, so there is no rest shape "
            "to save.",
            hint="Move those edits under the deformers first: bmaya exec "
            f"\"cmds.bakePartialHistory('{name}', prePostDeformers=True)\".",
        )
    return rest


def points_of(shape: str) -> list[list[float]]:
    scale = unit_per_cm()
    points = om.MFnMesh(dag_path(shape)).getPoints(om.MSpace.kObject)
    return [[meshfile.single(point[axis] * scale) for axis in range(3)] for point in points]


def matrix_of(shape: str) -> list[float]:
    matrix = list(dag_path(shape).inclusiveMatrix())
    for place in (12, 13, 14):
        matrix[place] *= unit_per_cm()
    return [meshfile.single(value) for value in matrix]


def uv_sets(mesh: om.MFnMesh) -> list[dict[str, Any]]:
    found = []
    for name in mesh.getUVSetNames():
        us, vs = mesh.getUVs(name)
        uvs = [[meshfile.single(u), meshfile.single(v)] for u, v in zip(us, vs, strict=True)]
        faces = split_by(*mesh.getAssignedUVs(name))
        found.append({"name": name, "uvs": uvs, "faces": faces})
    return found


def hard_edges(mesh: om.MFnMesh) -> list[list[int]]:
    # By vertex pairs in one order: edge numbers are not the same in a rebuilt mesh.
    return sorted(
        sorted(mesh.getEdgeVertices(edge))
        for edge in range(mesh.numEdges)
        if not mesh.isEdgeSmooth(edge)
    )


def material_of(group: str, space: str) -> dict[str, Any]:
    shaders = cmds.listConnections(group + ".surfaceShader", source=True, destination=False)
    name = shaders[0] if shaders else group
    entry: dict[str, Any] = {"name": name}
    plug = _material.color_plug(name) if shaders else ""
    if not plug:
        return entry
    node = _material.texture_node(plug)
    if node:
        entry["texture"] = _material.texture_path(node)
    else:
        screen = _material.screen_color(plug, space)
        entry["color"] = [round(min(max(channel, 0.0), 1.0), 6) for channel in screen]
    return entry


def materials(mesh: om.MFnMesh, path: om.MDagPath) -> tuple[list[dict[str, Any]], list[int]]:
    groups, faces = mesh.getConnectedShaders(path.instanceNumber())
    space = _material.rendering_space()
    names = [om.MFnDependencyNode(group).name() for group in groups]
    return [material_of(name, space) for name in names], list(faces)


def blend_targets(node: str, shape: str, rest: list[list[float]]) -> tuple[list, int]:
    """The targets of one blend shape node for `shape`, and how many in-betweens stayed out."""
    geometry = cmds.ls(cmds.blendShape(node, query=True, geometry=True) or [], long=True)
    if shape not in geometry:
        return [], 0
    base = (cmds.blendShape(node, query=True, geometryIndices=True) or [0])[geometry.index(shape)]
    scale = unit_per_cm()
    targets = []
    between = 0
    for index, name in transfer.targets_of(node):
        group = f"{node}.inputTarget[{base}].inputTargetGroup[{index}]"
        item = f"{group}.inputTargetItem[{transfer.ITEM}]"
        items = cmds.getAttr(group + ".inputTargetItem", multiIndices=True) or []
        between += len([each for each in items if each != transfer.ITEM])
        offsets: dict[int, list[float]] = {}
        live = cmds.listConnections(item + ".inputGeomTarget", source=True, plugs=True)
        if live:
            # A target still in the scene: its points are the data, the node stores none.
            sculpt = points_of(cmds.ls(live[0].split(".")[0], long=True)[0])
            for vertex, (to, from_) in enumerate(zip(sculpt, rest, strict=False)):
                offset = [to[axis] - from_[axis] for axis in range(3)]
                if max(abs(value) for value in offset) > 1e-6 * scale:
                    offsets[vertex] = offset
        else:
            points = cmds.getAttr(item + ".inputPointsTarget") or []
            ids = transfer.component_ids(cmds.getAttr(item + ".inputComponentsTarget") or [])
            for vertex, point in zip(ids, points, strict=False):
                offsets[vertex] = [point[axis] * scale for axis in range(3)]
        verts = sorted(vertex for vertex in offsets if vertex < len(rest))
        targets.append(
            {
                "name": name,
                "weight": meshfile.single(cmds.getAttr(f"{node}.weight[{index}]")),
                "verts": verts,
                "offsets": [[meshfile.single(v) for v in offsets[vertex]] for vertex in verts],
            }
        )
    return targets, between


def left_out(shape: str, name: str, mesh: om.MFnMesh, between: int) -> list[str]:
    """What the mesh has that the file does not carry."""
    found = []
    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    if cmds.ls(history, type="skinCluster"):
        found.append(f"skin weights: save them with `bmaya skin {name} --save FILE.json`")
    others = [
        node
        for node in cmds.ls(history, type="geometryFilter")
        if cmds.nodeType(node) not in ("skinCluster", "blendShape", "tweak")
    ]
    if others:
        found.append("deformers " + ", ".join(others[:5]))
    if between:
        found.append(f"{between} in-between targets")
    if mesh.getColorSetNames():
        found.append("colour sets")
    if any(mesh.isNormalLocked(at) for at in range(mesh.numNormals)):
        found.append("locked normals")
    creases = cmds.polyCrease(shape + ".e[*]", query=True, value=True) or []
    if any(value > 0 for value in creases):
        found.append("creases")
    return [f"{name}: not in the file: {item}" for item in found]


def read_mesh(shape: str) -> tuple[dict[str, Any], list[str]]:
    path = dag_path(shape)
    mesh = om.MFnMesh(path)
    name = leaf(transform_of(shape))
    if not mesh.numPolygons:
        raise BridgeError(
            f"'{name}' has no faces to save.", hint="Name the meshes to save: `bmaya scene`."
        )
    if mesh.getHoles():
        raise BridgeError(
            f"'{name}' has faces with holes in them, which the file cannot hold.",
            hint=f"Triangulate it first: bmaya exec \"cmds.polyTriangulate('{name}')\".",
        )
    rest = rest_shape(shape)
    points = points_of(rest)
    listed, face_materials = materials(mesh, path)
    nodes = []
    between = 0
    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    for node in cmds.ls(history, type="blendShape"):
        targets, missed = blend_targets(node, shape, points)
        between += missed
        if targets:
            nodes.append({"node": node, "targets": targets})
    data = {
        "name": name,
        "rest": rest != shape,
        "matrix": matrix_of(shape),
        "points": points,
        "faces": faces_of(mesh),
        "uv_sets": uv_sets(mesh),
        "uv_current": mesh.currentUVSetName() if mesh.numUVSets else "",
        "hard_edges": hard_edges(mesh),
        "materials": listed,
        "face_materials": face_materials,
        "blend_shapes": nodes,
    }
    return data, left_out(shape, display_name(transform_of(shape)), mesh, between)


def meshes_to_save(params: dict[str, Any]) -> list[str]:
    names = text_param(params, "names")
    selected = bool_param(params, "selection_only")
    if selected and not cmds.ls(selection=True):
        raise BridgeError("Nothing is selected.", hint="Name the meshes after FILE instead.")
    if names or selected:
        meshes, source = target_meshes(names)
        found = [] if source == "scene" else meshes
    else:
        found = cmds.ls(type="mesh", long=True, noIntermediate=True) or []
    if not found:
        raise BridgeError("There is no mesh to save.", hint="`bmaya scene --type mesh` lists them.")
    return found


def export_mesh(params: dict[str, Any]) -> dict[str, Any]:
    path = text_param(params, "path")
    read = [read_mesh(shape) for shape in meshes_to_save(params)]
    data = {
        "format": meshfile.FORMAT,
        "version": meshfile.VERSION,
        "unit": cmds.currentUnit(query=True, linear=True),
        "up": cmds.upAxis(query=True, axis=True),
        "space": meshfile.SPACE,
        "meshes": [entry for entry, _ in read],
    }
    with written(path) as handle:
        json.dump(data, handle, separators=(",", ":"), allow_nan=False)
    entries = [
        {
            "name": mesh["name"],
            "verts": len(mesh["points"]),
            "faces": len(mesh["faces"]),
            "uv_sets": [each["name"] for each in mesh["uv_sets"]],
            "materials": [each["name"] for each in mesh["materials"]],
            "targets": sum(len(node["targets"]) for node in mesh["blend_shapes"]),
            **({"rest": True} if mesh["rest"] else {}),
        }
        for mesh, _ in read
    ]
    result: dict[str, Any] = {
        "path": path,
        "size": os.path.getsize(path),
        "unit": data["unit"],
        "up": data["up"],
        "meshes": listing(entries, LISTED),
        "issues": [issue for _, issues in read for issue in issues],
    }
    if any(mesh["rest"] for mesh, _ in read):
        result["note"] = "`rest` meshes are saved as they are under their deformers, not as posed."
    return result
