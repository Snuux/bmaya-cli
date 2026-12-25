from __future__ import annotations

import math
import random
import time
from collections.abc import Callable

import pytest
from bmaya_bridge import jointmotion as jm
from bmaya_bridge import motioncheck as mc
from bmaya_bridge.lodcheck import cross
from bmaya_bridge.skeleton import sub

STILL = (0.0, 0.0, 0.0, 1.0)
UP = (0.0, 1.0, 0.0)
DOWN = (0.0, -1.0, 0.0)
FORWARD = (0.0, 0.0, 1.0)
BACK = (0.0, 0.0, -1.0)
LEFT = (1.0, 0.0, 0.0)
RIGHT = (-1.0, 0.0, 0.0)
Bones = dict[str, tuple[str, mc.Vec]]
Moves = dict[str, list[mc.Quat]]


def spin(axis: mc.Vec, degrees: float) -> mc.Quat:
    half = math.radians(degrees) / 2.0
    x, y, z = jm.times(jm.unit(axis), math.sin(half))
    return (x, y, z, math.cos(half))


def toward(start: mc.Vec, end: mc.Vec, degrees: float) -> mc.Quat:
    """The turn that swings a bone pointing at `start` towards `end`."""
    return spin(cross(start, end), degrees)


def mirrored(turn: mc.Quat) -> mc.Quat:
    return (turn[0], -turn[1], -turn[2], turn[3])


def human(calf_forward: float = 1.0, foot_back: float = 2.0) -> Bones:
    """A T-pose facing +Z with Y up: elbows straight, knees bent a little, a twist helper on
    each thigh, three fingers on each hand."""
    bones: Bones = {
        "pelvis": ("", (0.0, 100.0, 0.0)),
        "spine": ("pelvis", (0.0, 115.0, 0.0)),
        "chest": ("spine", (0.0, 140.0, 0.0)),
        "neck": ("chest", (0.0, 155.0, 0.0)),
        "head": ("neck", (0.0, 165.0, 0.0)),
        "head_end": ("head", (0.0, 185.0, 0.0)),
    }
    for side, sign in (("l", 1.0), ("r", -1.0)):
        limbs: Bones = {
            "thigh": ("pelvis", (10.0, 95.0, 0.0)),
            "thigh_twist": ("thigh", (10.0, 95.0, 0.0)),
            "calf": ("thigh", (10.0, 52.0, calf_forward)),
            "foot": ("calf", (10.0, 8.0, -foot_back)),
            "ball": ("foot", (10.0, 0.0, 10.0)),
            "toe": ("ball", (10.0, 0.0, 18.0)),
            "clavicle": ("chest", (4.0, 145.0, 0.0)),
            "upperarm": ("clavicle", (16.0, 145.0, 0.0)),
            "forearm": ("upperarm", (44.0, 145.0, 0.0)),
            "hand": ("forearm", (72.0, 145.0, 0.0)),
        }
        for finger, depth in (("index", 3.0), ("middle", 0.0), ("ring", -3.0)):
            limbs[finger] = ("hand", (80.0, 145.0, depth))
            limbs[finger + "_end"] = (finger, (88.0 + 3.0 - abs(depth), 145.0, depth))
        for name, (parent, (x, y, z)) in limbs.items():
            above = parent if parent in bones else f"{parent}_{side}"
            bones[f"{name}_{side}"] = (above, (sign * x, y, z))
    return bones


def play(
    bones: Bones,
    moves: Moves,
    count: int,
    orients: dict[str, mc.Quat] | None = None,
    rename: Callable[[str], str] = str,
) -> tuple[jm.Skeleton, jm.Rest]:
    """Forward kinematics. A move is a joint's turn per frame in world axes, its parent held at
    rest; an orient is the rotation the joint has at rest."""
    skeleton: jm.Skeleton = {}
    rest: jm.Rest = {}
    carried: dict[str, list[mc.Quat]] = {}
    for name, (parent, home) in bones.items():
        orient = (orients or {}).get(name, STILL)
        turns = moves.get(name, [STILL] * count)
        if parent:
            offset = sub(home, bones[parent][1])
            above = skeleton[parent].positions
            positions = [
                jm.add(above[at], jm.rotate(carried[parent][at], offset)) for at in range(count)
            ]
            carried[name] = [mc.multiply(carried[parent][at], turns[at]) for at in range(count)]
        else:
            positions = [home] * count
            carried[name] = turns
        rotations = [mc.multiply(turn, orient) for turn in carried[name]]
        skeleton[name] = jm.Node(name, rename(name), parent, positions, rotations)
        rest[name] = jm.Place(home, orient)
    return skeleton, rest


def carried_off(
    skeleton: jm.Skeleton, rest: jm.Rest, turns: list[mc.Quat], rest_turn: mc.Quat = STILL
) -> tuple[jm.Skeleton, jm.Rest]:
    """The whole clip turned and shifted through the world, another way each frame."""
    moved = {}
    for path, node in skeleton.items():
        positions = [
            jm.add(jm.rotate(turns[at], place), (7.0 * at, 0.0, -3.0 * at))
            for at, place in enumerate(node.positions)
        ]
        rotations = [mc.multiply(turns[at], own) for at, own in enumerate(node.rotations)]
        moved[path] = node._replace(positions=positions, rotations=rotations)
    turned = {
        path: jm.Place(jm.rotate(rest_turn, place.position), mc.multiply(rest_turn, place.rotation))
        for path, place in rest.items()
    }
    return moved, turned


def setup(count: int, up: int = 1, step: float = 1.0) -> mc.Setup:
    frames = [index * step for index in range(count)]
    return mc.Setup(frames, mc.spans(frames, []), 185.0, 1.0, up, 30.0)


def wave(count: int, size: float, shift: float = 0.0) -> list[float]:
    return [size * math.sin(2.0 * math.pi * (at / (count - 1) + shift)) for at in range(count)]


def walk(count: int = 25, knee: float = 30.0, roll: float = 0.0) -> Moves:
    """Legs swinging, feet kept level, arms hanging from the T-pose and swinging against the
    legs while each upper arm rolls about itself."""
    moves: Moves = {}
    for side, away, shift in (("l", LEFT, 0.0), ("r", RIGHT, 0.5)):
        hips = wave(count, 25.0, shift)
        knees = [knee + bend for bend in wave(count, knee, shift + 0.25)]
        arms = wave(count, 20.0, shift + 0.5)
        rolls = wave(count, roll, shift + 0.1)
        moves[f"thigh_{side}"] = [toward(DOWN, FORWARD, hip) for hip in hips]
        moves[f"calf_{side}"] = [toward(DOWN, BACK, bend) for bend in knees]
        moves[f"foot_{side}"] = [toward(FORWARD, UP, knees[at] - hips[at]) for at in range(count)]
        moves[f"upperarm_{side}"] = [
            mc.multiply(
                toward(DOWN, FORWARD, arms[at]),
                mc.multiply(toward(away, DOWN, 90.0), spin(away, rolls[at])),
            )
            for at in range(count)
        ]
        moves[f"forearm_{side}"] = [toward(away, FORWARD, 25.0 + arm) for arm in arms]
    return moves


def angles(
    skeleton: jm.Skeleton,
    rest: jm.Rest,
    picked: list[str],
    contacts: list[str] | None = None,
    up: int = 1,
) -> dict[str, jm.Joint]:
    count = len(skeleton[picked[0]].positions)
    joints = jm.joint_angles(skeleton, rest, picked, contacts or [], setup(count, up), False)
    return {f"{joint.name} {joint.kind}": joint for joint in joints}


def same(one: dict[str, jm.Joint], other: dict[str, jm.Joint]) -> None:
    assert one.keys() == other.keys()
    for key, joint in one.items():
        twin = other[key]
        assert joint.axis == pytest.approx(twin.axis, abs=1e-6), key
        assert joint.angle == pytest.approx(twin.angle, abs=1e-6), key
        for turn, expected in zip(joint.turn, twin.turn, strict=True):
            assert turn == pytest.approx(expected, abs=1e-6), key


LIMBS = ["thigh_l", "calf_l", "foot_l", "upperarm_l", "forearm_l", "thigh_r", "calf_r", "foot_r"]
LIMBS += ["upperarm_r", "forearm_r"]
FEET = ["foot_l", "foot_r"]


def test_a_flexion_put_into_a_joint_comes_back_in_degrees() -> None:
    moves = {
        "thigh_l": [toward(DOWN, FORWARD, 30.0)],
        "calf_l": [toward(DOWN, BACK, 40.0)],
        "foot_l": [toward(FORWARD, UP, 15.0)],
        "forearm_l": [toward(LEFT, FORWARD, 50.0)],
        "upperarm_r": [mc.multiply(toward(DOWN, FORWARD, 20.0), toward(RIGHT, DOWN, 90.0))],
        "upperarm_l": [toward(LEFT, DOWN, 90.0)],
    }
    found = angles(*play(human(), moves, 1), [*moves])
    read = {key.split()[0]: joint.angle[0] for key, joint in found.items()}
    assert read == pytest.approx(
        {
            "thigh_l": 30.0,
            "calf_l": 40.0,
            "foot_l": 15.0,
            "forearm_l": 50.0,
            "upperarm_r": 20.0,
            "upperarm_l": 0.0,
        },
        abs=1e-6,
    )
    assert found["calf_l joint"].parent == "thigh_l" and found["calf_l joint"].side == "l"


def test_the_trunk_bending_forward_and_a_heel_coming_up_on_any_heading_are_positive() -> None:
    moves = {
        "spine": [toward(UP, FORWARD, 10.0)],
        "neck": [toward(UP, FORWARD, 12.0)],
        "head": [toward(UP, FORWARD, 14.0)],
        "foot_r": [toward(FORWARD, DOWN, 35.0)],
    }
    walking_elsewhere = carried_off(*play(human(), moves, 1), [spin(UP, 100.0)])
    found = angles(*walking_elsewhere, [*moves], FEET)
    read = {key: joint.angle[0] for key, joint in found.items()}
    assert read == pytest.approx(
        {
            "spine joint": 10.0,
            "neck joint": 12.0,
            "head joint": 14.0,
            "foot_r joint": -35.0,
            "foot_r ground": 35.0,
        },
        abs=1e-6,
    )
    assert found["foot_r ground"].parent == "" and found["foot_r ground"].axis == LEFT


def test_how_joints_are_oriented_changes_nothing() -> None:
    random.seed(4)
    orients = {
        name: spin((random.random(), random.random(), 0.3), 300.0 * random.random())
        for name in human()
    }
    plain = angles(*play(human(), walk(), 25), LIMBS, FEET)
    turned = angles(*play(human(), walk(), 25, orients), LIMBS, FEET)
    same(plain, turned)


def test_carrying_the_character_through_the_world_changes_nothing() -> None:
    moves = walk()
    moves["foot_l"] = [spin((1.0, 0.0, 0.5), 3.0 * at) for at in range(25)]
    skeleton, rest = play(human(), moves, 25)
    headings = [spin(UP, 15.0 * at) for at in range(25)]
    plain = angles(skeleton, rest, LIMBS, FEET)
    carried = angles(*carried_off(skeleton, rest, headings, spin(UP, 140.0)), LIMBS, FEET)
    assert plain["foot_l ground"].angle == pytest.approx(carried["foot_l ground"].angle, abs=1e-6)
    for key in plain:
        if key.endswith("joint"):
            assert plain[key].angle == pytest.approx(carried[key].angle, abs=1e-6), key


def test_one_rig_keeps_its_axes_in_another_clip() -> None:
    jumping = {name: [toward(DOWN, BACK, 80.0)] * 3 for name in ("calf_l", "calf_r")}
    jumping["upperarm_l"] = [spin((0.2, 0.9, 0.4), 70.0 * at) for at in range(3)]
    one = angles(*play(human(), walk(), 25), LIMBS, FEET)
    other = angles(*play(human(), jumping, 3), LIMBS, FEET)
    assert {key: joint.axis for key, joint in one.items()} == {
        key: joint.axis for key, joint in other.items()
    }


def test_left_and_right_are_mirror_images() -> None:
    moves = walk(roll=30.0)
    for name in ("thigh", "calf", "foot", "upperarm", "forearm"):
        moves[f"{name}_r"] = [mirrored(turn) for turn in moves[f"{name}_l"]]
    found = angles(*play(human(), moves, 25), LIMBS, FEET)
    for key, joint in found.items():
        if joint.side == "l":
            twin = found[key.replace("_l ", "_r ")]
            assert joint.angle == pytest.approx(twin.angle, abs=1e-6), key
            assert twin.axis == pytest.approx((joint.axis[0], -joint.axis[1], -joint.axis[2])), key


def test_a_spin_of_several_turns_is_unwrapped_whatever_the_sign_of_its_quaternions() -> None:
    bones: Bones = {"frame": ("", (0.0, 0.0, 0.0)), "door": ("frame", (50.0, 0.0, 0.0))}
    turns = [spin(DOWN, 50.0 * at) for at in range(30)]
    flipped = [
        turn if at % 3 else (-turn[0], -turn[1], -turn[2], -turn[3])
        for at, turn in enumerate(turns)
    ]
    plain = angles(*play(bones, {"door": turns}, 30), ["door"])["door joint"]
    other = angles(*play(bones, {"door": flipped}, 30), ["door"])["door joint"]
    assert plain.axis == pytest.approx(UP) and plain.side == ""
    assert plain.angle == pytest.approx([-50.0 * at for at in range(30)], abs=1e-6)
    assert other.angle == pytest.approx(plain.angle, abs=1e-6)
    assert [part for turn in other.turn for part in turn] == pytest.approx(
        [part for turn in plain.turn for part in turn], abs=1e-6
    )


def test_a_knee_hyperextended_at_rest_still_flexes_positive() -> None:
    bones = human(calf_forward=-1.0, foot_back=0.0)
    found = angles(*play(bones, {"calf_l": [toward(DOWN, BACK, 40.0)]}, 1), ["calf_l"])
    assert found["calf_l joint"].angle[0] == pytest.approx(40.0, abs=1e-6)


def test_an_arm_hanging_from_a_t_pose_swings_about_zero_however_it_rolls() -> None:
    found = angles(*play(human(), walk(roll=40.0), 25), ["upperarm_l", "upperarm_r"])
    assert found["upperarm_l joint"].angle == pytest.approx(wave(25, 20.0, 0.5), abs=1e-6)
    assert found["upperarm_r joint"].angle == pytest.approx(wave(25, 20.0, 0.0), abs=1e-6)


def test_a_z_up_scene_reads_the_same() -> None:
    skeleton, rest = play(human(), walk(), 25)
    tip = spin(LEFT, 90.0)
    tipped = carried_off(skeleton, rest, [tip] * 25, tip)
    plain = angles(skeleton, rest, LIMBS + ["spine"], FEET)
    other = angles(*tipped, LIMBS + ["spine"], FEET, up=2)
    for key, joint in plain.items():
        assert joint.angle == pytest.approx(other[key].angle, abs=1e-6), key
        assert jm.rotate(tip, joint.axis) == pytest.approx(other[key].axis, abs=1e-6), key


def test_a_rig_without_side_names_tells_its_sides_by_where_they_are() -> None:
    numbers = {name: f"bone{index}" for index, name in enumerate(human())}
    named = play(human(), walk(), 25)
    numbered = play(human(), walk(), 25, rename=numbers.__getitem__)
    assert (
        jm.read_rig(*numbered, 1, []).sides["calf_r"] == "r"
        and jm.read_rig(*numbered, 1, []).sides["neck"] == ""
    )
    one = angles(*named, LIMBS, FEET)
    other = angles(*numbered, LIMBS, FEET)
    for key, joint in one.items():
        twin = other[key.replace(key.split()[0], numbers[key.split()[0]])]
        assert (joint.side, joint.angle) == (twin.side, twin.angle), key


def test_names_escaped_by_fbx_tell_the_side_before_the_place_does() -> None:
    def escaped(name: str) -> str:
        return "rig:" + name.replace("_l", "FBXASC046r").replace("_r", "FBXASC046l")

    skeleton, rest = play(human(), {}, 1, rename=escaped)
    sides = jm.read_rig(skeleton, rest, 1, []).sides
    assert [sides[path] for path in ("thigh_l", "hand_r", "head")] == ["r", "l", ""]


def dog() -> Bones:
    bones: Bones = {"pelvis": ("", (0.0, 50.0, 0.0)), "chest": ("pelvis", (0.0, 50.0, 60.0))}
    for side, x in (("l", 8.0), ("r", -8.0)):
        bones[f"thigh_{side}"] = ("pelvis", (x, 50.0, 0.0))
        bones[f"shank_{side}"] = (f"thigh_{side}", (x, 32.0, 10.0))
        bones[f"hock_{side}"] = (f"shank_{side}", (x, 14.0, -4.0))
        bones[f"paw_{side}"] = (f"hock_{side}", (x, 2.0, -2.0))
        bones[f"claw_{side}"] = (f"paw_{side}", (x, 0.0, 5.0))
    return bones


def more_bent(bones: Bones, name: str, child: str, degrees: float) -> mc.Quat:
    parent = bones[name][0]
    inward = sub(bones[name][1], bones[parent][1])
    outward = sub(bones[child][1], bones[name][1])
    return spin(cross(inward, outward), degrees)


def test_a_leg_bent_at_rest_reads_more_bend_as_positive() -> None:
    bones = dog()
    moves = {
        "shank_l": [more_bent(bones, "shank_l", "hock_l", 20.0)],
        "hock_r": [more_bent(bones, "hock_r", "paw_r", 30.0)],
    }
    found = angles(*play(bones, moves, 1), ["shank_l", "hock_r"], ["paw_l", "paw_r"])
    assert found["shank_l joint"].angle[0] == pytest.approx(20.0, abs=1e-6)
    assert found["hock_r joint"].angle[0] == pytest.approx(30.0, abs=1e-6)


def test_a_bare_chain_reads_more_bend_as_positive_and_has_no_sides() -> None:
    bones: Bones = {
        "base": ("", (0.0, 0.0, 0.0)),
        "arm": ("base", (0.0, 30.0, 0.0)),
        "wrist": ("arm", (0.0, 60.0, 5.0)),
        "tip": ("wrist", (0.0, 85.0, 15.0)),
    }
    moves = {
        name: [more_bent(bones, name, child, 25.0)]
        for name, child in (("arm", "wrist"), ("wrist", "tip"))
    }
    found = angles(*play(bones, moves, 1), ["arm", "wrist"])
    assert [joint.angle[0] for joint in found.values()] == pytest.approx([25.0, 25.0], abs=1e-6)
    assert [joint.side for joint in found.values()] == ["", ""]


def test_odd_skeletons_are_measured_without_complaint() -> None:
    alone: Bones = {"ball": ("", (0.0, 5.0, 0.0))}
    stacked: Bones = {
        "a": ("", (0.0, 0.0, 0.0)),
        "b": ("a", (0.0, 0.0, 0.0)),
        "c": ("b", (0.0, 0.0, 0.0)),
        "d": ("c", (0.0, 10.0, 0.0)),
    }
    for bones in (alone, stacked, human()):
        moves = {name: [spin((1.0, 2.0, 3.0), 20.0 * at) for at in range(4)] for name in bones}
        skeleton, rest = play(bones, moves, 4)
        picked = jm.default_joints(skeleton, jm.read_rig(skeleton, rest, 1, []), [], list(skeleton))
        assert picked and len(picked) <= 8
        assert len(jm.joint_angles(skeleton, rest, list(skeleton), [], setup(4), True)) == len(
            bones
        )
        assert jm.stands(rest, skeleton, 1)
        assert jm.built_rest(skeleton, [], setup(4)).keys() == rest.keys()
        assert jm.limb(jm.read_rig(skeleton, rest, 1, []), picked[0])


def test_a_limb_runs_from_its_first_long_bone_through_the_contact_to_the_tip() -> None:
    rig = jm.read_rig(*play(human(), {}, 1), 1, [])
    assert jm.limb(rig, "foot_l") == ["thigh_l", "calf_l", "foot_l", "ball_l", "toe_l"]
    assert jm.limb(rig, "hand_r")[:4] == [
        "upperarm_r",
        "forearm_r",
        "hand_r",
        "middle_r",
    ]


def hung_on(bones: Bones, extra: Bones) -> Bones:
    return {**bones, **extra}


def both(name: str, parent: str, x: float, y: float, z: float) -> Bones:
    return {
        f"{name}_{side}": (f"{parent}_{side}", (sign * x, y, z))
        for side, sign in (("l", 1.0), ("r", -1.0))
    }


def rolled(bones: Bones, above: str, below: str) -> Bones:
    """With a roll joint half-way down a bone, in the chain itself."""
    out: Bones = {}
    for name, (parent, place) in bones.items():
        if name[:-2] == below:
            roll = f"{above}roll{name[-2:]}"
            middle = jm.times(jm.add(bones[parent][1], place), 0.5)
            out[roll] = (parent, middle)
            parent = roll
        out[name] = (parent, place)
    return out


def odd_bodies() -> dict[str, Bones]:
    plain = human()
    knee = {
        **both("calf_corrective", "calf", 10.0, 52.0, 1.0),
        **both("calf_front", "calf_corrective", 10.0, 52.0, 7.0),
    }
    twists = {
        **both("thigh_turn", "thigh", 10.0, 81.0, 0.0),
        **both("thigh_turn_end", "thigh_turn", 10.0, 55.0, 0.0),
        **both("calf_turn", "calf", 10.0, 22.0, -1.0),
        **both("calf_turn_end", "calf_turn", 10.0, -4.0, -2.0),
    }
    holster: Bones = {
        "holster_l": ("thigh_l", (15.0, 90.0, 0.0)),
        "pistol_l": ("holster_l", (15.0, 80.0, 0.0)),
    }
    tail: Bones = {
        "tail_1": ("pelvis", (0.0, 90.0, -12.0)),
        "tail_2": ("tail_1", (0.0, 3.0, -40.0)),
        "tail_3": ("tail_2", (0.0, 2.0, -90.0)),
        "tail_4": ("tail_3", (0.0, 2.0, -140.0)),
    }
    every = plain
    for above, below in (
        ("thigh", "calf"),
        ("calf", "foot"),
        ("upperarm", "forearm"),
        ("forearm", "hand"),
    ):
        every = rolled(every, above, below)
    short = hung_on(plain, both("thigh", "pelvis", 10.0, 78.0, 0.0))
    short |= both("thigh_twist", "thigh", 10.0, 78.0, 0.0)
    short |= {name: ("pelvis", short[name][1]) for name in ("thigh_l", "thigh_r")}
    return {
        "correctives": hung_on(plain, knee),
        "twists with ends": hung_on(plain, twists),
        "holster": hung_on(plain, holster),
        "a joint far below": hung_on(plain, {"anchor": ("pelvis", (0.0, -90.0, 0.0))}),
        "tail": hung_on(plain, tail),
        "rolls": every,
        "short thighs": short,
    }


@pytest.mark.parametrize("body", odd_bodies())
def test_extra_joints_and_short_thighs_do_not_move_the_knee(body: str) -> None:
    moves = {
        "thigh_l": [toward(DOWN, FORWARD, 30.0)],
        "calf_l": [toward(DOWN, BACK, 40.0)],
        "upperarm_l": [toward(LEFT, DOWN, 90.0)],
        "forearm_l": [toward(LEFT, FORWARD, 50.0)],
    }
    picked = ["thigh_l", "calf_l", "foot_l", "upperarm_l", "forearm_l", "hand_l", "clavicle_l"]
    skeleton, rest = play(odd_bodies()[body], moves, 1)
    found = angles(skeleton, rest, picked, FEET)
    places = [found[f"{name} joint"].place for name in picked]
    assert places == ["leg 0", "leg 1", "leg 2", "arm 0", "arm 1", "arm 2", "arm -1"]
    bent = [found[f"{name} joint"].angle[0] for name in ("thigh_l", "calf_l", "forearm_l")]
    assert bent == pytest.approx([30.0, 40.0, 50.0], abs=1e-6)
    assert jm.limb(jm.read_rig(skeleton, rest, 1, FEET), "foot_l")[0] == "thigh_l"

    def knee_from_built(bones: Bones) -> float:
        moving, _ = play(bones, moves, 1)
        built = jm.built_rest(moving, FEET, setup(1))
        return angles(moving, built, ["calf_l"], FEET)["calf_l joint"].angle[0]

    assert knee_from_built(odd_bodies()[body]) == pytest.approx(knee_from_built(human()), abs=1.0)


def test_two_legs_that_start_at_one_point_are_two_legs() -> None:
    bones = {
        name: (parent, (0.0 if name[:-2] in ("thigh", "calf", "foot") else x, y, z))
        for name, (parent, (x, y, z)) in human().items()
    }
    rig = jm.read_rig(*play(bones, {}, 1), 1, FEET)
    assert [jm.limb(rig, foot)[0] for foot in FEET] == ["thigh_l", "thigh_r"]


def test_a_skeleton_without_left_and_right_names_reads_the_same() -> None:
    moves = {"thigh_l": [toward(DOWN, FORWARD, 30.0)], "calf_l": [toward(DOWN, BACK, 40.0)]}
    for body in ("correctives", "tail"):
        bones = odd_bodies()[body]
        numbers = {name: f"joint{index}" for index, name in enumerate(bones)}
        skeleton, rest = play(bones, moves, 1, rename=numbers.__getitem__)
        found = angles(skeleton, rest, ["thigh_l", "calf_l"], FEET)
        joints = [found[f"{numbers[name]} joint"] for name in ("thigh_l", "calf_l")]
        assert [joint.angle[0] for joint in joints] == pytest.approx([30.0, 40.0], abs=1e-6), body
        assert [joint.place for joint in joints] == ["leg 0", "leg 1"], body


def test_a_leg_lifted_at_rest_is_still_a_leg() -> None:
    bones = human()
    for name in ("foot_l", "ball_l", "toe_l"):
        x, y, z = bones[name][1]
        bones[name] = (bones[name][0], (x, y + 40.0, z - 40.0))
    found = angles(*play(bones, {}, 1), ["calf_l"], FEET)
    assert found["calf_l joint"].place == "leg 1"


def test_a_hand_among_the_contacts_stays_a_hand() -> None:
    moves = {"forearm_l": [toward(LEFT, FORWARD, 50.0)]}
    skeleton, rest = play(human(), moves, 1)
    forearm = angles(skeleton, rest, ["forearm_l"], [*FEET, "hand_l"])["forearm_l joint"]
    assert forearm.angle[0] == pytest.approx(50.0, abs=1e-6) and forearm.place == "arm 1"


def test_a_bird_walks_on_a_short_thigh_that_goes_forward() -> None:
    bones: Bones = {"pelvis": ("", (0.0, 50.0, 0.0)), "chest": ("pelvis", (0.0, 60.0, 25.0))}
    bones |= {
        name: (parent.replace("body_l", "pelvis").replace("body_r", "pelvis"), place)
        for name, (parent, place) in {
            **both("thigh", "body", 8.0, 48.0, 0.0),
            **both("shin", "thigh", 8.0, 42.0, 9.0),
            **both("hock", "shin", 8.0, 24.0, -4.0),
            **both("foot", "hock", 8.0, 3.0, 2.0),
            **both("toe", "foot", 8.0, 0.0, 10.0),
        }.items()
    }
    names = ["thigh_l", "shin_l", "hock_l", "foot_l"]
    found = angles(*play(bones, {}, 1), names, ["foot_l", "foot_r"])
    assert [found[f"{name} joint"].place for name in names] == ["leg 0", "leg 1", "leg 2", "leg 3"]


def test_default_joints_are_the_legs_of_the_contacts_or_what_turns_most() -> None:
    skeleton, rest = play(human(), walk(), 25)
    legs = ["thigh_l", "calf_l", "foot_l", "thigh_r", "calf_r", "foot_r"]
    rig = jm.read_rig(skeleton, rest, 1, FEET)
    assert jm.default_joints(skeleton, rig, FEET, list(skeleton)) == legs

    moves: Moves = {name: [toward(LEFT, UP, 0.4 * at) for at in range(2)] for name in human()}
    lively = [
        "spine",
        "thigh_l",
        "calf_l",
        "foot_l",
        "forearm_l",
        "hand_l",
        "thigh_r",
        "calf_r",
        "hand_r",
    ]
    for size, name in enumerate(lively):
        moves[name] = [toward(LEFT, UP, (10.0 + size) * at) for at in range(2)]
    skeleton, rest = play(human(), moves, 2)
    found = jm.default_joints(skeleton, jm.read_rig(skeleton, rest, 1, []), [], list(human()))
    assert found == lively[1:]


def test_speed_is_a_central_difference_in_degrees_a_second_inside_each_span() -> None:
    bones: Bones = {"frame": ("", (0.0, 0.0, 0.0)), "door": ("frame", (50.0, 0.0, 0.0))}
    turned = [0.0, 2.0, 6.0, 12.0, 20.0, 90.0, 92.0, 96.0, 102.0, 110.0]
    skeleton, rest = play(bones, {"door": [spin(UP, angle) for angle in turned]}, 10)
    frames = [2.0 * at for at in range(10)]
    two_clips = mc.Setup(frames, [(0, 4), (5, 9)], 50.0, 1.0, 1, 30.0)
    joint = jm.joint_angles(skeleton, rest, ["door"], [], two_clips, False)[0]
    half = [30.0, 45.0, 75.0, 105.0, 120.0]
    assert joint.speed == pytest.approx(half + half, abs=1e-6)

    cycle = [
        10.0 * math.sin(at * math.tau / 9.0) + 5.0 * math.cos(at * math.tau / 9.0)
        for at in range(10)
    ]
    skeleton, rest = play(bones, {"door": [spin(UP, angle) for angle in cycle]}, 10)
    looped = jm.joint_angles(skeleton, rest, ["door"], [], setup(10), True)[0]
    wrapped = (cycle[1] - cycle[8]) / 2.0 * 30.0
    assert looped.speed[0] == pytest.approx(wrapped) and looped.speed[9] == pytest.approx(wrapped)


def folded(bones: Bones) -> jm.Rest:
    """The pose a rig without joint orients takes at zero: every bone along one axis."""
    rest: jm.Rest = {}
    for name, (parent, home) in bones.items():
        if parent:
            reach = math.dist(home, bones[parent][1])
            rest[name] = jm.Place(jm.add(rest[parent].position, (0.0, 0.0, -reach)), STILL)
        else:
            rest[name] = jm.Place(home, STILL)
    return rest


def test_a_rig_folded_up_at_zero_does_not_stand() -> None:
    skeleton, rest = play(human(), walk(), 25)
    assert jm.stands(rest, skeleton, 1)
    assert not jm.stands(folded(human()), skeleton, 1)

    posing, _ = play(human(), {}, 1)
    assert not jm.stands(folded(human()), posing, 1)


def test_a_built_rest_reads_a_walk_as_its_real_rest_does_whatever_frame_it_starts_on() -> None:
    picked = ["thigh_l", "calf_l", "foot_l", "thigh_r", "calf_r", "upperarm_l", "forearm_r"]
    for knee, start in ((30.0, 0), (55.0, 9)):
        moves = {name: turns[start:] + turns[:start] for name, turns in walk(knee=knee).items()}
        skeleton, rest = play(human(), moves, 25)
        headings = [spin(UP, 200.0)] * 25
        skeleton, rest = carried_off(skeleton, rest, headings)
        real = angles(skeleton, rest, picked, FEET)
        built = jm.built_rest(skeleton, FEET, setup(25))
        made = angles(skeleton, built, picked, FEET)
        for key, joint in real.items():
            assert made[key].angle == pytest.approx(joint.angle, abs=6.0), key
            if "arm" not in key:
                assert made[key].axis == pytest.approx(joint.axis, abs=0.05), key


def test_a_thousand_frames_of_eight_joints_take_well_under_a_second() -> None:
    skeleton, rest = play(human(), walk(count=1000), 1000)
    started = time.perf_counter()
    jm.joint_angles(skeleton, rest, LIMBS[:8], FEET, setup(1000), True)
    assert time.perf_counter() - started < 0.5
