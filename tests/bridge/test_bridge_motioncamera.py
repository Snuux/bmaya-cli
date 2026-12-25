from __future__ import annotations

import math

import pytest
from bmaya_bridge import motioncamera
from bmaya_bridge.motioncheck import Vec

SIZE = 170.0
FPS = 30.0


def walk(count: int, speed: float, sway: float = 3.0) -> list[Vec]:
    """A trunk that goes along z, slower and faster and side to side with each step."""
    steps = [2.0 * math.pi * at / 15.0 for at in range(count)]
    return [
        (sway * math.sin(turn / 2.0), 95.0 + 2.0 * math.cos(turn), speed * at + math.sin(turn))
        for at, turn in enumerate(steps)
    ]


def followed(trunk: list[Vec], loop: bool = False) -> list[Vec]:
    return motioncamera.follow(trunk, SIZE, 1, FPS, loop)


@pytest.mark.parametrize("loop", [False, True])
def test_the_camera_goes_evenly_with_one_that_walks_away(loop: bool) -> None:
    path = followed(walk(31, 5.0), loop)
    speeds = [after[2] - before[2] for before, after in zip(path, path[1:], strict=False)]
    assert speeds == pytest.approx([5.0] * 30, abs=0.1)
    assert max(abs(at[0]) for at in path) < 1.0, "it sways with the steps"
    assert {at[1] for at in path} == {0.0}, "it bobs"


def test_the_camera_stands_still_before_one_that_stays_in_its_place() -> None:
    assert set(followed(walk(31, 0.0))) == {(0.0, 0.0, 0.0)}
    crouch = [(0.0, 95.0 - 2.0 * at, 0.5 * at) for at in range(31)]
    assert set(followed(crouch)) == {(0.0, 0.0, 0.0)}


def test_the_camera_goes_up_with_a_climb_and_turns_a_corner_without_a_jerk() -> None:
    climb = followed([(0.0, 8.0 * at, 0.0) for at in range(61)])
    assert climb[-1] == pytest.approx((0.0, 480.0, 0.0))

    corner = [(6.0 * max(at - 40, 0), 95.0, 6.0 * min(at, 40)) for at in range(81)]
    path = followed(corner)
    bends = [
        math.dist(after, (2 * at[0] - before[0], 0.0, 2 * at[2] - before[2]))
        for before, at, after in zip(path, path[1:], path[2:], strict=False)
    ]
    assert max(bends) < 0.3
    assert max(math.hypot(a[0] - p[0], a[2] - p[2]) for a, p in zip(corner, path, strict=True)) < 60


def test_a_single_frame_has_the_camera_where_it_stands() -> None:
    assert followed([(4.0, 95.0, 7.0)]) == [(0.0, 0.0, 0.0)]
