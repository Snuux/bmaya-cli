"""`bmaya skin --shape`: corrective blend shapes that come in with the angle of a joint."""

from __future__ import annotations

from typing import Any

import body_sample
import numpy as np
from checks_bend import bend, build
from checks_export import library_missing
from checks_fix import trouble, weights
from checks_keep import spots
from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds

from bmaya_cli import cli


def shape(spec: str, **params: object) -> dict[str, Any]:
    return call("shape_skin", name="body", shape=spec, **params)


def told_shapes(name: str = "body") -> list[dict[str, Any]]:
    return assert_read_only("get_skin_info", names=name)["meshes"][0].get("shapes", {"items": []})[
        "items"
    ]


def weight_of(name: str, node: str = "body_blendShape") -> float:
    return cmds.getAttr(f"{node}.{name}")


def bent(degrees: float, joint: str = "shin_l") -> np.ndarray:
    cmds.setAttr(f"{joint}.rotateX", degrees)
    points = spots("body")
    cmds.setAttr(f"{joint}.rotateX", 0)
    return points


def assert_kept_poses(found: dict[str, Any]) -> None:
    assert "WORSE" not in found["poses"]["verdict"], found["poses"]


def check_shape_of_a_knee() -> str:
    build(body_sample.body())
    rest, before = spots("body"), bent(130)
    call("diff_mesh", name="body", mark=True)
    found = shape("knee_l=knee_140")
    against_mark = call("diff_mesh", name="body")
    assert against_mark["moved"] == 0 and not against_mark["topology_changed"], against_mark
    assert found["shapes"] == ["knee_140_l"] and found["pose"] == "knee_140", found
    assert_kept_poses(found)
    in_pose = found["in_pose"]
    assert in_pose["from_elastic"]["now"] < 0.7 * in_pose["from_elastic"]["was"], in_pose
    assert in_pose["volume"]["now"] > in_pose["volume"]["was"], in_pose
    assert np.abs(spots("body") - rest).max() < 1e-5, "the bind pose moved"
    moved = np.linalg.norm(bent(130) - before, axis=1).max()
    assert moved > 0.3, f"the bent knee moved by {moved}"

    ways = []
    for degrees in range(0, 136, 5):
        cmds.setAttr("shin_l.rotateX", degrees)
        ways.append(weight_of("knee_140_l"))
    cmds.setAttr("shin_l.rotateX", 0)
    steps = np.diff(ways)
    assert ways[0] == 0.0 and ways[-1] > 0.95 and steps.min() > -1e-6, ways
    assert steps.max() < 0.12, f"the shape jumps in: {ways}"
    # Turning the whole body, or the thigh, is no bend of the knee.
    cmds.setAttr("pelvis.rotate", 40, 70, -30, type="double3")
    cmds.setAttr("thigh_l.rotate", -80, 20, 10, type="double3")
    assert weight_of("knee_140_l") < 1e-6, weight_of("knee_140_l")
    for joint in ("pelvis", "thigh_l"):
        cmds.setAttr(joint + ".rotate", 0, 0, 0, type="double3")

    assert not any(row.get("stale") or row.get("by_hand") for row in told_shapes()), told_shapes()

    build(body_sample.body())
    shape("knee_l=knee_140")
    cmds.undo()
    assert not cmds.ls("knee_140_l*", "body_blendShape"), "one undo did not take all nodes back"
    assert np.abs(bent(130) - before).max() < 1e-6, "one undo did not take the shape back"
    return f"{moved:.2f} cm at the knee, 0 in the bind pose"


def check_shape_of_both_sides() -> str:
    build(body_sample.body())
    found = shape("shoulder_l=arm_up", mirror="x")
    assert found["shapes"] == ["arm_up_l", "arm_up_r"], found["shapes"]
    assert_kept_poses(found)
    rows = [
        np.array(
            cmds.getAttr(
                f"body_blendShape.inputTarget[0].inputTargetGroup[{index}]"
                ".inputTargetItem[6000].inputPointsTarget"
            )
        )[:, :3]
        for index in (0, 1)
    ]
    lengths = [np.sort(np.linalg.norm(one, axis=1))[-20:] for one in rows]
    assert np.abs(lengths[0] - lengths[1]).max() < 1e-3, "the sides differ"

    again = shape("shoulder_l=arm_up", mirror="x")
    assert again["replaced"] == ["arm_up_l", "arm_up_r"], again
    assert len(told_shapes()) == 2, told_shapes()
    second = [again["in_pose"][key] for key in ("from_elastic", "volume")]
    assert second == [found["in_pose"][key] for key in ("from_elastic", "volume")], (found, again)
    return f"{found['changed']} vertices, both sides alike; the same shape when made again"


def check_shape_beside_a_face() -> str:
    """The face has a target that is still connected to its sculpt, and is half on."""
    build(body_sample.body())
    plain = shape("elbow_l")
    cmds.undo()
    smile = cmds.duplicate("body", name="smile")[0]
    cmds.move(0, 1.5, 0, f"{smile}.vtx[0:11]", relative=True)
    node = cmds.blendShape(smile, "body", frontOfChain=True, name="face")[0]
    cmds.setAttr(f"{node}.smile", 0.4)
    rest = spots("body")
    found = shape("elbow_l")
    assert abs(found["max_move"] - plain["max_move"]) < 0.002, (found, plain)
    assert found["node"] == node and cmds.ls(type="blendShape") == [node], found
    assert np.abs(spots("body") - rest).max() < 1e-5, "the face moved"
    assert abs(cmds.getAttr(node + ".smile") - 0.4) < 1e-6 and cmds.objExists("smile")
    cmds.move(0, 1.0, 0, "smile.vtx[0:11]", relative=True)
    moved = np.linalg.norm(spots("body") - rest, axis=1).max()
    assert abs(moved - 0.4) < 1e-3, f"the live target of the face gives {moved}"
    names = cmds.listAttr(node + ".weight", multi=True)
    cmds.undo()
    assert names[0] == "smile" and names[1] == found["shapes"][0], names
    return f"{names} on one node"


def check_shape_sculpted_and_stale() -> str:
    build(body_sample.body())
    shape("knee_l=knee_140")
    plug = (
        "body_blendShape.inputTarget[0].inputTargetGroup[0].inputTargetItem[6000].inputPointsTarget"
    )
    made = cmds.getAttr(plug)
    sculpted = [(made[0][0] + 0.5, *made[0][1:]), *made[1:]]
    cmds.setAttr(plug, len(sculpted), *sculpted, type="pointArray")
    assert told_shapes()[0].get("by_hand") is True, told_shapes()
    expect_error("shape_skin", "sculpted by hand", name="body", shape="knee_l=knee_140")
    cmds.setAttr(plug, len(made), *made, type="pointArray")
    assert "by_hand" not in told_shapes()[0], told_shapes()

    call("fold_skin", name="body", joint="knee_l", width="0.4")
    stale = told_shapes()[0]
    assert "make it anew with --shape knee_l=knee_140" in stale["stale"], stale
    found = shape("knee_l=knee_140")
    assert found["replaced"] == ["knee_140_l"] and "stale" not in told_shapes()[0], found

    helper = cmds.createNode("joint", name="knee_help_l", parent="thigh_l")
    cmds.xform(helper, worldSpace=True, translation=(9.5, 51, 4))
    cmds.skinCluster("body_skin", edit=True, addInfluence=helper, weight=0.0, lockWeights=False)
    rows, names = weights()
    near = np.flatnonzero(np.linalg.norm(spots("body") - [9.5, 51, 4], axis=1) < 8.0)
    for vertex in near.tolist():
        cmds.skinPercent("body_skin", f"body.vtx[{vertex}]", transformValue=[(helper, 0.4)])
    assert "knee_help_l" in told_shapes()[0]["stale"], told_shapes()
    return f"stale after a fold and after a helper joint on {len(near)} vertices of {len(rows)}"


def check_shape_replayed() -> str:
    build(body_sample.body())
    cmds.duplicate("body", name="body_new")
    cmds.delete("body_new", constructionHistory=True)
    call("bind_skin", name="body", root="pelvis")
    found = shape("knee_l=knee_140")
    steps = call("get_skin_info", names="body")["meshes"][0]["steps"]
    assert steps[-1] == "--shape knee_l=knee_140", steps
    replayed = call("replay_skin", name="body_new", source="body")
    assert [row["step"] for row in replayed["steps"]] == steps, replayed
    assert not any("error" in row for row in replayed["steps"]), replayed["steps"]
    (mine,), (other,) = told_shapes(), told_shapes("body_new")
    assert mine["shape"] == other["shape"] and mine["node"] != other["node"], (mine, other)
    cmds.setAttr("shin_l.rotateX", 120)
    off = np.abs(spots("body") - spots("body_new")).max()
    assert off < 0.02, f"the replayed shape is {off} off"
    cmds.setAttr("shin_l.rotateX", 0)

    call("replay_skin", name="body", source="")
    assert len(told_shapes()) == 1 and "stale" not in told_shapes()[0], told_shapes()
    return f"{found['changed']} vertices again on a new mesh, within {off:.4f}"


def check_shape_over_helper_joints() -> str:
    """Helpers move the skin too: the shape must be right on top of them, and be told stale when
    they go."""
    build(body_sample.body())
    cmds.duplicate("body", name="body_new")
    cmds.delete("body_new", constructionHistory=True)
    call("bind_skin", name="body", root="pelvis")
    call("helper_joints", name="body", kinds="elbow,knee,twist")
    found = shape("knee_l=knee_140")
    assert_kept_poses(found)
    gaps = found["in_pose"]["from_elastic"]
    assert gaps["now"] < 0.7 * gaps["was"], found["in_pose"]
    # In the scene it moves the skin as far as the reply says, helpers and all.
    moved = np.linalg.norm(bent(136) - before_shape(136), axis=1).max()
    assert abs(moved - found["max_move"]) < 0.05 * found["max_move"], (moved, found["max_move"])

    # The left one creases less than hand-made skins do, and every shape would sharpen it.
    elbow = shape("elbow_r=elbow_140")
    assert_kept_poses(elbow)
    gaps = elbow["in_pose"]["from_elastic"]
    assert gaps["now"] < gaps["was"], elbow["in_pose"]

    replayed = call("replay_skin", name="body_new", source="body")
    steps = [row["step"] for row in replayed["steps"]]
    assert [step.split()[0] for step in steps] == ["--bind", "--helpers", "--shape", "--shape"], (
        steps
    )
    assert not any("error" in row for row in replayed["steps"]), replayed["steps"]
    cmds.setAttr("shin_l.rotateX", 120)
    off = np.abs(spots("body") - spots("body_new")).max()
    cmds.setAttr("shin_l.rotateX", 0)
    assert off < 0.02, f"the replayed shape is {off} off"

    assert not any("stale" in row for row in told_shapes()), told_shapes()
    call("helper_joints", name="body", kinds="off")
    assert all("stale" in row for row in told_shapes()), told_shapes()
    return f"{moved:.2f} cm over the helpers, replayed within {off:.4f}, stale without them"


def before_shape(degrees: float) -> np.ndarray:
    """The bent body with the driver of its shape cut off."""
    plug = "body_blendShape.knee_140_l"
    source = cmds.listConnections(plug, plugs=True, source=True, destination=False)[0]
    cmds.disconnectAttr(source, plug)
    cmds.setAttr(plug, 0.0)
    points = bent(degrees)
    cmds.connectAttr(source, plug)
    return points


def check_the_advised_shape_helps() -> str:
    """What `--bend` tells to run is run as it stands, after all that mends weights."""
    build(body_sample.body())
    before = bend(limit=100)
    row = trouble(before, "elbow_l", "crease")
    assert row["fix"] == "bmaya skin body --shape elbow_l=elbow_90", row
    assert "--shape" not in before["next"] and "--fold" in before["next"], before["next"]
    given = cli.build_parser().parse_args(row["fix"].split()[1:])
    shape(given.shape)
    now = trouble(bend(limit=100), "elbow_l", "crease")
    assert now["score"] < row["score"], (row, now)
    return f"{row['score']} to {now['score']}"


def check_shape_names_the_clothes() -> str:
    build(body_sample.body())
    alone = shape("knee_l=knee_140")["next"]
    assert "transfer" not in alone, alone
    cmds.duplicate("body", name="trousers")
    cmds.delete("trousers", constructionHistory=True)
    call("edit_skin", name="trousers", copy_from="body")
    said = shape("knee_l=knee_140")["next"]
    assert "`bmaya transfer body trousers --targets knee_140_l --follow`" in said, said
    call("transfer_shapes", name="body", to="trousers", targets="knee_140_l", follow=True)
    cmds.setAttr("shin_l.rotateX", 130)
    off = np.abs(spots("body") - spots("trousers")).max()
    cmds.setAttr("shin_l.rotateX", 0)
    assert off < 0.05, f"the trousers with the shape are {off} off the body"
    return f"the trousers follow within {off:.3f}"


def check_shape_in_a_posed_animated_scene() -> str:
    """The shape does not depend on the pose the skeleton stands in, on a group that turns the
    character, nor on the unit."""
    build(body_sample.body())
    plain_move = shape("knee_l=knee_140")["max_move"]
    plain = bent(130)
    cmds.setKeyframe("shin_l", attribute="rotateX", time=1, value=0)
    cmds.setKeyframe("shin_l", attribute="rotateX", time=10, value=130)
    cmds.currentTime(10)
    cmds.currentUnit(linear="m")
    try:
        found = shape("knee_l=knee_140")
    finally:
        cmds.currentUnit(linear="cm")
    assert found["unit"] == "m" and found["max_move"] < 0.1, found
    off = np.abs(spots("body") - plain).max()
    assert off < 1e-3, f"made in a pose the shape is {off} off"
    assert shape("knee_l=knee_140")["max_move"] == plain_move, found
    # A second one for the same joint is made on top of the first.
    shape("knee_l=100")
    assert [row["shape"] for row in told_shapes()] == ["knee_140_l", "knee_100_l"], told_shapes()
    weight = weight_of("knee_140_l")
    group = cmds.group("pelvis", name="mover")
    cmds.setAttr(group + ".rotate", 0, 120, 45, type="double3")
    assert abs(weight_of("knee_140_l") - weight) < 1e-6, "turning the character changed it"
    return f"posed, in metres, under a turned group: {off:.5f} cm off"


def check_shape_in_game_files() -> str:
    build(body_sample.body())
    shape("knee_l=knee_140")
    cmds.setKeyframe("shin_l", attribute="rotateX", time=1, value=0)
    cmds.setKeyframe("shin_l", attribute="rotateX", time=11, value=130)
    times = (1, 4, 6, 8, 11)
    plug = "body_blendShape.knee_140_l"
    weights_now = [cmds.getAttr(plug, time=time) for time in times]
    rate = cmds.currentUnit(query=True, time=True)
    scene = WORK_DIR / "shape_export.ma"
    cmds.file(rename=str(scene))
    cmds.file(save=True, type="mayaAscii")
    asked = {"names": "body,pelvis", "animation": True, "start": "1", "end": "11"}
    missing = library_missing()
    files = [("export_fbx", "shape.fbx"), *([] if missing else [("export_gltf", "shape.glb")])]
    for command, name in files:
        cmds.file(str(scene), open=True, force=True)
        path = str(WORK_DIR / name)
        found = call(command, path=path, **asked)
        assert "the clip has their curves" in " ".join(found["issues"]), found["issues"]
        cmds.file(new=True, force=True)
        cmds.currentUnit(time=rate)
        if command == "export_gltf":
            call("import_gltf", path=path)
        else:
            call("scene_file", action="import", path=path)
        back = [cmds.getAttr(plug, time=time) for time in times]
        assert np.abs(np.array(back) - weights_now).max() < 0.002, (name, back, weights_now)
    told = [round(value, 2) for value in weights_now]
    return f"{len(files)} files carry the weights {told} {missing}"


def check_shape_errors() -> str:
    build(body_sample.body())
    for contains, spec, params in (
        ("no place that can have a shape", "fingers_l", {}),
        ("no place that can have a shape", "kneecap", {}),
        ("no pose of it", "knee_l=arm_up", {}),
        ("a roll", "shoulder_l=arm_roll_in", {}),
        ("no pose or angle", "knee_l=deep", {}),
        ("no pose or angle", "knee_l=400", {}),
        ("Bad mirror", "knee_l", {"mirror": "side"}),
    ):
        expect_error("shape_skin", contains, name="body", shape=spec, **params)
    cmds.setAttr("body_skin.skinningMethod", 1)
    expect_error("shape_skin", "linear skinning", name="body", shape="knee_l")
    cmds.setAttr("body_skin.skinningMethod", 0)
    assert not cmds.ls(type="blendShape"), "a refusal left a node"
    before = bend()["places"]
    assert before == bend()["places"]
    return "refusals say what to pass and change nothing"


CHECKS = [
    ("shape_skin", check_shape_of_a_knee),
    ("shape both sides", check_shape_of_both_sides),
    ("shape beside a face", check_shape_beside_a_face),
    ("shape by hand, stale", check_shape_sculpted_and_stale),
    ("shape replayed", check_shape_replayed),
    ("shape posed", check_shape_in_a_posed_animated_scene),
    ("shape in game files", check_shape_in_game_files),
    ("shape over helpers", check_shape_over_helper_joints),
    ("shape as advised", check_the_advised_shape_helps),
    ("shape names clothes", check_shape_names_the_clothes),
    ("shape errors", check_shape_errors),
]
