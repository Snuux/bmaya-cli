"""What `cleanup` fixes, and what it must leave exactly as it was."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import maya.api.OpenMaya as om
from harness import call
from maya import cmds


def mesh_of(name: str) -> om.MFnMesh:
    shape = cmds.listRelatives(name, shapes=True, fullPath=True, noIntermediate=True)[0]
    return om.MFnMesh(om.MSelectionList().add(shape).getDagPath(0))


def creases(read: Callable[[], tuple[om.MUintArray, om.MDoubleArray]]) -> list[list[float]]:
    try:
        return [list(values) for values in read()]
    except RuntimeError:  # the mesh has no creases
        return []


def state(name: str) -> dict[str, Any]:
    """Everything of a mesh that a cleanup must not touch on a clean one."""
    mesh = mesh_of(name)
    sets = mesh.getUVSetNames()
    engines, assigned = mesh.getConnectedShaders(0)
    return {
        "points": [(round(p.x, 6), round(p.y, 6), round(p.z, 6)) for p in mesh.getPoints()],
        "faces": [list(mesh.getPolygonVertices(face)) for face in range(mesh.numPolygons)],
        "uvs": [[list(values) for values in mesh.getUVs(one)] for one in sets],
        "face_uvs": [[list(values) for values in mesh.getAssignedUVs(one)] for one in sets],
        "current_set": mesh.currentUVSetName(),
        "hard": [not mesh.isEdgeSmooth(edge) for edge in range(mesh.numEdges)],
        "edge_creases": creases(mesh.getCreaseEdges),
        "vertex_creases": creases(mesh.getCreaseVertices),
        "colors": {
            one: [(c.r, c.g, c.b) for c in mesh.getFaceVertexColors(one)]
            for one in mesh.getColorSetNames()
        },
        "materials": [om.MFnDependencyNode(engine).name() for engine in engines],
        "assigned": list(assigned),
        "history": [
            cmds.nodeType(node) for node in cmds.listHistory(name, pruneDagObjects=True) or []
        ],
    }


def dressed(name: str) -> str:
    """Creases, a colour set, a second current UV set, two materials and hard edges."""
    cmds.polyCrease(name + ".e[0:3]", value=2)
    cmds.polyCrease(name + ".vtx[0]", vertexValue=2)
    cmds.polyColorSet(name, create=True, colorSet="paint")
    cmds.polyColorPerVertex(name + ".vtx[0:5]", rgb=(1, 0, 0))
    cmds.polyUVSet(name, copy=True, uvSet="map1", newUVSet="second")
    cmds.polyUVSet(name, currentUVSet=True, uvSet="second")
    shader = cmds.shadingNode("lambert", asShader=True)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    cmds.sets(name + ".f[0:2]", edit=True, forceElement=group)
    cmds.polySoftEdge(name, angle=30, constructionHistory=False)
    cmds.delete(name, constructionHistory=True)
    return name


def cube(name: str, **options: float) -> str:
    return cmds.polyCube(name=name, constructionHistory=False, **options)[0]


def united(name: str, *parts: str) -> str:
    return cmds.polyUnite(*parts, constructionHistory=False, name=name)[0]


def card(name: str = "card") -> str:
    """A double-sided card: two planes on each other, facing opposite ways."""
    front = cmds.polyPlane(subdivisionsX=2, subdivisionsY=2, constructionHistory=False)[0]
    back = cmds.duplicate(front)[0]
    cmds.polyNormal(back, normalMode=0, constructionHistory=False)
    return united(name, front, back)


def check_cleanup_leaves_clean() -> str:
    cmds.file(new=True, force=True)
    makes: dict[str, Callable[[], str]] = {
        "cube": lambda: dressed(cube("m")),
        "sphere": lambda: dressed(cmds.polySphere(name="m", constructionHistory=False)[0]),
        "torus": lambda: dressed(cmds.polyTorus(name="m", constructionHistory=False)[0]),
        "plane": lambda: dressed(cmds.polyPlane(name="m", constructionHistory=False)[0]),
        "tiny cube": lambda: cube("m", width=0.001, height=0.001, depth=0.001),
        "tiny sphere": lambda: cmds.polySphere(
            name="m", radius=0.05, subdivisionsX=60, subdivisionsY=60, constructionHistory=False
        )[0],
    }
    for label, make in makes.items():
        name = make()
        before = state(name)
        for ngons in (False, True):
            call("cleanup_mesh", name=name, ngons=ngons)
            changed = [key for key, value in state(name).items() if value != before[key]]
            assert not changed, (label, ngons, changed)
        cmds.delete(name)
    capped = dressed(cmds.polyCylinder(name="m", subdivisionsCaps=0, constructionHistory=False)[0])
    before = state(capped)
    call("cleanup_mesh", name=capped)
    assert state(capped) == before, "n-gons or their mesh changed without --ngons"

    # Non-manifold after the weld; splitting it would open every face of both cubes.
    pair = [cube("low"), cube("high")]
    cmds.move(1, 1, 0, pair[1])
    edge = welded(united("edge", *pair))
    before = state(edge)
    call("cleanup_mesh", name=edge)
    assert state(edge) == before, "cubes sharing an edge were pulled apart"

    other = cube("other")
    cmds.select(other)
    for name in (card(), united("two", cube("a"), cube("b"))):
        cmds.select(other)
        before = state(name)
        fixed = call("cleanup_mesh", name=name)
        assert fixed["double_sided"] and fixed["before"] == fixed["after"], fixed
        after = state(name)
        for key in ("points", "faces", "face_uvs", "assigned"):
            assert after[key] == before[key], (name, key)
        assert cmds.ls(selection=True) == [other], cmds.ls(selection=True)
    return f"{len(makes) + 1} clean meshes and two doubled ones unchanged, selection kept"


def area_by_material(name: str) -> dict[str, float]:
    mesh = mesh_of(name)
    engines, assigned = mesh.getConnectedShaders(0)
    faces = om.MItMeshPolygon(mesh.dagPath())
    found: dict[str, float] = {}
    while not faces.isDone():
        material = om.MFnDependencyNode(engines[assigned[faces.index()]]).name()
        found[material] = found.get(material, 0.0) + faces.getArea()
        faces.next()
    return {material: round(area, 4) for material, area in found.items()}


def issues(name: str) -> str:
    return " | ".join(call("audit_mesh", names=name)["meshes"][0]["issues"])


def capped_cylinder() -> str:
    return dressed(cmds.polyCylinder(name="m", subdivisionsCaps=0, constructionHistory=False)[0])


def welded(name: str) -> str:
    cmds.polyMergeVertex(name, distance=0.001, constructionHistory=False)
    return name


def welded_card() -> str:
    return welded(card("m"))


def doubled_face() -> str:
    box = cube("box")
    face = cmds.duplicate(box)[0]
    cmds.delete(face + ".f[1:5]")
    return welded(united("m", box, face))


def face_extruded_in_place() -> str:
    box = cube("m")
    cmds.polyExtrudeFacet(box + ".f[0]", constructionHistory=False)
    return box


def split_beside_card() -> str:
    box = cube("box")
    cmds.polySplitVertex(box + ".vtx[0:7]", constructionHistory=False)
    cmds.move(3, 0, 0, box)
    return united("m", box, card())


def check_cleanup_defects() -> str:
    cases: dict[str, tuple[Callable[[], str], str, bool]] = {
        "n-gons": (capped_cylinder, "n-gons", True),
        "welded card": (welded_card, "lamina faces", False),
        "doubled face": (doubled_face, "lamina faces", False),
        "extruded in place": (face_extruded_in_place, "zero-length edges", False),
    }
    for label, (make, issue, ngons) in cases.items():
        cmds.file(new=True, force=True)
        name = make()
        assert issue in issues(name), (label, issues(name))
        areas = area_by_material(name) if ngons else {}
        before = state(name)
        cmds.flushUndo()
        call("cleanup_mesh", name=name, ngons=ngons)
        left = issues(name)
        bad = ("n-gons", "lamina", "zero-", "manifold", "history", "winding", "inward")
        assert not any(text in left for text in bad), (label, left)
        if ngons:
            assert area_by_material(name) == areas, (label, areas, area_by_material(name))
            assert state(name)["current_set"] == "second"
        cmds.undo()
        assert state(name)["faces"] == before["faces"], (label, "one undo")

    cmds.file(new=True, force=True)
    name = split_beside_card()
    fixed = call("cleanup_mesh", name=name)
    assert fixed["before"]["verts"] - fixed["after"]["verts"] == 16, fixed
    assert fixed["double_sided"] == 8, fixed
    return f"{len(cases)} defect kinds cleaned in one undo step, a card beside a split cube kept"


def corners(name: str) -> list[list[tuple[float, float, float]]]:
    """The world points of each face, whatever the vertex numbers."""
    mesh = mesh_of(name)
    points = mesh.getPoints(om.MSpace.kWorld)
    return sorted(
        sorted(
            (round(points[v].x, 4), round(points[v].y, 4), round(points[v].z, 4))
            for v in mesh.getPolygonVertices(face)
        )
        for face in range(mesh.numPolygons)
    )


def weights(name: str) -> set[tuple[tuple[float, ...], tuple[float, ...]]]:
    """(position, weights) of every vertex."""
    cluster = cmds.ls(cmds.listHistory(name), type="skinCluster")[0]
    out = set()
    for index in range(cmds.polyEvaluate(name, vertex=True)):
        vertex = f"{name}.vtx[{index}]"
        position = cmds.pointPosition(vertex, world=True)
        row = cmds.skinPercent(cluster, vertex, query=True, value=True)
        out.add(
            (tuple(round(v, 4) for v in position), tuple(round(w, 4) for w in row)),
        )
    return out


def check_cleanup_skinned() -> str:
    cmds.file(new=True, force=True)
    tube = cmds.polyCylinder(
        name="m", subdivisionsX=8, subdivisionsY=4, subdivisionsCaps=0, constructionHistory=False
    )[0]
    cmds.polySplitVertex(tube + ".vtx[8:15]", constructionHistory=False)
    cmds.select(clear=True)
    low = cmds.joint(name="low", position=(0, -1, 0))
    up = cmds.joint(name="up", position=(0, 0, 0))
    cmds.skinCluster(low, up, tube, toSelectedBones=True)
    cmds.setAttr(up + ".rotateZ", 50)
    bent, skin, count = corners(tube), weights(tube), cmds.polyEvaluate(tube, vertex=True)
    call("cleanup_mesh", name=tube)
    left = cmds.polyEvaluate(tube, vertex=True)
    assert count - left > 8, (count, left)
    assert corners(tube) == bent, "the bent mesh moved"
    assert weights(tube) == skin, "weights changed"
    cmds.setAttr(up + ".rotateZ", -30)
    other = corners(tube)
    cmds.setAttr(up + ".rotateZ", 50)
    call("cleanup_mesh", name=tube, ngons=True)
    assert "n-gons" not in issues(tube) and weights(tube) == skin, issues(tube)
    cmds.setAttr(up + ".rotateZ", -30)
    assert len(corners(tube)) > len(other)
    return f"bent skin kept its shape and weights, {count} vertices to {left}"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("cleanup leaves clean", check_cleanup_leaves_clean),
    ("cleanup defects", check_cleanup_defects),
    ("cleanup skinned", check_cleanup_skinned),
]
