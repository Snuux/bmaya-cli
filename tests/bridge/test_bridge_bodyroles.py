from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import bodyroles

BODY = body_sample.body()
SIDED = {
    "clavicle": "Shoulder",
    "upperarm": "Arm",
    "lowerarm": "ForeArm",
    "hand": "Hand",
    "thigh": "UpLeg",
    "shin": "Leg",
    "foot": "Foot",
    "toe": "ToeBase",
}
MIXAMO = {
    **{
        f"{ours}_{side}": f"mixamorig:{word}{theirs}"
        for side, word in (("l", "Left"), ("r", "Right"))
        for ours, theirs in SIDED.items()
    },
    "pelvis": "mixamorig:Hips",
    "chest": "mixamorig:Spine2",
    "head": "mixamorig:Head",
}
BIPED = {
    **{
        f"{ours}_{side.lower()}": f"Bip01 {side} {theirs}"
        for side in "LR"
        for ours, theirs in (
            ("clavicle", "Clavicle"),
            ("upperarm", "UpperArm"),
            ("lowerarm", "Forearm"),
            ("hand", "Hand"),
            ("thigh", "Thigh"),
            ("shin", "Calf"),
            ("foot", "Foot"),
            ("toe", "Toe0"),
        )
    },
    "pelvis": "Bip01 Pelvis",
    "head": "Bip01 Head",
}


def role_joints(sample: body_sample.Sample, found: bodyroles.Body) -> dict[str, int]:
    return {role: index for role, index in found.roles.items() if not role.startswith("thumb")}


@pytest.mark.parametrize("names", [MIXAMO, BIPED])
def test_the_same_roles_under_other_names(names: dict[str, str]) -> None:
    plain = body_sample.roles(BODY)
    other = body_sample.roles(body_sample.renamed(BODY, names))
    assert plain.missing == other.missing == []
    assert plain.unknown == other.unknown == []
    assert role_joints(BODY, plain) == role_joints(BODY, other)
    assert plain.fingers == other.fingers and plain.thumbs == other.thumbs


def test_a_nameless_elbow_is_found_by_the_shape_of_the_arm_and_told() -> None:
    found = body_sample.roles(body_sample.renamed(BODY, {"lowerarm_l": "joint7_l"}))
    assert found.roles["forearm_l"] == BODY.names.index("lowerarm_l")
    assert found.by_shape == ["forearm_l"]


def test_a_skeleton_with_no_names_at_all_is_read_by_its_shape() -> None:
    names = {name: f"joint{index}" for index, name in enumerate(BODY.names) if name != "head"}
    found = body_sample.roles(body_sample.renamed(BODY, names))
    assert found.missing == []
    named = body_sample.roles(BODY).roles
    assert found.roles == {role: i for role, i in named.items() if not role.startswith("toe")}


def test_a_joint_nothing_speaks_for_is_named_and_can_be_given() -> None:
    plain = body_sample.fingerless(BODY)
    limb = {"arm_l": "upperarm_l", "forearm_l": "lowerarm_l", "hand_l": "hand_l"}
    names = {name: f"bone_{number}" for number, name in enumerate(limb.values())}
    sample = body_sample.renamed(plain, names)
    found = body_sample.roles(sample)
    given = {role: plain.names.index(name) for role, name in limb.items()}
    assert found.missing == list(limb)
    assert set(given.values()) <= set(found.unknown)

    helped = body_sample.roles(sample, given)
    assert helped.missing == helped.unknown == []
    assert helped.roles == body_sample.roles(plain).roles


def test_a_helper_that_stands_in_the_ankle_is_not_the_foot() -> None:
    foot = BODY.names.index("foot_l")
    sample = BODY._replace(
        names=[*BODY.names, "ankle_l_fit"],
        parents=[*BODY.parents, BODY.names.index("shin_l")],
        at=np.vstack([BODY.at, BODY.at[foot]]),
    )
    assert body_sample.roles(sample).roles["foot_l"] == foot
