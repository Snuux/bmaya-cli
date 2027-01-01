"""What `object` says: everything about one node, or a short entry for each of several."""

from __future__ import annotations

from typing import Any

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _drivers
from bmaya_bridge.handlers._common import (
    anim_curves,
    dag_path,
    display_name,
    display_type,
    few,
    frame,
    int_param,
    key_times,
    listing,
    resolve,
    rnd,
    rnd_list,
    shapes_of,
    short_name,
    text_param,
)

CHILDREN_LIMIT = 20
HISTORY_LIMIT = 15
ANIM_LIMIT = 40
HISTORY_NOISE = {"groupId", "groupParts", "tweak"}
WILDCARDS = "*?"


def world_box(path: str) -> list[float]:
    """Lowest and highest corner in the scene unit; empty when there is nothing to measure."""
    try:
        box = cmds.exactWorldBoundingBox(path)
    except RuntimeError:
        return []
    return box if box and box[0] <= box[3] else []


def transform_info(path: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "t": rnd_list(cmds.xform(path, query=True, worldSpace=True, translation=True)),
        "r": rnd_list(cmds.xform(path, query=True, worldSpace=True, rotation=True)),
        "s": rnd_list(cmds.xform(path, query=True, worldSpace=True, scale=True)),
    }
    box = world_box(path)
    if box:
        info["bbox"] = rnd_list(box)
        info["size"] = rnd_list(box[axis + 3] - box[axis] for axis in range(3))
    info["pivot"] = rnd_list(cmds.xform(path, query=True, worldSpace=True, rotatePivot=True))
    info["visible"] = bool(cmds.getAttr(path + ".visibility"))

    parents = cmds.listRelatives(path, parent=True, fullPath=True) or []
    if parents:
        info["parent"] = display_name(parents[0])
    children = cmds.listRelatives(path, children=True, type="transform", fullPath=True) or []
    if children:
        names = [display_name(child) for child in children]
        info["children"] = listing(names, CHILDREN_LIMIT)
    return info


def material_names(shape: str) -> list[str]:
    engines = cmds.listConnections(shape, type="shadingEngine") or []
    materials = []
    for engine in dict.fromkeys(engines):
        shaders = cmds.listConnections(engine + ".surfaceShader") or [engine]
        for shader in shaders:
            if shader not in materials:
                materials.append(shader)
    return materials


def mesh_info(shape: str) -> dict[str, Any]:
    counts = cmds.polyEvaluate(shape, vertex=True, edge=True, face=True, triangle=True)
    info: dict[str, Any] = {
        "shape": display_name(shape),
        "verts": counts["vertex"],
        "edges": counts["edge"],
        "faces": counts["face"],
        "tris": counts["triangle"],
        "uv_sets": cmds.polyUVSet(shape, query=True, allUVSets=True) or [],
    }
    color_sets = cmds.polyColorSet(shape, query=True, allColorSets=True) or []
    if color_sets:
        info["color_sets"] = color_sets
    info["materials"] = material_names(shape)

    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    types = [cmds.nodeType(node) for node in history]
    types = [t for t in types if t not in HISTORY_NOISE]
    if types:
        info["history"] = listing(types, HISTORY_LIMIT)
    skins = cmds.ls(history, type="skinCluster") or []
    if skins:
        influences = cmds.skinCluster(skins[0], query=True, influence=True) or []
        info["skin"] = {"name": skins[0], "influences": len(influences)}
    return info


def joint_info(path: str) -> dict[str, Any]:
    descendants = cmds.listRelatives(path, allDescendents=True, type="joint") or []
    return {
        "orient": rnd_list(cmds.getAttr(path + ".jointOrient")[0]),
        "radius": rnd(cmds.getAttr(path + ".radius")),
        "child_joints": len(descendants),
    }


def anim_info(node: str) -> dict[str, Any] | None:
    entries = []
    for attr, curve in anim_curves(node):
        times = key_times(curve)
        entry: dict[str, Any] = {"attr": attr, "keys": len(times)}
        if times:
            entry["range"] = [frame(min(times)), frame(max(times))]
        entries.append(entry)
    if not entries:
        return None
    return listing(entries, ANIM_LIMIT)


def describe(path: str) -> dict[str, Any]:
    """Everything about one node."""
    node_type = cmds.nodeType(path)
    info: dict[str, Any] = {"name": path, "type": node_type}

    transform = ""
    shapes: list[str] = []
    if cmds.objectType(path, isAType="transform"):
        transform = path
        shapes = shapes_of(path)
        if shapes:
            info["shape_type"] = cmds.nodeType(shapes[0])
    elif cmds.objectType(path, isAType="shape"):
        shapes = [path]
        parents = cmds.listRelatives(path, parent=True, fullPath=True) or []
        transform = parents[0] if parents else ""

    if transform:
        info.update(transform_info(transform))
    meshes = [shape for shape in shapes if cmds.nodeType(shape) == "mesh"]
    if meshes:
        info["mesh"] = mesh_info(meshes[0])
    if node_type == "joint":
        info["joint"] = joint_info(path)

    anim = anim_info(transform or path)
    if anim:
        info["anim"] = anim
    drivers = _drivers.driven_attributes(transform or path)
    if drivers:
        info["drivers"] = drivers
    if meshes:
        stack = _drivers.deformers(meshes[0])
        if stack:
            info["deformers"] = stack
    return info


def is_wildcard(name: str) -> bool:
    return any(sign in name for sign in WILDCARDS)


def matches(pattern: str) -> tuple[list[str], int]:
    """The nodes of a wildcard, and how many more it matches outside the hierarchy: those
    (materials, animation curves) are listed only when no node in the hierarchy matches."""
    found = cmds.ls(pattern, long=True) or []
    in_hierarchy = cmds.ls(pattern, long=True, type="dagNode") or []
    if not in_hierarchy:
        return found, 0
    nodes = [
        node
        for node in in_hierarchy
        if not (
            cmds.objectType(node, isAType="shape") and cmds.getAttr(node + ".intermediateObject")
        )
    ]
    return nodes, len(found) - len(in_hierarchy)


def named_nodes(names: list[str]) -> tuple[list[str], list[str], int]:
    """The nodes in the order they were asked for, the names that match nothing, and how
    many matches of the wildcards are left out."""
    nodes: dict[str, None] = {}
    from_wildcards: set[str] = set()
    missing = []
    left_out = 0
    for name in names:
        if is_wildcard(name):
            found, others = matches(name)
            left_out += others
            from_wildcards.update(found)
        else:
            found = cmds.ls(name, long=True) or []
        if not found:
            missing.append(name)
        nodes.update(dict.fromkeys(found))

    for node in from_wildcards:
        if not cmds.objectType(node, isAType="shape"):
            continue
        if node.rpartition("|")[0] in nodes:
            del nodes[node]
    return list(nodes), missing, left_out


def switched_off(path: str) -> str:
    """What keeps this node and all under it from being drawn, as words that follow "hidden
    by"; "" when nothing about the node itself does."""
    if not cmds.getAttr(path + ".visibility"):
        return "visibility"
    if cmds.getAttr(path + ".overrideEnabled") and not cmds.getAttr(path + ".overrideVisibility"):
        layers = cmds.listConnections(
            path + ".drawOverride", source=True, destination=False, type="displayLayer"
        )
        if layers:
            return "layer " + layers[0]
        return "drawing override"
    if not cmds.getAttr(path + ".lodVisibility"):
        return "lodVisibility"
    return ""


def hidden_by(path: str, causes: dict[str, str]) -> str:
    """What other than the node's own `visibility` hides it: the topmost parent, a display
    layer, or all its shapes. `causes` remembers `switched_off` between nodes."""

    def cause_of(node: str) -> str:
        if node not in causes:
            causes[node] = switched_off(node)
        return causes[node]

    parts = path.split("|")
    for depth in range(2, len(parts)):
        parent = "|".join(parts[:depth])
        cause = cause_of(parent)
        if cause.startswith("layer "):
            return cause
        if cause:
            return f"parent {display_name(parent)}"

    own = cause_of(path)
    if own and own != "visibility":
        return own
    shapes = shapes_of(path) if cmds.objectType(path, isAType="transform") else []
    if shapes and all(cause_of(shape) for shape in shapes):
        cause = cause_of(shapes[0])
        if cause.startswith("layer "):
            return cause
        return f"shape {display_name(shapes[0])}"
    return ""


def meshes_below(node: str) -> list[str]:
    """Paths of the drawn meshes at and under a node. `listRelatives` names an instanced shape
    only once and `ls -allPaths` also by paths outside the node; this walk does neither."""
    walk = om.MItDag()
    walk.reset(dag_path(node), om.MItDag.kDepthFirst, om.MFn.kMesh)
    meshes = []
    while not walk.isDone():
        path = walk.getPath()
        if not om.MFnDagNode(path).isIntermediateObject:
            meshes.append(path.fullPathName())
        walk.next()
    return meshes


def short_entry(
    node: str, causes: dict[str, str], counts: dict[str, tuple[int, int]]
) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": display_name(node), "type": display_type(node)}
    if not cmds.objectType(node, isAType="dagNode"):
        return entry

    meshes = meshes_below(node)
    if meshes:
        for mesh in meshes:
            if mesh not in counts:
                found = cmds.polyEvaluate(mesh, vertex=True, triangle=True)
                counts[mesh] = (found["vertex"], found["triangle"])
        if len(meshes) > 1:
            entry["meshes"] = len(meshes)
        entry["verts"] = sum(counts[mesh][0] for mesh in meshes)
        entry["tris"] = sum(counts[mesh][1] for mesh in meshes)
    box = world_box(node)
    if box:
        entry["bbox"] = rnd_list(box)

    if not cmds.getAttr(node + ".visibility"):
        entry["visible"] = False
    cause = hidden_by(node, causes)
    if cause:
        entry["hidden_by"] = cause
    return entry


def get_object_info(params: dict[str, Any]) -> dict[str, Any]:
    names = params.get("names")
    if not names:
        return describe(resolve(text_param(params, "name")))

    nodes, missing, left_out = named_nodes(names)
    if not nodes:
        first = short_name(missing[0]).strip(WILDCARDS)
        search = f"bmaya scene --query {first}" if first else "bmaya scene"
        raise BridgeError(
            f"No node matches {few(missing, 5)}.",
            hint=f"`{search}` lists the names there are. In a namespace write it too: "
            "bmaya object 'ns:name*'.",
        )

    result: dict[str, Any] = {}
    if missing:
        result["missing"] = missing
    if left_out:
        result["note"] = (
            f"{left_out} more nodes outside the hierarchy (materials, curves) match the "
            "wildcard and are not listed; name one to see it"
        )
    if len(nodes) == 1:
        return {**result, **describe(nodes[0])}

    limit = int_param(params, "limit", 50, 1, 500)
    causes: dict[str, str] = {}
    counts: dict[str, tuple[int, int]] = {}
    result["shown"] = min(len(nodes), limit)
    result["total"] = len(nodes)
    result["nodes"] = [short_entry(node, causes, counts) for node in nodes[:limit]]
    return result
