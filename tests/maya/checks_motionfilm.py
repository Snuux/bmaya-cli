"""The frames of the film of `bmaya motion`: the sheet at every frame of a clip, in chunks."""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable
from unittest import mock

import numpy as np
from bmaya_bridge import motionlayout, motionleaders
from bmaya_bridge.handlers import _motionstage, _sequence, motion
from bmaya_bridge.handlers._board import Color, Point
from checks_motion import build_skeleton
from checks_motionstage import WALK, add_props, green, place_of, scene_the_same, walking_body
from harness import WORK_DIR, assert_read_only, pixels_of
from maya import cmds

CLIP = "0:24"
CYCLE = 24
FRAMES = 12
BELT = 5.0
"""How far the ground goes in a frame under a cycle in place, in cm."""


class Pen:
    """Keeps the lines that are drawn on the ground."""

    def __init__(self) -> None:
        self.lines: list[tuple[Point, Point]] = []

    def line(self, start: Point, end: Point, _color: Color, _width: float) -> None:
        self.lines.append((start, end))


def film(
    name: str, offset: int, count: int, **params: object
) -> tuple[_motionstage.Stage, list[np.ndarray]]:
    """The stage and the pictures of one chunk."""
    stages = []
    draw = _motionstage.draw_frame

    def kept(image: object, stage: _motionstage.Stage, index: int) -> None:
        stages.append(stage)
        draw(image, stage, index)

    folder = WORK_DIR / name
    unhurried = mock.patch.object(_sequence, "CHUNK_SECONDS", 600.0)
    with unhurried, mock.patch.object(_motionstage, "draw_frame", kept):
        reply = assert_read_only(
            "get_motion", folder=str(folder), offset=offset, count=count, **{**WALK, **params}
        )
    assert (reply["rendered"], reply["offset"]) == (count, offset), reply
    assert "joints" in reply and "issues" in reply, "the numbers of the motion are not there"
    places = range(offset, offset + count)
    return stages[0], [pixels_of(str(folder / f"frame_{at:05d}.png")) for at in places]


def off_the_lines(stage: _motionstage.Stage, index: int, point: np.ndarray) -> float:
    """How many pixels the ground's nearest line is from a point of the world."""
    pen = Pen()
    _motionstage.draw_ground(pen, stage, index)
    at = _motionstage.on_sheet(stage, point - stage.path[index])
    return min(motionleaders.distance(at, *line) for line in pen.lines)


def check_motionfilm_chunks() -> str:
    """Chunks make the film one call would, and each frame of it is the sheet of that frame. Only
    the first one measures the clip."""
    walking_body()
    add_props()
    _, whole = film("whole", 0, FRAMES, frames=CLIP, loop=False)
    _, parts = film("parts", 0, 5, frames=CLIP, loop=False)
    with mock.patch.object(motion, "sampled_tracks", side_effect=AssertionError("measured again")):
        parts += film("parts", 5, 7, frames=CLIP, loop=False)[1]
    for index, (one, other) in enumerate(zip(whole, parts, strict=True)):
        assert (one == other).all(), f"frame {index} is another one in a chunk"

    sheets = _motionstage.sheets

    def all_seen(*asked: object) -> object:
        measured, compared, ground, _, width = asked
        return sheets(measured, compared, ground, list(range(CYCLE + 1)), width)

    with mock.patch.object(_motionstage, "sheets", all_seen):
        params = {**WALK, "frames": CLIP, "loop": False}
        reply = assert_read_only("get_motion", image=True, at="6", **params)
    assert (pixels_of(reply["path"]) == whole[6]).all(), "a frame is not the sheet of the frame"

    beside = round(motionlayout.WIDTH * 0.72)
    for index, picture in enumerate(whole[1:], start=1):
        assert (picture[:, beside:] == whole[0][:, beside:]).all(), f"the tables jump at {index}"
        assert (picture != whole[index - 1]).any(), f"frame {index} is the one before it"

    cmds.setKeyframe("calf_l", attribute="rotateZ", time=2, value=40.0)
    _, again = film("parts", 0, 5, frames=CLIP, loop=False)
    charts = round(motionlayout.WIDTH * 0.28)
    changed = again[2][:, :charts] != parts[2][:, :charts]
    assert changed.any(), "a new film in the same folder has the charts of the old one"
    return f"{FRAMES} frames alike in 1 and in 2 chunks, frame 6 is its sheet"


def check_motionfilm_walks_away() -> str:
    """One that walks away stays in its place, and the ground goes by under it."""
    walking_body()
    stage, pictures = film("away", 9, 16, frames=CLIP, loop=False)
    area = _motionstage.figure_area(stage.plan)
    for index, picture in enumerate(pictures, start=9):
        _, columns = np.nonzero(green(picture))
        assert area.left - 4 <= columns.min() and columns.max() <= area.right + 4, index

    hips = next(path for path in stage.figure.body.nodes if path.endswith("|hips"))
    places = np.array([place_of(stage, hips, index) for index in range(CYCLE + 1)])
    assert np.ptp(places, axis=0).max() < 1.0, f"the character drifts: {places}"

    across, _, along = stage.floor.tile
    assert stage.path[-1][2] > 2.0 * along, "it hardly goes anywhere"
    # Between two lines along the walk, so that only those across it are near.
    beside = np.array([0.5 * across, 0.0, 0.0])
    for index in range(CYCLE + 1):
        line = along * round(stage.path[index][2] / along)
        off = off_the_lines(stage, index, beside + [0.0, 0.0, line])
        assert off < 0.5, f"the ground does not stand in the world at {index}: {off:.1f} px"
    between = off_the_lines(stage, 0, beside + [0.0, 0.0, 0.5 * along])
    assert between > 5.0, "the lines are too close to tell anything"
    return f"the hips keep within {np.ptp(places, axis=0).max():.2f} px"


def key_treadmill() -> None:
    """Feet that go straight back on the ground for half of the cycle, and forward above it."""
    for foot, offset in (("foot_l", 0), ("foot_r", CYCLE // 2)):
        x, y, _ = cmds.xform(foot, query=True, worldSpace=True, translation=True)
        for at in range(CYCLE + 1):
            step = (at + offset) % CYCLE
            back = min(step, CYCLE - step)
            lift = 12.0 * math.sin(2.0 * math.pi * step / CYCLE) if step > CYCLE // 2 else 0.0
            cmds.currentTime(at)
            place = (x, y - lift, BELT * (CYCLE / 4.0 - back))
            cmds.xform(foot, worldSpace=True, translation=place)
            cmds.setKeyframe(foot, attribute="translate")
    cmds.currentTime(0)


def check_motionfilm_in_place() -> str:
    """Under a cycle in place the ground goes with the foot that stands on it."""
    build_skeleton()
    key_treadmill()
    stage, _ = film("place", 0, 2)
    assert not stage.path.any(), "the camera moves before one that stays in its place"
    across, _, tile = stage.floor.tile
    assert tile >= 3.0 * BELT, f"tiles of {tile} seem to go back"
    for index in range(CYCLE + 1):
        line = tile * round(BELT * index / tile) - BELT * index
        off = off_the_lines(stage, index, np.array([0.5 * across, 0.0, line]))
        assert off < 0.5, f"the ground leaves the foot at {index}: {off:.1f} px"
    around = BELT * CYCLE / tile
    assert abs(around - round(around)) < 1e-6, f"the ground jumps with the loop: {around} tiles"
    return f"{around:.0f} tiles of {tile:.1f} cm a cycle"


def check_motionfilm_keeps_the_scene() -> str:
    walking_body()
    add_props()
    cmds.pointLight(name="lamp")
    cmds.hide("mark")
    cmds.select("wall", "calf_l")
    cmds.currentTime(3)
    cmds.file(modified=False)
    with scene_the_same():
        film("scene", 3, 3, frames=CLIP, loop=False)
        with mock.patch.object(_motionstage, "draw_marks", side_effect=RuntimeError("stop")):
            with contextlib.suppress(RuntimeError):
                film("scene", 0, 1)
    return "after a chunk, and after an error in one"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("motionfilm chunks", check_motionfilm_chunks),
    ("motionfilm walks away", check_motionfilm_walks_away),
    ("motionfilm in place", check_motionfilm_in_place),
    ("motionfilm keeps the scene", check_motionfilm_keeps_the_scene),
]
