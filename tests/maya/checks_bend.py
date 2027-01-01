"""`bmaya skin --bend`: a body bent into extreme poses, its trouble named, the scene put back."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import body_sample
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import numpy as np
from body_sample import Sample
from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds

BACKWARD = np.diag([-1.0, 1.0, -1.0])
OTHER_NAMES = {
    "upperarm_l": "LeftArm",
    "lowerarm_l": "LeftForeArm",
    "hand_l": "LeftHand",
    "upperarm_r": "RightArm",
    "lowerarm_r": "RightForeArm",
    "hand_r": "RightHand",
    "thigh_l": "LeftUpLeg",
    "shin_l": "LeftLeg",
    "foot_l": "LeftFoot",
    "thigh_r": "RightUpLeg",
    "shin_r": "RightLeg",
    "foot_r": "RightFoot",
    "pelvis": "Hips",
}


def set_weights(sample: Sample, by_hand: bool = False) -> None:
    """Stands for another skin, so what bmaya remembered of the last one goes; `by_hand` for the
    artist's work on this one."""
    if not by_hand and cmds.attributeQuery("bmayaSkin", node="body_skin", exists=True):
        cmds.deleteAttr("body_skin.bmayaSkin")
    selection = om.MSelectionList().add("body_skin").add("body")
    fn = oma.MFnSkinCluster(selection.getDependNode(0))
    path = selection.getDagPath(1)
    path.extendToShape()
    order = [sample.names.index(joint.partialPathName()) for joint in fn.influenceObjects()]
    component = om.MFnSingleIndexedComponent()
    verts = component.create(om.MFn.kMeshVertComponent)
    component.setCompleteData(len(sample.points))
    values = om.MDoubleArray(sample.weights[:, order].ravel().tolist())
    fn.setWeights(path, verts, om.MIntArray(range(len(order))), values, False)


def build(sample: Sample, seed: int | None = None) -> None:
    """The body bound to its skeleton; a seed turns every joint's own axes at random."""
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=1, maxTime=24, animationStartTime=1, animationEndTime=24)
    turns = np.zeros((len(sample.names), 3))
    if seed is not None:
        turns = np.random.default_rng(seed).uniform(-180.0, 180.0, turns.shape)
    for name, over, spot, turn in zip(
        sample.names, sample.parents, sample.at.tolist(), turns.tolist(), strict=True
    ):
        cmds.select(clear=True)
        cmds.joint(name=name, position=spot, orientation=turn)
        if over >= 0:
            cmds.parent(name, sample.names[over])
    made = om.MFnMesh().create(
        om.MPointArray(sample.points.tolist()), sample.counts, sample.corners
    )
    cmds.rename(om.MFnDagNode(made).name(), "body")
    cmds.sets("body", edit=True, forceElement="initialShadingGroup")
    cmds.skinCluster(sample.names, "body", toSelectedBones=True, name="body_skin")
    set_weights(sample)
    cmds.select(clear=True)


def bend(**params: object) -> dict[str, Any]:
    return assert_read_only("get_skin_bend", name="body", **params)


def check_spoiled_skins() -> str:
    build(body_sample.body())
    healthy = bend()
    assert healthy["places"][0]["score"] < 2.5, healthy["places"][0]
    assert healthy["joints"] == {"roles": 22}, healthy["joints"]

    told = []
    for issue, (spoil, place) in body_sample.SPOILED.items():
        spoiled = spoil(body_sample.body())
        set_weights(spoiled)
        found = bend(limit=3)
        first = found["worst"]["items"][0]
        assert (first["place"], first["issue"]) == (place, issue), (issue, found["worst"])
        assert "also" not in first and first["score"] > 3.0, first
        assert found["places"][0]["place"] == place, found["places"]
        assert found["worst"]["shown"] == 3 < found["worst"]["total"], found["worst"]

        column = {
            name: spoiled.weights[first["verts"]][:, i] for i, name in enumerate(spoiled.names)
        }
        assert first["bones"], first
        for name, share in first["bones"].items():
            assert 0.0 < share <= round(float(column[name].max()), 2), (name, share)
        told.append(f"{place} {issue} {first['score']}")
    return "found first: " + ", ".join(told)


def saved(name: str) -> dict[str, Any]:
    file = WORK_DIR / f"{name}.json"
    bend(save=str(file))
    return json.loads(file.read_text(encoding="utf-8"))


def check_other_names_and_axes() -> str:
    plain = body_sample.torn_armpit(body_sample.body())
    build(plain)
    first = saved("plain")
    build(body_sample.renamed(body_sample.turned(plain, BACKWARD), OTHER_NAMES), seed=5)
    cmds.currentUnit(linear="m")
    second = saved("other")
    cmds.currentUnit(linear="cm")
    assert first["front"] == [0, 0, 1] and second["front"] == [0, 0, -1], second["front"]

    for one, two in zip(first["cells"], second["cells"], strict=True):
        assert (one["place"], one["pose"]) == (two["place"], two["pose"]), (one, two)
        for measure in ("volume", "bulge", "crease", "stretch"):
            pair = (one[measure], two[measure])
            assert pair == (None, None) or abs(pair[0] - pair[1]) < 0.1, (measure, one, two)
    one, two = first["problems"][0], second["problems"][0]
    assert (one["verts"], one["pose"]) == (two["verts"], two["pose"]), (one, two)
    renamed = {OTHER_NAMES.get(name, name): share for name, share in one["bones"].items()}
    assert renamed == two["bones"], (renamed, two["bones"])
    return f"{len(second['cells'])} measures alike with other names, axes, units and facing"


def check_roles() -> str:
    limb = {"arm_l": "upperarm_l", "forearm_l": "lowerarm_l", "hand_l": "hand_l"}
    names = {name: f"bone_{number}" for number, name in enumerate(limb.values())}
    build(body_sample.renamed(body_sample.fingerless(body_sample.body()), names))
    lost = bend()
    assert lost["joints"]["missing"] == list(limb), lost["joints"]
    assert set(names.values()) <= set(lost["joints"]["no_role"]["items"]), lost["joints"]
    assert "--role arm_l=JOINT" in lost["next"], lost["next"]
    assert "elbow_l" not in str(lost["places"]), lost["places"]

    given = ",".join(f"{role}={names[name]}" for role, name in limb.items())
    found = bend(role=given)
    assert "missing" not in found["joints"] and "no_role" not in found["joints"], found["joints"]
    assert "elbow_l" in str(found["places"]), found["places"]
    expect_error("get_skin_bend", "ROLE=JOINT", name="body", role="elbow=bone_1")
    expect_error("get_skin_bend", "bmaya bones", name="body", role="hand_l=no_such_joint")

    whole = body_sample.body()
    build(whole)
    cmds.skinCluster("body_skin", edit=True, unbind=True)
    legs = ("thigh", "shin", "foot", "toe")
    cmds.skinCluster([n for n in whole.names if not n.startswith(legs)], "body", tsb=True)
    cmds.select(clear=True)
    shirt = bend()
    assert "shin_l" in shirt["joints"]["missing"] and "--role" not in shirt["next"], shirt

    build(whole)
    cmds.skinCluster("body_skin", edit=True, unbind=True)
    cmds.skinCluster(
        [name for name in whole.names if name != "head"], "body", tsb=True, name="body_skin"
    )
    assert "--role head=JOINT" in bend()["next"], "the skull hangs on a joint nobody knows"
    path = om.MSelectionList().add("body").getDagPath(0).extendToShape()
    fn = oma.MFnSkinCluster(om.MSelectionList().add("body_skin").getDependNode(0))
    joints = [joint.partialPathName() for joint in fn.influenceObjects()]
    component = om.MFnSingleIndexedComponent()
    verts = component.create(om.MFn.kMeshVertComponent)
    component.setCompleteData(len(whole.points))
    rows = np.array(fn.getWeights(path, verts)[0]).reshape(-1, len(joints))
    neck, chest = joints.index("neck"), joints.index("chest")
    rows[:, chest] += 0.95 * rows[:, neck]
    rows[:, neck] *= 0.05
    order = om.MIntArray(range(len(joints)))
    fn.setWeights(path, verts, order, om.MDoubleArray(rows.ravel().tolist()), False)
    collar = bend()
    assert "head" in collar["joints"]["missing"] and "--role" not in collar["next"], collar["next"]
    return "an unknown arm is named, and measured once its joints are given; a shirt has no legs"


def scene_state() -> dict[str, Any]:
    state: dict[str, Any] = {
        "time": cmds.currentTime(query=True),
        "selection": cmds.ls(selection=True),
        "auto key": cmds.autoKeyframe(query=True, state=True),
        "ik": cmds.ikSystem(query=True, solve=True),
        "nodes": sorted(cmds.ls()),
        "points": cmds.xform("body.vtx[*]", query=True, worldSpace=True, translation=True),
    }
    for node in cmds.ls(type="transform"):
        links = cmds.listConnections(
            node, source=True, destination=False, plugs=True, connections=True
        )
        state[node] = {
            "matrix": cmds.getAttr(node + ".worldMatrix[0]"),
            "values": [cmds.getAttr(f"{node}.{name}") for name in ("t", "r", "s")],
            "links": sorted(zip((links or [])[::2], (links or [])[1::2], strict=True)),
            "locked": cmds.listAttr(node, locked=True),
        }
    for joint in cmds.ls(type="joint"):
        state[joint]["limits"] = cmds.transformLimits(joint, query=True, enableRotationZ=True)
    for curve in cmds.ls(type="animCurve"):
        state[curve] = cmds.keyframe(curve, query=True, valueChange=True, timeChange=True)
    return state


def with_helper(sample: Sample) -> Sample:
    """A joint in the middle of the left forearm that takes half of its skin's turn."""
    lower, hand = (sample.names.index(name) for name in ("lowerarm_l", "hand_l"))
    along = (sample.points - sample.at[lower]) @ (sample.at[hand] - sample.at[lower])
    along /= float(np.sum((sample.at[hand] - sample.at[lower]) ** 2))
    shared = sample.weights[:, lower] * body_sample.smooth((along - 0.3) / 0.3)
    weights = np.c_[sample.weights, shared]
    weights[:, lower] -= shared
    return sample._replace(
        names=[*sample.names, "forearm_twist_l"],
        parents=[*sample.parents, lower],
        at=np.vstack([sample.at, (sample.at[lower] + sample.at[hand]) / 2.0]),
        weights=weights,
    )


def check_the_scene_stays() -> str:
    build(with_helper(body_sample.body()))
    still = bend()
    cmds.orientConstraint("lowerarm_l", "hand_l", "forearm_twist_l", maintainOffset=True)
    cmds.setAttr("forearm_twist_l_orientConstraint1.interpType", 2)
    cmds.setKeyframe("upperarm_l", attribute="rotateZ", time=1, value=0)
    cmds.setKeyframe("upperarm_l", attribute="rotateZ", time=20, value=60)
    cmds.setKeyframe("pelvis", attribute="translateX", time=1, value=0)
    cmds.setKeyframe("pelvis", attribute="translateX", time=20, value=30)
    cmds.expression(
        string="head.rotateY = time * 20", object="head", unitConversion="none", name="look"
    )
    cmds.expression(string="neck.rotateX = time * 20", name="nod")
    cmds.createNode("transform", name="spine_ctrl")
    cmds.orientConstraint("spine_ctrl", "spine_02", maintainOffset=True)
    cmds.setAttr("spine_ctrl.rotateY", 15)
    cmds.ikHandle(startJoint="thigh_r", endEffector="foot_r", solver="ikRPsolver", name="leg_ik")
    cmds.move(0, 20, 10, "leg_ik", relative=True)
    cmds.setAttr("shin_l.rotateY", lock=True)
    cmds.transformLimits("lowerarm_r", rotationZ=(-5, 5), enableRotationZ=(True, True))
    cmds.autoKeyframe(state=True)
    cmds.currentTime(12)
    cmds.select("spine_ctrl", "body")

    before = scene_state()
    cmds.file(modified=False)
    found = bend(limit=100, image=True)
    changed = cmds.file(query=True, modified=True)
    after = scene_state()
    cmds.autoKeyframe(state=False)
    different = [name for name in before if before[name] != after[name]]
    assert not different and before.keys() == after.keys(), different
    assert not changed, "the scene is marked as changed"
    assert "stuck" not in found["joints"], found["joints"]
    assert found["joints"]["follow_others"]["items"] == ["forearm_twist_l"], found["joints"]

    # The rig stood posed all along, and only the helper may tell the two apart.
    def shape(result: dict[str, Any], place: str) -> dict[str, Any]:
        return next(row for row in result["places"] if place in (row["place"], row.get("also")))

    assert shape(still, "knee_r") == shape(found, "knee_r"), found["places"]
    cells = saved("helper")["cells"]
    rolled = {c["place"]: c["volume"] for c in cells if c["pose"] == "forearm_roll_in"}
    assert rolled["wrist_l"] > rolled["wrist_r"] + 5.0, (rolled["wrist_l"], rolled["wrist_r"])
    return f"wrist keeps {rolled['wrist_l']:.0f}% with a helper, {rolled['wrist_r']:.0f}% without"


def check_save_and_compare() -> str:
    build(body_sample.thin_elbow(body_sample.body()))
    file = str(WORK_DIR / "deep" / "before.json")
    first = bend(save=file)
    assert first["saved"]["path"] == file and first["saved"]["size"] > 1000, first["saved"]
    assert "--fold elbow_l --width 1,1 --inside 1.6,1.6` gives the worst place" in first["next"], (
        first["next"]
    )
    with open(file, encoding="utf-8") as handle:
        data = json.load(handle)
    worst = data["problems"][0]
    assert {"verts", "bones", "pose", "score"} <= worst.keys(), worst
    assert len(data["poses"]) == first["poses"] and data["poses"][0]["turns"], data["poses"][0]

    same = bend(against=file)["against"]
    assert same["better"]["total"] == same["worse"]["total"] == 0, same

    set_weights(body_sample.swollen_knee(body_sample.body()))
    changes = bend(against=file, limit=3)
    better = changes["against"]["better"]["items"][0]
    worse = changes["against"]["worse"]["items"][0]
    assert better["place"] == "elbow_l" and better["was"] < better["now"], better
    assert (worse["place"], worse["measure"]) == ("knee_l", "bulge"), worse
    assert len(json.dumps(changes)) < 6000, len(json.dumps(changes))
    return (
        f"elbow {better['was']}% to {better['now']}%, knee bulge {worse['was']} to {worse['now']}"
    )


def check_next_tells_what_a_bind_replaces() -> str:
    """bmaya knows the hand work only in a skin it made."""
    build(body_sample.fingerless(body_sample.body()))
    file = str(WORK_DIR / "bind.json")
    sample = body_sample.fingerless(body_sample.body())
    waist = np.abs(body_sample.off_joint(sample, "pelvis")[:, 1]) < 14.0
    held = body_sample.given_to(sample, "", waist * 0.5, {"hand_l": 1.0})
    set_weights(held)
    foreign = bend(save=file)["next"]
    assert "--bind` gives every vertex new weights, one painted by hand too" in foreign, foreign
    assert "ask the user" in foreign, foreign

    joints = [name for name in sample.names if cmds.objExists(name)]
    call("bind_skin", name="body", root=joints[0])
    painted = [int(vertex) for vertex in np.flatnonzero(waist)]
    set_weights(held, by_hand=True)
    known = bend(save=file)["next"]
    assert "--bind` gives the mesh new weights but for the" in known, known
    count = int(known.partition("but for the ")[2].split()[0])
    assert count >= len(painted), (count, len(painted))
    return f"asks first for a foreign skin, names {count} vertices for its own"


def check_errors() -> str:
    build(body_sample.body())
    missing = str(WORK_DIR / "nothing.json")
    expect_error("get_skin_bend", "--bend --save FILE", name="body", against=missing)
    other = WORK_DIR / "other.json"
    other.write_text("{}", encoding="utf-8")
    expect_error("get_skin_bend", "--bend --save FILE", name="body", against=str(other))
    cmds.polyCube(name="crate")
    expect_error("get_skin_bend", "--bind", name="crate")
    cmds.setAttr("body_skin.envelope", 0)
    expect_error("get_skin_bend", "envelope", name="body")

    cmds.select(clear=True)
    joints = [cmds.joint(name=f"link_{i}", position=(300, 10 * i, 0)) for i in range(3)]
    cmds.polyCylinder(name="rope", height=20, subdivisionsHeight=6)
    cmds.move(300, 10, 0, "rope")
    cmds.skinCluster(joints, "rope", toSelectedBones=True)
    cmds.select(clear=True)
    expect_error("get_skin_bend", "--role", name="rope")
    expect_error("get_skin_bend", "MESH --bend", name="")
    return "a missing file, no skin, a dead skin and no body all say what to do"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("get_skin_bend", check_spoiled_skins),
    ("bend names and axes", check_other_names_and_axes),
    ("bend roles", check_roles),
    ("bend scene stays", check_the_scene_stays),
    ("bend save and compare", check_save_and_compare),
    ("bend bind words", check_next_tells_what_a_bind_replaces),
    ("bend errors", check_errors),
]
