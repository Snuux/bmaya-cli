from __future__ import annotations

import math

import pytest
from bmaya_bridge import gait
from bmaya_bridge.jointmotion import Node, Place, Rest, Skeleton
from bmaya_bridge.motioncheck import Quat, Setup, Vec, multiply, spans
from bmaya_bridge.motionreport import Contact, Cycle

STILL: Quat = (0.0, 0.0, 0.0, 1.0)
REST = {
    "hips": (0.0, 90.0, 0.0),
    "thigh_l": (10.0, 90.0, 0.0),
    "calf_l": (10.0, 50.0, 1.0),
    "foot_l": (10.0, 10.0, 0.0),
    "ball_l": (10.0, 2.0, 14.0),
    "thigh_r": (-10.0, 90.0, 0.0),
    "calf_r": (-10.0, 50.0, 1.0),
    "foot_r": (-10.0, 10.0, 0.0),
    "ball_r": (-10.0, 2.0, 14.0),
}
PARENTS = {
    "hips": "",
    "thigh_l": "hips",
    "calf_l": "thigh_l",
    "foot_l": "calf_l",
    "ball_l": "foot_l",
    "thigh_r": "hips",
    "calf_r": "thigh_r",
    "foot_r": "calf_r",
    "ball_r": "foot_r",
}
STRIDE = 120.0
STANCE = 0.6
SWING_HEIGHT = 12.0


def pitch(degrees: float) -> Quat:
    half = math.radians(degrees) / 2.0
    return (math.sin(half), 0.0, 0.0, math.cos(half))


def foot_at(phase: float, stride: float, lift: float) -> tuple[float, float]:
    """How far ahead of its landing the foot is, and how high: still, then swinging through."""
    if phase < STANCE:
        return 0.0, 0.0
    share = (phase - STANCE) / (1.0 - STANCE)
    return stride * (share - math.sin(2.0 * math.pi * share) / (2.0 * math.pi)), (
        lift * math.sin(math.pi * share)
    )


def walk(
    count: int = 32,
    cycles: int = 1,
    in_place: bool = False,
    slip: float = 0.0,
    lift: float = SWING_HEIGHT,
    turn: Quat = STILL,
) -> tuple[Skeleton, Rest, list[float]]:
    """Two feet that stand still while the hips go on by a stride each cycle. `slip` drags the
    left foot sideways by that much in each stance."""
    frames = [float(at) for at in range(count * cycles + 1)]
    paths: dict[str, list[Vec]] = {name: [] for name in REST}
    for at in frames:
        time = at / count
        for name, (x, y, z) in REST.items():
            side = 0.5 if name.endswith("_r") else 0.0
            landed = math.floor(time + side) - side
            along, height = foot_at(time - landed, STRIDE, lift)
            sideways = 0.0
            if name[:4] in ("foot", "ball"):
                z += STRIDE * landed + along
                y += height
                if side == 0.0:
                    sideways = slip * min((time - landed) / STANCE, 1.0) * (height == 0.0)
            else:
                z += STRIDE * time
            if in_place:
                z -= STRIDE * time
            paths[name].append(turned(turn, (x + sideways, y, z)))
    skeleton = {
        name: Node(name, name, PARENTS[name], points, [turn] * len(frames))
        for name, points in paths.items()
    }
    return skeleton, {name: Place(at, STILL) for name, at in REST.items()}, frames


def turned(turn: Quat, point: Vec) -> Vec:
    return gait.rotate(turn, point)


def measured(
    motion: tuple[Skeleton, Rest, list[float]], loop: bool = True
) -> tuple[list[Contact], Cycle | None]:
    skeleton, rest, frames = motion
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    return gait.measure(skeleton, rest, ["foot_l", "foot_r"], setup, loop)


@pytest.mark.parametrize("in_place", [False, True])
def test_a_walk_reads_the_same_in_place_and_through_the_world(in_place: bool) -> None:
    contacts, cycle = measured(walk(in_place=in_place))
    left, right = contacts
    assert left.planted == [(0.0, 19.0)] and right.planted == [(0.0, 3.0), (16.0, 32.0)]
    assert left.share == right.share == pytest.approx(0.59, abs=0.01)
    assert max(left.slide + right.slide) == pytest.approx(0.0, abs=0.01)
    assert cycle.frames == 32 and cycle.seconds == pytest.approx(32 / 30)
    assert cycle.stride == pytest.approx(STRIDE, abs=0.5)
    assert cycle.leg == pytest.approx(80.0, abs=0.1), "the foot lies flat and is not leg"
    assert cycle.phase[0] == 0.0 and cycle.phase[8] == 0.25 and cycle.phase[-1] == 1.0


def test_the_side_view_goes_forward_whichever_way_the_character_walks() -> None:
    half = math.sin(math.pi / 2.0)
    for motion in (walk(), walk(in_place=True), walk(turn=(0.0, half, 0.0, 0.0))):
        leg = measured(motion)[0][0].leg
        assert leg.names == ["thigh_l", "calf_l", "foot_l", "ball_l"]
        first, last = leg.points[0], leg.points[-1]
        assert first[0] == pytest.approx((0.0, 90.0))
        assert last[0] == pytest.approx((STRIDE, 90.0), abs=0.5)
        assert first[3][0] > first[2][0], "the toe points along"


def test_a_foot_that_slips_says_how_far() -> None:
    left, right = measured(walk(slip=4.0))[0]
    assert left.slide[0] == 0.0 and left.slide[19] == pytest.approx(3.96, abs=0.01)
    assert left.slide[20:] == [0.0] * 13, "nothing slips in the air"
    assert max(right.slide) == pytest.approx(0.0, abs=0.05)


def test_a_slip_goes_on_through_the_seam_of_a_loop() -> None:
    skeleton, rest, frames = walk()
    drift = [(0.1 * at, 0.0, 0.0) for at in frames]
    for name in ("foot_r", "ball_r"):
        node = skeleton[name]
        moved = [gait.add(a, b) for a, b in zip(node.positions, drift, strict=True)]
        skeleton[name] = node._replace(positions=moved)
    right = measured((skeleton, rest, frames))[0][1]
    assert right.slide[16] == 0.0 and right.slide[32] == pytest.approx(1.6, abs=0.05)
    assert right.slide[0] == pytest.approx(right.slide[32])
    assert right.slide[3] == pytest.approx(1.9, abs=0.05)


def test_a_foot_stands_from_heel_strike_to_toe_off() -> None:
    skeleton, rest, frames = walk()
    heel = (10.0, 2.0, -5.6)
    for at in [*range(8), *range(12, 20)]:
        turn, pivot = (
            (pitch(5.0 * (at - 8)), heel) if at < 8 else (pitch(6.0 * (at - 11)), REST["ball_l"])
        )
        for name in ("foot_l", "ball_l"):
            skeleton[name].positions[at] = gait.add(
                pivot, gait.rotate(turn, gait.sub(REST[name], pivot))
            )
            skeleton[name].rotations[at] = turn
    left = measured((skeleton, rest, frames))[0][0]
    ankle, toe = skeleton["foot_l"].positions, skeleton["ball_l"].positions
    assert toe[0][1] > 13.0, "the toe is far up when the heel lands"
    assert ankle[19][1] > 17.0, "the ankle is far up when the toe leaves"
    assert left.planted == [(0.0, 19.0)]
    assert max(left.slide) < 1.0, "rolling over the foot is no slip"


def test_a_toe_that_skims_the_ground_is_not_standing() -> None:
    left, right = measured(walk(lift=1.0))[0]
    assert left.share == right.share == pytest.approx(0.65, abs=0.04)


def test_a_jump_of_one_frame_does_not_split_a_stance() -> None:
    skeleton, rest, frames = walk()
    for name in ("foot_l", "ball_l"):
        points = skeleton[name].positions
        points[10:20] = [gait.add(point, (6.0, 0.0, 0.0)) for point in points[10:20]]
    assert measured((skeleton, rest, frames))[0][0].planted == [(0.0, 19.0)]


def test_frames_two_apart_give_the_same_shares() -> None:
    skeleton, rest, frames = walk()
    contacts, cycle = measured((skeleton, rest, [2.0 * at for at in frames]))
    assert contacts[0].share == pytest.approx(0.59, abs=0.01) and cycle.frames == 64


def test_a_leg_down_to_the_toe_is_as_long_as_one_down_to_the_ankle() -> None:
    skeleton, rest, frames = walk()
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    (toe,), _ = gait.measure(skeleton, rest, ["ball_l"], setup, True)
    assert toe.leg.length == pytest.approx(80.0, abs=0.1)


def test_a_clip_of_several_strides_gives_one_cycle() -> None:
    contacts, cycle = measured(walk(count=24, cycles=3))
    assert len(contacts[0].planted) == 3
    assert cycle.frames == 24 and cycle.stride == pytest.approx(STRIDE, abs=0.5)
    assert cycle.phase[30] == pytest.approx(0.25)


def test_two_unlike_strides_are_one_cycle() -> None:
    skeleton, rest, frames = walk(cycles=2)
    for name in ("foot_l", "ball_l"):
        points = skeleton[name].positions
        points[52:60] = [gait.add(point, (0.0, 20.0, 0.0)) for point in points[52:60]]
    contacts, cycle = measured((skeleton, rest, frames))
    assert len(contacts[0].planted) == 2 and cycle.frames == 64


def test_phase_starts_where_the_first_contact_lands() -> None:
    skeleton, rest, frames = walk()
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    _, cycle = gait.measure(skeleton, rest, ["foot_r", "foot_l"], setup, True)
    assert cycle.phase[16] == 0.0 and cycle.phase[0] == 0.5 and cycle.phase[24] == 0.25


def test_without_a_loop_or_contacts_only_what_is_known_is_said() -> None:
    motion = walk()
    contacts, cycle = measured(motion, loop=False)
    assert len(contacts) == 2 and cycle is None
    skeleton, rest, frames = motion
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    assert gait.measure(skeleton, rest, [], setup, False) == ([], None)
    contacts, cycle = gait.measure(skeleton, rest, [], setup, True)
    assert contacts == [] and (cycle.frames, cycle.stride, cycle.leg) == (32.0, STRIDE, 0.0)
    assert gait.measure({}, {}, [], setup, True)[1].stride == 0.0


def test_a_lone_node_that_never_moves_stands_all_the_time() -> None:
    frames = [0.0, 1.0, 2.0]
    ball = Node("ball", "ball", "", [(0.0, 5.0, 0.0)] * 3, [STILL] * 3)
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    rest = {"ball": Place((0.0, 5.0, 0.0), multiply(STILL, STILL))}
    (contact,), cycle = gait.measure({"ball": ball}, rest, ["ball"], setup, True)
    assert contact.planted == [(0.0, 2.0)] and contact.share == 1.0 and contact.leg is None
    assert cycle.phase == [0.0, 0.5, 1.0]
