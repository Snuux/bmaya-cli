from __future__ import annotations

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import meshcheck
from bmaya_bridge.handlers._common import dag_path, display_name, split_by
from bmaya_bridge.handlers._skin import audit_skin
from bmaya_bridge.shapecheck import Problem, ShapeFacts, classify


def stored_inside_out(shape: str) -> bool:
    mesh = om.MFnMesh(dag_path(shape))
    points = [(p.x, p.y, p.z) for p in mesh.getPoints(om.MSpace.kObject)]
    faces = split_by(*mesh.getVertices())
    wound = meshcheck.winding(points, faces)
    return wound.inward * 2 > wound.shells


def locked_normals(shape: str) -> int:
    try:
        mesh = om.MFnMesh(dag_path(shape))
    except ValueError:
        return 0
    return sum(1 for index in range(mesh.numNormals) if mesh.isNormalLocked(index))


def facts_of(shape: str) -> ShapeFacts:
    intermediate = bool(cmds.getAttr(shape + ".intermediateObject"))
    try:
        faces = om.MFnMesh(dag_path(shape)).numPolygons
    except ValueError:
        faces = 0
    feeds = False
    if intermediate:
        readers = cmds.listConnections(
            [shape + ".outMesh", shape + ".worldMesh"], source=False, destination=True
        )
        feeds = bool(readers)
    opposite = bool(cmds.getAttr(shape + ".opposite"))
    inward = opposite and not intermediate and faces > 0 and stored_inside_out(shape)
    parents = cmds.listRelatives(shape, allParents=True, fullPath=True) or []
    return ShapeFacts(
        name=shape.rsplit("|", 1)[-1],
        intermediate=intermediate,
        faces=faces,
        feeds=feeds,
        instances=len(parents),
        opposite=opposite,
        inward=inward,
    )


def shape_problems(transform: str, gltf: bool = False) -> list[Problem]:
    shapes = cmds.listRelatives(transform, shapes=True, type="mesh", fullPath=True) or []
    return classify([facts_of(shape) for shape in shapes], gltf)


def mesh_transforms(nodes: list[str]) -> list[str]:
    out: list[str] = []
    for node in nodes:
        shapes = cmds.listRelatives(node, allDescendents=True, type="mesh", fullPath=True) or []
        if cmds.nodeType(node) == "mesh":
            shapes.append(node)
        for shape in shapes:
            parent = cmds.listRelatives(shape, parent=True, fullPath=True)
            if parent and parent[0] not in out:
                out.append(parent[0])
    return out


def preflight(nodes: list[str], gltf: bool = False) -> tuple[list[str], list[str]]:
    """Problems of every mesh under the nodes, skin ones too: (blocking, the rest), each led by
    the mesh name."""
    blocking = []
    issues = []
    for transform in mesh_transforms(nodes):
        name = display_name(transform)
        for problem in shape_problems(transform, gltf):
            (blocking if problem.blocking else issues).append(f"{name}: {problem.text}")
        shown = cmds.listRelatives(transform, shapes=True, type="mesh", fullPath=True) or []
        for shape in shown:
            if cmds.getAttr(shape + ".intermediateObject"):
                continue
            issues.extend(f"{name}: {line}" for line in audit_skin(shape)[1])
            locked = locked_normals(shape)
            if locked:
                issues.append(
                    f"{name}: {locked} locked normals: the file keeps them, with a vertex for "
                    "each different normal at a corner. Unlocking "
                    f"(`cmds.polyNormalPerVertex('{name}', unFreezeNormal=True)`) gives the "
                    "shading back to soft and hard edges and can change the look: compare a "
                    "picture before and after"
                )
    return blocking, issues
