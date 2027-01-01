"""How a skin bends as plain data: what `bmaya skin --bend` measures, saves and compares.

Pure Python: no maya import. Lengths are scene units. A pose is a turn per joint as a
quaternion (x, y, z, w) in the world axes of the bind pose, counted against the joint's parent.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from bmaya_bridge.skeleton import rounded

FORMAT = "bmaya-bend"
VERSION = 1

Quat = tuple[float, float, float, float]
Vec = tuple[float, float, float]

# Volume lost by pose, in percent: what good rigs still lose, a studio one that keeps its bends
# with corrective shapes (MHR, github.com/facebookresearch/MHR) and a finished game body with
# half joints. Weights alone lose more at an elbow and a knee.
USUAL_LOSS = {
    "arm_up": 12.0,
    "arm_front": 15.0,
    "arm_roll_in": 15.0,
    "arm_roll_out": 15.0,
    "elbow_90": 8.0,
    "elbow_140": 14.0,
    "forearm_roll_in": 20.0,
    "forearm_roll_out": 20.0,
    "wrist_down": 15.0,
    "fist": 15.0,
    "leg_front": 15.0,
    "squat": 18.0,
    "knee_90": 8.0,
    "knee_140": 14.0,
}
OTHER_LOSS = 10.0
HINGED = ("elbow", "knee")
STRAIGHT_LOSS = 4.0
# The rest by place: the mean of the worst that the hand-made skins of three bodies show, for a
# knee the studio rig with them. Nobody publishes limits, so these only put unlike measures on one
# scale.
USUAL = {
    "fingers": {"bulge": 25.0, "crease": 60.0, "stretch": 1.45},
    "wrist": {"bulge": 11.0, "crease": 35.0, "stretch": 1.4},
    "elbow": {"bulge": 15.0, "crease": 55.0, "stretch": 1.75},
    "shoulder": {"bulge": 24.0, "crease": 30.0, "stretch": 1.8},
    "ankle": {"bulge": 14.0, "crease": 15.0, "stretch": 1.25},
    "knee": {"bulge": 15.0, "crease": 50.0, "stretch": 1.7},
    "hip": {"bulge": 21.0, "crease": 50.0, "stretch": 1.95},
    "neck": {"bulge": 10.0, "crease": 15.0, "stretch": 1.3},
    "spine": {"bulge": 12.0, "crease": 15.0, "stretch": 1.9},
}
MEASURES = ("volume", "bulge", "crease", "stretch")
COLUMNS = (*MEASURES, "twist")
ISSUES = {"volume": "thin", "bulge": "bulge", "crease": "crease", "stretch": "tear"}
DIGITS = {"volume": 0, "bulge": 0, "crease": 0, "stretch": 2, "twist": 1, "score": 1}
HOLDS = 1.5
"""A place no more than this many times worse than usual is good enough to leave: the finished skins
of three characters have places of 1.6 to 2.8."""
CHANGED = 0.1
WORTH = 0.5
"""An edit is worth it when what it spoils is less than this share of what it mends."""
ALIKE = 0.8


class Cell(NamedTuple):
    """One place in one pose; `volume` is None where the pose does not turn the place's joint."""

    place: str
    pose: str
    volume: float | None
    bulge: float
    crease: float
    stretch: float


class Problem(NamedTuple):
    """The pose where a place shows one kind of trouble most. `value` is in the unit of
    `measure`, `score` how many times worse than usual, `bones` the mean weight on `verts`,
    first the bone that carries them farthest from their own."""

    place: str
    spot: str
    issue: str
    measure: str
    pose: str
    value: float
    score: float
    verts: list[int]
    bones: dict[str, float]


class Joint(NamedTuple):
    name: str
    parent: str
    at: Vec


class Place(NamedTuple):
    """The skin that belongs to a place, and the joint it bends at ("" for the spine and the
    fingers, which have several)."""

    name: str
    joint: str
    verts: list[int]


class Pose(NamedTuple):
    name: str
    places: list[str]
    roll: bool
    turns: dict[str, Quat]


class Report(NamedTuple):
    scene: str
    mesh: str
    skin: str
    unit: str
    up: str
    front: Vec
    verts: int
    joints: list[Joint]
    roles: dict[str, str]
    places: list[Place]
    poses: list[Pose]
    cells: list[Cell]
    problems: list[Problem]


def usual(measure: str, place: str, pose: str) -> float:
    """What a hand-made skin shows there, in the unit of the measure."""
    if measure == "volume":
        return 100.0 - USUAL_LOSS.get(pose, loss_between(pose))
    return USUAL[place.partition("_")[0]][measure]


def loss_between(pose: str) -> float:
    """For a joint at an angle of the caller, knee_110: between the angles that were measured."""
    part, _, degrees = pose.partition("_")
    if part not in HINGED:
        return OTHER_LOSS
    angle = min(float(degrees), 140.0)
    marks = [
        (0.0, STRAIGHT_LOSS),
        (90.0, USUAL_LOSS[f"{part}_90"]),
        (140.0, USUAL_LOSS[f"{part}_140"]),
    ]
    (low, less), (high, more) = marks[:2] if angle < 90.0 else marks[1:]
    return less + (more - less) * max(0.0, (angle - low) / (high - low))


def score(measure: str, value: float, place: str, pose: str) -> float:
    """1 is what hand-made skins come to there, 0 is no damage at all."""
    whole = {"volume": 100.0, "stretch": 1.0}.get(measure, 0.0)
    return max(0.0, (value - whole) / (usual(measure, place, pose) - whole))


def issue_of(measure: str, place: str, rolled: bool) -> str:
    """A limb that loses its shape in a roll is twisted, whatever measure shows it."""
    if rolled and measure != "bulge" and place not in ("neck", "spine"):
        return "twist"
    return ISSUES[measure]


def scores(cells: list[Cell]) -> dict[tuple[str, str, str], tuple[float, float]]:
    """(value, score) by place, measure and pose."""
    found = {}
    for cell in cells:
        for measure in MEASURES:
            value = getattr(cell, measure)
            if value is not None:
                at = score(measure, value, cell.place, cell.pose)
                found[cell.place, measure, cell.pose] = (value, at)
    return found


def place_scores(report: Report) -> dict[str, float]:
    """How bad each place is at its worst."""
    worst = {place.name: 0.0 for place in report.places}
    for (place, _, _), (_, at) in scores(report.cells).items():
        worst[place] = max(worst[place], at)
    return worst


def shown(measure: str, value: float) -> float | int:
    return rounded(value, DIGITS[measure])


def worst_at(report: Report) -> dict[str, dict[str, tuple[float, float]]]:
    """(value, score) of each measure at its worst, by place. `twist` is the score of the worst
    measure in a roll, whatever measure that is."""
    rolls = {pose.name for pose in report.poses if pose.roll}
    found: dict[str, dict[str, tuple[float, float]]] = {place.name: {} for place in report.places}
    for (place, measure, pose), (value, at) in scores(report.cells).items():
        entries = [(measure, value)]
        if issue_of(measure, place, pose in rolls) == "twist":
            entries.append(("twist", at))
        for name, shown_value in entries:
            if name not in found[place] or at > found[place][name][1]:
                found[place][name] = (shown_value, at)
    return found


def place_rows(report: Report, old: Report | None = None) -> list[dict[str, Any]]:
    """The worst value of each measure at each place, the worst place first; `was` holds those
    of `old`. A place goes with its twin when that is about as bad."""
    before = worst_at(old) if old else {}
    rows = []
    for place, worst in worst_at(report).items():
        row: dict[str, Any] = {"place": place, "score": score_of(worst)}
        row.update({name: shown(name, worst[name][0]) for name in COLUMNS if name in worst})
        if place in before:
            row["was"] = {"score": shown("score", score_of(before[place]))}
            row["was"].update(
                {
                    name: shown(name, before[place][name][0])
                    for name in COLUMNS
                    if name in before[place]
                }
            )
        rows.append(row)
    rows.sort(key=lambda row: -row["score"])

    kept: dict[str, dict[str, Any]] = {}
    for row in rows:
        twin = kept.get(twin_of(row["place"]))
        if twin and row["score"] >= ALIKE * twin["score"]:
            twin["also"] = row["place"]
        else:
            kept[row["place"]] = row
    for row in kept.values():
        row["score"] = shown("score", row["score"])
    return list(kept.values())


def score_of(worst: dict[str, tuple[float, float]]) -> float:
    return max((at for _, at in worst.values()), default=0.0)


def twin_of(place: str) -> str:
    part, _, side = place.rpartition("_")
    return f"{part}_{'r' if side == 'l' else 'l'}" if part else ""


def problem_rows(report: Report, old: Report | None = None) -> list[dict[str, Any]]:
    """The problems, the worst first, numbered as on the sheet; `was` is what `old` has at the
    same place in the same pose. The other side goes with its twin when it is about as bad in the
    same way."""
    before = scores(old.cells) if old else {}
    by_kind = {(problem.place, problem.issue): problem for problem in report.problems}
    told: set[tuple[str, str]] = set()
    rows = []
    for problem in report.problems:
        if (problem.place, problem.issue) in told:
            continue
        also = ""
        twin = by_kind.get((twin_of(problem.place), problem.issue))
        if twin and twin.score >= ALIKE * problem.score:
            also = twin.place
            told.add((twin.place, twin.issue))
        was = before.get((problem.place, problem.measure, problem.pose))
        rows.append({"n": len(rows) + 1, **problem_row(problem, also, was[0] if was else None)})
    return rows


def problem_row(problem: Problem, also: str = "", was: float | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"place": problem.place}
    if also:
        row["also"] = also
    if problem.spot:
        row["spot"] = problem.spot
    row.update(
        issue=problem.issue,
        pose=problem.pose,
        **{problem.measure: shown(problem.measure, problem.value)},
    )
    if was is not None:
        row["was"] = shown(problem.measure, was)
    row.update(
        usual=shown(problem.measure, usual(problem.measure, problem.place, problem.pose)),
        score=shown("score", problem.score),
        verts=problem.verts,
        bones=problem.bones,
    )
    return row


def to_mend(rows: list[dict[str, Any]]) -> int:
    """How many troubles are bad enough to work on; a skin without one holds."""
    return sum(row["score"] > HOLDS for row in rows)


def measure_of(row: dict[str, Any]) -> str:
    """The measure a row of `problem_rows` is about."""
    return next(measure for measure in MEASURES if measure in row)


def past_usual(score: float) -> bool:
    """Whether a score is a trouble, by the number that is shown."""
    return shown("score", score) > 1.0


def compare(old: Report, new: Report) -> dict[str, Any]:
    """What got worse and is worse than usual now, and what was worse than usual and got better,
    by place and measure, each in the pose where it changed most: a fix for one pose often breaks
    another. The other side goes with its twin when the same pose changed it the same way.
    `within_usual` counts the rest, which moved without being a trouble."""
    before = scores(old.cells)
    after = scores(new.cells)
    changes: dict[tuple[str, str, str], tuple[bool, float, str]] = {}
    for key in before.keys() & after.keys():
        place, measure, pose = key
        change = after[key][1] - before[key][1]
        if abs(change) < CHANGED:
            continue
        way = "worse" if change > 0 else "better"
        trouble = past_usual((after if change > 0 else before)[key][1])
        changes[place, measure, way] = max(
            changes.get((place, measure, way), (False, 0.0, "")), (trouble, abs(change), pose)
        )

    lists: dict[str, list[dict[str, Any]]] = {"better": [], "worse": []}
    within = {"better": 0, "worse": 0}
    told: dict[tuple[str, str, str, str, bool], dict[str, Any]] = {}
    for (place, measure, way), (trouble, _, pose) in sorted(
        changes.items(), key=lambda item: (-item[1][1], item[0])
    ):
        twin = told.get((twin_of(place), measure, pose, way, trouble))
        if twin:
            twin["also"] = place
            continue
        key = (place, measure, pose)
        row = {
            "place": place,
            "measure": measure,
            "pose": pose,
            "was": shown(measure, before[key][0]),
            "now": shown(measure, after[key][0]),
        }
        told[place, measure, pose, way, trouble] = row
        if trouble:
            lists[way].append(row)
        else:
            within[way] += 1
    out: dict[str, Any] = {**lists, "within_usual": within}
    alone = {place.name for place in old.places} ^ {place.name for place in new.places}
    if alone:
        out["only_in_one"] = sorted(alone)
    if old.verts != new.verts:
        out["note"] = f"the mesh had {old.verts} vertices then and has {new.verts} now"
    return out


def verdict(old: Report, new: Report) -> str:
    """Whether an edit of the weights was worth it, in words. What stays within the usual is told
    apart: a mended tear always gives some volume back, and so does a mended crease."""
    before, after = scores(old.cells), scores(new.cells)
    keys = before.keys() & after.keys()
    worse = [key for key in keys if after[key][1] - before[key][1] >= CHANGED]
    if not worse:
        return "no pose got worse"

    def told(key: tuple[str, str, str]) -> str:
        place, measure, pose = key
        was, now = (shown(measure, found[key][0]) for found in (before, after))
        limit = shown(measure, usual(measure, place, pose))
        return f"{place} in {pose}, {measure} {was} to {now} (usual {limit})"

    troubles = [key for key in worse if past_usual(after[key][1])]
    most = told(max(troubles or worse, key=lambda key: (after[key][1], key)))
    if not troubles:
        return f"no pose got worse than hand-made skins are; nearest to it is {most}"

    over = {key: max(after[key][1], 1.0) - max(before[key][1], 1.0) for key in keys}
    lost = sum(change for change in over.values() if change > 0.0)
    won = -sum(change for change in over.values() if change < 0.0)
    count = f"in {len({key[2] for key in troubles})} of {len(new.poses)} poses"
    if lost < WORTH * won:
        mended = told(min(keys, key=lambda key: (over[key], key)))
        return f"BETTER on the whole: {mended}; a little worse {count}, most of all {most}"
    return f"WORSE {count}, most of all {most}"


def to_dict(report: Report) -> dict[str, Any]:
    data = report._asdict()
    for key in ("joints", "places", "poses", "cells", "problems"):
        data[key] = [entry._asdict() for entry in data[key]]
    return {"format": FORMAT, "version": VERSION, **data}


def from_dict(data: object) -> Report:
    """The report in `data`; ValueError says why it is not one."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("it is not a file `bmaya skin --bend --save` wrote")
    if data.get("version") != VERSION:
        raise ValueError(f"it has version {data.get('version')}, this bmaya reads {VERSION}")
    kinds = {"joints": Joint, "places": Place, "poses": Pose, "cells": Cell, "problems": Problem}
    try:
        fields = {name: data[name] for name in Report._fields}
        for key, kind in kinds.items():
            fields[key] = [kind(**entry) for entry in data[key]]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"it is damaged: {exc}") from exc
    return Report(**fields)
