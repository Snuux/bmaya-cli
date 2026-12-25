from __future__ import annotations

import math
import random
from itertools import combinations

import pytest
from bmaya_bridge import motionleaders
from bmaya_bridge.motionleaders import Goal, Leader, Point, Slot

LEFT = 546.0
BEND = 702.0
LABEL = 18.0
"""A label is this high and stands on its line."""


def charts(count: int) -> list[Slot]:
    """The angle charts of a sheet with contacts and issues: 29 pixels between two fields."""
    pitch = 676.0 / count
    return [Slot(170.0 + at * pitch, 170.0 + (at + 1) * pitch - 29.0) for at in range(count)]


def leg(hip: Point, thigh: float, knee: float, pitch: float) -> list[Point]:
    """The hip, the knee, the ankle and the middle of the foot of a leg 480 pixels long; angles
    are degrees forward of straight down, and the foot goes on from the ankle at `pitch`."""

    def on(start: Point, length: float, degrees: float) -> Point:
        turned = math.radians(degrees)
        return start[0] + length * math.sin(turned), start[1] + length * math.cos(turned)

    bend = on(hip, 240.0, thigh)
    ankle = on(bend, 240.0, thigh - knee)
    return [hip, bend, ankle, on(ankle, 40.0, 90.0 - pitch)]


def legs(phase: float, apart: float = 30.0) -> list[Point]:
    """Joints of both legs in a walk, the pairs beside each other as on the sheet."""
    both = []
    for hip, shift in (((1010.0 + apart, 505.0), 0.0), ((1010.0, 510.0), 0.5)):
        turn = 2.0 * math.pi * (phase + shift)
        knee = 30.0 - 28.0 * math.cos(turn + 1.8)
        both.append(leg(hip, 25.0 * math.cos(turn), knee, 25.0 * math.sin(turn)))
    return [joint for pair in zip(*both, strict=True) for joint in pair]


def drawn(joints: list[Point], shares: list[float]) -> tuple[list[int], list[Leader]]:
    slots = charts(len(joints))
    goals = [Goal(share, joint) for share, joint in zip(shares, joints, strict=True)]
    order = motionleaders.best_order(slots, [goals], BEND)
    assert sorted(order) == list(range(len(joints)))
    lines = motionleaders.leaders(slots, [goals[at] for at in order], LEFT, BEND)
    assert [line.joint for line in lines] == [joints[at] for at in order]
    return order, lines


def meet(one: Leader, other: Leader) -> bool:
    """Whether the slanted parts of two lines have a point in common, by looking for it."""
    if one.joint == other.joint:
        return False

    def height(line: Leader, x: float) -> float:
        share = (x - line.bend[0]) / (line.joint[0] - line.bend[0])
        return line.bend[1] + share * (line.joint[1] - line.bend[1])

    end = min(one.joint[0], other.joint[0])
    before, after = (height(one, x) - height(other, x) for x in (BEND, end))
    return before * after < 0.0


def assert_readable(lines: list[Leader]) -> None:
    for one, other in combinations(lines, 2):
        assert not meet(one, other), (one, other)
    heights = [line.start[1] for line in lines]
    for upper, lower in zip(heights, heights[1:], strict=False):
        assert lower - upper >= LABEL + 10.0, "labels over each other"
    for line, slot in zip(lines, charts(len(lines)), strict=True):
        assert slot.top <= line.start[1] <= slot.bottom, "a line leaves another chart"
        assert line.start[1] == line.bend[1], "a label is not level"


@pytest.mark.parametrize("each", [3, 4])
def test_the_lines_of_two_legs_never_cross_in_a_walk(each: int) -> None:
    for step in range(12):
        joints = legs(step / 12.0)[: 2 * each]
        shares = [0.5 + 0.45 * math.cos(step + 1.7 * at) for at in range(len(joints))]
        assert_readable(drawn(joints, shares)[1])


@pytest.mark.parametrize("apart", [0.0, 4.0])
def test_a_leg_hidden_by_the_other_one_gets_its_own_lines(apart: float) -> None:
    near = leg((1000.0, 510.0), 5.0, 12.0, 0.0)
    joints = [point for x, y in near for point in ((x + apart, y - apart), (x, y))]
    _, lines = drawn(joints, [0.2, 0.8] * 4)
    assert_readable(lines)
    assert len({line.start for line in lines}) == 8


def test_charts_stay_in_the_order_they_come_in_when_nothing_is_in_the_way() -> None:
    joints = [(950.0, 200.0), (980.0, 380.0), (990.0, 560.0), (1000.0, 800.0)]
    order, lines = drawn(joints, [0.1, 0.9, 0.5, 0.4])
    assert order == [0, 1, 2, 3]
    top, bottom = charts(4)[1]
    assert lines[1].start[1] == pytest.approx(bottom - 0.9 * (bottom - top))


def test_a_line_does_not_run_through_the_joint_of_another() -> None:
    """Two elbows at one height: the line to the far one keeps clear of the near one."""
    near, far = (967.0, 276.0), (1008.0, 277.0)
    others = [(1032.0, 398.0), (982.0, 410.0), (985.0, 436.0), (1005.0, 430.0)]
    order, lines = drawn([near, far, *others], [0.5, 1.0, 0.4, 0.4, 0.1, 0.1])
    assert order[:2] == [1, 0]
    assert motionleaders.distance(near, lines[0].bend, lines[0].joint) > 8.0


def test_an_order_that_takes_two_exchanges_to_reach_is_found() -> None:
    joints = [(1190.0, 500.0), (940.0, 310.0), (950.0, 450.0)]
    assert_readable(drawn(joints, [0.0, 1.0, 1.0])[1])


def test_a_film_keeps_one_order_that_is_the_best_over_all_its_frames() -> None:
    """The far elbow is above in one frame and below in the three others."""
    up, down = (1000.0, 200.0), (1000.0, 800.0)
    lifted = [Goal(0.5, down), Goal(0.5, up)]
    lowered = [Goal(0.5, up), Goal(0.5, down)]
    slots = charts(2)
    assert motionleaders.best_order(slots, [lifted], BEND) == [1, 0]
    assert motionleaders.best_order(slots, [lifted, lowered, lowered], BEND) == [0, 1]
    assert motionleaders.best_order(slots, [lowered, lifted, lifted], BEND) == [1, 0]


def test_joints_anywhere_get_lines_that_do_not_cross() -> None:
    dice = random.Random(7)
    for count in (2, 4, 6, 8, 8, 8, 8):
        joints = [(dice.uniform(760.0, 1330.0), dice.uniform(90.0, 1000.0)) for _ in range(count)]
        assert_readable(drawn(joints, [dice.random() for _ in joints])[1])
