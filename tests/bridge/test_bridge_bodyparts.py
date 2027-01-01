"""Which skin may meet at a bend."""

from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import bodyparts, bodyroles
from bmaya_bridge.bodyroles import Joint

SAMPLE = body_sample.body()
JOINTS = body_sample.roles(SAMPLE).joints


def folds(joints: list[Joint], one: str, other: str) -> bool:
    body = bodyroles.find_body(joints, 1)
    names = [joint.name for joint in body.joints]
    found = bodyparts.folds_of(body)[names.index(one), names.index(other)]
    assert found == bodyparts.folds_of(body)[names.index(other), names.index(one)]
    return bool(found)


def with_joint(name: str, over: str, at: np.ndarray) -> list[Joint]:
    """The sample with one joint more, which carries nothing on."""
    parent = SAMPLE.names.index(over) if over else -1
    return [*JOINTS, Joint(f"|{name}", name, parent, tuple(at.tolist()), True)]


def place(name: str) -> np.ndarray:
    return SAMPLE.at[SAMPLE.names.index(name)]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("shin_l", "thigh_l"),
        ("upperarm_l", "clavicle_l"),
        ("upperarm_l", "chest"),
        ("upperarm_l", "spine_01"),
        ("thigh_l", "pelvis"),
        ("thigh_l", "spine_01"),
        ("index_01_l", "hand_l"),
        ("index_03_l", "index_01_l"),
        ("neck", "clavicle_l"),
    ],
)
def test_skin_that_meets_at_a_bend_is_a_fold(one: str, other: str) -> None:
    assert folds(JOINTS, one, other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("thigh_l", "thigh_r"),
        ("shin_l", "pelvis"),
        ("hand_l", "thigh_l"),
        ("lowerarm_l", "chest"),
        ("index_03_l", "hand_l"),
        ("index_01_l", "middle_01_l"),
        ("upperarm_l", "head"),
        ("thigh_l", "chest"),
        ("upperarm_l", "pelvis"),
    ],
)
def test_parts_that_met_are_no_fold(one: str, other: str) -> None:
    assert not folds(JOINTS, one, other)


def test_a_twist_joint_folds_like_the_bone_it_is_on() -> None:
    joints = with_joint("calf_twist_l", "shin_l", (place("shin_l") + place("foot_l")) / 2.0)
    assert folds(joints, "calf_twist_l", "thigh_l")
    assert not folds(joints, "calf_twist_l", "pelvis")


@pytest.mark.parametrize("over", ["thigh_l", ""])
def test_a_half_joint_folds_with_both_sides_of_its_bend(over: str) -> None:
    joints = with_joint("half_knee_l", over, place("shin_l"))
    assert folds(joints, "half_knee_l", "thigh_l")
    assert folds(joints, "half_knee_l", "foot_l")
    assert not folds(joints, "half_knee_l", "toe_l")


def test_lids_that_met_are_no_fold() -> None:
    joints = [*JOINTS]
    at = {
        "jaw": ("head", (0.0, 2.0, 2.0)),
        "chin": ("jaw", (0.0, -2.0, 8.0)),
        "lid_up": ("head", (3.0, 8.0, 8.0)),
        "lid_low": ("head", (3.0, 6.0, 8.0)),
    }
    for name, (over, offset) in at.items():
        index = [joint.name for joint in joints].index(over)
        spot = tuple((place("head") + offset).tolist())
        joints.append(Joint(f"|{name}", name, index, spot, True))
    assert not folds(joints, "lid_up", "lid_low")
    assert folds(joints, "lid_up", "head")
    assert folds(joints, "chin", "jaw")


def test_a_skeleton_that_is_no_body_goes_by_its_joints() -> None:
    joints = [
        Joint(f"|rope_{number}", f"rope_{number}", number - 1, (5.0 * number, 0.0, 0.0), True)
        for number in range(4)
    ]
    assert folds(joints, "rope_0", "rope_1")
    assert not folds(joints, "rope_0", "rope_3")


def test_joints_without_a_skeleton_are_never_a_fold() -> None:
    joints = [
        Joint(f"|prop_{number}", f"prop_{number}", -1, (5.0 * number, 0.0, 0.0), True)
        for number in range(3)
    ]
    assert not folds(joints, "prop_0", "prop_1")
