"""`bmaya rig`: where left and right are driven otherwise, what is left to do before the rig is
handed over, the length of the lists."""

from __future__ import annotations

from typing import Any

import rig_sample
from harness import assert_read_only
from maya import cmds

RIG = "get_rig_info"


def rig(**params: object) -> dict[str, Any]:
    return assert_read_only(RIG, root="rig", **params)


def check_sides() -> str:
    rig_sample.biped()
    assert rig()["issues"] == [], "a rig that mirrors has nothing to say"

    cmds.delete(cmds.listRelatives("hand_l", children=True, type="orientConstraint"))
    cmds.parentConstraint("arm_l_ctrl", "hand_l", maintainOffset=True)
    cmds.addAttr("arm_r_ctrl", longName="fist", keyable=True)
    cmds.delete(cmds.listRelatives("toe_r", children=True, type="orientConstraint"))
    loop, *sides = rig()["issues"]
    assert loop.startswith("hand_l is the end of the IK handle arm_l_ik"), loop
    assert sides == [
        "hand_l is driven in translate and rotate by a parentConstraint to arm_l_ctrl; "
        "hand_r in rotate by an orientConstraint to arm_r_ctrl",
        "toe_l is driven in rotate by an orientConstraint to toe_l_ctrl; toe_r by nothing",
        "arm_r_ctrl has fist to key and arm_l_ctrl has not",
    ], sides
    # The skeleton outside of the group of the controls belongs to the rig as well.
    cmds.parent("pelvis", world=True)
    assert rig()["issues"][1:] == sides
    return "a parentConstraint, a joint nothing drives, an attribute of one side"


def check_handover() -> str:
    rig_sample.biped()
    found = rig()["handover"]
    assert found["no_master"]["total"] == 9 and "cog_ctrl" in found["no_master"]["items"], found
    assert found["unlocked"] == {"scale": 1, "visibility": 42, "controls": 42}, found
    inside = found["inside_the_mesh"]["items"]
    assert {"cog_ctrl", "chest_ctrl", "head_ctrl"} <= set(inside), inside
    assert not {"arm_l_ctrl", "leg_r_pole"} & set(inside), inside
    assert not {"not_at_zero", "scaled", "dead_attributes"} & set(found), found

    master = rig_sample.control("master_ctrl", (0.0, 0.0, 0.0), "rig")
    for group in cmds.listRelatives("rig", children=True, type="transform"):
        if group.endswith("_ctrl_grp") and group != "master_ctrl_grp" or group.endswith("pole_grp"):
            cmds.parent(group, master)
    cmds.parent("arm_l_ctrl_grp", "rig")
    cmds.parentConstraint(master, "arm_l_ctrl_grp", maintainOffset=True)
    for control in ("cog_ctrl", "head_ctrl"):
        cmds.scale(12, 12, 12, f"{control}.cv[*]", relative=True, objectCenterPivot=True)
    cmds.setAttr("head_ctrl.rotateX", 5)
    cmds.setAttr("leg_l_ctrl.translateY", 5)
    cmds.setKeyframe("leg_l_ctrl.translateY")
    cmds.setAttr("arm_r_ctrl_grp.scaleX", -1)
    cmds.addAttr("arm_r_ctrl", longName="fist", keyable=True)
    found = rig(limit=2)["handover"]
    assert found["master"] == "master_ctrl" and "no_master" not in found, found
    assert found["not_at_zero"]["items"] == ["head_ctrl"], found["not_at_zero"]
    assert found["scaled"]["items"] == [{"name": "arm_r_ctrl_grp", "scale": [-1, 1, 1]}], found
    assert found["dead_attributes"]["items"] == ["arm_r_ctrl.fist"], found
    assert not {"cog_ctrl", "head_ctrl"} & set(found["inside_the_mesh"]["items"]), found
    return "master, zero, scale, dead attributes, buried controls"


def check_limit() -> str:
    rig_sample.biped()
    found = rig()
    held = found["constraints"]
    assert held["shown"] == 30 < held["total"], held["total"]
    assert found["next"] == f"`bmaya rig rig --limit {held['total']}` lists everything.", found
    whole = rig(limit=held["total"])
    assert len(whole["constraints"]["items"]) == held["total"] and "next" not in whole, whole
    assert rig(limit=3)["controls"]["shown"] == 3
    return f"{held['total']} constraints on request"


CHECKS = [(RIG, check_sides), (RIG, check_handover), (RIG, check_limit)]
