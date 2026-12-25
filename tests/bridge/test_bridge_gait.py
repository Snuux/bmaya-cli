from __future__ import annotations

import math
from collections.abc import Callable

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
    ground = grounded(motion, loop=loop)
    return ground.contacts, ground.cycle


def grounded(
    motion: tuple[Skeleton, Rest, list[float]],
    contacts: tuple[str, ...] = ("foot_l", "foot_r"),
    loop: bool = True,
    clips: tuple[tuple[float, float], ...] = (),
) -> gait.Ground:
    """Every measurement here also checks that the issues say what the contacts say."""
    skeleton, rest, frames = motion
    setup = Setup(frames, spans(frames, list(clips)), 100.0, 1.0, 1, 30.0)
    ground = gait.measure(skeleton, rest, list(contacts), setup, loop)
    by_name = {contact.name: contact for contact in ground.contacts}
    for issue in ground.slides:
        contact, (first, last) = by_name[issue["node"]], issue["frames"]
        assert any(start <= first and last <= end for start, end in contact.planted), issue
        assert 0.0 < issue["slide"] <= 2.0 * max(contact.slide) + 0.01, issue
    return ground


def moved(motion: tuple[Skeleton, Rest, list[float]], side: str, by: dict[int, Vec]) -> None:
    """Shifts a foot in the frames named."""
    for name in (f"foot_{side}", f"ball_{side}"):
        points = motion[0][name].positions
        for at, offset in by.items():
            points[at] = gait.add(points[at], offset)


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
    assert left.slide[0] == 0.0 and left.slide[19] == pytest.approx(3.75, abs=0.01)
    assert left.slide[20:] == [0.0] * 13, "nothing slips in the air"
    assert max(right.slide) == pytest.approx(0.0, abs=0.05)


def test_a_foot_that_still_comes_down_does_not_slip_yet() -> None:
    motion = walk()
    moved(motion, "r", {16: (0.0, 0.0, -1.8)})
    ground = grounded(motion)
    right = ground.contacts[1]
    assert right.planted == [(0.0, 3.0), (16.0, 32.0)] and ground.slides == []
    assert max(right.slide) < 0.05, "it moves only in the frame it lands in"


def test_an_issue_counts_the_slip_of_its_own_frames() -> None:
    motion = walk()
    slow = {at: 0.3 * min(at, 10) for at in range(20)}
    fast = {at: 1.0 * min(max(at - 10, 0), 3) for at in range(20)}
    moved(motion, "l", {at: (slow[at] + fast[at], 0.0, 0.0) for at in range(20)})
    ground = grounded(motion)
    (issue,) = ground.slides
    assert (issue["frames"], issue["slide"], issue["speed"]) == ([10, 13], 3, 1)
    assert max(ground.contacts[0].slide) == pytest.approx(5.7, abs=0.05)


def test_a_slip_too_short_to_see_is_no_issue() -> None:
    motion = walk()
    moved(motion, "l", {at: (0.9 * min(max(at - 10, 0), 2), 0.0, 0.0) for at in range(20)})
    ground = grounded(motion)
    assert ground.slides == []
    assert max(ground.contacts[0].slide) == pytest.approx(1.8, abs=0.05), "the number stays"


def test_a_slip_goes_on_through_the_seam_of_a_loop() -> None:
    skeleton, rest, frames = walk()
    drift = [(0.1 * at, 0.0, 0.0) for at in frames]
    for name in ("foot_r", "ball_r"):
        node = skeleton[name]
        moved = [gait.add(a, b) for a, b in zip(node.positions, drift, strict=True)]
        skeleton[name] = node._replace(positions=moved)
    right = measured((skeleton, rest, frames))[0][1]
    assert right.slide[16] == 0.0 and right.slide[32] == pytest.approx(1.5, abs=0.05)
    assert right.slide[0] == pytest.approx(right.slide[32])
    assert right.slide[3] == pytest.approx(1.8, abs=0.05)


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


def uphill(
    motion: tuple[Skeleton, Rest, list[float]], height: Callable[[float], float]
) -> tuple[Skeleton, Rest, list[float]]:
    for node in motion[0].values():
        node.positions[:] = [(x, y + height(z), z) for x, y, z in node.positions]
    return motion


def test_a_walk_up_or_down_a_slope_stands_as_on_a_flat_floor() -> None:
    flat = grounded(walk(cycles=3))
    for rise in (-0.4, 0.2, 0.4):
        ground = grounded(uphill(walk(cycles=3), lambda z, rise=rise: rise * z))
        for level, sloped in zip(flat.contacts, ground.contacts, strict=True):
            assert sloped.planted == level.planted and sloped.share == level.share
        assert ground.slides == [] and ground.belt == gait.STILL
        assert ground.cycle.frames == 32.0 and ground.cycle.stride == flat.cycle.stride


def test_a_foot_in_the_air_does_not_stand_in_a_clip_that_goes_uphill() -> None:
    held = uphill(walk(cycles=3), lambda z: 0.2 * z)
    pause = {at: (0.0, 30.0 if at < 42 else 45.0, 0.0) for at in range(33, 51)}
    moved(held, "l", pause)
    assert grounded(held).contacts[0].planted == [(0.0, 19.0), (64.0, 83.0)]

    jump = walk(cycles=3)
    for name, node in jump[0].items():
        x, y, z = REST[name]
        for at in range(36, 50):
            height = 60.0 * math.sin(math.pi * (at - 35) / 15)
            node.positions[at] = (x, y + height, z + 1.25 * STRIDE)
    planted = [contact.planted for contact in grounded(jump, loop=False).contacts]
    assert not [span for spans in planted for span in spans if 38 <= span[0] <= 46], planted


def test_a_leg_held_up_all_the_clip_does_not_stand() -> None:
    motion = walk(in_place=True)
    whole = grounded(motion)
    moved(
        motion,
        "l",
        {at: gait.sub((10.0, 50.0, 0.0), motion[0]["foot_l"].positions[at]) for at in range(33)},
    )
    ground = grounded(motion)
    left, right = ground.contacts
    assert left.planted == [] and left.share == 0.0 and max(left.slide) == 0.0
    assert right.planted == whole.contacts[1].planted
    assert ground.belt == pytest.approx(whole.belt) and ground.slides == []


def test_beside_a_leg_held_up_a_foot_that_never_steps_slides() -> None:
    motion = walk(in_place=True)
    for name, node in motion[0].items():
        x, y, z = REST[name]
        lift = 40.0 if name in ("foot_l", "ball_l") else 0.0
        gone = 1.0 if name in ("foot_r", "ball_r") else 0.0
        node.positions[:] = [(x, y + lift, z + gone * at) for at in motion[2]]
    ground = grounded(motion, loop=False)
    assert ground.belt == gait.STILL and [issue["slide"] for issue in ground.slides] == [32]


def test_a_toe_that_skims_the_ground_is_not_standing() -> None:
    skeleton, rest, frames = walk(lift=1.0)
    ankle, toe = skeleton["foot_l"], skeleton["ball_l"].positions
    reach = gait.sub(REST["foot_l"], REST["ball_l"])
    for at in range(20, 32):
        heel_up = pitch(40.0 * math.sin(math.pi * (at - 19) / 13))
        ankle.positions[at] = gait.add(toe[at], gait.rotate(heel_up, reach))
        ankle.rotations[at] = heel_up
    ground = grounded((skeleton, rest, frames))
    assert max(place[1] for place in toe) < 3.1, "the toe stays within a hair of the ground"
    assert ground.contacts[0].share == pytest.approx(0.62, abs=0.04)
    assert not [issue for issue in ground.slides if issue["node"] == "foot_l"]


def test_a_foot_dragged_flat_along_the_ground_slides() -> None:
    motion = walk()
    for name in ("foot_l", "ball_l"):
        height = REST[name][1]
        points = motion[0][name].positions
        points[:] = [(x, height, z) for x, _, z in points]
    ground = grounded(motion)
    assert ground.contacts[0].share == 1.0 and ground.contacts[1].share < 0.7
    (issue,) = ground.slides
    assert issue["node"] == "foot_l" and issue["slide"] == pytest.approx(STRIDE, abs=1.0)


def low_step(start: int) -> tuple[Skeleton, Rest, list[float]]:
    """In 60 frames the left foot goes up fast, forward and slowly down flat in the ten frames
    from `start`, through the end of the clip if need be; the right one stands still."""
    motion = walk(count=60)
    for name, node in motion[0].items():
        x, y, z = REST[name]
        for at in range(61):
            lift, ahead = 0.0, 0.5 * at
            if name in ("foot_l", "ball_l"):
                landed, since = divmod(at - start, 60)
                share = min(since / 10, 1.0)
                lift = 4.0 * math.sin(math.pi * share**0.3)
                ahead = 30.0 * (landed + share)
            elif name in ("foot_r", "ball_r"):
                ahead = 0.0
            node.positions[at] = (x, y + lift, z + ahead)
    return motion


def test_a_step_that_lands_flat_is_no_slide() -> None:
    ground = grounded(low_step(start=10), loop=False)
    left, right = ground.contacts
    assert left.planted == [(0.0, 10.0), (20.0, 60.0)] and right.share == 1.0
    assert ground.slides == []


def test_a_step_through_the_seam_of_a_loop_is_no_slide() -> None:
    ground = grounded(low_step(start=53))
    assert ground.contacts[0].planted == [(3.0, 53.0)] and ground.slides == []


def test_a_jump_of_one_frame_does_not_split_a_stance() -> None:
    motion = walk()
    moved(motion, "l", dict.fromkeys(range(10, 20), (6.0, 1.0, 0.0)))
    ground = grounded(motion)
    left = ground.contacts[0]
    assert left.planted == [(0.0, 19.0)] and ground.slides == []
    assert left.slide[9] < 0.1 and left.slide[10] == left.slide[19] == pytest.approx(6.0, abs=0.1)


def test_a_jerk_there_and_back_counts_the_way_out() -> None:
    motion = walk()
    moved(motion, "l", {10: (0.0, 0.0, 23.0)})
    ground = grounded(motion)
    left = ground.contacts[0]
    (issue,) = ground.slides
    assert issue["frames"] == [9, 11] and issue["slide"] == pytest.approx(23.0, abs=0.1)
    assert left.planted == [(0.0, 19.0)] and max(left.slide) == left.slide[10]


def test_a_foot_that_slides_faster_than_the_walk_is_caught() -> None:
    motion = walk()
    gone = {at: (0.0, 0.0, 5.0 * min(at - 6, 6)) for at in range(6, 20)}
    moved(motion, "l", gone)
    (issue,) = grounded(motion).slides
    assert issue["frames"] == [6, 12] and issue["slide"] == pytest.approx(30.0, abs=0.1)
    assert issue["speed"] == pytest.approx(5.0, abs=0.1)


def test_one_contact_that_goes_along_with_the_body_slides() -> None:
    frames = [float(at) for at in range(21)]
    skeleton = {
        name: Node(name, name, PARENTS[name], [(x, y, z + 3.0 * at) for at in frames], [STILL] * 21)
        for name, (x, y, z) in REST.items()
    }
    rest = {name: Place(at, STILL) for name, at in REST.items()}
    alone = grounded((skeleton, rest, frames), ("foot_l",), loop=False)
    assert alone.belt == (0.0, 0.0, 0.0) and alone.contacts[0].share == 1.0
    assert [(issue["slide"], issue["speed"]) for issue in alone.slides] == [(60, 3)]
    both = grounded((skeleton, rest, frames), loop=False)
    assert both.belt == pytest.approx((0.0, 0.0, 3.0)) and both.slides == []


def loose_walk_in_place(drift_from: int = 99) -> tuple[Skeleton, Rest, list[float]]:
    """Two nodes with no skeleton: each goes back with the ground and up and over again."""
    left: list[Vec] = []
    right: list[Vec] = []
    for at in range(21):
        if at <= 10:
            left.append((-2.0 * at, 0.0, 0.0))
            right.append((-20.0 + 2.0 * at, 5.0 * math.sin(math.pi * at / 10), 10.0))
        else:
            left.append((-20.0 + 2.0 * (at - 10), 5.0 * math.sin(math.pi * (at - 10) / 10), 0.0))
            right.append((-2.0 * (at - 10), 0.0, 10.0 + max(0, min(at, 17) - drift_from)))
    paths = {"foot_l": left, "foot_r": right}
    skeleton = {name: Node(name, name, "", path, [STILL] * 21) for name, path in paths.items()}
    rest = {name: Place(path[0], STILL) for name, path in paths.items()}
    return skeleton, rest, [float(at) for at in range(21)]


def test_nodes_without_a_skeleton_on_a_treadmill() -> None:
    ground = grounded(loose_walk_in_place())
    assert math.hypot(*ground.belt) == pytest.approx(2.0) and ground.slides == []
    left, right = ground.contacts
    assert left.planted == [(0.0, 10.0)] and right.planted == [(10.0, 20.0)]
    assert ground.cycle.stride == pytest.approx(40.0) and ground.cycle.leg == 0.0


def test_a_foot_that_drifts_sideways_on_a_treadmill_slides() -> None:
    assert grounded(loose_walk_in_place(drift_from=13)).slides == [
        {"type": "foot_slide", "node": "foot_r", "frames": [13, 17], "slide": 4, "speed": 1}
    ]


def test_a_stance_does_not_go_on_into_the_next_clip() -> None:
    motion = walk()
    moved(motion, "l", dict.fromkeys(range(11, 33), (50.0, 0.0, 0.0)))
    ground = grounded(motion, loop=False, clips=((0.0, 10.0), (11.0, 32.0)))
    assert ground.contacts[0].planted == [(0.0, 10.0), (11.0, 19.0)]
    assert max(ground.contacts[0].slide) < 0.1 and ground.slides == []


def test_a_clip_over_a_part_of_the_range_changes_nothing() -> None:
    whole = grounded(walk())
    assert grounded(walk(), clips=((8.0, 14.0),)) == whole
    still = [
        contact.share
        for contact in grounded(low_step(10), clips=((0.0, 20.0), (21.0, 60.0))).contacts
    ]
    assert still[1] == 1.0, "a step no one compared is no time off the ground"


def test_frames_two_apart_give_the_same_shares() -> None:
    skeleton, rest, frames = walk()
    contacts, cycle = measured((skeleton, rest, [2.0 * at for at in frames]))
    assert contacts[0].share == pytest.approx(0.59, abs=0.01) and cycle.frames == 64


def test_a_leg_down_to_the_toe_is_as_long_as_one_down_to_the_ankle() -> None:
    skeleton, rest, frames = walk()
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    (toe,) = gait.measure(skeleton, rest, ["ball_l"], setup, True).contacts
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


def test_a_leg_dragged_along_does_not_hide_the_cycle() -> None:
    motion = walk(cycles=2)
    for name in ("foot_l", "ball_l"):
        x, y, z = REST[name]
        motion[0][name].positions[:] = [
            (x, y, z + STRIDE * at / 32 + 8.0 * math.sin(math.tau * at / 32)) for at in motion[2]
        ]
    contacts, cycle = measured(motion)
    assert contacts[0].share == 1.0
    assert cycle.frames == 32 and cycle.stride == pytest.approx(STRIDE, abs=0.5)


@pytest.mark.parametrize("scale, frames", [(1.0, 20.0), (3.0, 40.0)])
def test_nodes_without_a_skeleton_have_a_cycle_when_they_come_back(
    scale: float, frames: float
) -> None:
    skeleton, rest, _ = loose_walk_in_place()
    twice = {
        name: node._replace(
            positions=node.positions[:-1] + [(x, scale * y, z) for x, y, z in node.positions],
            rotations=[STILL] * 41,
        )
        for name, node in skeleton.items()
    }
    ground = grounded((twice, rest, [float(at) for at in range(41)]))
    assert [len(contact.planted) for contact in ground.contacts] == [2, 2]
    assert ground.cycle.frames == frames


def test_phase_starts_where_the_first_contact_lands() -> None:
    skeleton, rest, frames = walk()
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    cycle = gait.measure(skeleton, rest, ["foot_r", "foot_l"], setup, True).cycle
    assert cycle.phase[16] == 0.0 and cycle.phase[0] == 0.5 and cycle.phase[24] == 0.25


def test_without_a_loop_or_contacts_only_what_is_known_is_said() -> None:
    motion = walk()
    contacts, cycle = measured(motion, loop=False)
    assert len(contacts) == 2 and cycle is None
    skeleton, rest, frames = motion
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    assert gait.measure(skeleton, rest, [], setup, False) == ([], None, (0.0, 0.0, 0.0), [])
    contacts, cycle, *_ = gait.measure(skeleton, rest, [], setup, True)
    assert contacts == [] and (cycle.frames, cycle.stride, cycle.leg) == (32.0, STRIDE, 0.0)
    assert gait.measure({}, {}, [], setup, True).cycle.stride == 0.0


def test_a_lone_node_that_never_moves_stands_all_the_time() -> None:
    frames = [0.0, 1.0, 2.0]
    ball = Node("ball", "ball", "", [(0.0, 5.0, 0.0)] * 3, [STILL] * 3)
    setup = Setup(frames, spans(frames, []), 100.0, 1.0, 1, 30.0)
    rest = {"ball": Place((0.0, 5.0, 0.0), multiply(STILL, STILL))}
    (contact,), cycle, *_ = gait.measure({"ball": ball}, rest, ["ball"], setup, True)
    assert contact.planted == [(0.0, 2.0)] and contact.share == 1.0 and contact.leg is None
    assert cycle.phase == [0.0, 0.5, 1.0]
