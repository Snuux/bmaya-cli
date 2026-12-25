from __future__ import annotations

import json

import motion_sample
import pytest
from bmaya_bridge import motionreport


@pytest.mark.parametrize("report", [motion_sample.walk(), motion_sample.punch()])
def test_a_report_survives_its_file(report: motionreport.Report) -> None:
    text = json.dumps(motionreport.to_dict(report))
    again = motionreport.to_dict(motionreport.from_dict(json.loads(text)))
    assert json.dumps(again) == text


def test_every_list_per_frame_is_as_long_as_the_frames() -> None:
    report = motion_sample.walk()
    count = len(report.frames)
    for joint in report.joints:
        assert len(joint.angle) == len(joint.speed) == len(joint.turn) == count
    for contact in report.contacts:
        assert len(contact.height) == len(contact.slide) == len(contact.leg.points) == count
    assert len(report.cycle.phase) == count


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"format": "other"}, "motion --save"),
        ({"version": 99}, "version 99"),
        ({"joints": [{"name": "knee"}]}, "damaged"),
    ],
)
def test_a_file_that_is_no_report_says_why(change: dict, why: str) -> None:
    data = {**motionreport.to_dict(motion_sample.punch()), **change}
    with pytest.raises(ValueError, match=why):
        motionreport.from_dict(data)
