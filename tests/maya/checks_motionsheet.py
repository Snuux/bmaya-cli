"""The sheet of `bmaya motion`, drawn from made-up reports and read back as pixels."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import motion_sample
import numpy as np
from bmaya_bridge import motionlayout
from bmaya_bridge.handlers import _board, _motionsheet, motion
from bmaya_bridge.handlers._images import PAPER
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.motionlayout import Plan, Plot, Rect
from bmaya_bridge.motionreport import Report
from harness import WORK_DIR, pixels_of

DRAW_SECONDS = 1.0
CLOSE = 60
ISSUES: list[dict[str, Any]] = [
    {"type": "flip", "node": "calf_l", "frames": [21, 22], "turn": 171.3, "children": 2},
    {"type": "pop", "node": "calf_l", "frames": [21, 22], "turn": 38.5, "usual": 6.1},
    {"type": "pop", "node": "head", "frames": [3, 4], "move": 4.2, "usual": 0.3},
    {"type": "loop_pose", "node": "thigh_r", "frames": [0, 32], "move": 0.9, "turn": 3.2},
    {"type": "loop_speed", "node": "hip", "frames": [0, 32], "speed_out": 12.0, "speed_in": 60.2},
    {
        "type": "bone_length",
        "node": "hand_l",
        "parent": "lowerarm_l",
        "frames": [1, 24],
        "min": 21.77,
        "max": 26.39,
        "share": 0.2,
        "why": "moved by a parentConstraint to arm_l_ctrl",
    },
    {"type": "foot_slide", "node": "foot_l", "frames": [4, 9], "slide": 1.5, "speed": 0.4},
    {"type": "below_ground", "node": "foot_r", "frames": [20, 24], "depth": 2.1},
    {"type": "euler_jump", "node": "hip", "attr": "rotateX", "frames": [5, 6], "delta": -359.9},
    {"type": "clip_edge", "node": "hip", "edge": "end", "frame": 32, "attrs": 3},
    {"type": "subframe_keys", "node": "hip", "count": 5, "first": 3.517},
    {"type": "stray_keys", "node": "hip", "count": 12, "first": 40},
]


def drawn(report: Report, stage: bool = False) -> tuple[Plan, np.ndarray]:
    plan = motionlayout.plan(report, stage)
    path = str(WORK_DIR / "motionsheet.png")
    assert _motionsheet.draw(report, plan).save(path)
    pixels = pixels_of(path)
    assert pixels.shape == (motionlayout.HEIGHT, motionlayout.WIDTH, 3), pixels.shape
    return plan, pixels


def part(pixels: np.ndarray, rect: Rect) -> np.ndarray:
    left, top, right, bottom = (round(value) for value in rect)
    return pixels[top:bottom, left:right]


def orange(pixels: np.ndarray) -> np.ndarray:
    """Where the color of the issues is, washed out over the paper too."""
    red, green, blue = (pixels[..., index] for index in range(3))
    return (red - blue > 30) & (green - blue > 15)


def assert_curve(
    pixels: np.ndarray, plan: Plan, plot: Plot, frames: list[float], values: list[float]
) -> None:
    """The line of the clip goes through every value at the place the plan gives for its frame."""
    for at, value in zip(frames[1:-1], values[1:-1], strict=True):
        x, y = round(plot.x(plan.axis.place(at))), round(plot.y(value))
        near = pixels[y - 1 : y + 2, x - 1 : x + 2].reshape(-1, 3)
        off = np.abs(near - _board.CLIP).max(axis=1).min()
        assert off < CLOSE, f"no line at frame {at}, {off} off"


def check_motionsheet_walk() -> str:
    report = motion_sample.walk()
    plan, pixels = drawn(report)
    charts = {joint.name: plot for joint, plot in zip(plan.joints, plan.angles, strict=True)}
    for joint in (report.joints[0], report.joints[4]):
        plot = charts[joint.name]
        assert_curve(pixels, plan, plot, report.frames, joint.angle)
        assert not orange(part(pixels, plot.rect)).any(), f"{joint.name} has no issue"

    marked = {"calf_l": [21.5], "foot_l": [5.0, 8.0], "thigh_r": [0.0, 32.0]}
    for name, frames in marked.items():
        columns = orange(part(pixels, charts[name].rect)).mean(axis=0) > 0.5
        for at in frames:
            x = charts[name].x(plan.axis.place(at)) - charts[name].rect.left
            column = min(max(round(x), 2), len(columns) - 3)
            assert columns[column], f"{name} is not marked at frame {at}"
        assert columns.mean() < 0.25, f"{name} is marked all over"
    return "the curves and the marks of the issues are at their frames"


def check_motionsheet_stage() -> str:
    plan, pixels = drawn(motion_sample.walk(), stage=True)
    stage = plan.places.stage
    assert stage and stage.width > 700 and stage.height > 700, stage
    assert (part(pixels, stage) == PAPER).all(), "something is drawn where the character goes"
    return "the place of the character stays empty"


def check_motionsheet_without_a_cycle() -> str:
    report = motion_sample.punch()
    plan, pixels = drawn(report)
    for joint, plot in zip(plan.joints, plan.angles, strict=True):
        assert_curve(pixels, plan, plot, report.frames, joint.angle)
    assert not orange(pixels).any(), "a clip without issues has a mark"
    return "an action is drawn over its frames, with no marks"


def check_motionsheet_words() -> str:
    assert set(_motionsheet.WORDS) == set(motion.ORDER), "an issue has no words on the sheet"
    assert {issue["type"] for issue in ISSUES} == set(motion.ORDER)
    for issue in ISSUES:
        title, detail = _motionsheet.issue_words(issue, "cm")
        assert title and detail and "{" not in detail, (title, detail)
    for count, below in ((1, "1 node below it too"), (2, "2 nodes below it too")):
        _, detail = _motionsheet.issue_words({**ISSUES[0], "children": count}, "cm")
        assert detail.endswith(below), detail
    drawn(motion_sample.walk()._replace(issues=ISSUES))
    return f"{len(ISSUES)} issues of every type are told and drawn"


def check_motionsheet_long_names() -> str:
    names = [
        f"mixamorig_{side}{part}_blended_long_name" for side in "LR" for part in ("UpLeg", "Leg")
    ]
    gui = qt_gui()
    image = gui.QImage(8, 8, gui.QImage.Format_RGB32)
    painter = gui.QPainter(image)
    try:
        board = _board.Board(painter, "")
        cut = board.cut(names, 130.0)
        widest = max(board.width(name) for name in cut)
        escaped = _board.Board(painter, "hero:").short("hero:footFBXASC046l")
    finally:
        painter.end()
    assert escaped == "foot.l", escaped
    assert len(set(cut)) == len(names) and widest <= 130, cut
    return f"cut to {cut[0]} and still different"


def check_motionsheet_time() -> str:
    walk = motion_sample.walk()
    count = 1000
    frames = [float(index) for index in range(count)]
    joints = [
        joint._replace(
            angle=(joint.angle[:-1] * count)[:count], speed=(joint.speed[:-1] * count)[:count]
        )
        for joint in walk.joints
    ]
    report = walk._replace(frames=frames, joints=joints, contacts=[], cycle=None, issues=ISSUES * 4)
    drawn(walk)
    start = time.process_time()
    plan = motionlayout.plan(report)
    _motionsheet.draw(report, plan)
    spent = time.process_time() - start
    assert spent < DRAW_SECONDS, f"{spent:.2f} s for {count} frames"
    return f"{count} frames and {len(report.issues)} issues in {spent:.2f} s"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("motionsheet walk", check_motionsheet_walk),
    ("motionsheet stage", check_motionsheet_stage),
    ("motionsheet without a cycle", check_motionsheet_without_a_cycle),
    ("motionsheet words", check_motionsheet_words),
    ("motionsheet long names", check_motionsheet_long_names),
    ("motionsheet time", check_motionsheet_time),
]
