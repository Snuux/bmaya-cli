"""`bmaya motion` on a joint that leaves its bone length, and on what slides by design."""

from __future__ import annotations

from typing import Any

import rig_sample
from harness import assert_read_only, call
from maya import cmds

MOTION = "get_motion"


def key_hand() -> None:
    for time, value in ((1, 0.0), (6, 12.0), (12, 0.0)):
        cmds.setKeyframe("arm_l_ctrl", attribute="translateX", time=time, value=-value)
        cmds.setKeyframe("cog_ctrl", attribute="translateY", time=time, value=-value / 3.0)
    cmds.playbackOptions(minTime=1, maxTime=12)


def slid(**params: object) -> list[dict[str, Any]]:
    found = assert_read_only(MOTION, frames="1:12", **params)
    return [each for each in found["issues"]["items"] if each["type"] == "bone_length"]


def check_torn_bone() -> str:
    rig_sample.biped()
    key_hand()
    assert slid(names="pelvis") == [], "a hand that turns keeps its bone"

    # Half of the way of the hand goes to a control that stays.
    cmds.spaceLocator(name="stay")
    cmds.delete(cmds.pointConstraint("hand_l", "stay"))
    cmds.pointConstraint("arm_l_ctrl", "stay", "hand_l", maintainOffset=True)
    found = slid(names="pelvis")
    assert [each["node"] for each in found] == ["hand_l"], found
    torn = found[0]
    assert torn["parent"] == "lowerarm_l" and torn["max"] - torn["min"] > 2.0, torn
    assert torn["why"].startswith("moved by a pointConstraint to arm_l_ctrl"), torn
    sheet = call(MOTION, names="pelvis", frames="1:12", image=True)
    assert "bone_length" in sheet["issues"]["counts"], sheet["issues"]
    return f"{torn['min']} to {torn['max']} cm"


def check_what_slides_by_design() -> str:
    """The hips bob over a root, a limb stretches as a whole, a joint is scaled."""
    rig_sample.arm()
    rig_sample.stretch("upperarm", "forearm", "hand", "arm_ctrl")
    for time, value in ((1, 0.0), (12, 40.0)):
        cmds.setKeyframe("arm_ctrl", attribute="translateX", time=time, value=value)
    assert slid(names="chest") == []
    assert cmds.getAttr("hand.translateX", time=12) > 1.2 * cmds.getAttr("hand.translateX", time=1)

    rig_sample.arm()
    cmds.delete("arm_ik")
    for time, value in ((1, 1.0), (12, 1.5)):
        cmds.setKeyframe("forearm", attribute="scaleX", time=time, value=value)
    assert slid(names="chest") == []
    for time, value in ((1, 0.0), (12, 5.0)):
        cmds.setKeyframe("hand", attribute="translateY", time=time, value=value * 8.0)
    found = slid(names="chest")
    assert [(each["node"], each["why"]) for each in found] == [
        ("hand", "its translate has keys")
    ], found
    return "stretch and scale are quiet, keys on the hand's translate are told"


CHECKS = [(MOTION, check_torn_bone), (MOTION, check_what_slides_by_design)]
