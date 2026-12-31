"""`bmaya skin --fold`: the width and the middle of the bend at a joint."""

from __future__ import annotations

from typing import Any

import body_sample
import numpy as np
from body_sample import Sample
from checks_bend import build, set_weights, with_helper
from checks_fix import place_score, weights
from harness import assert_read_only, call, expect_error
from maya import cmds

DENSE_STEP = 0.7


def fold(joint: str, **params: object) -> dict[str, Any]:
    return call("fold_skin", name="body", joint=joint, **params)


def now(joint: str) -> dict[str, Any]:
    return call("get_skin_fold", name="body", joint=joint)


def held(rows: np.ndarray, *joints: str) -> np.ndarray:
    names = weights()[1]
    return rows[:, [names.index(joint) for joint in joints]]


def assert_only_these(before: np.ndarray, after: np.ndarray, *joints: str) -> None:
    others = [name for name in weights()[1] if name not in joints]
    assert (held(after, *others) == held(before, *others)).all(), "another joint changed"
    sums = [held(rows, *joints).sum(axis=1) for rows in (before, after)]
    assert np.abs(sums[0] - sums[1]).max() < 1e-9, "the two bones hold more or less than before"


def dense() -> Sample:
    """A body whose limbs have edge loops enough to show how wide a passage is."""
    step = body_sample.RING_STEP
    body_sample.RING_STEP = DENSE_STEP
    try:
        return body_sample.body()
    finally:
        body_sample.RING_STEP = step


def rows_between(rows: np.ndarray, sample: Sample, joint: str, front: bool) -> float:
    """How long the piece of the shin's skin is that the thigh shares, on one side."""
    offsets = body_sample.off_joint(sample, joint)
    side = offsets[:, 2] > 1.0 if front else offsets[:, 2] < -1.0
    share = held(rows, joint)[:, 0]
    mixed = side & (share > 0.02) & (share < 0.98) & (np.linalg.norm(offsets, axis=1) < 20.0)
    return float(np.ptp(offsets[mixed, 1]))


def check_fold_a_knee() -> str:
    sample = dense()
    build(sample)
    before = weights()[0]
    start = assert_read_only("get_skin_fold", name="body", joint="knee_l")["joints"][0]
    assert start["joint"] == "shin_l" and start["inside"] == "back", start
    assert (start["upper"], start["lower"]) == (["thigh_l"], ["shin_l"]), start

    told = []
    for width, inside in (("0.4,0.4", ""), ("1.8,1.8", ""), ("1.8,1.8", "0.5,0.5")):
        found = fold("knee_l", width=width, inside=inside)
        after = weights()[0]
        assert_only_these(before, after, "thigh_l", "shin_l")
        changed = np.abs(after - before).max(axis=1) > 0.0
        assert found["changed"] == changed.sum() > 0, found
        joint = found["joints"][0]
        front, back = (rows_between(after, sample, "shin_l", side) for side in (True, False))
        told.append((front, back))
        reach = joint["now"]["reach"]
        assert 0.5 * np.ptp(reach) < front <= np.ptp(reach), (front, joint)
        score = found["poses"]["score"]["knee_l"]
        assert score["now"] == place_score("knee_l"), score
        cmds.undo()
        assert (weights()[0] == before).all(), "one undo did not bring every weight back"
        cmds.redo()
        assert (weights()[0] == after).all(), "redo did not repeat the edit"
        read = now("shin_l")["joints"][0]["now"]
        assert read["off"] < 0.02, read
        cmds.undo()
    narrow, wide, apart = told
    assert narrow[0] * 2.5 < wide[0] and narrow[1] * 2.5 < wide[1], told
    assert apart[0] > 0.8 * wide[0] and apart[1] < 0.6 * wide[1], told

    options = dict(part.lstrip("-").split("=") for part in _pairs(start["now"]["set"]))
    fold("knee_l", width="0.3")
    fold("knee_l", **options)
    off = np.abs(weights()[0] - before).max()
    assert off < 0.03, f"the settings it told bring the weights back only within {off}"
    return f"shared skin {[tuple(round(side, 1) for side in pair) for pair in told]} cm"


def _pairs(text: str) -> list[str]:
    """`--width 1,1 --shift=0.2` as NAME=VALUE."""
    return [part.strip().replace(" ", "=") for part in text.split("--") if part.strip()]


def check_fold_the_middle() -> str:
    build(dense())
    before = weights()[0]
    middles = {}
    for shift in ("-0.5", "0", "0.5"):
        fold("elbow_l", width="1,1", shift=shift)
        middles[shift] = held(weights()[0], "lowerarm_l").sum()
        cmds.undo()
    assert middles["-0.5"] > middles["0"] > middles["0.5"], middles
    fold("elbow_l", shift="0.5")
    moved = now("elbow_l")["joints"][0]["now"]["set"]
    cmds.undo()
    was = now("elbow_l")["joints"][0]["now"]["set"]
    # The widths that were not named stay.
    first, second = (dict(part.split("=") for part in _pairs(text)) for text in (was, moved))
    off = np.abs(
        np.array(first["width"].split(","), float) - np.array(second["width"].split(","), float)
    )
    assert off.max() < 0.1 and "0.5" in second["shift"], (was, moved)
    assert (weights()[0] == before).all()
    return f"the forearm holds {[round(value) for value in middles.values()]}"


def check_fold_other_side_and_fingers() -> str:
    sample = dense()
    build(sample)
    before = weights()[0]
    fold("knee_l", width="0.5")
    alone = weights()[0]
    assert (held(alone, "shin_r") == held(before, "shin_r")).all(), "the right changed unasked"
    cmds.undo()
    found = fold("knee_l", width="0.5", inside="0.3", mirror="x")
    both = weights()[0]
    assert [row["joint"] for row in found["joints"]] == ["shin_l", "shin_r"], found["joints"]
    assert np.abs(held(both, "shin_l", "thigh_l").sum() - held(both, "shin_r", "thigh_r").sum()) < 1
    left, right = (np.sort(held(both, joint)[:, 0]) for joint in ("shin_l", "shin_r"))
    assert np.abs(left - right).max() < 1e-6, "the sides differ"
    cmds.undo()
    assert (weights()[0] == before).all(), "both sides are not one undo step"

    joints = [name for name in sample.names if name.startswith("index_") and name.endswith("_l")]
    found = fold(",".join(joints[1:]), width="0.6")
    assert_only_these(before, weights()[0], *joints)
    assert len(found["joints"]) == len(joints) - 1 and found["joints"][0]["place"] == "fingers_l"
    assert any("all fingers" in note for note in found["notes"]), found["notes"]
    return f"left and right alike, {len(joints) - 1} finger joints in one step"


def with_twist(sample: Sample) -> Sample:
    """A joint in the middle of the left upper arm that holds the lower half of its skin."""
    arm, lower = (sample.names.index(name) for name in ("upperarm_l", "lowerarm_l"))
    line = sample.at[lower] - sample.at[arm]
    along = (sample.points - sample.at[arm]) @ line / (line @ line)
    shared = sample.weights[:, arm] * body_sample.smooth((along - 0.3) / 0.3)
    held_now = np.c_[sample.weights, shared]
    held_now[:, arm] -= shared
    return sample._replace(
        names=[*sample.names, "upperarm_twist_l"],
        parents=[*sample.parents, arm],
        at=np.vstack([sample.at, (sample.at[arm] + sample.at[lower]) / 2.0]),
        weights=held_now,
    )


def check_fold_helpers_and_locks() -> str:
    build(with_twist(dense()))
    before = weights()[0]
    found = fold("elbow_l", width="1.5")
    after = weights()[0]
    assert found["joints"][0]["upper"] == ["upperarm_twist_l", "upperarm_l"], found["joints"]
    assert_only_these(before, after, "upperarm_l", "upperarm_twist_l", "lowerarm_l")
    assert np.abs(held(after, "upperarm_twist_l") - held(before, "upperarm_twist_l")).max() > 0.1
    cmds.undo()

    cmds.setAttr("upperarm_twist_l.lockInfluenceWeights", True)
    found = fold("elbow_l", width="1.5")
    assert found["joints"][0]["upper"] == ["upperarm_l"], found["joints"]
    assert found["joints"][0].get("kept") == ["upperarm_twist_l"], found["joints"]
    assert_only_these(before, weights()[0], "upperarm_l", "lowerarm_l")
    cmds.undo()
    cmds.setAttr("lowerarm_l.lockInfluenceWeights", True)
    expect_error("fold_skin", "locked", name="body", joint="elbow_l", width="1")
    assert (weights()[0] == before).all()

    sample = with_helper(dense())
    build(sample)
    cmds.orientConstraint("lowerarm_l", "hand_l", "forearm_twist_l", maintainOffset=True)
    cmds.setAttr("forearm_twist_l_orientConstraint1.interpType", 2)
    before = weights()[0]
    found = fold("hand_l", width="1.5", max=6)
    # It turns half as far as the hand, so it is neither of the two bones.
    assert found["joints"][0].get("kept") == ["forearm_twist_l"], found["joints"]
    assert_only_these(before, weights()[0], "lowerarm_l", "hand_l")
    return "a twist joint goes with its bone, a half joint and locked ones keep theirs"


def check_fold_poses_sizes_units() -> str:
    """The numbers are radii: another size, unit or pose of the scene gives the same weights."""
    sample = dense()
    settings = {"width": "1.2,0.8", "inside": "0.6", "shift": "0.2"}
    build(sample)
    fold("knee_l", **settings)
    plain = weights()[0]
    small = now("knee_l")["joints"][0]["radius"]

    set_weights(sample)
    cmds.setKeyframe("shin_l", attribute="rotateX", time=1, value=0)
    cmds.setKeyframe("shin_l", attribute="rotateX", time=10, value=70)
    cmds.currentTime(10)
    cmds.currentUnit(linear="m")
    try:
        found = fold("knee_l", **settings)
    finally:
        cmds.currentUnit(linear="cm")
        cmds.currentTime(1)
    assert np.abs(weights()[0] - plain).max() < 1e-6, "a pose or a unit changed the result"
    assert abs(found["joints"][0]["radius"] - small / 100.0) < 1e-3 and found["unit"] == "m"

    build(sample._replace(points=sample.points * 3.0, at=sample.at * 3.0))
    fold("knee_l", **settings)
    assert np.abs(weights()[0] - plain).max() < 1e-5, "a body three times as big bends otherwise"
    assert abs(now("knee_l")["joints"][0]["radius"] - 3.0 * small) < 0.01
    return f"radius {small} cm, the same weights posed, in metres and three times as big"


def check_fold_errors() -> str:
    build(body_sample.body())
    before = weights()[0]
    for contains, params in (
        ("Nothing to change", {"joint": "knee_l"}),
        ("Bad --width", {"joint": "knee_l", "width": "0,1"}),
        ("Bad --width", {"joint": "knee_l", "width": "1,2,3"}),
        ("Bad --inside", {"joint": "knee_l", "inside": "wide"}),
        ("Bad --shift", {"joint": "knee_l", "shift": "nan"}),
        ("is not a joint", {"joint": "kneecap", "width": "1"}),
        ("turns every way", {"joint": "upperarm_l", "width": "1"}),
        ("No bone comes to", {"joint": "pelvis", "width": "1"}),
        ("no twin", {"joint": "head", "width": "1", "mirror": "x"}),
        ("Bad mirror", {"joint": "knee_l", "width": "1", "mirror": "side"}),
    ):
        expect_error("fold_skin", contains, name="body", **params)
    assert (weights()[0] == before).all()

    cmds.file(new=True, force=True)
    cmds.polyCylinder(radius=1, height=20, subdivisionsY=20, name="body")
    joints = [cmds.joint(None, name=f"link_{i}", position=(0, 7 * i - 7, 0)) for i in range(3)]
    for one, other in zip(joints[1:], joints, strict=False):
        cmds.parent(one, other)
    cmds.skinCluster(joints, "body", toSelectedBones=True, name="body_skin")
    expect_error("fold_skin", "which way", name="body", joint="link_1", width="1", inside="0.5")
    found = fold("link_1", width="2")
    reach = found["joints"][0]["now"]["reach"]
    assert "poses" not in found and np.abs(np.array(reach) - [-2, 2]).max() < 0.05, found
    return "refusals say what to pass; a rope has a width but no inside"


CHECKS = [
    ("fold_skin", check_fold_a_knee),
    ("get_skin_fold", check_fold_the_middle),
    ("fold other side", check_fold_other_side_and_fingers),
    ("fold helpers", check_fold_helpers_and_locks),
    ("fold sizes", check_fold_poses_sizes_units),
    ("fold errors", check_fold_errors),
]
