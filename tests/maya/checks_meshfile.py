"""The mesh data file: `export FILE.json` and `file import FILE.json`."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import maya.api.OpenMaya as om
import numpy as np
from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds


def shape_of(node: str) -> str:
    return cmds.listRelatives(node, shapes=True, fullPath=True, noIntermediate=True)[0]


def mesh_of(shape: str) -> om.MFnMesh:
    return om.MFnMesh(om.MSelectionList().add(shape).getDagPath(0))


def facts(node: str) -> dict[str, Any]:
    """What Maya holds of a mesh, read without the code under test."""
    mesh = mesh_of(shape_of(node))
    points = mesh.getPoints(om.MSpace.kWorld)
    counts, connects = mesh.getVertices()
    uvs = {}
    for name in mesh.getUVSetNames():
        us, vs = mesh.getUVs(name)
        per_face, ids = mesh.getAssignedUVs(name)
        uvs[name] = (list(us), list(vs), list(per_face), list(ids))
    faces = cmds.polyEvaluate(node, face=True)
    groups = cmds.listConnections(shape_of(node), type="shadingEngine") or []
    materials = [""] * faces
    for group in set(groups):
        members = cmds.ls(cmds.sets(group, query=True) or [], flatten=True, long=True)
        for member in members:
            if member.split(".")[0] in (shape_of(node), cmds.ls(node, long=True)[0]):
                if ".f[" in member:
                    materials[int(member.split("[")[1][:-1])] = group
                else:
                    materials = [group] * faces
    return {
        "points": np.array([(p.x, p.y, p.z) for p in points]),
        "faces": (list(counts), list(connects)),
        "uvs": uvs,
        "current": mesh.currentUVSetName(),
        # Edge numbers are Maya's own: a rebuilt mesh numbers them anew, so pairs are compared.
        "hard": sorted(
            sorted(mesh.getEdgeVertices(at))
            for at in range(mesh.numEdges)
            if not mesh.isEdgeSmooth(at)
        ),
        "materials": materials,
    }


def same_facts(first: dict[str, Any], second: dict[str, Any]) -> None:
    for key in ("faces", "uvs", "current", "hard", "materials"):
        assert first[key] == second[key], f"{key} differ: {first[key]} != {second[key]}"
    gap = np.abs(first["points"] - second["points"]).max()
    assert gap < 1e-4, f"points differ by {gap}"


def material(name: str, color: tuple[float, float, float]) -> str:
    shader = cmds.shadingNode("lambert", asShader=True, name=name)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    cmds.setAttr(shader + ".color", *color, type="double3")
    return group


def rich_mesh(name: str) -> str:
    """A grid with an n-gon, faces without UVs, two UV sets, hard edges, two materials and
    two blend shapes, one with its target still in the scene."""
    node = cmds.polyPlane(name=name, width=10, height=10, sx=3, sy=3)[0]
    cmds.polyDelEdge(node + ".e[5]", cleanVertices=True, constructionHistory=False)
    cmds.delete(node, constructionHistory=True)
    cmds.polyMapDel(node + ".f[0]", constructionHistory=False)
    cmds.polyUVSet(node, create=True, uvSet="light")
    cmds.polyUVSet(node, currentUVSet=True, uvSet="light")
    cmds.polyPlanarProjection(node + ".f[1:4]", md="y")
    cmds.delete(node, constructionHistory=True)
    cmds.polySoftEdge(node, angle=180, constructionHistory=False)
    cmds.polySoftEdge(node + ".e[0:2]", angle=0, constructionHistory=False)
    for attr, value in (("tx", 3.0), ("ry", 30.0), ("sz", 2.0)):
        cmds.setAttr(f"{node}.{attr}", value)
    red = material("meshfile_red", (0.6, 0.1, 0.1))
    blue = material("meshfile_blue", (0.1, 0.1, 0.6))
    cmds.sets(node, edit=True, forceElement=red)
    cmds.sets(node + ".f[2:4]", edit=True, forceElement=blue)
    up = cmds.duplicate(node, name=name + "_up")[0]
    cmds.move(0, 2, 0, up + ".vtx[1]", relative=True, objectSpace=True)
    side = cmds.duplicate(node, name=name + "_side")[0]
    cmds.move(1, 0, 0.5, side + ".vtx[4:5]", relative=True, objectSpace=True)
    blend = cmds.blendShape(up, side, node, name=name + "_shapes")[0]
    cmds.delete(up)
    cmds.setAttr(f"{blend}.weight[0]", 0.25)
    cmds.select(clear=True)
    return node


def shapes_at(node: str, weights: list[float]) -> np.ndarray:
    blend = cmds.ls(cmds.listHistory(shape_of(node)), type="blendShape")[0]
    held = [cmds.getAttr(f"{blend}.weight[{at}]") for at in range(len(weights))]
    for at, weight in enumerate(weights):
        cmds.setAttr(f"{blend}.weight[{at}]", weight)
    found = facts(node)["points"]
    for at, weight in enumerate(held):
        cmds.setAttr(f"{blend}.weight[{at}]", weight)
    return found


def saved(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def cleared(*patterns: str) -> None:
    found = cmds.ls(*patterns)
    if found:
        cmds.delete(found)


def check_round_trip() -> str:
    node = rich_mesh("meshfile_grid")
    try:
        first_path = WORK_DIR / "grid.json"
        reply = assert_read_only("export_mesh", path=str(first_path), names=node)
        entry = reply["meshes"]["items"][0]
        assert entry["uv_sets"] == ["map1", "light"] and entry["targets"] == 2, entry
        data = saved(first_path)["meshes"][0]
        assert data["rest"] and data["uv_current"] == "light", data["uv_current"]
        assert any(not ids for ids in data["uv_sets"][0]["faces"]), "no face without UVs"
        assert max(len(face) for face in data["faces"]) > 4, "no n-gon"
        before = facts(node)
        posed = shapes_at(node, [1.0, 1.0])
        cleared("meshfile_*")

        made = call("import_mesh", path=str(first_path))
        name = made["imported"]["items"][0]
        assert name == node, name
        cmds.undo()
        assert not cmds.ls("meshfile_*"), f"undo left {cmds.ls('meshfile_*')}"
        cmds.redo()

        # The materials were made again under their own names.
        same_facts(before, facts(name))
        gap = np.abs(shapes_at(name, [1.0, 1.0]) - posed).max()
        assert gap < 1e-4, f"blend shapes differ by {gap}"
        second_path = WORK_DIR / "grid_again.json"
        call("export_mesh", path=str(second_path), names=name)
        first, second = saved(first_path), saved(second_path)
        for key in ("points", "faces", "uv_sets", "uv_current", "hard_edges", "face_materials"):
            assert first["meshes"][0][key] == second["meshes"][0][key], f"{key} changed"
        targets = first["meshes"][0]["blend_shapes"][0]["targets"]
        assert targets == second["meshes"][0]["blend_shapes"][0]["targets"], "targets changed"
        return "points, faces, two UV sets, edges, materials and two targets come back; one undo"
    finally:
        cleared("meshfile_*")


def check_other_unit() -> str:
    """A file from a centimetre, Y-up scene stands at the same place in a metre, Z-up one."""
    node = rich_mesh("meshfile_unit")
    path = WORK_DIR / "unit.json"
    call("export_mesh", path=str(path), names=node)
    before = facts(node)
    posed = shapes_at(node, [1.0, 0.0])
    cleared("meshfile_*")
    unit = cmds.currentUnit(query=True, linear=True)
    up = cmds.upAxis(query=True, axis=True)
    try:
        cmds.currentUnit(linear="m")
        cmds.upAxis(axis="z")
        name = call("import_mesh", path=str(path))["imported"]["items"][0]
        box = cmds.exactWorldBoundingBox(name)
        assert max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) < 1.0, box
        turn = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
        turned = dict(before, points=before["points"] @ turn)
        same_facts(turned, facts(name))
        gap = np.abs(shapes_at(name, [1.0, 0.0]) - posed @ turn).max()
        assert gap < 1e-4, f"blend shape deltas came out wrong by {gap} cm"
        again = WORK_DIR / "unit_again.json"
        call("export_mesh", path=str(again), names=name)
        assert saved(again)["unit"] == "m" and saved(again)["up"] == "z"
        low = np.array(saved(again)["meshes"][0]["points"]) * 100
        assert np.abs(low - np.array(saved(path)["meshes"][0]["points"])).max() < 1e-4
        offsets = saved(path)["meshes"][0]["blend_shapes"][0]["targets"][0]["offsets"]
        metres = saved(again)["meshes"][0]["blend_shapes"][0]["targets"][0]["offsets"]
        assert np.abs(np.array(metres) * 100 - np.array(offsets)).max() < 1e-4, "offsets"

        data = saved(path)
        data["meshes"][0]["points"][0][1] += 50.0
        path.write_text(json.dumps(data), encoding="utf-8")
        reply = call("import_mesh", path=str(path), onto=name)
        assert reply["moved"] == 1 and abs(reply["max_move"] - 0.5) < 1e-4, reply
        call("export_mesh", path=str(again), names=name)
        moved = np.array(saved(again)["meshes"][0]["points"]) * 100
        assert np.abs(moved - np.array(data["meshes"][0]["points"])).max() < 1e-4, "onto in m"
        return "a centimetre Y-up file stands the same in a metre Z-up scene"
    finally:
        cleared("meshfile_*")
        cmds.upAxis(axis=up)
        cmds.currentUnit(linear=unit)


def skinned_tube() -> tuple[str, str]:
    node = cmds.polyCylinder(name="meshfile_tube", radius=1, height=8, sa=8, sh=4)[0]
    cmds.select(clear=True)
    low = cmds.joint(name="meshfile_low", position=(0, -4, 0))
    cmds.joint(name="meshfile_high", position=(0, 0, 0))
    cmds.skinCluster(low, "meshfile_high", node, toSelectedBones=True)
    cmds.select(clear=True)
    return node, "meshfile_high"


def check_onto_skinned() -> str:
    node, joint = skinned_tube()
    try:
        cmds.setAttr(joint + ".rz", 40)
        posed = facts(node)["points"]
        path = WORK_DIR / "tube.json"
        call("export_mesh", path=str(path), names=node)
        data = saved(path)
        mesh = data["meshes"][0]
        assert mesh["rest"] and abs(max(p[0] for p in mesh["points"]) - 1) < 1e-4, "posed"
        mesh["points"] = [[p[0] * 2, p[1], p[2] * 2] for p in mesh["points"]]
        mesh["uv_sets"][0]["uvs"] = [[u * 0.5, v] for u, v in mesh["uv_sets"][0]["uvs"]]
        wide = WORK_DIR / "tube_wide.json"
        wide.write_text(json.dumps(data), encoding="utf-8")
        cluster = cmds.ls(cmds.listHistory(shape_of(node)), type="skinCluster")[0]
        weights = cmds.skinPercent(cluster, node + ".vtx[5]", query=True, value=True)
        before = facts(node)

        reply = call("import_mesh", path=str(wide), onto=node)
        assert reply["rest"] and reply["uv_sets"] == ["map1"] and reply["moved"] > 30, reply
        after = facts(node)
        assert abs(max(after["uvs"]["map1"][0]) - max(before["uvs"]["map1"][0]) * 0.5) < 1e-5
        assert cmds.ls(cmds.listHistory(shape_of(node)), type="skinCluster") == [cluster]
        assert cmds.skinPercent(cluster, node + ".vtx[5]", query=True, value=True) == weights
        assert after["materials"] == before["materials"]
        assert np.abs(after["points"] - posed).max() > 0.5, "the posed shape did not follow"
        check_path = WORK_DIR / "tube_after.json"
        call("export_mesh", path=str(check_path), names=node)
        got = np.array(saved(check_path)["meshes"][0]["points"])
        assert np.abs(got - np.array(mesh["points"])).max() < 1e-5, "the rest shape is not it"

        cmds.undo()
        same_facts(before, facts(node))
        cmds.redo()
        same_facts(after, facts(node))
        return f"{reply['moved']} points and the UVs go under the skin; one undo takes them back"
    finally:
        cleared("meshfile_*")


def check_onto_plain() -> str:
    """A mesh with construction history takes points too, and they stay after a rebuild."""
    node = cmds.polyCube(name="meshfile_box")[0]
    try:
        path = WORK_DIR / "box.json"
        call("export_mesh", path=str(path), names=node)
        data = saved(path)
        data["meshes"][0]["points"][0] = [-3.0, -0.5, 0.5]
        path.write_text(json.dumps(data), encoding="utf-8")
        reply = call("import_mesh", path=str(path), onto=node)
        assert reply["moved"] == 1 and not reply["rest"], reply
        cmds.dgdirty(allPlugs=True)
        assert cmds.pointPosition(node + ".vtx[0]", local=True) == [-3.0, -0.5, 0.5]
        cmds.undo()
        assert cmds.pointPosition(node + ".vtx[0]", local=True) == [-0.5, -0.5, 0.5]
        return "a point of a mesh with history moves and undo takes it back"
    finally:
        cleared("meshfile_*")


def check_topology_refusal() -> str:
    cube = cmds.polyCube(name="meshfile_cube")[0]
    ball = cmds.polySphere(name="meshfile_ball", sa=8, sh=4)[0]
    try:
        path = WORK_DIR / "cube.json"
        call("export_mesh", path=str(path), names=cube)
        expect_error("import_mesh", "has 26 vertices, the file 8", path=str(path), onto=ball)
        data = saved(path)
        face = data["meshes"][0]["faces"][2]
        data["meshes"][0]["faces"][2] = face[1:] + face[:1]
        data["meshes"][0]["hard_edges"] = []
        path.write_text(json.dumps(data), encoding="utf-8")
        before = facts(cube)
        expect_error("import_mesh", "face 2 is", path=str(path), onto=cube)
        same_facts(before, facts(cube))
        return "other counts and another face are named"
    finally:
        cleared("meshfile_*")


def check_broken_files() -> str:
    cube = cmds.polyCube(name="meshfile_cube")[0]
    path = WORK_DIR / "broken.json"
    call("export_mesh", path=str(path), names=cube)
    good = saved(path)
    cleared("meshfile_*")

    def broken(change: Callable[[dict[str, Any]], object], said: str) -> None:
        data = json.loads(json.dumps(good))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")
        nodes = cmds.ls()
        expect_error("import_mesh", said, path=str(path))
        assert cmds.ls() == nodes, f"{said}: the scene changed"

    second = json.loads(json.dumps(good["meshes"][0]))
    second["faces"][3] = [0, 1, 99]
    broken(lambda data: data["meshes"].append(second), "meshes[1].faces[3]")
    broken(lambda data: data["meshes"][0]["points"].pop(), "is 7, not a number from 0 to 6")
    broken(lambda data: data["meshes"][0]["uv_sets"][0]["faces"].pop(), "lists 5 faces")
    broken(lambda data: data.update(format="other"), "format")
    broken(lambda data: data["meshes"][0]["face_materials"].__setitem__(0, 4), "face_materials")
    path.write_text('{"format": "bmaya-mesh", ', encoding="utf-8")
    nodes = cmds.ls()
    expect_error("import_mesh", "not JSON", path=str(path))
    assert cmds.ls() == nodes
    expect_error("import_mesh", "Check the path", path=str(WORK_DIR / "missing.json"))
    return "a broken file names its place and leaves no node"


def check_refusals() -> str:
    cube = cmds.polyCube(name="meshfile_cube")[0]
    try:
        cmds.select(clear=True)
        expect_error(
            "export_mesh",
            "Nothing is selected",
            path=str(WORK_DIR / "no.json"),
            selection_only=True,
        )
        expect_error("export_mesh", "No meshes", path=str(WORK_DIR / "no.json"), names="persp")
        assert not (WORK_DIR / "no.json").exists()
        group = cmds.group(cube, name="meshfile_group")
        other = cmds.polyCube(name="meshfile_other")[0]
        cmds.parent(other, group)
        reply = call("export_mesh", path=str(WORK_DIR / "two.json"), names=group)
        assert reply["meshes"]["total"] == 2, reply
        return "a group saves both meshes; nothing to save is refused"
    finally:
        cleared("meshfile_*")


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("export_mesh", check_refusals),
    ("import_mesh", check_round_trip),
    ("mesh file in another unit", check_other_unit),
    ("mesh file onto a skin", check_onto_skinned),
    ("mesh file onto a plain mesh", check_onto_plain),
    ("mesh file topology", check_topology_refusal),
    ("mesh file broken", check_broken_files),
]
