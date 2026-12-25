from __future__ import annotations

import json

import motion_sample
import pytest
from bmaya_bridge import motionreport
from bmaya_bridge.skeleton import length_digits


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


def test_the_table_has_a_row_per_frame_and_units_in_its_names() -> None:
    header, *rows = motionreport.table(motion_sample.walk())
    assert len(rows) == 33 and {len(row) for row in rows} == {len(header)}
    assert header[:5] == ["frame", "time_s", "phase", "thigh_l_deg", "thigh_l_deg_s"]
    assert {"foot_l_ground_deg", "foot_l_height_cm", "foot_l_slide_cm"} <= set(header)
    planted = header.index("foot_l_planted")
    assert [row[planted] for row in rows] == [1] * 20 + [0] * 13
    bare, *_ = motionreport.table(motion_sample.punch())
    assert bare == [
        "frame",
        "time_s",
        "upperarm_r_deg",
        "upperarm_r_deg_s",
        "lowerarm_r_deg",
        "lowerarm_r_deg_s",
    ]
    assert motionreport.column("mixamorig:LeftLeg") == "mixamorig_LeftLeg"


@pytest.mark.parametrize(("unit", "per_cm"), [("m", 0.01), ("cm", 1.0), ("ft", 1 / 30.48)])
def test_a_slide_of_a_fraction_of_a_millimetre_shows_in_any_unit(unit: str, per_cm: float) -> None:
    walk = motion_sample.walk()
    slides = [
        contact._replace(slide=[0.036 * per_cm] * len(walk.frames)) for contact in walk.contacts
    ]
    report = motionreport.settled(walk._replace(unit=unit, contacts=slides))
    entry = motionreport.contact_entry(report.contacts[0], length_digits(1.0 / per_cm))
    assert entry["slide"] / per_cm == pytest.approx(0.036, abs=0.005)
    header, first, *_ = motionreport.table(report)
    slide = first[header.index(f"foot_l_slide_{unit}")]
    assert slide / per_cm == pytest.approx(0.036, abs=0.0005)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"format": "other"}, "motion --save"),
        ({"version": 99}, "version 99"),
        ({"joints": [{"name": "knee"}]}, "damaged"),
        ({"frames": [0.0, 1.0]}, "not as long as its frames"),
    ],
)
def test_a_file_that_is_no_report_says_why(change: dict, why: str) -> None:
    data = {**motionreport.to_dict(motion_sample.punch()), **change}
    with pytest.raises(ValueError, match=why):
        motionreport.from_dict(data)
