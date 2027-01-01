"""`bmaya rig --limits`: what a rig does past the reach of its limbs, and the scene as it was."""

from __future__ import annotations

import os
from typing import Any

import rig_sample
from harness import assert_read_only, call, expect_error
from maya import cmds

LIMITS = "check_rig_limits"
LIMB_ENDS = {"hand_l", "hand_r", "foot_l", "foot_r"}


def state_of_scene() -> dict[str, Any]:
    """Every number of every transform, what is keyed, what is connected and locked."""
    found: dict[str, Any] = {"frame": cmds.currentTime(query=True), "nodes": len(cmds.ls())}
    for node in cmds.ls(type="transform", long=True):
        for attr in ("translate", "rotate", "scale", "jointOrient"):
            if cmds.attributeQuery(attr, node=node, exists=True):
                found[f"{node}.{attr}"] = cmds.getAttr(f"{node}.{attr}")[0]
        found[node + " locked"] = cmds.listAttr(node, locked=True)
        found[node + " inputs"] = cmds.listConnections(node, destination=False, plugs=True)
        found[node + " keys"] = cmds.keyframe(node, query=True, valueChange=True)
    return found


def same(one: object, other: object) -> bool:
    """IK that solves the same pose again differs in the last digits."""
    numbers = isinstance(one, (tuple, list)) and all(isinstance(each, float) for each in one)
    if not numbers or not isinstance(other, (tuple, list)) or len(one) != len(other):
        return one == other
    return all(abs(before - after) < 1e-5 for before, after in zip(one, other, strict=True))


def limits(**params: object) -> dict[str, Any]:
    """The test itself, with the scene looked over before and after."""
    before = state_of_scene()
    result = assert_read_only(LIMITS, root="rig", **params)
    after = state_of_scene()
    changed = [key for key in before if not same(before[key], after[key])]
    assert not changed, (changed[:5], before[changed[0]], after[changed[0]])
    assert len(before) == len(after)
    return result


def worst_of(result: dict[str, Any]) -> dict[str, Any]:
    return result["worst"]["items"][0]


def control_of(result: dict[str, Any], name: str) -> dict[str, Any]:
    return next(row for row in result["controls"]["items"] if row["name"] == name)


def check_sound_limb() -> str:
    rig_sample.arm()
    cmds.select("arm_pole")
    found = limits()
    assert found["ok"] and found["issues"] == [], found["issues"]
    assert found["worst"]["total"] == 0, found["worst"]
    kinds = {row["name"]: row["kind"] for row in found["controls"]["items"]}
    assert kinds == {"arm_ctrl": "ik", "arm_pole": "pole"}, kinds
    hand = control_of(found, "arm_ctrl")
    assert (hand["limb"], hand["pulled"], hand["jump"]) == ("upperarm > hand", 0, 0), hand
    assert "stretch" not in hand, hand
    return f"IK arm of {hand['length']} cm is quiet"


def check_pulled_shoulder() -> str:
    """Another unit too: sizes are in the unit of the scene."""
    rig_sample.arm()
    cmds.pointConstraint("arm_ctrl", "clavicle", "upperarm", maintainOffset=True)
    cmds.pointConstraint("arm_ctrl", "upperarm", edit=True, weight=0.25)
    found = limits()
    worst = worst_of(found)
    named = (worst["control"], worst["what"], worst["joint"], worst["parent"])
    assert named == ("arm_ctrl", "pulled", "upperarm", "clavicle"), worst
    # A quarter against a whole weight: the shoulder goes a fifth of the way.
    assert abs(worst["size"] - worst["at"] / 5.0) < 0.05, worst
    assert "pointConstraint to arm_ctrl" in worst["why"], worst
    assert not found["ok"] and "upperarm leaves clavicle" in found["issues"][0], found["issues"]

    node, _, value = worst["with"][0].partition("=")
    held = call("get_object_info", name="upperarm", state={"set": [f"{node}={value}"]})
    assert held["state"]["set"], held

    cmds.currentUnit(linear="m")
    metres = worst_of(limits())
    cmds.currentUnit(linear="cm")
    assert abs(metres["size"] * 100.0 - worst["size"]) < 1.0, (metres, worst)
    return f"{worst['size']} cm off, {worst['share']} of the bone"


def check_flipping_elbow() -> str:
    rig_sample.arm()
    for value, twist in ((20.0, 0.0), (20.2, 150.0)):
        cmds.setDrivenKeyframe(
            "arm_ik.twist", currentDriver="arm_ctrl.tz", driverValue=value, value=twist
        )
    found = limits()
    worst = worst_of(found)
    assert (worst["control"], worst["what"], worst["joint"]) == ("arm_ctrl", "jump", "forearm")
    assert worst["size"] > 15.0 and worst["step"] < 1.0, worst
    assert "arm_ctrl.translateZ" in worst["why"], worst
    assert control_of(found, "arm_ctrl")["pulled"] == 0, found["controls"]
    step = f"{worst['size']} cm in {worst['step']} cm"

    # The pole over the hand's way in: the arm is bent when it crosses the line to it.
    rig_sample.arm(pole_at=(30.0, 122.0, 0.0), hand_at=(45.0, 122.0, 0.0))
    worst = worst_of(limits())
    assert (worst["what"], worst["joint"]) == ("jump", "forearm"), worst
    assert worst["why"].endswith("pole arm_pole"), worst
    return f"elbow jumps {step}; at its pole {worst['size']} cm"


def check_way_back() -> str:
    """An expression that remembers which way the control went last."""
    rig_sample.arm()
    cmds.expression(
        string="global float $last; float $now = arm_ctrl.translateX; "
        "arm_ik.twist = ($now < $last) ? 0 : 40; $last = $now;"
    )
    found = call(LIMITS, root="rig", controls="arm_ctrl")
    whats = {row["what"] for row in found["worst"]["items"]}
    assert "not_back" in whats, found["worst"]
    assert control_of(found, "arm_ctrl")["not_back"] > 1.0, found["controls"]
    return "a pose that depends on the way is told"


def check_keyed_control() -> str:
    rig_sample.arm()
    for time, value in ((1, 0.0), (10, -12.0), (20, 6.0)):
        cmds.setKeyframe("arm_ctrl", attribute="translateX", time=time, value=value)
        cmds.setKeyframe("arm_ctrl", attribute="rotateY", time=time, value=value)
    cmds.setAttr("arm_ctrl.translateY", lock=True)
    cmds.currentTime(7)
    keying = cmds.autoKeyframe(query=True, state=True)
    cmds.autoKeyframe(state=True)
    try:
        found = limits()
        assert cmds.autoKeyframe(query=True, state=True), "autokey was left off"
    finally:
        cmds.autoKeyframe(state=keying)
    assert found["ok"], found["issues"]
    assert cmds.keyframe("arm_ctrl", query=True, keyframeCount=True) == 6

    cmds.connectAttr("arm_pole.translateX", "arm_ctrl.translateZ")
    found = limits()
    assert found["controls"]["total"] == 2, found
    return "keys, a lock and a driven channel stay"


def check_other_rigs() -> str:
    """No controls, a switch that is off, a control that carries its joint, an even stretch."""
    rig_sample.arm()
    cmds.delete("arm_ctrl_grp", "arm_pole_grp")
    found = limits()
    assert [row["name"] for row in found["controls"]["items"]] == ["arm_ik"], found
    cmds.delete("arm_ik")
    expect_error(LIMITS, "--controls", root="rig")

    rig_sample.arm()
    cmds.setAttr("arm_ik.ikBlend", 0)
    cmds.setAttr("forearm.rotate", 10, 20, 30)
    expect_error(LIMITS, "arm_ik", root="rig")
    assert limits(state={"set": ["arm_ik.ikBlend=1"]})["ok"]

    rig_sample.arm()
    cmds.delete("arm_ctrl_grp", "arm_pole_grp", "arm_ik")
    rig_sample.fk("upperarm", "rig", free="tr")
    found = limits()
    assert found["issues"][0].startswith("upperarm_ctrl takes upperarm off clavicle"), found
    for axis in "xyz":
        cmds.setAttr(f"upperarm_ctrl.r{axis}", lock=True)
    expect_error(LIMITS, "without -o", root="rig", image=True)

    rig_sample.arm()
    rig_sample.stretch("upperarm", "forearm", "hand", "arm_ctrl")
    found = limits()
    assert found["ok"], found["issues"]
    stretch = control_of(found, "arm_ctrl")["stretch"]
    assert stretch > 1.5, found["controls"]
    return f"IK handle alone, IK off, free translate, stretch {stretch}"


def check_skin_on_other_joints() -> str:
    """The IK turns joints of its own; the limb, its pole and its flips are those of the skin."""
    rig_sample.arm()
    rig_sample.skinned_twin()
    found = limits()
    assert found["ok"], found["issues"]
    limbs = {row["name"]: row["limb"] for row in found["controls"]["items"]}
    assert set(limbs.values()) == {"skin_upperarm > skin_hand"}, limbs

    cmds.delete("skin_upperarm_parentConstraint1")
    cmds.parentConstraint("arm_ctrl", "skin_upperarm", maintainOffset=True)
    worst = worst_of(limits())
    named = (worst["what"], worst["joint"], worst["parent"])
    assert named == ("pulled", "skin_upperarm", "skin_clavicle"), worst
    return "measured on the skinned joints"


def check_biped() -> str:
    rig_sample.biped()
    found = limits(image=True)
    assert found["ok"], found["issues"]
    assert os.path.isfile(found["path"]), found
    assert "cog_ctrl" in found["skipped"]["body"]["items"], found["skipped"]
    quiet = found["seconds"]
    total = found["controls"]["total"]

    cmds.pointConstraint("arm_l_ctrl", "clavicle_l", "upperarm_l", maintainOffset=True)
    cmds.pointConstraint("arm_l_ctrl", "upperarm_l", edit=True, weight=0.25)
    for value, twist in ((-20.0, 0.0), (-20.4, 130.0)):
        cmds.setDrivenKeyframe(
            "leg_r_ik.twist", currentDriver="leg_r_ctrl.tx", driverValue=value, value=twist
        )
    found = limits(image=True, limit=2)
    told = {(row["what"], row["joint"]) for row in found["worst"]["items"]}
    assert told == {("pulled", "upperarm_l"), ("jump", "shin_r")}, found["worst"]
    assert (found["worst"]["shown"], found["worst"]["total"]) == (2, 3), found["worst"]
    hurt = {row["name"] for row in found["controls"]["items"] if row["pulled"] or row["jump"]}
    assert hurt == {"arm_l_ctrl", "clavicle_l_ctrl", "leg_r_ctrl"}, hurt

    asked = limits(controls="cog_ctrl")
    assert [row["name"] for row in asked["controls"]["items"]] == ["cog_ctrl"], asked
    cog = control_of(asked, "cog_ctrl")
    assert (cog["kind"], cog["limb"][:5]) == ("body", "thigh"), cog
    assert {limb.split(" > ")[1] for limb in cog["limbs"]} >= LIMB_ENDS, cog
    return f"{total} controls, {quiet} s"


def check_torn_hand() -> str:
    """A hand held in place by a constraint while the IK reads its place: a loop. It stands
    elsewhere after every control, and is not to be taken for something they all move."""
    rig_sample.biped()
    whole = {row["name"]: row["limb"] for row in limits()["controls"]["items"]}
    cmds.delete(cmds.listRelatives("hand_l", children=True, type="orientConstraint"))
    cmds.parentConstraint("arm_l_ctrl", "hand_l", maintainOffset=True)
    for time, value in ((1, 0.0), (20, 14.0)):
        for attr in ("tx", "ty", "rz"):
            cmds.setKeyframe("arm_l_ctrl", attribute=attr, time=time, value=-value)
    cmds.currentTime(1)
    for at in ("", "12"):
        found = call(LIMITS, root="rig", state={"at": at})
        assert not found["ok"] and "untested" not in found, found
        assert found["issues"][0].startswith("hand_l is the end of the IK handle"), found
        torn = {row["name"]: row["limb"] for row in found["controls"]["items"]}
        assert torn == whole, set(torn.items()) ^ set(whole.items())
    return f"{len(whole)} controls tested as in the sound rig"


def check_untested_limb() -> str:
    """A control that takes along more than its limb counts as one of the body."""
    rig_sample.biped()
    cmds.connectAttr("leg_r_ctrl.translateZ", "leg_l_ik.twist")
    cmds.connectAttr("leg_r_ctrl.translateY", "arm_l_ik.twist")
    found = limits()
    assert "leg_r_ctrl" in found["skipped"]["body"]["items"], found["skipped"]
    left = {"limb": "thigh_r > foot_r", "controls": ["leg_r_ctrl"]}
    assert found["untested"]["items"] == [left], found["untested"]
    assert not found["ok"] and "--controls leg_r_ctrl`" in found["next"], found["next"]

    rig_sample.biped()
    cmds.delete("index_01_r_ctrl_grp")
    found = limits()
    assert found["untested"]["items"] == [{"limb": "index_01_r > index_03_r"}], found
    return "a limb of the body's controls, a finger without a control"


def check_helper_moved_aside() -> str:
    """A point of the elbow that goes out with the bend, and one that hangs on the control."""
    rig_sample.biped()
    cmds.select("lowerarm_l")
    cmds.joint(name="elbow_tip_l", position=rig_sample.place_of("lowerarm_l"))
    cluster = cmds.ls(type="skinCluster")[0]
    cmds.skinCluster(cluster, edit=True, addInfluence="elbow_tip_l", weight=0.0)
    out = cmds.createNode("multDoubleLinear")
    cmds.connectAttr("lowerarm_l.rotateY", out + ".input1")
    cmds.setAttr(out + ".input2", 0.01)
    cmds.connectAttr(out + ".output", "elbow_tip_l.translateX")
    found = limits()
    assert found["ok"], (found["issues"], found["worst"])
    aside = found["aside"]
    assert aside["items"] == ["elbow_tip_l"] and aside["most"] > 0.5, aside

    cmds.connectAttr("arm_l_ctrl.translateX", out + ".input1", force=True)
    found = limits()
    assert "aside" not in found and worst_of(found)["joint"] == "elbow_tip_l", found["worst"]
    return f"{aside['most']} cm with the bend is meant, with the control it is not"


CHECKS = [
    (LIMITS, check_sound_limb),
    (LIMITS, check_pulled_shoulder),
    (LIMITS, check_flipping_elbow),
    (LIMITS, check_way_back),
    (LIMITS, check_keyed_control),
    (LIMITS, check_other_rigs),
    (LIMITS, check_skin_on_other_joints),
    (LIMITS, check_biped),
    (LIMITS, check_torn_hand),
    (LIMITS, check_untested_limb),
    (LIMITS, check_helper_moved_aside),
]
