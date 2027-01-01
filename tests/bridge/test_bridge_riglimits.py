from __future__ import annotations

from collections.abc import Callable

import numpy as np
from bmaya_bridge import riglimits
from bmaya_bridge.riglimits import JUMP, NOT_BACK, PULLED, Limb, Pose, Trip

BONE = 30.0
SOCKET = np.array([10.0, 0.0, 0.0])
CHAIN = [1, 2, 3]
REST = np.array([55.0, 0.0, 0.0])


def axes_along(line: np.ndarray, side: np.ndarray) -> np.ndarray:
    first = line / np.linalg.norm(line)
    third = side - first * float(side @ first)
    third /= np.linalg.norm(third)
    return np.array([first, np.cross(third, first), third])


def arm(goal: np.ndarray, bend: float = 1.0, shoulder: np.ndarray | None = None) -> Pose:
    """A clavicle that stays, an upper arm, a forearm and a hand; the elbow goes to -z."""
    top = SOCKET if shoulder is None else shoulder
    line = goal - top
    reach = min(float(np.linalg.norm(line)), 2.0 * BONE)
    line = line / np.linalg.norm(line)
    pole = np.array([0.0, 0.0, -bend])
    out = pole - line * float(pole @ line)
    out /= np.linalg.norm(out)
    elbow = top + line * reach / 2.0 + out * np.sqrt(max(BONE**2 - (reach / 2.0) ** 2, 0.0))
    hand = top + line * reach
    side = np.cross(line, out)
    upper = axes_along(elbow - top, side)
    fore = axes_along(hand - elbow, side)
    return Pose(np.array([np.zeros(3), top, elbow, hand]), np.array([np.eye(3), upper, fore, fore]))


def limb_at(rest: Pose) -> Limb:
    return riglimits.limb_of(rest, [-1, 0, 1, 2], [CHAIN])


def trip(pose_at: Callable[[float], Pose], reach: float = 78.0) -> Trip:
    offsets = riglimits.steps(reach, riglimits.STEPS)
    return riglimits.travel(pose_at, limb_at(pose_at(0.0)), offsets, linear=True)


def kinds(found: Trip) -> list[str]:
    return [find.what for find in found.finds]


def test_sound_arm_is_quiet_past_its_reach_and_through_its_shoulder() -> None:
    for way in np.vstack([np.eye(3), -np.eye(3)]):
        found = trip(lambda offset, way=way: arm(REST + way * offset + 1e-3))
        assert kinds(found) == [], (way, found.finds)
        assert found.pull < 1e-6
        assert found.stretch == 1.0


def test_shoulder_that_follows_the_hand_is_pulled() -> None:
    def pose_at(offset: float) -> Pose:
        lift = np.array([0.0, offset, 0.0])
        return arm(REST + lift, shoulder=SOCKET + lift * 0.25)

    found = trip(pose_at)
    assert kinds(found) == [PULLED]
    find = found.finds[0]
    assert (find.joint, find.offset) == (1, 78.0)
    assert abs(find.size - 78.0 * 0.25) < 1e-6
    assert 0.0 < find.start < 10.0


def test_a_helper_that_is_meant_to_go_aside_is_no_pull_until_it_goes_far() -> None:
    def going(share: float, aside: list[int]) -> Trip:
        def pose_at(offset: float) -> Pose:
            lift = np.array([0.0, offset, 0.0])
            return arm(REST + lift, shoulder=SOCKET + lift * share)

        limb = riglimits.limb_of(pose_at(0.0), [-1, 0, 1, 2], [CHAIN], aside)
        return riglimits.travel(pose_at, limb, riglimits.steps(78.0, 24), linear=True)

    meant = going(0.05, [1])
    assert kinds(meant) == [] and abs(meant.aside[1] - 3.9) < 1e-6
    assert kinds(going(0.05, [])) == [PULLED]
    assert kinds(going(0.25, [1])) == [PULLED]


def test_elbow_that_flips_is_a_jump_and_a_fast_bend_is_not() -> None:
    inward = np.array([-1.0, 0.0, 0.0])

    def flipping(offset: float) -> Pose:
        return arm(REST + inward * offset, bend=1.0 if offset < 21.0 else -1.0)

    found = trip(flipping, reach=30.0)
    assert kinds(found) == [JUMP]
    find = found.finds[0]
    assert find.joint == 2
    assert 21.0 <= find.offset <= 21.0 + find.step
    assert find.size > BONE

    straight = arm(np.array([70.0, 0.0, 0.0]))
    opening = riglimits.travel(
        lambda offset: arm(np.array([70.0 - offset, 0.0, 0.0])),
        limb_at(straight),
        riglimits.steps(30.0, 6),
        linear=True,
    )
    assert riglimits.leap(straight, arm(np.array([65.0, 0.0, 0.0])), limb_at(straight))[0] > 1.0
    assert kinds(opening) == []


def test_pose_that_depends_on_the_way_is_not_back() -> None:
    furthest = [0.0]

    def pose_at(offset: float) -> Pose:
        furthest[0] = max(furthest[0], offset)
        lean = np.array([0.0, 0.1 * furthest[0], 0.0])
        return arm(np.array([50.0 - offset / 4.0, 0.0, 0.0]) + lean)

    found = trip(pose_at, reach=40.0)
    assert kinds(found) == [NOT_BACK]
    assert found.finds[0].returning
    assert abs(found.finds[0].size - 4.0) < 0.2


def test_even_stretch_is_told_from_one_bone_that_comes_off() -> None:
    rest = arm(np.array([70.0, 0.0, 0.0]))
    limb = limb_at(rest)

    longer = rest.at.copy()
    longer[1:] = SOCKET + (rest.at[1:] - SOCKET) * 1.4
    off, stretch = riglimits.gaps(Pose(longer, rest.axes), limb)
    assert off.max() < 1e-6
    assert abs(stretch - 1.4) < 1e-6

    torn = rest.at.copy()
    torn[3, 0] += 12.0
    off, stretch = riglimits.gaps(Pose(torn, rest.axes), limb)
    assert (int(off.argmax()), round(float(off.max()), 6), stretch) == (3, 12.0, 1.0)


def test_pole_goes_round_the_line_of_its_limb() -> None:
    start, end = np.zeros(3), np.array([10.0, 0.0, 0.0])
    pole = np.array([4.0, 3.0, 0.0])
    quarter = riglimits.circle(pole, start, end, 90.0)
    assert np.allclose(quarter, [4.0, 0.0, 3.0])
    assert abs(riglimits.off_line(pole, start, end) - 3.0) < 1e-9
