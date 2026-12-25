from __future__ import annotations

from typing import Any

import motion_sample
import pytest
from bmaya_bridge import motioncompare, motionlayout
from bmaya_bridge.motioncompare import Sample
from bmaya_bridge.motionlayout import Plan, Rect
from bmaya_bridge.motionreport import Report

POP = {"type": "pop", "node": "calf_l", "frames": [21, 22], "turn": 38.5, "usual": 6.1}


def shifted_walk() -> Report:
    """A walk that starts in mid stride; the next one begins between frames 23 and 24."""
    report = motion_sample.walk()
    count = motion_sample.FRAMES
    phase = [((index + 8.5) % count) / count for index in range(count + 1)]
    return report._replace(cycle=report.cycle._replace(phase=phase))


def crowded(report: Report, count: int) -> Report:
    return report._replace(issues=[POP] * count)


def many_joints(report: Report) -> Report:
    joints = [
        joint._replace(name=f"{joint.name}_{index}")
        for index, joint in enumerate((report.joints * 4)[:12])
    ]
    return report._replace(joints=joints)


def bare_loop() -> Report:
    """A cycle of something that stands on nothing."""
    report = motion_sample.walk()
    cycle = report.cycle._replace(stride=0.0, leg=0.0)
    return report._replace(contacts=[], cycle=cycle)


def panels(plan: Plan) -> list[Rect]:
    places = plan.places
    found = [places.timeline, places.stage, places.issues, places.joints, places.contacts]
    return [rect for rect in found if rect] + [rect for _, rect in places.trails]


def overlap(one: Rect, other: Rect) -> bool:
    across = min(one.right, other.right) - max(one.left, other.left)
    down = min(one.bottom, other.bottom) - max(one.top, other.top)
    return across > 0.01 and down > 0.01


def test_a_clip_that_starts_in_mid_stride_goes_round_the_phase_axis() -> None:
    axis = motionlayout.time_axis(shifted_walk())
    assert axis.place(0) == axis.place(32) == 0.265625
    assert axis.place(23.5) == 0.0
    assert axis.pieces(19.5, 27.5) == [(0.875, 1.0), (0.0, 0.125)]


def test_a_curve_over_the_end_of_a_cycle_reaches_both_edges_of_the_chart() -> None:
    report = shifted_walk()
    lines = motionlayout.time_axis(report).curve(report.frames)
    assert len(lines) == 2
    assert lines[0][0] == (0.265625, 0.0) and lines[0][-1] == (1.0, 23.5)
    assert lines[1][0] == (0.0, 23.5) and lines[1][-1] == (0.265625, 32.0)


def test_the_last_frame_of_a_whole_stride_is_the_end_of_the_axis() -> None:
    report = motion_sample.walk()
    cycle = report.cycle._replace(phase=[*report.cycle.phase[:-1], 0.0])
    for walk in (report, report._replace(cycle=cycle)):
        axis = motionlayout.time_axis(walk)
        assert axis.place(32) == 1.0
        assert [len(line) for line in axis.curve(walk.frames)] == [33]


def test_a_clip_without_a_cycle_keeps_its_frames_on_the_axis() -> None:
    axis = motionlayout.time_axis(motion_sample.punch())
    assert (axis.low, axis.high) == (100.0, 124.0)
    assert axis.pieces(108, 109.5) == [(108.0, 109.5)]


@pytest.mark.parametrize(
    ("issue", "spans"),
    [
        (POP, [(21, 22)]),
        ({"type": "loop_pose", "node": "hip", "frames": [0, 32]}, [(0, 0), (32, 32)]),
        ({"type": "clip_edge", "node": "hip", "frame": 32}, [(32, 32)]),
        ({"type": "stray_keys", "node": "hip", "first": 40.5}, [(40.5, 40.5)]),
    ],
)
def test_a_seam_is_about_the_two_ends_and_not_the_frames_between(
    issue: dict[str, Any], spans: list[tuple[float, float]]
) -> None:
    assert motionlayout.issue_spans(issue) == spans


@pytest.mark.parametrize(
    ("numbers", "text"),
    [([4], "4"), ([3, 1, 2, 7], "1–3, 7"), ([1, 7, 9, 10, 12], "1, 7 +3")],
)
def test_numbers_on_one_mark_are_written_short(numbers: list[int], text: str) -> None:
    assert motionlayout.number_text(numbers) == text


def test_what_a_clip_does_not_have_gets_no_panel() -> None:
    plan = motionlayout.plan(motion_sample.punch())
    places = plan.places
    assert places.issues is places.contacts is places.stage is None
    assert not (places.trails or plan.bars or plan.lanes or plan.rulers)


def test_a_chart_holds_the_whole_range_of_the_samples() -> None:
    report = motion_sample.walk(knee_scale=1.25)
    samples = [Sample("s", motion_sample.walk(knee_scale=scale)) for scale in (-1.0, 0.5, 2.0)]
    compared = motioncompare.compare(report, samples)
    plan = motionlayout.plan(report, compared=compared)
    for match, plot in zip(compared.joints, plan.angles, strict=True):
        assert plot.low <= min(match.angle.low) and max(match.angle.high) <= plot.high
    fast = compared.joints[plan.joints.index(motionlayout.fastest(plan.joints))]
    assert plan.speed.low <= min(fast.speed.low) and max(fast.speed.high) <= plan.speed.high


@pytest.mark.parametrize("compared", [False, True], ids=["alone", "compared"])
@pytest.mark.parametrize("stage", [False, True])
@pytest.mark.parametrize("issues", [0, 3, 14, 20, 200])
@pytest.mark.parametrize(
    "report",
    [
        motion_sample.walk(),
        motion_sample.punch(),
        bare_loop(),
        many_joints(motion_sample.walk()),
        many_joints(motion_sample.punch()),
    ],
    ids=["walk", "punch", "loop", "walk_12", "punch_12"],
)
def test_panels_stay_on_the_sheet_and_off_each_other(
    report: Report, issues: int, stage: bool, compared: bool
) -> None:
    beside = motioncompare.compare(report, [Sample("before", report)]) if compared else None
    plan = motionlayout.plan(crowded(report, issues), stage, beside)
    found = panels(plan)
    for index, rect in enumerate(found):
        assert rect.width > 100 and rect.height > 25, rect
        assert rect.left >= motionlayout.MARGIN and rect.top >= motionlayout.BODY_TOP, rect
        assert rect.right <= motionlayout.WIDTH - motionlayout.MARGIN, rect
        assert rect.bottom <= motionlayout.BODY_BOTTOM + 0.01, rect
        assert not any(overlap(rect, other) for other in found[index + 1 :]), rect

    row = motionlayout.COMPARED_ROW if compared else motionlayout.TABLE_ROW
    assert plan.places.joints.height >= row * len(plan.joints), "the rows run into each other"

    charts = [plot.rect for plot in [*plan.angles, *plan.bars, plan.speed]]
    for index, rect in enumerate(charts):
        assert rect.height >= motionlayout.BAR, rect
        assert not any(overlap(rect, other) for other in charts[index + 1 :]), rect
    assert bool(plan.places.stage) == stage
    assert bool(plan.places.trails) == bool(report.contacts)
