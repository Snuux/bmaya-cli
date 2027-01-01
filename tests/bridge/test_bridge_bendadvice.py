from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import bendadvice, bendcheck, bendreport, bodyposes, helperjoints, shapepose
from bmaya_bridge.bendadvice import RULES, Advice

BODY = body_sample.body()
MISSING = {
    helper.place
    for helper in helperjoints.plan(body_sample.roles(BODY), helperjoints.KINDS).helpers
}


def column(name: str) -> int:
    return BODY.names.index(name)


def round_joint(joint: str, reach: float) -> np.ndarray:
    return np.linalg.norm(body_sample.off_joint(BODY, joint), axis=1) < reach


def moved(chosen: np.ndarray, joint: str, amount: float) -> body_sample.Sample:
    """The body with that much of the weight of the chosen skin given to one joint."""
    weights = BODY.weights.copy()
    weights[chosen] *= 1.0 - amount
    weights[chosen, column(joint)] += amount
    return BODY._replace(weights=weights)


def advised(
    sample: body_sample.Sample, place: str, measure: str, pose_name: str
) -> tuple[Advice, float]:
    """The advice for a measure of a place in a pose, and its score."""
    body = body_sample.roles(sample)
    skin = bendcheck.Skin(body, sample.points, np.array(sample.counts), np.array(sample.corners))
    pose = next(pose for pose in bodyposes.poses_of(body) if pose.name == pose_name)
    moves = bodyposes.carried(body, pose.turns)
    cells = skin.measure(pose, body_sample.deformed(sample, body, pose), moves)
    cell = next(cell for cell in cells if cell.place == place)
    verts = cell.worst[measure]
    score = bendreport.score(measure, getattr(cell, measure), place, pose_name)
    pulls = bendcheck.pulls(skin, verts, sample.weights, moves)
    side = bendcheck.spot(skin, place, verts)
    advice = bendadvice.advise(
        skin, sample.weights, place, side, measure, score, pose_name, verts, pulls, MISSING
    )
    return advice, score


def test_a_bone_of_the_other_leg_is_taken_off_the_knee() -> None:
    inner = round_joint("shin_l", 9.0) & (body_sample.off_joint(BODY, "shin_l")[:, 0] < 0.0)
    advice, score = advised(moved(inner, "thigh_r", 0.4), "knee_l", "bulge", "leg_side")
    assert score > 1.0
    assert advice.text() in (
        "Move weight from thigh_r to thigh_l",
        "Move weight from thigh_r to shin_l",
    )
    assert advice.zone.startswith("knee_l:") and "thigh_r" not in advice.holders


def test_an_armpit_that_stays_with_the_chest_is_given_to_the_arm() -> None:
    advice, score = advised(body_sample.torn_armpit(BODY), "shoulder_l", "stretch", "arm_up")
    assert score > 1.0
    assert advice.text() == "Move weight from chest to upperarm_l"
    assert advice.flags(1.0).startswith("--fix shoulder_l:under --grow ")
    assert {"chest", "upperarm_l"} <= set(advice.holders)


def test_a_finger_zone_grows_over_all_of_the_tip_that_is_held_wrong() -> None:
    skin = bendcheck.Skin(
        body_sample.roles(BODY), BODY.points, np.array(BODY.counts), np.array(BODY.corners)
    )
    starts = np.array([segment.start for segment in skin.segments])[skin.home]
    tip = np.flatnonzero(starts == column("index_03_l"))
    radius = skin.radius["fingers_l"]
    far = [(column("index_01_l"), 1.0)]

    def grown(wrong: np.ndarray) -> float:
        weights = moved(np.isin(np.arange(len(BODY.points)), wrong), "index_01_l", 1.0).weights
        return bendadvice.past_damage(skin, weights, tip[:3], far, radius) / radius

    assert grown(tip[:3]) == pytest.approx(2.0)
    assert 2.0 < grown(tip) <= 3.0


def test_the_chest_is_at_home_in_the_armpit() -> None:
    skin = bendcheck.Skin(
        body_sample.roles(BODY), BODY.points, np.array(BODY.counts), np.array(BODY.corners)
    )
    starts = np.array([segment.start for segment in skin.segments])[skin.home]
    ribs = round_joint("upperarm_l", 12.0) & (starts == column("clavicle_l"))
    advice, score = advised(moved(ribs, "chest", 0.5), "shoulder_l", "bulge", "arm_up")
    assert score > 1.0
    assert advice.text() == "Give clavicle_l more of the weight, chest less"


def test_two_bones_of_a_joint_are_blended_wider() -> None:
    weights = BODY.weights.copy()
    knee = round_joint("shin_l", 14.0)
    below = weights[knee, column("shin_l")] > weights[knee, column("thigh_l")]
    weights[knee] = 0.0
    weights[knee, np.where(below, column("shin_l"), column("thigh_l"))] = 1.0
    advice, score = advised(BODY._replace(weights=weights), "knee_l", "stretch", "squat")
    assert score > 1.0
    assert advice.words == bendadvice.BLEND
    assert set(advice.bones.values()) == {"thigh_l", "shin_l"}
    assert advice.flags(1.0).startswith("--fix knee_l:front --grow ")


def test_a_shape_is_told_with_the_pose_it_is_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bendadvice, "SHAPES", {("hip", "volume"): ("leg_front",)})
    monkeypatch.setattr(bendadvice, "USUAL", 0.0)
    monkeypatch.setattr(bendadvice, "FLAT", 100.0)
    advice, _ = advised(BODY, "hip_l", "volume", "leg_front")
    assert advice.text() == "Add a shape for this pose"
    assert advice.flags(1.0) == "--shape hip_l=leg_front"


def test_shapes_are_advised_in_poses_that_bend_the_place() -> None:
    poses = bodyposes.poses_of(body_sample.roles(BODY))
    for (part, _), names in bendadvice.SHAPES.items():
        assert set(names) <= set(shapepose.own_poses(poses, f"{part}_l")), part


def test_a_hand_that_holds_the_hip_asks_for_a_new_bind() -> None:
    outer = round_joint("thigh_l", 12.0) & (body_sample.off_joint(BODY, "thigh_l")[:, 0] > 2.0)
    advice, _ = advised(moved(outer, "hand_l", 0.5), "hip_l", "bulge", "arm_up")
    assert advice.text().startswith("Move weight from hand_l to ")
    assert advice.flags(1.0) == "--bind"


def test_a_flat_elbow_is_narrowed_before_it_gets_a_half_joint() -> None:
    advice, _ = advised(body_sample.thin_elbow(BODY), "elbow_l", "volume", "elbow_140")
    assert advice.flags(1.0) == "--fold elbow_l --width 1,1"
    advice, score = advised(BODY, "elbow_l", "volume", "elbow_140")
    assert score > 1.2 and advice.flags(1.0) == "--helpers elbow"


@pytest.mark.parametrize(
    ("place", "pose", "score", "mend"),
    [
        ("elbow_l", "elbow_140", 1.1, "half"),
        ("elbow_l", "elbow_140", 0.9, ""),
        ("wrist_l", "wrist_down", 1.1, ""),
        ("wrist_l", "wrist_up", 1.1, "shape"),
        ("ankle_l", "foot_down", 1.1, "shape"),
        ("ankle_l", "foot_down", 1.4, "fold"),
        ("knee_l", "knee_140", 4.4, "half"),
        ("knee_l", "knee_140", 5.1, "fold"),
        ("hip_l", "leg_front", 1.4, ""),
        ("hip_l", "leg_side", 1.4, "shape"),
        ("hip_l", "leg_side", 0.9, ""),
        ("hip_l", "leg_side", 2.2, "bind"),
        ("fingers_l", "fist", 2.2, "bind"),
    ],
)
def test_a_command_for_a_thin_limb_is_there_where_it_leaves_it_thicker(
    place: str, pose: str, score: float, mend: str
) -> None:
    cause = bendadvice.cause_of(place, "volume", score, pose, 0.0, "", MISSING)
    assert RULES["volume", cause].mend == mend


@pytest.mark.parametrize(
    ("place", "measure", "pose", "far", "stranger", "cause"),
    [
        ("knee_r", "bulge", "squat", 0.06, "leg_l", "other leg"),
        ("ankle_r", "stretch", "squat", 0.0, "", "joint"),
        ("ankle_r", "stretch", "squat", 0.1, "leg_r", "joint"),
        ("ankle_r", "bulge", "squat", 0.1, "leg_r", "too far"),
        ("neck", "bulge", "squat", 0.2, "", "too far"),
        ("neck", "bulge", "squat", 0.2, "arm_l", "other limb"),
        ("hip_l", "stretch", "squat", 0.5, "arm_l", "other limb"),
        ("hip_l", "stretch", "squat", 0.1, "leg_r", "joint"),
        ("hip_l", "stretch", "squat", 0.4, "leg_r", "other leg"),
        ("spine", "crease", "squat", 0.1, "arm_l", "other limb"),
        ("shoulder_l", "crease", "squat", 0.3, "arm_l", "too far"),
        ("fingers_l", "bulge", "squat", 0.9, "arm_l", "other finger"),
        ("elbow_l", "crease", "elbow_140", 0.0, "", "deep bend"),
        ("elbow_l", "crease", "elbow_90", 0.0, "", "one pose"),
        ("elbow_l", "crease", "elbow_90", 0.3, "arm_l", "too far"),
        ("elbow_l", "crease", "arm_roll_in", 0.0, "", "joint"),
        ("wrist_l", "volume", "arm_roll_in", 0.0, "", "roll"),
        ("shoulder_r", "volume", "arm_roll_in", 0.0, "", "roll"),
        ("hip_l", "volume", "arm_roll_in", 0.0, "", "joint"),
        ("neck", "volume", "arm_roll_in", 0.0, "", "joint"),
    ],
)
def test_the_cause_of_a_trouble(
    place: str, measure: str, pose: str, far: float, stranger: str, cause: str
) -> None:
    assert bendadvice.cause_of(place, measure, 1.5, pose, far, stranger, MISSING) == cause
    assert (measure, cause) in RULES


def test_a_wrung_wrist_gets_twist_joints_only_where_they_help() -> None:
    advice, score = advised(BODY, "wrist_l", "volume", "forearm_roll_in")
    assert score > 1.0 and advice.text() == "Let a twist joint take part of the turn"
    assert advice.flags(1.0) == "--helpers twist"
    held_from_afar = moved(round_joint("hand_l", 9.0), "chest", 0.4)
    advice, score = advised(held_from_afar, "wrist_l", "volume", "forearm_roll_in")
    assert score > 1.0 and advice.flags(1.0) == ""
    assert advice.text().startswith("Mend the weights here")


@pytest.mark.parametrize(
    ("place", "pose", "mend"),
    [("wrist_l", "forearm_roll_in", ""), ("elbow_l", "elbow_140", "shape")],
)
def test_what_is_left_for_a_place_that_has_its_helper(place: str, pose: str, mend: str) -> None:
    cause = bendadvice.cause_of(place, "volume", 1.1, pose, 0.0, "", set())
    assert RULES["volume", cause].mend == mend


def test_every_cause_has_a_rule_for_every_measure_that_can_have_it() -> None:
    strangers = ("", "leg_l", "leg_r", "arm_l", "arm_r")
    for place in all_places():
        for measure in bendreport.MEASURES:
            for pose in ("elbow_90", "leg_side", "arm_roll_in"):
                for stranger in strangers:
                    for far, score in ((0.0, 1.2), (0.1, 3.0), (0.6, 3.0)):
                        cause = bendadvice.cause_of(
                            place, measure, score, pose, far, stranger, MISSING
                        )
                        assert (measure, cause) in RULES, (place, measure, cause)


def all_places() -> list[str]:
    parts = ("shoulder", "elbow", "wrist", "fingers", "hip", "knee", "ankle")
    return ["neck", "spine", *(f"{part}_{side}" for part in parts for side in "lr")]


def test_places_a_zone_cannot_mend_get_words_alone() -> None:
    assert bendadvice.mends("ankle_r", "front")
    assert not bendadvice.mends("neck", "over") and not bendadvice.mends("hip_l", "under")
    assert not bendadvice.mends("spine", "")


def test_no_command_is_said_where_none_helps() -> None:
    """The skin between the thighs, with a helper joint that holds the thigh's."""
    under = body_sample.off_joint(BODY, "thigh_l")
    near = (np.linalg.norm(under, axis=1) < 14.0) & (under[:, 0] < -3.0) & (under[:, 1] < 0.0)
    advice, score = advised(moved(near, "thigh_r", 0.7), "hip_l", "bulge", "leg_side")
    assert score > 1.0 and advice.flags(1.0) == ""
    assert advice.text() == bendadvice.NO_FIX and not advice.bones


def test_weight_goes_to_the_helper_that_holds_the_skin() -> None:
    body = body_sample.roles(BODY)
    thigh = body.roles["thigh_l"]
    twist = body.joints[thigh]._replace(path="|twist", name="twist_l", parent=thigh, rides=True)
    helped = body._replace(joints=[*body.joints, twist])
    skin = bendcheck.Skin(helped, BODY.points, np.array(BODY.counts), np.array(BODY.corners))
    vertex = int(np.linalg.norm(BODY.points - np.array((16.0, 75.0, 0.5)), axis=1).argmin())
    weights = np.c_[BODY.weights, np.zeros(len(BODY.weights))]
    assert bendadvice.taker(skin, weights, vertex) == thigh
    weights[:, -1], weights[:, thigh] = 0.8 * weights[:, thigh], 0.2 * weights[:, thigh]
    assert bendadvice.taker(skin, weights, vertex) == len(body.joints)


def test_a_spot_whose_surroundings_are_wrong_too_asks_for_a_new_bind() -> None:
    """--fix takes the weights of the skin round its zone."""
    wide = round_joint("upperarm_l", 40.0) & (BODY.points[:, 0] > 0.0)
    advice, _ = advised(moved(wide, "lowerarm_l", 0.6), "shoulder_l", "stretch", "arm_up")
    assert "lowerarm_l" in advice.bones.values()
    assert advice.flags(1.0) == "--bind"


def test_a_name_with_a_path_is_safe_in_a_shell() -> None:
    advice = Advice("", {}, "knee_l:back", 2.0, ("a|shin", "thigh"))
    assert advice.flags(0.01) == '--fix knee_l:back --grow 0.02 --bones "a|shin,thigh"'


def test_a_skin_just_bound_is_not_sent_to_bind_again() -> None:
    anew = bendadvice.Advice("Bind anew, or add a shape for this pose", {}, command="--bind")
    told = bendadvice.once_bound(anew, "shoulder_l", "thin", "arm_back")
    assert told.command == "--shape shoulder_l=arm_back"
    assert not bendadvice.once_bound(anew, "fingers_l", "thin", "fist").command
    assert not bendadvice.once_bound(anew, "hip_l", "crease", "squat").command
    fold = anew._replace(command="--fold wrist_l --width 1,1")
    assert bendadvice.once_bound(fold, "wrist_l", "thin", "wrist_down") == fold
