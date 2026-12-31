"""Hand work on a skin outlives a new bind, a fix, a fold and a changed mesh."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import body_sample
import numpy as np
from checks_bend import build
from checks_fix import weights
from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds

EXACT = 1e-9
# The solver of a bind gives the last digits another turn each time.
SAME_BIND = 1e-4
ARM = {"upperarm_l": 0.7, "lowerarm_l": 0.3}


def spots(name: str) -> np.ndarray:
    flat = cmds.xform(name + ".vtx[*]", query=True, translation=True, objectSpace=True)
    return np.array(flat).reshape(-1, 3)


def near(joint: str, radius: float, name: str = "body") -> list[int]:
    at = cmds.xform(joint, query=True, translation=True, worldSpace=True)
    return np.flatnonzero(np.linalg.norm(spots(name) - at, axis=1) < radius).tolist()


def painted(verts: list[int], share: dict[str, float], name: str = "body") -> np.ndarray:
    """What a brush leaves: Maya's own edit, which bmaya sees nothing of."""
    cmds.undoInfo(openChunk=True)
    for vertex in verts:
        cmds.skinPercent(
            f"{name}_skin", f"{name}.vtx[{vertex}]", transformValue=list(share.items())
        )
    cmds.undoInfo(closeChunk=True)
    return weights(name, f"{name}_skin")[0][verts]


def bound_body() -> None:
    build(body_sample.body())
    cmds.delete("body_skin")
    call("bind_skin", name="body", root="pelvis")


def report(name: str = "body") -> dict[str, Any]:
    return assert_read_only("get_skin_info", names=name, limit=1)["meshes"][0]


def steepest(rows: np.ndarray, held: list[int], name: str = "body") -> float:
    """The most weight that changes hands along an edge out of the held vertices."""
    from bmaya_bridge.handlers._keep import edges_of

    a, b = edges_of(cmds.listRelatives(name, shapes=True, fullPath=True)[0])
    inside = np.isin(np.arange(len(rows)), held)
    out = inside[a] != inside[b]
    return float(0.5 * np.abs(rows[a[out]] - rows[b[out]]).sum(axis=1).max())


def check_hand_work_is_kept() -> str:
    build(body_sample.body())
    assert report()["by_hand"] is None, "a skin bmaya did not make has a record"
    foreign = call("bind_skin", name="body", root="auto")["by_hand"]
    assert "no record" in foreign["notes"][0] and "kept" not in foreign, foreign

    before = weights()[0]
    assert report()["by_hand"]["verts"] == 0, report()
    elbow = near("lowerarm_l", 6.0)
    own = painted(elbow, ARM)
    seen = report()["by_hand"]
    assert seen["verts"] == len(elbow) and seen["where"]["items"][0]["joint"] == "upperarm_l", seen

    again = call("bind_skin", name="body", root="auto")
    now = weights()[0]
    assert np.abs(now[elbow] - own).max() < EXACT, "the new bind changed hand work"
    others = np.setdiff1d(np.arange(len(now)), elbow)
    assert np.abs(now - before)[others].max() < SAME_BIND, "the same bind moved the skin beside"
    assert again["by_hand"]["kept"] == len(elbow), again

    fixed = call("fix_skin", name="body", zone="elbow_l", bones="upperarm_l,lowerarm_l", grow="4")
    assert np.abs(weights()[0][elbow] - own).max() < EXACT, "the fix changed hand work"
    assert fixed["by_hand"]["kept"] == len(elbow) and fixed["changed"] > 0, fixed["by_hand"]
    folded = call("fold_skin", name="body", joint="lowerarm_l", width="1.5,1.5")
    assert np.abs(weights()[0][elbow] - own).max() < EXACT, "the fold changed hand work"
    assert folded["by_hand"]["kept"] > 0 and folded["changed"] > 0, folded
    assert report()["by_hand"]["verts"] == len(elbow)
    text = "vtx:" + ",".join(map(str, elbow))
    expect_error("fix_skin", "--free all", name="body", zone=text, bones="upperarm_l,lowerarm_l")

    held = weights()[0]
    freed = call("bind_skin", name="body", root="auto", free="all")
    assert "kept" not in freed.get("by_hand", {}), freed
    assert np.abs(weights()[0] - before).max() < SAME_BIND, "freed vertices did not get the bind's"
    record = cmds.getAttr("body_skin.bmayaSkin")
    cmds.undo()
    assert (weights()[0] == held).all(), "one undo did not bring every weight back"
    assert cmds.getAttr("body_skin.bmayaSkin") != record, "undo left the record of the bind"
    cmds.redo()
    assert cmds.getAttr("body_skin.bmayaSkin") == record
    assert report()["by_hand"]["verts"] == 0, "the freed vertices are still held"
    return f"{len(elbow)} painted vertices through a bind, a fix and a fold; --free all; undo"


def check_skin_beside_runs_in() -> str:
    """Another bind gives other weights; the skin beside hand work has to come to it."""
    bound_body()
    chest = near("chest", 26.0)
    hand = [v for v in chest if spots("body")[v][2] > 0][:60]
    painted(hand, {"neck": 0.5})
    was = steepest(weights()[0], hand)
    call("bind_skin", name="body", root="auto", skip="chest")
    jump = steepest(weights()[0], hand)
    cmds.undo()
    from bmaya_bridge import skincarry

    kept, skincarry.RINGS = skincarry.RINGS, 0
    try:
        call("bind_skin", name="body", root="auto", skip="chest")
        hard = steepest(weights()[0], hand)
    finally:
        skincarry.RINGS = kept
    assert jump < 0.75 * hard, (was, jump, hard)
    return f"the step beside {len(hand)} vertices: {was:.2f} painted, {jump:.2f}, else {hard:.2f}"


def check_free_a_zone() -> str:
    bound_body()
    elbow, knee = near("lowerarm_l", 5.0), near("shin_r", 8.0)
    painted(elbow, ARM)
    painted(knee, {"shin_r": 0.8, "thigh_r": 0.2})
    rows = weights()[0]
    found = call("free_skin", name="body", zone="elbow_l+wrist_l")
    assert (found["freed"], found["still_held"]) == (len(elbow), len(knee)), found
    assert found["zone"] == "elbow_l+wrist_l", "the command line takes the bridge for an old one"
    assert (weights()[0] == rows).all(), "--free alone changed weights"
    call("bind_skin", name="body", root="auto", free="near:shin_r:6.5")
    now = weights()[0]
    assert np.abs(now - rows)[elbow].max() > 0.05, "the freed elbow kept its weights"
    left = report()["by_hand"]["verts"]
    assert 0 < left <= len(knee), left
    build(body_sample.body())
    expect_error("free_skin", "--bind", name="body", zone="all")
    first = call("fix_skin", name="body", zone="knee_l", bones="thigh_l,shin_l")["by_hand"]
    assert "no record" in first["notes"][0] and "kept" not in first, first
    painted(elbow, ARM)
    bound = call("bind_skin", name="body", root="auto")["by_hand"]
    assert bound["kept"] == len(elbow) and "came from elsewhere" in bound["notes"][0], bound
    return f"{len(elbow)} freed, {left} of {len(knee)} still held"


def check_saved_and_exported() -> str:
    bound_body()
    elbow = near("lowerarm_l", 5.0)
    own = painted(elbow, ARM)
    file = str(WORK_DIR / "kept.ma")
    cmds.file(rename=file)
    cmds.file(save=True, type="mayaAscii", force=True)
    text = open(file, encoding="utf-8").read()
    assert "requires" in text and 'requires "bmaya' not in text, "the scene needs a plug-in"
    cmds.file(file, open=True, force=True)
    assert report()["by_hand"]["verts"] == len(elbow), "the scene file lost the record"
    call("bind_skin", name="body", root="auto")
    assert np.abs(weights()[0][elbow] - own).max() < 1e-12

    path = WORK_DIR / "kept.fbx"
    call("export_fbx", path=str(path), names="body,pelvis")
    data = path.read_bytes()
    assert b"Deformer" in data and b"bmayaSkin" not in data, "the record got into the FBX"
    size = len(cmds.getAttr("body_skin.bmayaSkin"))
    return f"{size / len(spots('body')):.1f} bytes a vertex in the scene, none in the FBX"


def check_joints_renamed_and_gone() -> str:
    bound_body()
    toe = near("foot_l", 6.0)
    painted(toe, {"foot_l": 0.6, "shin_l": 0.4})
    call("fix_skin", name="body", zone="knee_l", bones="thigh_l,shin_l")
    cmds.rename("shin_l", "calf_l")
    seen = report()
    assert seen["by_hand"]["verts"] == len(toe), "a new name made hand work of the whole shin"
    assert "calf_l" in " ".join(seen["steps"]), seen["steps"]

    cmds.parent("foot_l", "thigh_l")
    cmds.delete("calf_l")
    seen = report()
    assert seen["by_hand"]["verts"] == len(toe), (seen["by_hand"], len(toe))
    assert seen["by_hand"]["lost_joints"] == {"shin_l": len(toe)}, seen
    bound = call("bind_skin", name="body", root="auto")
    assert bound["by_hand"]["lost_joints"] == {"shin_l": len(toe)}, bound["by_hand"]
    rows, joints = weights()
    assert np.abs(rows.sum(axis=1) - 1.0).max() < 1e-6, "weights went with the joint"
    assert (rows[toe][:, joints.index("foot_l")] > 0.99).all()
    return f"{len(toe)} vertices named with the joint they lost"


def check_loops_cut_into_the_skin() -> str:
    """Maya's own way: loops on the skinned mesh, then its history baked."""
    bound_body()
    elbow = near("lowerarm_l", 6.0)
    painted(elbow, ARM)
    faces = cmds.polyListComponentConversion([f"body.vtx[{v}]" for v in elbow], toFace=True)
    cmds.polySubdivideFacet(faces, divisions=1, constructionHistory=True)
    unbaked = report()
    assert unbaked["by_hand"] is None, unbaked["by_hand"]
    cmds.bakePartialHistory("body", prePostDeformers=True)
    count = len(spots("body"))
    seen = report()["by_hand"]
    assert seen["verts"] > 1.5 * len(elbow), (seen, len(elbow))
    rows = weights()[0]
    call("bind_skin", name="body", root="auto")
    now = weights()[0]
    assert np.abs(now[elbow] - rows[elbow]).max() < 1e-5, "the cut mesh lost hand work"
    return f"{len(elbow)} held of {count}; {seen['verts']} with the new ones between them"


def finer(name: str) -> str:
    """The body as it was before the skin, with four faces for each one, not skinned."""
    source = next(
        shape
        for shape in cmds.listRelatives("body", shapes=True, fullPath=True)
        if cmds.getAttr(shape + ".intermediateObject")
    )
    copy = cmds.polyEvaluate(source, vertex=True)
    made = cmds.createNode("transform", name=name)
    shape = cmds.createNode("mesh", name=name + "Shape", parent=made)
    cmds.connectAttr(source + ".outMesh", shape + ".inMesh")
    cmds.polyEvaluate(shape, vertex=True)
    cmds.disconnectAttr(source + ".outMesh", shape + ".inMesh")
    cmds.polySubdivideFacet(made + ".f[*]", divisions=1, constructionHistory=False)
    assert cmds.polyEvaluate(made, vertex=True) > 3 * copy
    return made


def check_replay_on_a_new_mesh() -> str:
    bound_body()
    elbow, chest = near("lowerarm_l", 6.0), near("neck", 10.0)
    painted(elbow, ARM)
    painted(chest, {"head": 0.5})
    ids = "vtx:" + ",".join(map(str, near("shin_r", 9.0)))
    call("fix_skin", name="body", zone=ids, bones="thigh_r,shin_r")
    call("fold_skin", name="body", joint="shin_l", width="1.2,0.8")
    old_rows, joints = weights()
    old_spots = spots("body")
    finer("cut")
    found = call("replay_skin", name="cut", source="body")
    assert [("error" in step) for step in found["steps"]] == [False] * 3, found["steps"]
    assert found["steps"][1]["changed"] > 60, found["steps"]
    assert found["by_hand"]["kept"] > 2 * (len(elbow) + len(chest)), found["by_hand"]
    assert "no_place" not in found["by_hand"], found["by_hand"]

    rows, names = weights("cut", "cut_skin")
    order = [names.index(joint) for joint in joints]
    new_spots = spots("cut")
    worst = 0.0
    for vertex in [*elbow, *chest]:
        twin = int(np.linalg.norm(new_spots - old_spots[vertex], axis=1).argmin())
        worst = max(worst, float(np.abs(rows[twin][order] - old_rows[vertex]).max()))
    assert worst < 1e-3, worst
    seen = report("cut")
    assert len(seen["steps"]) == 3 and seen["by_hand"]["verts"] == found["by_hand"]["kept"], seen
    cmds.delete("cut")
    finer("cut")
    call("replay_skin", name="cut", source="body")
    cmds.undo()
    assert not cmds.ls("cut_skin"), "one undo did not take the replay back"

    same = call("replay_skin", name="body")
    assert np.abs(weights()[0] - old_rows).max() < 2e-3, "the same steps made another skin"
    assert [step["step"] for step in same["steps"]][0] == "--bind pelvis", same["steps"]
    return f"{found['by_hand']['kept']} held on {len(new_spots)} vertices, off by {worst:.4f}"


def of_helpers(rows: np.ndarray, joints: list[str]) -> np.ndarray:
    """The columns of the helper joints."""
    ours = [column for column, joint in enumerate(joints) if "twist" in joint or "half" in joint]
    assert ours, joints
    return rows[:, ours]


def check_helpers_and_hand_work() -> str:
    from bmaya_bridge import skincarry

    bound_body()
    plain = weights()[0]
    call("helper_joints", name="body")
    assert report()["by_hand"]["verts"] == 0, "the helpers' own share counts as hand work"
    assert report()["steps"][-1] == "--helpers elbow,knee,twist", report()["steps"]
    call("helper_joints", name="body", kinds="off")
    assert report()["by_hand"]["verts"] == 0 and np.abs(weights()[0] - plain).max() < EXACT

    elbow, right = near("lowerarm_l", 6.0), near("lowerarm_r", 6.0)
    own = painted(elbow, ARM)
    names = weights()[1]
    kept, skincarry.RINGS = skincarry.RINGS, 0
    call("helper_joints", name="body")
    hard = steepest(of_helpers(*weights()), elbow)
    skincarry.RINGS = kept
    call("helper_joints", name="body", kinds="off")
    found = call("helper_joints", name="body")
    rows, joints = weights()
    order = [joints.index(joint) for joint in names]
    assert (rows[elbow][:, order] == own).all(), "the helpers took from what was painted"
    assert of_helpers(rows, joints)[right].max() > 0.3, "no helper on the right"
    assert found["by_hand"]["kept"] > 0.5 * len(elbow), found["by_hand"]
    assert report()["by_hand"]["verts"] == len(elbow), report()["by_hand"]
    beside = steepest(of_helpers(rows, joints), elbow)
    assert beside < 0.75 * hard, (beside, hard)

    again = call("bind_skin", name="body", root="auto")
    rows, joints = weights()
    assert np.abs(rows[elbow][:, [joints.index(name) for name in names]] - own).max() < EXACT
    assert of_helpers(rows, joints)[right].max() > 0.3, "the bind took them out"
    assert again["by_hand"]["kept"] == len(elbow), again["by_hand"]
    assert "undone" not in str(again["by_hand"]), again["by_hand"]
    assert report()["by_hand"]["verts"] == len(elbow), "the bind's own share counts as hand work"

    taken = call("helper_joints", name="body", kinds="off")
    rows, joints = weights()
    assert joints == names and (rows[elbow] == own).all(), "off changed what was painted"
    away = np.setdiff1d(np.arange(len(rows)), near("lowerarm_l", 25.0))
    assert np.abs(rows - plain)[away].max() < SAME_BIND, "off did not give the bind back"
    assert report()["by_hand"]["verts"] == len(elbow), (report()["by_hand"], taken)

    call("helper_joints", name="body", free="elbow_l")
    rows, joints = weights()
    assert of_helpers(rows, joints)[elbow].max() > 0.3, "a freed elbow got no helper"
    expect_error("helper_joints", "is there already", name="body", kinds="elbow")
    return f"{len(elbow)} painted vertices, helpers end there by {beside:.2f}, else {hard:.2f}"


def check_replay_with_helpers() -> str:
    bound_body()
    call("fix_skin", name="body", zone="knee_l", bones="thigh_l,shin_l")
    painted(near("lowerarm_l", 6.0), ARM)
    call("helper_joints", name="body")
    call("fold_skin", name="body", joint="shin_r", width="1.2,0.8")
    arm = near("lowerarm_twist_01_r", 5.0)
    painted(arm, {"lowerarm_twist_01_r": 0.5})
    rows, joints = weights()
    was = report()
    finer("cut")
    found = call("replay_skin", name="cut", source="body")
    assert not any("error" in step for step in found["steps"]), found["steps"]
    assert [step["step"] for step in found["steps"]] == was["steps"], found["steps"]
    new, names = weights("cut", "cut_skin")
    order = [names.index(joint) for joint in joints]
    held = [*near("lowerarm_l", 6.0), *arm]
    old_spots, new_spots = spots("body"), spots("cut")
    twins = [int(np.linalg.norm(new_spots - old_spots[v], axis=1).argmin()) for v in held]
    worst = float(np.abs(new[twins][:, order] - rows[held]).max())
    assert worst < 1e-3, f"hand work changed on the way by {worst}"
    knee = near("shin_l", 9.0)
    twins = [int(np.linalg.norm(new_spots - old_spots[v], axis=1).argmin()) for v in knee]
    half = joints.index("shin_half_l")
    gap = float(np.abs(new[twins, order[half]] - rows[knee, half]).mean())
    assert rows[knee, half].max() > 0.3 and gap < 0.05, gap
    assert set(names) == set(joints), set(names) ^ set(joints)

    call("replay_skin", name="body")
    same, now = weights()
    assert now == joints, set(now) ^ set(joints)
    off = float(np.abs(same - rows).max())
    assert off < 0.02, f"the same steps made another skin, by {off}"
    call("helper_joints", name="cut", kinds="off")
    call("helper_joints", name="body", kinds="off")
    assert not cmds.ls("*_half_*", "*_twist_*", type="joint")
    return f"{len(was['steps'])} steps; hand work off by {worst:.4f}, the same mesh by {off:.4f}"


def check_replay_that_cannot() -> str:
    bound_body()
    top = float(cmds.xform("head", query=True, translation=True, worldSpace=True)[1])
    head = np.flatnonzero(spots("body")[:, 1] > top + 8.0).tolist()
    painted(head, {"head": 0.5, "neck": 0.5})
    call("fix_skin", name="body", zone="elbow_l", bones="upperarm_l,lowerarm_l")
    finer("cut")
    faces = [f"cut.f[{i}]" for i in range(cmds.polyEvaluate("cut", face=True))]
    cmds.delete([face for face in faces if cmds.exactWorldBoundingBox(face)[4] > top])
    found = call("replay_skin", name="cut", source="body")
    assert found["by_hand"]["no_place"]["verts"] == len(head), found["by_hand"]
    assert "no place on cut" in " ".join(found["issues"]), found["issues"]

    cmds.delete("cut")
    finer("cut")
    cmds.setAttr("lowerarm_l.rotateZ", 30)
    expect_error("replay_skin", "bmaya bones body --bind", name="cut", source="body")
    build(body_sample.body())
    expect_error("replay_skin", "--bind", name="body")
    finer("cut")
    expect_error("replay_skin", "--copy-from body", name="cut", source="body")
    return "a removed head is named; a posed skeleton and an unknown skin are refused"


def check_given_weights_replace() -> str:
    bound_body()
    elbow = near("lowerarm_l", 5.0)
    own = painted(elbow, ARM)
    file = str(WORK_DIR / "kept.json")
    call("save_skin_weights", name="body", path=file)
    trimmed = call("edit_skin", name="body", max=3, normalize=True)
    assert "by_hand" not in trimmed and report()["by_hand"]["verts"] == len(elbow), trimmed

    mirrored = call("edit_skin", name="body", mirror="+x")
    seen = report()["by_hand"]
    assert "by_hand" not in mirrored and seen["verts"] == 2 * len(elbow), (mirrored, seen)
    call("bind_skin", name="body", root="auto")
    assert report()["by_hand"]["verts"] == 2 * len(elbow), "the mirrored hand work is not held"
    assert np.abs(weights()[0][elbow] - own).max() < 1e-6

    call("mirror_node", name="body", new_name="twin")
    assert report("twin")["by_hand"]["verts"] == 2 * len(elbow), "a mirrored copy forgot them"
    cmds.delete("twin")

    loaded = call("edit_skin", name="body", load=file)
    assert loaded["by_hand"]["replaced"] == 2 * len(elbow), loaded
    assert report()["by_hand"]["verts"] == 0
    return f"a trim keeps {len(elbow)}, a mirror doubles them, a file takes their place"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("skin keeps hand work", check_hand_work_is_kept),
    ("skin beside hand work", check_skin_beside_runs_in),
    ("free_skin", check_free_a_zone),
    ("skin memory in files", check_saved_and_exported),
    ("skin memory, joints", check_joints_renamed_and_gone),
    ("skin memory, new loops", check_loops_cut_into_the_skin),
    ("replay_skin", check_replay_on_a_new_mesh),
    ("helper_joints, hand work", check_helpers_and_hand_work),
    ("replay_skin helper_joints", check_replay_with_helpers),
    ("replay_skin refused", check_replay_that_cannot),
    ("skin, given weights", check_given_weights_replace),
]
