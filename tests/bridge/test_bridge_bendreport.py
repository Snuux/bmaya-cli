from __future__ import annotations

import json

import pytest
from bmaya_bridge import bendreport
from bmaya_bridge.bendreport import Cell, Problem


def report(cells: list[Cell], problems: list[Problem] | None = None) -> bendreport.Report:
    names = dict.fromkeys(cell.place for cell in cells)
    return bendreport.Report(
        "body.ma",
        "body",
        "body_skin",
        "cm",
        "y",
        (0.0, 0.0, 1.0),
        8,
        [bendreport.Joint("shin_l", "", (0.0, 51.0, 0.0))],
        {"shin_l": "shin_l"},
        [bendreport.Place(name, "", [0, 1]) for name in names],
        [bendreport.Pose("knee_90", ["knee_l"], False, {"shin_l": (0.0, 0.0, 0.0, 1.0)})],
        cells,
        problems or [],
    )


def problem(place: str, score: float) -> Problem:
    return Problem(place, "back", "thin", "volume", "knee_90", 40.0, score, [1], {"shin_l": 1.0})


WHOLE = report(
    [
        Cell("knee_l", "knee_90", 81.0, 11.0, 27.5, 1.6),
        Cell("knee_r", "knee_90", 82.0, 11.0, 27.5, 1.6),
        Cell("spine", "knee_90", None, 0.0, 0.0, 1.0),
    ],
    [problem("knee_l", 1.5), problem("knee_r", 1.4)],
)


def test_a_report_survives_its_file() -> None:
    text = json.dumps(bendreport.to_dict(WHOLE))
    again = bendreport.to_dict(bendreport.from_dict(json.loads(text)))
    assert json.dumps(again) == text


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"format": "bmaya-motion"}, "skin --bend --save"),
        ({"version": 99}, "version 99"),
        ({"cells": [{"place": "knee_l"}]}, "damaged"),
    ],
)
def test_a_file_that_is_no_report_says_why(change: dict, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        bendreport.from_dict({**bendreport.to_dict(WHOLE), **change})


def test_the_worst_place_is_first_and_a_like_twin_shares_its_row() -> None:
    knee, spine = bendreport.place_rows(WHOLE)
    assert (knee["place"], knee["also"], knee["volume"]) == ("knee_l", "knee_r", 81)
    assert spine == {"place": "spine", "score": 0.0, "bulge": 0, "crease": 0, "stretch": 1}


def test_problems_of_both_sides_are_told_once() -> None:
    rows = bendreport.problem_rows(WHOLE)
    assert [(row["place"], row["also"], row["volume"]) for row in rows] == [
        ("knee_l", "knee_r", 40)
    ]


def test_a_comparison_names_the_pose_that_changed_most() -> None:
    before = report([cell._replace(volume=50.0) for cell in WHOLE.cells[:2]] + WHOLE.cells[2:])
    now = report(
        [
            Cell("knee_l", "knee_90", 95.0, 30.0, 27.5, 1.6),
            Cell("knee_r", "knee_90", 50.0, 11.0, 27.5, 1.62),
        ]
    )
    changes = bendreport.compare(before, now)
    assert changes["better"] == [
        {"place": "knee_l", "measure": "volume", "pose": "knee_90", "was": 50, "now": 95}
    ]
    assert changes["worse"] == [
        {"place": "knee_l", "measure": "bulge", "pose": "knee_90", "was": 11, "now": 30}
    ]
    assert changes["only_in_one"] == ["spine"]


def test_changes_within_usual_are_counted_and_not_listed() -> None:
    was = Cell("knee_l", "knee_90", 95.0, 4.0, 27.5, 1.6)
    better = was._replace(crease=20.0)
    moved = report([better._replace(bulge=8.0)])
    changes = bendreport.compare(report([was]), moved)
    assert (changes["better"], changes["worse"]) == ([], [])
    assert changes["within_usual"] == {"better": 1, "worse": 1}
    assert "than hand-made skins are" in bendreport.verdict(report([was]), moved)

    spoiled = bendreport.compare(moved, report([better._replace(bulge=60.0)]))
    assert [row["measure"] for row in spoiled["worse"]] == ["bulge"]
    assert spoiled["within_usual"] == {"better": 0, "worse": 0}


def test_a_new_trouble_is_told_before_a_larger_change_that_stays_usual() -> None:
    was = [
        Cell("knee_l", "knee_90", 95.0, 0.0, 0.0, 1.0),
        Cell("knee_l", "squat", 95.0, 14.0, 0.0, 1.0),
    ]
    now = [was[0]._replace(bulge=12.0), was[1]._replace(bulge=20.0)]
    (row,) = bendreport.compare(report(was), report(now))["worse"]
    assert (row["pose"], row["was"], row["now"]) == ("squat", 14, 20)


def test_both_sides_that_change_alike_share_a_row() -> None:
    now = report([cell._replace(crease=60.0) for cell in WHOLE.cells if cell.place != "spine"])
    (row,) = bendreport.compare(WHOLE, now)["worse"]
    assert {row["place"], row["also"]} == {"knee_l", "knee_r"} and row["now"] == 60


def test_a_limb_that_folds_in_a_roll_is_twisted_and_a_swollen_one_is_not() -> None:
    assert bendreport.issue_of("volume", "wrist_l", True) == "twist"
    assert bendreport.issue_of("bulge", "wrist_l", True) == "bulge"
    assert bendreport.issue_of("volume", "wrist_l", False) == "thin"
    assert bendreport.issue_of("crease", "neck", True) == "crease"


@pytest.mark.parametrize(
    ("volume", "crease", "told"),
    [
        (96.0, 27.5, "no pose got worse"),
        (98.0, 20.0, "no pose got worse"),
        (93.0, 27.5, "no pose got worse than hand-made skins are; nearest to it is knee_l"),
        (60.0, 27.5, "WORSE in 1 of 1 poses, most of all knee_l in knee_90, volume 96 to 60"),
        (93.0, 80.0, "WORSE in 1 of 1 poses, most of all knee_l in knee_90, crease 28 to 80"),
    ],
)
def test_an_edit_that_spoils_a_pose_is_told_from_one_that_stays_usual(
    volume: float, crease: float, told: str
) -> None:
    cells = [Cell("knee_l", "knee_90", volume, 11.0, crease, 1.6), *WHOLE.cells[1:]]
    was = [WHOLE.cells[0]._replace(volume=96.0), *WHOLE.cells[1:]]
    said = bendreport.verdict(report(was), report(cells))
    assert said == told or (told != "no pose got worse" and said.startswith(told)), said


@pytest.mark.parametrize(("volume", "way"), [(91.0, "BETTER on the whole: "), (70.0, "WORSE in 1")])
def test_a_big_mend_is_worth_a_small_loss_and_not_a_big_one(volume: float, way: str) -> None:
    creased = report([Cell("knee_l", "knee_90", 96.0, 11.0, 80.0, 1.6)])
    mended = report([Cell("knee_l", "knee_90", volume, 11.0, 27.5, 1.6)])
    said = bendreport.verdict(creased, mended)
    assert said.startswith(way), said
    assert ("crease 80 to 28" in said) == way.startswith("BETTER"), said
    assert f"volume 96 to {volume:.0f}" in said, said


def test_usual_volume_at_an_angle_lies_between_the_measured_ones() -> None:
    kept = [
        bendreport.usual("volume", "knee_l", pose)
        for pose in ("knee_60", "knee_90", "knee_110", "knee_140")
    ]
    assert kept == sorted(kept, reverse=True) and len(set(kept)) == 4


def test_a_place_is_as_bad_as_its_worst_measure() -> None:
    assert bendreport.place_scores(report([Cell("spine", "knee_90", None, 24.0, 15.0, 1.0)])) == {
        "spine": 2.0
    }


def test_a_sheet_and_a_reply_count_the_troubles_the_same() -> None:
    before = report([Cell("knee_l", "knee_90", 60.0, 11.0, 27.5, 1.6)])
    rows = bendreport.problem_rows(
        report(WHOLE.cells, [*WHOLE.problems, problem("spine", 1.1)]), before
    )
    assert [(row["n"], row["place"], row.get("also")) for row in rows] == [
        (1, "knee_l", "knee_r"),
        (2, "spine", None),
    ]
    assert rows[0]["was"] == 60 and "was" not in rows[1]
    assert bendreport.measure_of(rows[0]) == "volume"


def test_places_have_their_worst_roll_and_what_they_were() -> None:
    now = report(
        [
            Cell("wrist_l", "wrist_down", 90.0, 1.0, 20.0, 1.2),
            Cell("wrist_l", "forearm_roll_in", 85.0, 2.0, 30.0, 2.8),
            Cell("spine", "forearm_roll_in", None, 24.0, 15.0, 1.0),
        ]
    )
    now.poses.append(bendreport.Pose("forearm_roll_in", ["wrist_l"], True, {}))
    old = report([Cell("wrist_l", "wrist_down", 70.0, 1.0, 20.0, 1.2)])
    wrist, spine = bendreport.place_rows(now, old)
    assert (wrist["place"], spine["place"]) == ("wrist_l", "spine")
    assert wrist["twist"] == wrist["score"] > 1.0, wrist
    assert "twist" not in spine
    assert wrist["was"]["volume"] == 70 and "was" not in spine
    assert "was" not in bendreport.place_rows(now)[0]


def test_what_is_to_be_mended_starts_at_half_past_usual() -> None:
    rows = [{"score": score} for score in (2.4, 1.6, 1.5, 1.3, 0.9)]
    assert bendreport.to_mend(rows) == 2
