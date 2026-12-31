"""`bmaya diff --save` and `--against FILE.npz`: the skin of two scenes over the same poses."""

from __future__ import annotations

import rig_sample
from checks_riglimits import state_of_scene
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of
from maya import cmds

SAVE = "save_skin_poses"
AGAINST = "compare_skin_poses"
HELPER = "hip_helper_l"


def bookmark(name: str, start: float, end: float) -> None:
    node = cmds.createNode("timeSliderBookmark")
    cmds.setAttr(node + ".name", name, type="string")
    cmds.setAttr(node + ".timeRangeStart", start)
    cmds.setAttr(node + ".timeRangeStop", end)


def hero(helper_under: str = "thigh_l", start: float = 0.0) -> None:
    """The biped with a helper joint in the hip that holds the skin around it, and a kick of 20
    frames. Under another joint the helper stands at the same place in the bind pose."""
    rig_sample.biped()
    cmds.select(clear=True)
    cmds.joint(name=HELPER, position=rig_sample.place_of("thigh_l"))
    cmds.parent(HELPER, helper_under)
    skin = cmds.ls(type="skinCluster")[0]
    cmds.skinCluster(skin, edit=True, addInfluence=HELPER, weight=0.0)
    y = rig_sample.place_of("thigh_l")[1]
    for vertex in range(cmds.polyEvaluate("body", vertex=True)):
        plug = f"body.vtx[{vertex}]"
        at = cmds.pointPosition(plug, world=True)
        if abs(at[1] - y + 6.0) < 9.0 and 1.0 < at[0] < 30.0:
            cmds.skinPercent(skin, plug, transformValue=[(HELPER, 1.0)])
    for frame, height, ahead in ((0, 0.0, 0.0), (10, 30.0, 45.0), (20, 0.0, 0.0)):
        at = start + frame
        cmds.setKeyframe("leg_l_ctrl", attribute="translateY", time=at, value=height)
        cmds.setKeyframe("leg_l_ctrl", attribute="translateZ", time=at, value=ahead)
    bookmark("kick", start, start + 20)
    cmds.currentTime(start)
    cmds.select(clear=True)


def kept(command: str, **params: object) -> dict:
    """The call with the scene looked over before and after."""
    before = state_of_scene()
    result = assert_read_only(command, **params)
    after = state_of_scene()
    changed = [key for key in before if before[key] != after[key]]
    assert not changed, (changed[:5], before[changed[0]], after[changed[0]])
    return result


def path_to(name: str) -> str:
    return str(WORK_DIR / f"{name}.npz").replace("\\", "/")


def check_slid_skin() -> str:
    path = path_to("kick")
    hero()
    cmds.select("leg_l_ctrl")
    saved = kept(SAVE, path=path, clip="kick", poses=["leg_r_ctrl.tz=40 leg_r_ctrl.ty=20"])
    assert saved["states"] == 22, saved
    assert "thinned" not in saved, saved

    hero(start=100.0)
    same = kept(AGAINST, path=path)
    assert same["ok"], same["issues"]
    assert same["worst"]["items"] == [], same
    assert same["states"] == {"compared": 22, "of": 22}, same
    assert same["clips"] == {"kick": {"file": [0, 20], "here": [100, 120]}}, same

    hero("pelvis")
    found = kept(AGAINST, path=path, image=True)
    worst = found["worst"]["items"][0]
    assert worst["mesh"] == "body", worst
    assert worst["state"].startswith("kick "), worst
    assert worst["near"] == HELPER, worst
    assert worst["parent"] == {"was": "thigh_l", "now": "pelvis"}, worst
    assert worst["distance"] > 3.0, worst
    assert found["issues"][0].startswith(f"body is {worst['distance']} cm off"), found
    assert pixels_of(found["path"]).shape[1] == found["width"]
    return f"{worst['distance']} cm at {worst['state']}, quiet when equal, {found['seconds']} s"


def check_other_scene() -> str:
    """A namespace, other faces, meshes without a pair, a pose that cannot be held."""
    path = path_to("poses")
    hero()
    cmds.polySphere(name="ball", radius=5.0)
    cmds.move(60, 20, 0, "ball")
    cmds.polyCube(name="only_before")
    call(SAVE, path=path, poses=["leg_l_ctrl.tz=40", "leg_l_ctrl.ty=30", "cog_ctrl.ty=-5"])

    hero()
    cmds.polySphere(name="ball", radius=5.0, subdivisionsX=30, subdivisionsY=30)
    cmds.move(60, 20, 0, "ball")
    cmds.polyMoveVertex("ball.vtx[200]", translateY=2.0)
    cmds.polyCube(name="only_here")
    cmds.setAttr("cog_ctrl.ty", lock=True)
    cmds.namespace(add="new")
    for node in ("leg_l_ctrl", "body"):
        cmds.rename(node, f"new:{node}")
    found = kept(AGAINST, path=path)
    by = {row["name"]: row["by"] for row in found["meshes"]["items"]}
    assert by == {"new:body": "vertices", "ball": "surface"}, by
    rows = [(row["mesh"], row["vertex"]) for row in found["worst"]["items"]]
    assert rows == [("ball", 200)], found["worst"]
    assert found["states"] == {"compared": 2, "of": 3}, found
    assert "locked" in found["missing"]["items"][0]["why"], found["missing"]
    assert found["unpaired"]["file"]["items"] == ["only_before"], found["unpaired"]
    assert found["unpaired"]["here"]["items"] == ["only_here"], found["unpaired"]
    assert not found["ok"], found
    expect_error(AGAINST, "bmaya diff", path=path_to("none"))
    return f"poses in a namespace, {found['worst']['items'][0]['distance']} cm on other faces"


CHECKS = [
    (SAVE, check_slid_skin),
    (AGAINST, check_other_scene),
]
