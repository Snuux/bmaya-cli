"""`bmaya skin --helpers`: joints for bends and rolls, how they follow, and how they go again."""

from __future__ import annotations

import json
from typing import Any
from unittest import mock

import body_sample
import numpy as np
import rig_sample
from bmaya_bridge import bodyposes, helperjoints
from bmaya_bridge.handlers import bend as bend_handler
from checks_bend import build, scene_state
from checks_bind import points
from harness import WORK_DIR, call, expect_error
from maya import cmds

DRIVERS = ("multMatrix", "blendMatrix", "decomposeMatrix", "composeMatrix")
FLOATS = 1e-4
"""Points of a mesh are floats: this is as near as they get at the size of a body."""
TINY_LOST = 1e-4
"""A bind writes no weights under a millionth, so two binds differ by some of those."""
FOREARM = ("lowerarm_twist_01_l", "lowerarm_twist_02_l")


def skin_weights(mesh: str = "body") -> dict[str, np.ndarray]:
    from bmaya_bridge.handlers import helpers
    from bmaya_bridge.handlers.skin import skinned_mesh

    shape, cluster = skinned_mesh(mesh)
    paths, held = helpers.read_weights(cluster, shape)
    return {path.rpartition("|")[2]: held[:, column] for column, path in enumerate(paths)}


def help_body(**params: object) -> dict[str, Any]:
    return call("helper_joints", name="body", **params)


def farthest(one: np.ndarray, other: np.ndarray) -> float:
    return float(np.abs(one - other).max())


def same_weights(one: dict[str, np.ndarray], other: dict[str, np.ndarray]) -> float:
    assert one.keys() == other.keys(), one.keys() ^ other.keys()
    return max(farthest(one[joint], other[joint]) for joint in one)


def volumes(pose: str) -> dict[str, float]:
    path = str(WORK_DIR / "helpers_bend.json")
    call("get_skin_bend", name="body", save=path)
    with open(path, encoding="utf-8") as handle:
        cells = json.load(handle)["cells"]
    return {cell["place"]: cell["volume"] for cell in cells if cell["pose"] == pose}


def matrix(node: str) -> np.ndarray:
    return np.array(cmds.xform(node, query=True, worldSpace=True, matrix=True)).reshape(4, 4)


def check_helpers_keep_volume() -> str:
    build(body_sample.body(), seed=3)
    still, held = points("body"), skin_weights()
    without = {pose: volumes(pose) for pose in ("elbow_140", "knee_140", "forearm_roll_out")}
    cmds.select("head")
    cmds.flushUndo()
    found = help_body()
    assert cmds.ls(selection=True) == ["head"], "it changed the selection"
    assert found["helpers"]["total"] == 16, found
    assert "skipped" not in found, found["skipped"]
    assert not found["issues"], found["issues"]
    assert farthest(points("body"), still) < 1e-9, "the mesh moved in the bind pose"
    now = skin_weights()
    assert farthest(sum(now.values()), np.ones(len(still))) < 1e-9

    half = now["lowerarm_half_l"]
    bones = held["upperarm_l"] + held["lowerarm_l"]
    assert (half <= bones + 1e-9).all(), "the half joint took skin of other joints"
    taken = half > 0.05
    # The arm bends to the front, so the elbow points to the back and the fold is in front.
    assert (still[taken, 2] < 0.5).all(), still[taken, 2].max()

    told = []
    for pose, place in (
        ("elbow_140", "elbow_l"),
        ("knee_140", "knee_l"),
        ("forearm_roll_out", "wrist_l"),
    ):
        was, kept = without[pose][place], volumes(pose)[place]
        assert was + 5.0 < kept < 103.0, (pose, was, kept)
        told.append(f"{pose} {was:.0f} -> {kept:.0f} %")

    cmds.undo()
    assert not cmds.objExists("lowerarm_half_l"), "undo left a joint"
    assert not cmds.ls(type=DRIVERS), "undo left nodes"
    assert same_weights(skin_weights(), held) == 0.0, "undo lost weights"
    return ", ".join(told)


def check_helpers_follow_a_whole_turn() -> str:
    """The roll is shared out evenly from one half turn to the other, however the wrist bends."""
    build(body_sample.body(), seed=5)
    help_body(kinds="twist")
    hand, forearm = matrix("hand_l"), matrix("lowerarm_l")
    axis = bodyposes.unit(hand[3, :3] - forearm[3, :3])
    across = bodyposes.unit(np.cross(axis, (0.0, 0.0, 1.0)))
    rest = {joint: matrix(joint)[:3, :3] for joint in FOREARM}
    worst = 0.0
    for bend in (0.0, 60.0, 110.0):
        for roll in range(-179, 180, 2):
            turn = bodyposes.turned(axis, roll) @ bodyposes.turned(across, bend)
            goal = hand.copy()
            goal[:3, :3] = hand[:3, :3] @ turn
            cmds.xform("hand_l", worldSpace=True, matrix=goal.ravel().tolist())
            for joint, share in zip(FOREARM, (0.45, 0.9), strict=True):
                wanted = rest[joint] @ bodyposes.turned(axis, share * roll)
                worst = max(worst, farthest(matrix(joint)[:3, :3], wanted))
    assert worst < 1e-6, worst

    arm = matrix("upperarm_l")
    axis = bodyposes.unit(forearm[3, :3] - arm[3, :3])
    joint = matrix("upperarm_twist_01_l")
    for roll in (-170, -90, 30, 90, 170):
        goal = arm.copy()
        goal[:3, :3] = arm[:3, :3] @ bodyposes.turned(axis, roll)
        cmds.xform("upperarm_l", worldSpace=True, matrix=goal.ravel().tolist())
        wanted = joint[:3, :3] @ bodyposes.turned(axis, 0.1 * roll)
        assert farthest(matrix("upperarm_twist_01_l")[:3, :3], wanted) < 1e-6, roll
    return f"540 turns of the wrist, off by {worst:.1e} at most"


def check_helpers_in_any_scene() -> str:
    """A skeleton away from its bind pose, a scaled group, meters, and bones that stretch."""
    build(body_sample.body(), seed=7)
    cmds.group("pelvis", name="scaled")
    cmds.xform("scaled", pivots=(0, 0, 0))
    for joint in ("upperarm_l", "lowerarm_r", "thigh_l", "hand_l"):
        cmds.setAttr(f"{joint}.rotate", 20, 30, -25)
    cmds.setAttr("scaled.scale", 2, 2, 2)
    cmds.currentUnit(linear="m")
    help_body()
    cmds.setAttr("scaled.scale", 1, 1, 1)
    for joint in ("upperarm_l", "lowerarm_r", "thigh_l", "hand_l"):
        cmds.setAttr(f"{joint}.rotate", 0, 0, 0)
    cmds.currentUnit(linear="cm")
    off = farthest(points("body"), body_sample.body().points)
    assert off < FLOATS, f"at the bind pose the mesh is {off} off"

    cmds.setAttr("scaled.scale", 2, 2, 2)
    off = farthest(points("body"), 2.0 * body_sample.body().points)
    assert off < FLOATS, f"scaled the mesh is {off} off"
    cmds.setAttr("scaled.scale", 1, 1, 1)

    start = matrix("lowerarm_l")[3, :3]
    bone = np.array(cmds.getAttr("hand_l.translate")[0])
    cmds.setAttr("hand_l.translate", *(1.5 * bone))
    share = np.linalg.norm(matrix(FOREARM[0])[3, :3] - start) / 1.5 / np.linalg.norm(bone)
    assert abs(share - 0.45) < 1e-6, share
    return "bind pose kept from a pose, scaled and in meters; a longer bone spreads its joints"


def check_helpers_go_again() -> str:
    build(body_sample.body())
    still, held = points("body"), skin_weights()
    help_body(kinds="elbow,knee")
    found = help_body(kinds="elbow,twist")
    assert found["helpers"]["total"] == 12, found
    assert any("lowerarm_half_l is there already" in line for line in found["skipped"]["items"])
    path = str(WORK_DIR / "helpers.ma")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii")
    cmds.file(path, open=True, force=True)

    vertex = int(skin_weights()["lowerarm_half_l"].argmax())
    cmds.skinPercent("body_skin", f"body.vtx[{vertex}]", transformValue=[("chest", 0.4)])
    gone = help_body(kinds="off")
    assert gone["removed"]["total"] == 16, gone
    assert gone["changed"] == gone["exact"] + 1, gone
    now = skin_weights()
    assert now["chest"][vertex] == 0.4, "it lost what was painted since"
    assert abs(sum(row[vertex] for row in now.values()) - 1.0) < 1e-9
    assert min(now[joint][vertex] for joint in ("upperarm_l", "lowerarm_l")) > 0.1
    others = np.arange(len(still)) != vertex
    off = max(farthest(now[joint][others], held[joint][others]) for joint in held)
    assert now.keys() == held.keys(), now.keys() ^ held.keys()
    assert off == 0.0, off
    assert farthest(points("body")[others], still[others]) < 1e-9
    assert not cmds.ls(type=DRIVERS), cmds.ls(type=DRIVERS)
    expect_error("helper_joints", "no helper joints", name="body", kinds="off")
    return f"{gone['exact']} vertices have their weights back to the last digit"


def check_helpers_of_two_meshes() -> str:
    """A second mesh on the skeleton takes the joints that are there, and they stay for it."""
    build(body_sample.body())
    cmds.duplicate("body", name="suit")
    cmds.skinCluster(cmds.skinCluster("body", query=True, influence=True), "suit", tsb=True)
    call("edit_skin", name="suit", copy_from="body")
    help_body(kinds="elbow,twist")
    joints = len(cmds.ls(type="joint"))
    call("helper_joints", name="suit", kinds="elbow,twist")
    assert len(cmds.ls(type="joint")) == joints, "it made the joints again"
    cmds.setAttr("lowerarm_l.rotateY", -110)
    cmds.setAttr("hand_l.rotateX", 80)
    off = farthest(points("suit"), points("body"))
    assert off < 1e-6, f"the two meshes part by {off}"

    gone = help_body(kinds="off")
    assert gone["removed"]["total"] == 0 and gone["kept"]["total"] == 14, gone
    gone = call("helper_joints", name="suit", kinds="off")
    assert gone["removed"]["total"] == 14, gone
    return "14 joints for two meshes, gone with the second"


def check_helpers_and_bind_agree() -> str:
    """A bind to a skeleton with helpers gives what helpers after the bind give."""
    build(body_sample.body())
    call("bind_skin", name="body")
    plain = skin_weights()
    help_body()
    after = skin_weights()
    again = call("bind_skin", name="body")
    assert again["helper_joints"]["total"] == 16, again
    assert "helpers" not in again, again["helpers"]
    off = same_weights(skin_weights(), after)
    assert off < TINY_LOST, off
    help_body(kinds="off")
    now = skin_weights()
    off = max(farthest(now[joint], plain.get(joint, np.zeros(1))) for joint in now)
    assert off < TINY_LOST, off

    build(body_sample.body())
    help_body(kinds="elbow")
    found = call("check_skin", name="body")
    named = [row["joint"] for row in found["worst"]["items"] if "joint" in row]
    assert not [name for name in named if "half" in name], named
    return "the same weights both ways; --check does not mind them"


def check_helpers_and_fold() -> str:
    """--fold divides what the two bones hold and leaves the half joint its skin."""
    build(body_sample.body())
    was = volumes("knee_140")["knee_l"]
    help_body()
    before, helped = skin_weights(), volumes("knee_140")["knee_l"]
    found = call("fold_skin", name="body", joint="knee_l", width="1,1")["joints"][0]
    assert "shin_half_l" in found["kept"], found
    assert "thigh_twist_01_l" not in found.get("kept", []), found
    after = skin_weights()
    changed = {joint for joint in after if farthest(after[joint], before[joint]) > 1e-6}
    assert changed and changed <= {"thigh_l", "shin_l", "thigh_twist_01_l", "thigh_twist_02_l"}, (
        changed
    )
    folded = volumes("knee_140")["knee_l"]
    assert folded > was + 5.0, (was, helped, folded)

    gone = help_body(kinds="off")
    total = sum(skin_weights().values())
    assert farthest(total, np.ones(len(total))) < 1e-9
    assert 0 < gone["exact"] < gone["changed"], gone
    return f"knee_140 {was:.0f} -> {helped:.0f} -> {folded:.0f} % after --fold; off cleans up"


def check_helpers_on_a_rig() -> str:
    """IK arms and legs, FK the rest, keys that are there before the helpers."""
    rig_sample.biped()
    for frame, height, ahead in ((0, 0.0, 0.0), (10, 30.0, 45.0), (20, 0.0, 0.0)):
        cmds.setKeyframe("leg_l_ctrl", attribute="translateY", time=frame, value=height)
        cmds.setKeyframe("leg_l_ctrl", attribute="translateZ", time=frame, value=ahead)
    cmds.setKeyframe("arm_l_ctrl", attribute="rotateX", time=0, value=0)
    cmds.setKeyframe("arm_l_ctrl", attribute="rotateX", time=20, value=120)
    cmds.currentTime(0)
    still = points("body")
    help_body()
    assert farthest(points("body"), still) < 1e-6, "the mesh moved"
    turns = []
    for frame in (0, 10, 20):
        cmds.currentTime(frame)
        turns.append(
            [
                np.abs(cmds.getAttr(f"{joint}.rotate")[0]).max()
                for joint in ("shin_half_l", *FOREARM)
            ]
        )
    assert max(turns[0]) < 0.01, turns
    assert turns[1][0] > 20.0, turns
    assert turns[2][2] > 20.0, turns
    state = scene_state()
    call("get_skin_bend", name="body")
    assert scene_state() == state, "--bend left the rig changed"
    return "follow IK and constraints; --bend puts the rig back"


def check_helpers_said_by_bend() -> str:
    build(body_sample.body())
    found = call("get_skin_bend", name="body")
    assert "--helpers" in found["helpers"], found
    kinds = found["helpers"].partition("--helpers ")[2].partition("`")[0]
    help_body(kinds=kinds)
    left = call("get_skin_bend", name="body")
    assert "helpers" not in left, left["helpers"]
    assert left["joints"]["roles"] == found["joints"]["roles"], left["joints"]
    return kinds


def check_hands_that_turn_over() -> str:
    """No score tells of a wrist rolled farther than the poses go, so the reply does."""
    build(body_sample.body())

    def said() -> str:
        with mock.patch.object(bend_handler, "kinds_that_help", return_value=[]):
            return call("get_skin_bend", name="body").get("helpers", "")

    told = said()
    assert "80 degrees" in told and "--helpers wrist`" in told, told
    made = help_body(kinds="wrist_l")["helpers"]["items"]
    assert [row["parent"] for row in made] == ["lowerarm_l"] * 2, made
    assert said() == told, "the right hand is wrung as before"
    help_body(kinds="wrist")
    assert said() == ""
    build(body_sample.body())
    cmds.setAttr("body_skin.skinningMethod", 1)
    assert said() == "", "a dual quaternion skin is not wrung"
    return told


def own_half_joint(side: str = "l") -> tuple[str, str]:
    """A half joint the way a rig has it, by a network of its own, with a joint for the fold."""
    cmds.loadPlugin("quatNodes", quiet=True)
    forearm, name = f"lowerarm_{side}", f"elbow_bow_{side}"
    at = cmds.xform(forearm, query=True, worldSpace=True, translation=True)
    cmds.select(f"upperarm_{side}")
    half = cmds.joint(name=name, position=at)
    orient = cmds.getAttr(forearm + ".jointOrient")[0]
    cmds.setAttr(half + ".jointOrient", *orient)
    fold = cmds.joint(name=f"elbow_fold_{side}", position=(at[0], at[1], at[2] + 2.0))
    whole, slerp = cmds.createNode("eulerToQuat"), cmds.createNode("quatSlerp")
    back = cmds.createNode("quatToEuler")
    cmds.connectAttr(forearm + ".rotate", whole + ".inputRotate")
    cmds.setAttr(slerp + ".input1QuatW", 1.0)
    cmds.connectAttr(whole + ".outputQuat", slerp + ".input2Quat")
    cmds.setAttr(slerp + ".inputT", 0.5)
    cmds.connectAttr(slerp + ".outputQuat", back + ".inputQuat")
    cmds.connectAttr(back + ".outputRotate", half + ".rotate")
    return half, fold


def check_helpers_the_rig_has() -> str:
    """Half joints of the rig get their skin from a bind and from --helpers, as ours do."""
    build(body_sample.body())
    call("bind_skin", name="body")
    plain = volumes("elbow_140")["elbow_l"]
    call("helper_joints", name="body", kinds="elbow")
    ours = volumes("elbow_140")["elbow_l"]

    build(body_sample.body())
    joints = [own_half_joint(side) for side in "lr"]
    found = help_body(kinds="elbow")
    assert {row["joint"] for row in found["helpers"]["items"]} == {half for half, _ in joints}
    assert not cmds.ls("lowerarm_half_*"), "it made a second one"

    cmds.setAttr("lowerarm_l.rotate", 20, -70, 10)
    cmds.skinCluster("body", edit=True, unbind=True)
    cmds.setAttr("lowerarm_l.rotate", 0, 0, 0)
    made = call("bind_skin", name="body", root="pelvis")
    assert set(made["helper_joints"]["items"]) == {half for half, _ in joints}, made
    assert {fold for _, fold in joints} <= set(made["helpers"]["items"]), made
    kept = volumes("elbow_140")["elbow_l"]
    assert kept > plain + 5.0 and abs(kept - ours) < 3.0, (plain, ours, kept)
    return f"elbow_140 {plain:.0f} -> {kept:.0f} %, with joints made here {ours:.0f} %"


def check_helpers_refused() -> str:
    build(body_sample.body())
    expect_error("helper_joints", "elbow, knee", name="body", kinds="ankle")
    help_body(kinds="knee")
    expect_error("helper_joints", "is there already", name="body", kinds="knee")
    cmds.polyCube(name="crate")
    expect_error("helper_joints", "no skin", name="crate")
    cmds.delete("body")
    return "unknown kinds, twice the same, no skin"


def check_full_bends_are_skipped() -> str:
    build(body_sample.body())
    limit = helperjoints.FULL
    helperjoints.FULL = 76.5
    try:
        found = help_body()
    finally:
        helperjoints.FULL = limit
    assert found["skipped"]["items"] == ["elbow: full already, 77 % volume"], found
    assert cmds.objExists("shin_half_l") and not cmds.objExists("lowerarm_half_l")
    return found["skipped"]["items"][0]


CHECKS = [
    ("helper_joints of the rig", check_helpers_the_rig_has),
    ("helper_joints", check_helpers_keep_volume),
    ("helper_joints follow a whole turn", check_helpers_follow_a_whole_turn),
    ("helper_joints in any scene", check_helpers_in_any_scene),
    ("helper_joints go again", check_helpers_go_again),
    ("helper_joints of two meshes", check_helpers_of_two_meshes),
    ("helper_joints and bind agree", check_helpers_and_bind_agree),
    ("helper_joints and fold", check_helpers_and_fold),
    ("helper_joints on a rig", check_helpers_on_a_rig),
    ("helper_joints said by bend", check_helpers_said_by_bend),
    ("helper_joints of a hand", check_hands_that_turn_over),
    ("helper_joints refused", check_helpers_refused),
    ("helper_joints where it is full", check_full_bends_are_skipped),
]
