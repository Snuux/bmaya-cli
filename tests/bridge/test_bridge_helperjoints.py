"""Which helper joints a body gets, how they follow, and what they take of the skin."""

from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import helperjoints
from bmaya_bridge.bendcheck import Skin
from bmaya_bridge.bodyposes import carried, poses_of, turned
from bmaya_bridge.bodyroles import Body, unit
from bmaya_bridge.helperjoints import KINDS, Helper, Shared

MOST = 4


@pytest.fixture(scope="module")
def sample() -> body_sample.Sample:
    return body_sample.body()


@pytest.fixture(scope="module")
def body(sample: body_sample.Sample) -> Body:
    return body_sample.roles(sample)


def deformed(points: np.ndarray, weights: np.ndarray, moves: np.ndarray) -> np.ndarray:
    blended = np.einsum("nj,jik->nik", weights, moves)
    return np.einsum("ni,nik->nk", np.c_[points, np.ones(len(points))], blended)[:, :3]


def by_place(body: Body, *kinds: str) -> dict[str, Helper]:
    return {helper.place: helper for helper in helperjoints.plan(body, kinds).helpers}


def test_a_body_gets_every_kind_on_both_sides(body: Body) -> None:
    found = by_place(body, *KINDS)
    ones = {"elbow", "knee", "hip", "shoulder"}
    twists = {f"twist_{bone}" for bone in ("arm", "forearm", "thigh")}
    wanted = {f"{one}_{side}" for one in ones for side in "lr"}
    wanted |= {f"{one}_{side}_{number}" for one in twists for side in "lr" for number in (1, 2)}
    fingers = {place for place in found if place.startswith("finger_")}
    assert found.keys() - fingers == wanted
    assert len(fingers) == 2 * sum(map(len, [*body.fingers["l"], body.thumbs["l"]]))

    names = [joint.name for joint in body.joints]
    elbow = found["elbow_l"]
    assert elbow.name == "lowerarm_half_l"
    assert names[elbow.parent] == "upperarm_l"
    assert found["twist_forearm_r_2"].name == "lowerarm_twist_02_r"
    assert names[found["twist_forearm_r_2"].leader] == "hand_r"


def test_a_side_and_the_forearms_can_be_asked_for_alone(body: Body) -> None:
    assert by_place(body, "elbow_l").keys() == {"elbow_l"}
    forearms = {f"twist_forearm_{side}_{number}" for side in "lr" for number in (1, 2)}
    assert by_place(body, "wrist").keys() == forearms
    right = {place for place in forearms if "_r_" in place}
    assert by_place(body, "wrist_r", "knee_r").keys() == right | {"knee_r"}
    assert len(by_place(body, "twist_l")) == 6


@pytest.mark.parametrize("degrees", [40.0, 80.0, 120.0, 150.0])
def test_a_wrist_is_as_narrow_as_told(
    sample: body_sample.Sample, body: Body, degrees: float
) -> None:
    """Against the skin itself, turned about the forearm by its weights."""
    hand = body.roles["hand_l"]
    skin = Skin(body, sample.points, np.array(sample.counts), np.array(sample.corners))
    at = np.array(body.joints[hand].at)
    axis = unit(at - np.array(body.joints[body.roles["forearm_l"]].at))
    moves = carried(body, {hand: turned(axis, degrees)})
    posed = deformed(sample.points, sample.weights, moves)

    def away(points: np.ndarray) -> np.ndarray:
        offsets = points - at
        return np.linalg.norm(offsets - (offsets @ axis)[:, None] * axis, axis=1)

    verts = skin.places["wrist_l"]
    height = (sample.points[verts] - at) @ axis
    before, after = away(sample.points)[verts], away(posed)[verts]
    rings = [abs(height - one) < 0.1 for one in height]
    narrowest = min(after[ring].sum() / before[ring].sum() for ring in rings if ring.sum() > 5)
    told = helperjoints.left_of_wrist(skin, sample.weights, "l", degrees)
    assert told == pytest.approx(narrowest, abs=0.02)
    assert told < 1.0


def test_a_place_with_a_helper_gets_no_second_one(body: Body) -> None:
    elbow = by_place(body, "elbow")["elbow_l"]
    old = body.joints[0]._replace(
        path="|old", name="old", parent=elbow.parent, at=tuple(elbow.at), skins=True, rides=True
    )
    more = body._replace(joints=[*body.joints, old])
    found = helperjoints.plan(more, ["elbow"])
    assert [helper.place for helper in found.helpers] == ["elbow_r"]
    assert found.skipped == ["elbow_l: old is there already"]
    ours = helperjoints.plan(more, ["elbow"], own=[len(body.joints)])
    assert len(ours.helpers) == 2


def test_a_twist_joint_at_a_bend_leaves_room_for_the_half_joint(body: Body) -> None:
    elbow = by_place(body, "elbow")["elbow_l"]
    roll = body.joints[0]._replace(
        path="|roll",
        name="lowerarm_twist_01_l",
        parent=elbow.parent,
        at=tuple(elbow.at),
        skins=True,
        rides=True,
    )
    found = helperjoints.plan(body._replace(joints=[*body.joints, roll]), ["elbow"])
    assert [helper.place for helper in found.helpers] == ["elbow_l", "elbow_r"]
    assert found.skipped == []


@pytest.mark.parametrize(
    ("joint", "word", "number", "name"),
    [
        ("lowerarm_l", "twist", 1, "lowerarm_twist_01_l"),
        ("LeftForeArm", "twist", 2, "LeftForeArmTwist2"),
        ("Elbow_L", "half", 0, "ElbowHalf_L"),
        ("rig:calf_r", "half", 0, "rig:calf_half_r"),
        ("|root|shin.R", "half", 0, "shin_half.R"),
        ("finger", "half", 0, "finger_half"),
    ],
)
def test_names_go_on_as_the_skeleton_has_them(
    joint: str, word: str, number: int, name: str
) -> None:
    assert helperjoints.helper_name(joint, word, number) == name


@pytest.mark.parametrize("bend", [0.0, 70.0, 120.0])
def test_a_roll_is_shared_without_a_jump(body: Body, bend: float) -> None:
    helper = by_place(body, "twist")["twist_forearm_l_1"]
    across = unit(np.cross(helper.axis, (0.0, 0.0, 1.0)))
    for roll in range(-179, 180, 2):
        turn = turned(helper.axis, roll) @ turned(across, bend)
        found = helperjoints.turn_of(helper, {helper.leader: turn})
        np.testing.assert_allclose(found, turned(helper.axis, helper.share * roll), atol=1e-9)


def test_an_axis_of_the_joint_lies_along_its_bone() -> None:
    axis = unit(np.array([1.0, -2.0, 0.5]))
    for degrees in (0.0, 35.0, 170.0):
        frame = turned(np.array([0.3, 1.0, -0.2]), degrees)
        found, index = helperjoints.frame_along(frame, axis)
        assert abs(found[index] @ axis) == pytest.approx(1.0)
        np.testing.assert_allclose(found @ found.T, np.eye(3), atol=1e-12)
        moved = np.degrees(np.arccos(((found @ frame.T).trace() - 1) / 2).clip(-1, 1))
        assert moved <= 54.8, "farther than the nearest axis can be"


def test_only_the_two_bones_give_skin_and_the_fold_keeps_them(
    sample: body_sample.Sample, body: Body
) -> None:
    helpers = helperjoints.plan(body, KINDS).helpers
    first = len(sample.names)
    out = helperjoints.shared_out(body, sample.points, sample.weights, helpers, MOST)
    np.testing.assert_allclose(out.sum(axis=1), 1.0, atol=1e-9)
    assert (out > 0.0).sum(axis=1).max() <= MOST
    for number, helper in enumerate(helpers, first):
        bones = list(dict.fromkeys(helper.bones))
        held = sample.weights[:, bones].sum(axis=1)
        assert out[:, number].any(), helper.place
        assert not out[held == 0.0, number].any(), helper.place

    alone = by_place(body, "elbow")["elbow_l"]
    out = helperjoints.shared_out(body, sample.points, sample.weights, [alone], MOST)
    offsets = sample.points - alone.at
    near = np.linalg.norm(offsets, axis=1) < 6.0
    fold = near & (offsets[:, 2] > 3.0)
    back = near & (offsets[:, 2] < -3.0)
    # Half of the skin at the back, not more: with all of it the elbow comes to a point.
    assert 0.45 < out[back, first].max() < 0.55
    assert out[fold, first].max() == 0.0
    np.testing.assert_array_equal(out[fold, :first], sample.weights[fold])


def test_bends_and_rolls_keep_their_volume(sample: body_sample.Sample, body: Body) -> None:
    helpers = helperjoints.plan(body, ["elbow", "knee", "twist"]).helpers
    shared = helperjoints.shared_out(body, sample.points, sample.weights, helpers, MOST)
    old = body.joints[0]
    added = [
        old._replace(name=one.name, parent=one.parent, at=tuple(one.at), rides=True)
        for one in helpers
    ]
    more = body._replace(joints=[*body.joints, *added])
    skin = Skin(body, sample.points, np.array(sample.counts), np.array(sample.corners))
    places = {"elbow_140": "elbow_l", "knee_140": "knee_l", "forearm_roll_in": "wrist_l"}
    for pose in poses_of(body):
        if pose.name not in places:
            continue
        turns = dict(pose.turns)
        for number, one in enumerate(helpers, len(body.joints)):
            turns[number] = helperjoints.turn_of(one, pose.turns)
        volumes = []
        for weights, joints, moved in (
            (sample.weights, body, pose.turns),
            (shared, more, turns),
        ):
            moves = carried(joints, moved)
            posed = deformed(sample.points, weights, moves)
            cells = skin.measure(pose, posed, moves)
            volumes += [cell.volume for cell in cells if cell.place == places[pose.name]]
        was, now = volumes
        assert was + 5.0 < now < 104.0, (pose.name, was, now)


def test_weights_come_back() -> None:
    """Columns: upper, lower, half, another joint."""
    before = np.array([[0.5, 0.5, 0.0, 0.0], [0.25, 0.75, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
    after = np.array([[0.1, 0.1, 0.8, 0.0], [0.0, 0.5, 0.5, 0.0], [0.0, 0.0, 0.0, 1.0]])
    known = Shared(np.array([0, 1]), before[:2], after[:2])
    out, exact = helperjoints.given_back(after, [(2, 0, 1)], known)
    np.testing.assert_array_equal(out, before)
    assert exact == 2

    painted = after.copy()
    painted[1] = [0.0, 0.2, 0.4, 0.4]
    out, exact = helperjoints.given_back(painted, [(2, 0, 1)], known)
    assert exact == 1
    np.testing.assert_allclose(out[1], [0.1, 0.5, 0.0, 0.4])
    out, exact = helperjoints.given_back(painted, [(2, 0, 1)], None)
    assert exact == 0
    np.testing.assert_allclose(out[1], [0.2, 0.4, 0.0, 0.4])
