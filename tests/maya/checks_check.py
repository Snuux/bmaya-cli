"""`bmaya skin --check`: what would spoil a skin, named before it is made."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from typing import Any
from unittest import mock

import body_sample
import numpy as np
from body_sample import Sample
from checks_bind import make_joints, make_mesh, points
from harness import assert_read_only, call, expect_error
from maya import cmds

FINGERS = [f"{name}_0{part}_l" for name in ("index", "middle", "pinky") for part in (1, 2, 3)]


def dense() -> Sample:
    with mock.patch.object(body_sample, "RING_STEP", 0.7):
        return body_sample.body()


def build(sample: Sample) -> None:
    cmds.file(new=True, force=True)
    cuts = np.cumsum(sample.counts)[:-1]
    faces = [tuple(face) for face in np.split(np.array(sample.corners), cuts)]
    make_mesh("body", sample.points, faces)
    make_joints(sample.names, np.array(sample.parents), sample.at)


@contextlib.contextmanager
def aside(names: list[str], step: list[float]) -> Iterator[None]:
    """The joints beside their places, their children left where they are."""
    for name in names:
        cmds.move(*step, name, relative=True, worldSpace=True, preserveChildPosition=True)
    yield
    for name in reversed(names):
        back = [-value for value in step]
        cmds.move(*back, name, relative=True, worldSpace=True, preserveChildPosition=True)


def check(**params: object) -> dict[str, Any]:
    joints = cmds.ls(type="joint")
    stood = [cmds.getAttr(joint + ".worldMatrix[0]") for joint in joints], points("body").tolist()
    nodes = set(cmds.ls(long=True))
    reply = assert_read_only("check_skin", name="body", **params)
    assert set(cmds.ls(long=True)) == nodes, "the check left nodes behind"
    now = [cmds.getAttr(joint + ".worldMatrix[0]") for joint in joints], points("body").tolist()
    assert now == stood, "the check moved something"
    return reply


def issues(reply: dict[str, Any]) -> dict[str, str]:
    return {row.get("joint", ""): row["issue"] for row in reply["worst"]["items"]}


def check_good_body() -> str:
    sample = dense()
    build(sample)
    cmds.select("body")
    reply = check(root="pelvis")
    assert reply["issues"] == [] and reply["worst"]["total"] == 0, reply
    assert reply["next"] == "`bmaya skin body --bind pelvis`", reply["next"]
    assert "notes" not in reply, reply["notes"]
    return f"{reply['joints']} joints, nothing found"


def check_joints_aside() -> str:
    sample = dense()
    build(sample)
    with aside(FINGERS, [0.0, 0.0, 2.0]):
        reply = check(limit=4, root="auto")
        assert reply["worst"]["shown"] == 4 and reply["worst"]["total"] == 9, reply["worst"]
        whole = check(limit=20)
        assert sorted(issues(whole)) == sorted(FINGERS), whole
        for row in whole["worst"]["items"]:
            true = sample.at[sample.names.index(row["joint"])]
            assert np.allclose(row["to"], true, atol=0.01) and abs(row["off"] - 2.0) < 0.01, row

        cmds.currentUnit(linear="m")
        try:
            row = check(limit=1)["worst"]["items"][0]
            true = sample.at[sample.names.index(row["joint"])] / 100.0
            assert np.allclose(row["to"], true, atol=0.001) and abs(row["off"] - 0.02) < 1e-3, row
        finally:
            cmds.currentUnit(linear="cm")

        picture = check(image=True, max_size=1200)
        assert os.path.getsize(picture["path"]) > 10_000, picture
        os.remove(picture["path"])

        bound = call("bind_skin", name="body", root="pelvis")
        told = [line for line in bound["issues"] if "--check pelvis" in line]
        assert len(told) == 1 and "outside the body" in told[0], bound["issues"]
        cmds.undo()
        assert "--mend" in whole["next"] and "9 joints" in whole["next"], whole["next"]
    return f"{len(FINGERS)} finger joints 2 cm aside, each with its place"


def matrices(joints: list[str]) -> np.ndarray:
    return np.array([cmds.getAttr(joint + ".worldMatrix[0]") for joint in joints])


def check_mend() -> str:
    """All joints go back at once, whoever hangs below whom, and nothing else moves or turns."""
    build(dense())
    joints = cmds.ls(type="joint")
    good = matrices(joints)
    picked = ["index_01_l", "index_02_l", "shin_l", "lowerarm_r"]
    for unit, scale in (("cm", 1.0), ("m", 0.01)):
        cmds.currentUnit(linear=unit)
        try:
            with aside(picked, [0.0, 0.0, 2.0 * scale]):
                wrong = matrices(joints)
                reply = call("mend_joints", name="body", root="pelvis")
                moved = [row["joint"] for row in reply["moved"]["items"]]
                assert sorted(moved) == sorted(picked), reply
                assert reply["issues"] == [] and "--bind pelvis" in reply["next"], reply
                gap = np.abs(matrices(joints) - good).max()
                assert gap < 0.02, f"off by {gap}"
                cmds.undo()
                assert np.allclose(matrices(joints), wrong, atol=1e-9), "undo left something"
        finally:
            cmds.currentUnit(linear="cm")
    assert call("mend_joints", name="body")["moved"]["total"] == 0
    return f"{len(picked)} joints back within {gap:.3f} cm"


def check_mend_refuses() -> str:
    build(dense())
    cmds.polyCube(name="glove")
    with aside(["index_02_l"], [0.0, 0.0, 2.0]):
        stood = matrices(cmds.ls(type="joint"))
        cmds.setKeyframe("index_03_l", attribute="translateX")
        expect_error("mend_joints", "without the animation", name="body")
        cmds.delete(cmds.listConnections("index_03_l.translateX", type="animCurve"))

        cmds.setAttr("index_02_l.translateX", lock=True)
        reply = call("mend_joints", name="body")
        assert reply["moved"]["total"] == 0, reply
        assert "locked" in reply["skipped"]["items"][0]["why"] and "skipped" in reply["next"]
        cmds.setAttr("index_02_l.translateX", lock=False)

        cmds.skinCluster("index_02_l", "glove", toSelectedBones=True, name="glove_skin")
        expect_error("mend_joints", "'glove', edit=True, unbind=True", name="body")
        cmds.skinCluster("glove", edit=True, unbind=True)
        assert np.allclose(matrices(cmds.ls(type="joint")), stood), "a refusal moved something"

        call("bind_skin", name="body", root="pelvis")
        expect_error("mend_joints", "'body', edit=True, unbind=True", name="body")
        assert "--rebind --keep-shape" in call("check_skin", name="body")["next"]
    return "keys, a lock and a skin"


def check_picture_shows_every_place() -> str:
    build(dense())
    with aside(["index_02_l", "lowerarm_r"], [0.0, 0.0, 3.0]):
        one = check(image=True, max_size=900)
    assert sorted(one["pictured"]) == ["index_02_l", "lowerarm_r"], one["pictured"]
    assert len(one["views"]) == 2, one["views"]
    # The step goes along z, which the front view does not see.
    assert all("front" not in views and "persp" in views for views in one["views"]), one["views"]
    tile = one["width"] // 3
    assert 2 * tile < one["height"] < 3 * tile, (one["width"], one["height"])
    os.remove(one["path"])
    return f"{one['width']}x{one['height']} for two places"


def check_few_loops() -> str:
    build(body_sample.body())
    reply = check(root="pelvis", limit=20)
    assert set(issues(reply).values()) == {"loops"} and reply["worst"]["total"] == 16, reply
    row = reply["worst"]["items"][0]
    assert len(row["edges"]) == body_sample.SIDES_ROUND, row
    for edge in row["edges"]:
        ends = cmds.polyListComponentConversion(f"body.e[{edge}]", fromEdge=True, toVertex=True)
        spots = [cmds.pointPosition(vertex) for vertex in cmds.ls(ends, flatten=True)]
        gaps = np.linalg.norm(np.array(spots) - row["at"], axis=1)
        assert gaps.max() < 3.0, f"edge {edge} is not at {row['joint']}"

    script = reply["next"].partition('bmaya exec "')[2].partition('"`')[0]
    count = cmds.polyEvaluate("body", vertex=True)
    exec(script, {"cmds": cmds})
    added = cmds.polyEvaluate("body", vertex=True) - count
    assert added == body_sample.SIDES_ROUND, f"the command added {added} vertices"
    return f"16 finger bends, one loop is {added} vertices"


def check_other_faults() -> str:
    build(dense())
    cmds.polyNormal("body.f[50]", normalMode=0, constructionHistory=False)
    assert issues(check()) == {"": "normals"}
    cmds.polyNormal("body.f[50]", normalMode=0, constructionHistory=False)

    with aside(["shin_l"], [0.0, 0.0, 2.0]):
        assert issues(check()) == {"shin_l": "sides"}
    cmds.select("lowerarm_l")
    cmds.joint(name="extra", position=cmds.xform("lowerarm_l", q=True, ws=True, t=True))
    cmds.select(clear=True)
    reply = check()
    assert issues(reply) == {"extra": "one place"} and "--skip extra" in reply["next"], reply
    assert issues(check(skip="extra")) == {}
    return "normals, sides, two joints in one place"


def check_skinned_body() -> str:
    """A skinned mesh is checked at its bind pose, however it stands now."""
    build(dense())
    call("bind_skin", name="body", root="pelvis")
    cmds.setAttr("lowerarm_l.rotateZ", 60)
    reply = check()
    assert reply["issues"] == [] and "bind pose" in reply["notes"][0], reply
    assert "--bend" in reply["next"], reply
    expect_error("check_skin", "bmaya bones body --bind", name="body", image=True)
    return "posed arm, nothing found"


def check_what_is_no_body() -> str:
    build(dense())
    expect_error("check_skin", "--skip", name="body", skip="body")
    expect_error("check_skin", "ROLE=JOINT", name="body", role="elbow=shin_l")
    cmds.polyCube(name="crate", height=20)
    cmds.select(clear=True)
    cmds.joint(name="crate_root", position=(0, -10, 0))
    cmds.joint(name="crate_lid", position=(0, 10, 0))
    expect_error("check_skin", "--check", name="crate")
    reply = assert_read_only("check_skin", name="crate", root="crate_root")
    assert reply["issues"] == [] and "no arms or legs" in reply["notes"][0], reply
    return "a crate gets a note"


CHECKS = [
    ("check_skin", check_good_body),
    ("check_skin joints", check_joints_aside),
    ("mend_joints", check_mend),
    ("mend_joints refuses", check_mend_refuses),
    ("check_skin picture", check_picture_shows_every_place),
    ("check_skin loops", check_few_loops),
    ("check_skin faults", check_other_faults),
    ("check_skin skinned", check_skinned_body),
    ("check_skin crate", check_what_is_no_body),
]
