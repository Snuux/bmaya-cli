from __future__ import annotations

import math

import motion_sample
import pytest
from bmaya_bridge import jointmotion as jm
from bmaya_bridge import motionfigure
from bmaya_bridge.skeleton import dot

from .test_bridge_jointmotion import (
    FEET,
    FORWARD,
    LEFT,
    RIGHT,
    STILL,
    UP,
    Bones,
    carried_off,
    dog,
    human,
    play,
    spin,
)

LEGS = ["thigh_l", "calf_l", "foot_l", "thigh_r", "calf_r", "foot_r"]
SMALL = ("index", "middle", "ring")


def drawn(
    bones: Bones,
    measured: list[str],
    feet: list[str] | None = None,
    weighted: set[str] | None = None,
) -> list[motionfigure.Bone]:
    skeleton, rest = play(bones, {}, 1)
    return motionfigure.drawn_bones(skeleton, rest, measured, feet or [], weighted or set(), 1)


def ends(bones: list[motionfigure.Bone]) -> set[str]:
    return {path for bone in bones for path in bone[:2]}


def test_a_body_is_drawn_without_fingers_and_helpers() -> None:
    body = human()
    for name, (above, (x, y, z)) in human().items():
        if name.startswith(SMALL) and "end" in name:
            body[name] = (above, (math.copysign(84.0, x), y, z))
    bones = drawn(body, LEGS, FEET)
    kept = {name for name in body if not name.startswith(SMALL) and "twist" not in name}
    fingers = {"index_l", "index_r"}
    assert ends(bones) == kept | fingers
    assert bones[0].start == "pelvis"
    assert len({bone.end for bone in bones}) == len(bones)


def test_a_head_as_short_as_a_finger_is_drawn_and_a_helper_on_a_bone_is_not() -> None:
    bones = human()
    del bones["head_end"]
    bones["neck"] = ("chest", (0.0, 146.0, 0.0))
    bones["head"] = ("neck", (0.0, 149.0, 1.0))
    bones["calf_roll_l"] = ("calf_l", (10.0, 24.0, -1.3))
    found = ends(drawn(bones, LEGS, FEET))
    assert {"neck", "head"} <= found
    assert "calf_roll_l" not in found


def test_a_measured_joint_is_drawn_whatever_it_is() -> None:
    found = drawn(human(), ["index_l"])
    assert motionfigure.Bone("index_l", "index_end_l", True) in found
    assert sum(bone.lit for bone in found) == 1


def test_measured_joints_light_the_bones_after_them_and_a_foot_down_to_the_toes() -> None:
    lit = [(bone.start, bone.end) for bone in drawn(human(), LEGS, FEET) if bone.lit]
    for side in "lr":
        chain = [f"{name}_{side}" for name in ("thigh", "calf", "foot", "ball", "toe")]
        assert set(zip(chain, chain[1:], strict=False)) <= set(lit)
    assert len(lit) == 8


def test_with_a_skin_what_moves_none_of_it_is_left_out() -> None:
    bones = human()
    bones["pole"] = ("pelvis", (0.0, 100.0, 60.0))
    assert "pole" in ends(drawn(bones, LEGS))
    assert "pole" not in ends(drawn(bones, LEGS, weighted=set(human())))


def test_a_root_under_the_feet_is_not_drawn() -> None:
    bones: Bones = {"root": ("", (0.0, 0.0, 0.0)), **human()}
    bones["pelvis"] = ("root", bones["pelvis"][1])
    assert drawn(bones, LEGS)[0].start == "pelvis"
    assert drawn(bones, ["root"])[0].start == "root"


def test_a_bare_chain_and_a_dog_are_drawn_whole() -> None:
    chain: Bones = {"a": ("", (0.0, 0.0, 0.0)), "b": ("a", (0.0, 9.0, 0.0)), "c": ("b", LEFT)}
    assert [bone[:2] for bone in drawn(chain, ["b"])] == [("a", "b"), ("b", "c")]
    assert len(drawn(dog(), [])) >= 8


def test_the_tilt_of_a_foot_is_at_the_bone_after_it() -> None:
    bones = drawn(human(), LEGS, FEET)
    assert motionfigure.tilted_part(bones, "foot_l") == "ball_l"
    assert motionfigure.tilted_part(bones, "toe_l") == "toe_l"


def test_charts_go_down_the_body_with_the_pairs_beside_each_other() -> None:
    _, rest = play(human(), {}, 1)
    paths = ["foot_l", "thigh_l", "head", "calf_l", "foot_r", "calf_r", "thigh_r"]
    order = [paths[at] for at in motionfigure.top_down(rest, paths, 1)]
    assert order == ["head", "thigh_l", "thigh_r", "calf_l", "calf_r", "foot_l", "foot_r"]


@pytest.mark.parametrize(
    ("sides", "beside"), [({"l", "r"}, RIGHT), ({"r", ""}, RIGHT), ({""}, RIGHT), ({"l"}, LEFT)]
)
def test_the_camera_stands_at_the_measured_side_a_little_to_the_front(
    sides: set[str], beside: jm.Vec
) -> None:
    skeleton, rest = play(human(), {}, 1)
    toward = motionfigure.look_from(skeleton, rest, FEET, "pelvis", sides, 1, [0])
    assert math.hypot(*toward) == pytest.approx(1.0)
    assert dot(toward, beside) > 0.85
    assert 0.3 < dot(toward, FORWARD) < 0.5
    assert 0.0 < dot(toward, UP) < 0.2


def test_the_camera_goes_round_with_the_character() -> None:
    turn = spin(UP, 130.0)
    still, rest = play(human(), {}, 1)
    skeleton, _ = carried_off(still, rest, [turn])
    plain = motionfigure.look_from(still, rest, FEET, "pelvis", {""}, 1, [0])
    turned = motionfigure.look_from(skeleton, rest, FEET, "pelvis", {""}, 1, [0])
    assert turned == pytest.approx(jm.rotate(turn, plain))
    assert still["pelvis"].rotations == [STILL]


def test_the_camera_of_a_film_stands_for_the_way_the_character_faces_on_the_whole() -> None:
    still, rest = play(human(), {}, 4)
    plain = motionfigure.look_from(still, rest, FEET, "pelvis", {""}, 1, [0])

    swaying, _ = carried_off(still, rest, [spin(UP, turn) for turn in (30.0, -30.0, 20.0, -20.0)])
    film = motionfigure.look_from(swaying, rest, FEET, "pelvis", {""}, 1, [0, 1, 2, 3])
    assert film == pytest.approx(plain)

    round_about, _ = carried_off(still, rest, [spin(UP, 90.0 * at) for at in range(4)])
    film = motionfigure.look_from(round_about, rest, FEET, "pelvis", {""}, 1, [0, 1, 2, 3])
    assert film == pytest.approx(plain)


def test_the_first_issue_inside_the_clip_names_the_frame() -> None:
    walk = motion_sample.walk()
    assert motionfigure.default_frame(walk) == 21
    late = {"type": "stray_keys", "node": "hip", "count": 12, "first": 40}
    keys = {"type": "subframe_keys", "node": "hip", "count": 5, "first": 3.517}
    assert motionfigure.default_frame(walk._replace(issues=[late, keys])) == 4
    assert motionfigure.default_frame(walk._replace(issues=[late])) == 0
    assert motionfigure.default_frame(motion_sample.punch()) == 0
