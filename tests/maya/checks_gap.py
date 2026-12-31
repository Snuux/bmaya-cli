"""`bmaya diff` for meshes whose vertices do not pair up: the distance between the surfaces."""

from __future__ import annotations

import maya.api.OpenMaya as om
import numpy as np
from harness import assert_read_only, call, pixels_of
from maya import cmds

RADIUS = 50.0
BUMP = np.array((0.0, 0.0, RADIUS))
DENT = np.array((RADIUS, 0.0, 0.0))


def ball(name: str, around: int, *lumps: tuple[np.ndarray, float]) -> str:
    """A ball with lumps of 4 cm around the given places, that high."""
    cmds.polySphere(name=name, radius=RADIUS, subdivisionsX=around, subdivisionsY=around, ch=False)
    selection = om.MSelectionList()
    selection.add(name)
    mesh = om.MFnMesh(selection.getDagPath(0))
    points = np.array(mesh.getPoints())[:, :3]
    out = points / np.linalg.norm(points, axis=1, keepdims=True)
    for at, height in lumps:
        away = np.linalg.norm(points - at, axis=1)
        points = points + out * (height * np.clip(1.0 - away / 4.0, 0.0, 1.0))[:, None]
    mesh.setPoints([om.MPoint(*each) for each in points])
    mesh.updateSurface()
    return name


def check_small_place() -> str:
    cmds.file(new=True, force=True)
    ball("scan", 240, (BUMP, 3.0), (DENT, -2.0))
    ball("retopo", 40)
    found = assert_read_only("diff_mesh", name="retopo", against="scan", image=True, max_size=1600)
    assert found["topology_changed"], found
    assert found["surface"]["to_other"]["median"] < 0.2, found["surface"]
    first, second = found["worst"]["items"][:2]
    assert abs(first["distance"] - 3.0) < 0.2, first
    assert (first["side"], second["side"]) == ("inside", "outside"), found["worst"]
    assert np.linalg.norm(np.array(first["other_at"]) - BUMP) < 4.0, first
    assert np.linalg.norm(np.array(second["at"]) - DENT) < 3.0, second
    assert len(found["issues"]) == 2, found["issues"]
    assert "inside scan" in found["issues"][0], found["issues"]
    assert pixels_of(found["path"]).shape[1] == found["width"]

    ball("plain", 240)
    quiet = call("diff_mesh", name="retopo", against="plain")
    assert "issues" not in quiet, quiet
    return f"{first['distance']} cm on a mesh {found['surface']['to_other']['median']} cm off"


def check_mark_and_place() -> str:
    """A mark of other faces is compared too; a hole and a mesh that stands elsewhere are told."""
    cmds.file(new=True, force=True)
    ball("body", 60)
    cmds.currentUnit(linear="m")
    call("diff_mesh", name="body", mark=True)
    cmds.polyReduce("body", percentage=60, constructionHistory=False)
    reduced = call("diff_mesh", name="body")
    assert reduced["surface"]["unit"] == "m", reduced["surface"]
    assert 0.0 < reduced["surface"]["to_other"]["max"] < 0.02, reduced["surface"]
    assert "issues" not in reduced, reduced["issues"]

    cmds.currentUnit(linear="cm")
    ball("open", 60)
    cmds.delete("open.f[3400:3599]")
    hole = call("diff_mesh", name="open", against="body")
    first = hole["worst"]["items"][0]
    assert (first["side"], first["from"]) == ("beside", "body"), first
    assert "past the edge of open" in hole["issues"][0], hole["issues"]

    cmds.move(200, 0, 0, "open")
    away = call("diff_mesh", name="open", against="body")
    assert "stand" in away["issues"][0] and len(away["issues"]) == 1, away["issues"]
    assert not {"surface", "worst", "next"} & set(away), away
    cmds.file(new=True, force=True)
    return f"{reduced['surface']['to_other']['max']} m after a reduce, {hole['issues'][0]}"


def check_joint_of_a_skin() -> str:
    """`near` names the joint of a skinned mesh, and none once history changed its vertices."""
    cmds.file(new=True, force=True)
    ball("scan", 120, (BUMP, 3.0))
    ball("skinned", 40)
    joints = []
    for name, z in (("joint_back", -40), ("joint_front", 40)):
        cmds.select(clear=True)
        joints.append(cmds.joint(name=name, position=(0, 0, z)))
    cmds.skinCluster(joints, "skinned", toSelectedBones=True)
    near = call("diff_mesh", name="skinned", against="scan")
    assert near["worst"]["items"][0]["near"] == "joint_front", near["worst"]
    assert "near joint_front" in near["issues"][0], near["issues"]
    cmds.polyReduce("skinned", percentage=30)
    after = call("diff_mesh", name="skinned", against="scan")
    assert "near" not in after["worst"]["items"][0], after["worst"]
    cmds.file(new=True, force=True)
    return near["issues"][0]


def check_place_inside_a_long_face() -> str:
    """The nearest vertex of a face a metre long says little about a dent in its middle."""
    cmds.file(new=True, force=True)
    plank = {"width": 120, "height": 20, "axis": (0, 1, 0), "constructionHistory": False}
    cmds.polyPlane(name="plank", subdivisionsX=1, subdivisionsY=2, **plank)
    cmds.polyPlane(name="dented", subdivisionsX=60, subdivisionsY=10, **plank)
    middle = "dented.vtx[{}]".format(61 * 3 + 30)
    cmds.move(0, 2, 0, middle, relative=True)
    found = call("diff_mesh", name="plank", against="dented")
    first = found["worst"]["items"][0]
    assert abs(first["face_long"] - np.hypot(120, 10)) < 0.1 and first["face"] in (0, 1), first
    corners = cmds.polyListComponentConversion(f"plank.f[{first['face']}]", toVertex=True)
    low = cmds.exactWorldBoundingBox(corners)
    assert low[2] <= cmds.pointPosition(middle)[2] <= low[5], (first, low)
    assert f"inside face {first['face']}" in found["issues"][0], found["issues"]
    assert "--fit near:" in found["next"], found["next"]
    cmds.file(new=True, force=True)
    return found["issues"][0]


CHECKS = [
    ("diff_mesh inside a long face", check_place_inside_a_long_face),
    ("diff_mesh surfaces", check_small_place),
    ("diff_mesh surfaces of a mark", check_mark_and_place),
    ("diff_mesh surfaces of a skin", check_joint_of_a_skin),
]
