"""`bmaya skin MESH --fold JOINT`: how wide the skin passes from one bone of a limb to the next
and where the middle of the passage lies, apart for the outside and the inside of the bend.

Widths are counted in radii of the limb. The curve is in `bmaya_bridge.foldwidth`.
"""

from __future__ import annotations

import math
from typing import Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import bendreport, foldwidth, skinweights
from bmaya_bridge.bendreport import Problem
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.foldwidth import LEAST, Read, Side
from bmaya_bridge.handlers import _keep, _scipy
from bmaya_bridge.handlers._common import (
    few,
    int_param,
    rnd,
    split_names,
    text_param,
    undo_off,
    unit_per_cm,
)
from bmaya_bridge.handlers._fixzone import Subject, measured, read_subject
from bmaya_bridge.handlers._foldjoint import Fold, Folds
from bmaya_bridge.handlers._skin import BUDGET, parse_mirror
from bmaya_bridge.handlers.fix import POSES_SHOWN, told_poses, write
from bmaya_bridge.handlers.skin import MOST_BUDGET, skinned_mesh
from bmaya_bridge.skinmemory import Step

WIDEST = 10.0
NAMES_SHOWN = 8
UNLIKE = 0.05
SAME_SCORE = 0.15
HELD = 0.05
NARROWER = 0.7
WIDER = 1.4
FIRST_TRY = 1.0
WIDTH_USE = (
    "Widths are in radii of the limb, along the upper bone and along the lower one: --width 1,1, "
    "or --width 1.5,0.8 --inside 0.6,0.6 for another inside of the bend. "
    f"From {LEAST} to {WIDEST:g}."
)
SHIFT_USE = (
    "It moves the middle of the passage down the limb, in radii: --shift 0.3, up the limb with "
    "--shift -0.3, and --shift=-0.1,0.3 moves the outside and the inside apart."
)
MIRROR_USE = "--mirror x does the same to the joint of the other side, found by its name."


class Asked(NamedTuple):
    """What the caller gave; what is None stays as the skin has it now."""

    width: tuple[float, float] | None
    inside: tuple[float, float] | None
    shift: tuple[float, float] | None

    def sides(self, now: Read) -> tuple[Side, Side]:
        middle = (0.0, 0.0) if self.width else (now.outer.shift, now.inner.shift)
        outer, inner = self.shift or middle
        out = self.width or now.outer[:2]
        return Side(*out, outer), Side(*(self.inside or self.width or now.inner[:2]), inner)


class Bent(NamedTuple):
    """One joint: where its skin lies and the passage it has now."""

    fold: Fold
    field: foldwidth.Field
    was: Read


def get_skin_fold(params: dict[str, Any]) -> dict[str, Any]:
    """The passage a skin has, without a change."""
    subject, folds, role = read_params(params)
    with undo_off():
        bends = bends_of(subject, folds, folds.named(text_param(params, "joint")))
        before = measured(subject, role)
    result: dict[str, Any] = {
        "name": subject.name,
        "skin": subject.cluster,
        "unit": cmds.currentUnit(query=True, linear=True),
        "joints": [told_joint(subject, folds, bend) for bend in bends],
    }
    places = places_of(bends)
    if before and places:
        scores = bendreport.place_scores(before.report)
        result["score"] = {place: bendreport.shown("score", scores[place]) for place in places}
        result["troubles"] = [
            told_trouble(problem)
            for place in places
            for problem in before.report.problems
            if problem.place == place
        ][: int_param(params, "limit", POSES_SHOWN, 1, 1000)]
    names = ",".join(folds.name(bend.fold.joint) for bend in bends)
    call = f"bmaya skin {subject.name} --fold {names} --width {FIRST_TRY:g},{FIRST_TRY:g}"
    told = [
        f"`{call}` makes a passage as wide as the limb is thick; narrower keeps the volume, "
        "wider softens the crease",
        f"`bmaya skin {subject.name} --save FILE.json` keeps the weights of now exactly, "
        "`now.set` only about",
    ]
    if "score" in result and max(result["score"].values()) <= 1.0:
        told.insert(0, "it bends as well as hand-made skins do")
    result["next"] = "; ".join(told)
    return result


def fold_skin(params: dict[str, Any]) -> dict[str, Any]:
    asked = Asked(
        pair_of(params, "width", LEAST, WIDTH_USE),
        pair_of(params, "inside", LEAST, WIDTH_USE),
        pair_of(params, "shift", -WIDEST, SHIFT_USE),
    )
    if not any(asked):
        raise BridgeError("Nothing to change.", hint=WIDTH_USE)
    limit = int_param(params, "limit", POSES_SHOWN, 1, 1000)
    mirrored = parse_mirror(text_param(params, "mirror"), MIRROR_USE) is not None
    subject, folds, role = read_params(params)
    joints = folds.named(text_param(params, "joint"))
    twin_of = {joint: folds.twin_of(joint) for joint in joints} if mirrored else {}
    with undo_off():
        bends = bends_of(subject, folds, sorted({*joints, *twin_of.values()}))
        before = measured(subject, role)

    sides = {bend.fold.joint: asked.sides(bend.was) for bend in bends}
    sides |= {twin: sides[joint] for joint, twin in twin_of.items() if twin not in joints}
    if asked.inside or (asked.shift and asked.shift[0] != asked.shift[1]):
        refuse_sideless(folds, bends)
    most = int_param(params, "max", BUDGET, 1, MOST_BUDGET)
    weights = subject.weights
    full = np.zeros(len(weights), bool)
    counts = {}
    for bend in bends:
        fold, field = bend.fold, bend.field
        share = foldwidth.shares(field, *sides[fold.joint])
        found = foldwidth.laid(weights, fold.upper, fold.lower, share, field.own, most)
        counts[fold.joint] = int(differs(weights, found.weights).sum())
        weights, full = found.weights, full | found.full
    kept = _keep.read(subject.cluster, subject.shape)
    asked = differs(subject.weights, weights)
    free = text_param(params, "free")
    if free:
        asking = _keep.asking_of(subject.shape, subject.cluster, free)
        kept = _keep.freed(kept, asked & _keep.zone_of(asking, free))
    by_hand = {}
    if asked.any():
        _keep.refuse_all_held(kept, asked, f"--fold {text_param(params, 'joint')}")
        weights = _keep.round_it(kept, asked & kept.held, weights, most)
        changed = differs(subject.weights, weights)
        write(subject, np.flatnonzero(changed), weights)
        by_hand = _keep.changed(kept, changed, weights, Step.of("fold_skin", params), asked)
    changed = differs(subject.weights, weights)
    with undo_off():
        after = measured(subject, role) if before else None

    result: dict[str, Any] = {
        "name": subject.name,
        "skin": subject.cluster,
        "changed": int(changed.sum()),
        "unit": cmds.currentUnit(query=True, linear=True),
        "joints": [
            told_joint(subject, folds, bend, sides[bend.fold.joint])
            | {"changed": counts[bend.fold.joint]}
            for bend in bends
        ],
    }
    if by_hand:
        result["by_hand"] = by_hand
    notes = notes_of(folds, bends, sides, int(full.sum()), most)
    places = places_of(bends)
    if before and after and places:
        result["poses"] = told_poses(before.report, after.report, dict.fromkeys(places, 0), limit)
        fingers = [place for place in places if place.startswith("fingers")]
        if fingers:
            notes.append(f"{', '.join(fingers)}: one score for all fingers of the hand")
    else:
        notes.append("the poses were not compared: --bend measures no place at these joints")
    if notes:
        result["notes"] = notes
    troubles = [one for one in after.report.problems if one.place in places] if after else []
    result["next"] = next_step(subject, folds, bends, sides, result, troubles)
    return result


def read_params(params: dict[str, Any]) -> tuple[Subject, Folds, str]:
    role = text_param(params, "role")
    shape, cluster = skinned_mesh(text_param(params, "name"))
    _scipy.load(("skinning.zone",), "bmaya skin --fold")
    subject = read_subject(shape, cluster)
    return subject, Folds(subject, role), role


def pair_of(
    params: dict[str, Any], key: str, least: float, usage: str
) -> tuple[float, float] | None:
    """One number stands for both."""
    text = text_param(params, key)
    if not text:
        return None
    try:
        numbers = [float(part) for part in split_names(text)]
    except ValueError:
        numbers = []
    fits = all(math.isfinite(number) and least <= number <= WIDEST for number in numbers)
    if len(numbers) not in (1, 2) or not fits:
        raise BridgeError(f"Bad --{key} '{text}'.", hint=usage)
    return numbers[0], numbers[-1]


def bends_of(subject: Subject, folds: Folds, joints: list[int]) -> list[Bent]:
    points, triangles = subject.mesh.points, subject.mesh.triangles
    outward = foldwidth.outward(points, triangles)
    found = []
    for fold in folds.read(joints):
        field = foldwidth.field(fold.limb, points, triangles, outward)
        upper, lower = (subject.weights[:, group].sum(axis=1) for group in (fold.upper, fold.lower))
        was = foldwidth.read(field, upper, lower, fold.limb, bool(fold.inside))
        if was is None:
            raise BridgeError(
                f"No skin at '{folds.name(fold.joint)}' is held by its two bones.",
                hint=f"`bmaya skin {subject.name} --bind` makes weights; --fold divides them.",
            )
        found.append(Bent(fold, field, was))
    return found


def refuse_sideless(folds: Folds, bends: list[Bent]) -> None:
    for bend in bends:
        if not bend.fold.inside:
            raise BridgeError(
                f"Nothing tells which way '{folds.name(bend.fold.joint)}' bends, so it has no "
                "inside.",
                hint="Leave --inside out, or name the joints of the body with --role.",
            )


def differs(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    return np.abs(one - other).max(axis=1) > skinweights.CHANGE_TOLERANCE


def places_of(bends: list[Bent]) -> list[str]:
    return list(dict.fromkeys(bend.fold.place for bend in bends if bend.fold.place))


def told_joint(
    subject: Subject, folds: Folds, bend: Bent, sides: tuple[Side, Side] | None = None
) -> dict[str, Any]:
    """`upper` and `lower` are the joints that count as the two bones, `kept` the others that
    hold skin in the passage, like a half joint, and keep it."""
    fold, was = bend.fold, bend.was
    out: dict[str, Any] = {"joint": folds.name(fold.joint)}
    if fold.place:
        out["place"] = fold.place
    out["upper"] = [subject.joints[index] for index in fold.upper]
    out["lower"] = [subject.joints[index] for index in fold.lower]
    held = foldwidth.crossing(bend.field, was.outer, was.inner)
    if held.any():
        means = subject.weights[held].mean(axis=0)
        own = {*fold.upper, *fold.lower}
        kept = [i for i in np.argsort(-means).tolist() if means[i] >= HELD and i not in own]
        if kept:
            out["kept"] = [subject.joints[index] for index in kept[:NAMES_SHOWN]]
    if fold.inside:
        out["inside"] = fold.inside
    out["radius"] = rnd(bend.field.radius * unit_per_cm(), 3)
    present = told_sides(bend, (was.outer, was.inner)) | {"off": rnd(was.off, 2)}
    if sides is None:
        out["now"] = present
    else:
        out["was"] = present
        out["now"] = told_sides(bend, sides)
    return out


def told_sides(bend: Bent, sides: tuple[Side, Side]) -> dict[str, Any]:
    """`set` are the options that make this passage, `reach` where it begins and ends from the
    joint in scene units."""
    outer, inner = sides
    alike = outer == inner
    out: dict[str, Any] = {"set": options(outer, inner)}
    reach = [reached(bend, outer)] if alike else [reached(bend, outer), reached(bend, inner)]
    out["reach"] = reach[0]
    if not alike:
        out["reach_inside"] = reach[1]
    return out


def reached(bend: Bent, side: Side) -> list[float]:
    ends = (side.shift - side.up, side.shift + side.down)
    return [rnd(end * bend.field.radius * unit_per_cm(), 2) for end in ends]


def options(outer: Side, inner: Side) -> str:
    width, inside = numbers(outer.up, outer.down), numbers(inner.up, inner.down)
    shift, shift_inside = numbers(outer.shift), numbers(inner.shift)
    parts = [f"--width {width}"]
    if inside != width:
        parts.append(f"--inside {inside}")
    if (shift, shift_inside) != ("0", "0"):
        # With a space argparse would read a pair that begins below zero as an option.
        both = shift if shift == shift_inside else f"{shift},{shift_inside}"
        parts.append(f"--shift={both}")
    return " ".join(parts)


def numbers(*values: float) -> str:
    return ",".join(f"{round(value, 2) + 0.0:g}" for value in values)


def told_trouble(problem: Problem) -> dict[str, Any]:
    out: dict[str, Any] = {"place": problem.place}
    if problem.spot:
        out["spot"] = problem.spot
    return out | {
        "issue": problem.issue,
        "pose": problem.pose,
        problem.measure: bendreport.shown(problem.measure, problem.value),
        "score": bendreport.shown("score", problem.score),
    }


def notes_of(
    folds: Folds,
    bends: list[Bent],
    sides: dict[int, tuple[Side, Side]],
    full: int,
    most: int,
) -> list[str]:
    notes = []
    rough = [folds.name(bend.fold.joint) for bend in bends if bend.was.off > UNLIKE]
    if rough:
        notes.append(
            f"{few(rough, NAMES_SHOWN)}: the weights before were not of this shape, so `was` is "
            "only near them; `bmaya undo` brings them back exactly"
        )
    past = []
    for bend in bends:
        limb, radius = bend.fold.limb, bend.field.radius
        up, down = foldwidth.lengths(limb, radius)
        if any(s.up - s.shift > up or s.down + s.shift > down for s in sides[bend.fold.joint]):
            past.append(folds.name(bend.fold.joint))
    if past:
        notes.append(f"{few(past, NAMES_SHOWN)}: the passage reaches past the end of a bone")
    if full:
        notes.append(
            f"{full} vertices already have {most} influences or more: they went whole to the bone "
            "that has more of them; --max allows more"
        )
    return notes


def next_step(
    subject: Subject,
    folds: Folds,
    bends: list[Bent],
    sides: dict[int, tuple[Side, Side]],
    result: dict[str, Any],
    troubles: list[Problem],
) -> str:
    undo = "`bmaya undo` takes it back"
    if not result["changed"]:
        return "nothing changed: the skin already passes this way"
    scores = result["poses"]["score"] if "poses" in result else {}
    worst = max(scores, key=lambda place: scores[place]["now"], default="")
    if not worst or scores[worst]["now"] <= 1.0 or not troubles:
        joint = folds.name(bends[0].fold.joint)
        return (
            f"{undo}; look at the bend: bmaya views {subject.name} --style clay --with "
            f"{joint}.rx=90 -o bent.png, or ry, rz: the axis it bends on"
        )
    trouble = next(one for one in troubles if one.place == worst)
    if trouble.issue == "twist":
        return (
            f"{undo}. The worst at {worst} is a twist in {trouble.pose}, which no width mends: "
            "that takes a twist joint along the bone, with skin of its own, like those of "
            f"`bmaya skin {subject.name} --helpers twist`"
        )
    thinner = trouble.measure in ("volume", "bulge")
    by, kind = (NARROWER, "narrower") if thinner else (WIDER, "wider")
    here = [bend for bend in bends if bend.fold.place == worst]
    names = {name for bend in here for name in lower_names(subject, bend)}
    if not names.intersection(trouble.bones):
        return (
            f"{undo}. The worst at {worst} is {trouble.issue} in skin that "
            f"{few(list(trouble.bones), NAMES_SHOWN)} hold, not the bones of this bend: "
            f"`bmaya skin {subject.name} --bend` says where"
        )
    bend = max(here, key=lambda one: pull_of(subject, one, trouble))
    outer, inner = (
        side._replace(up=scaled(side.up, by), down=scaled(side.down, by))
        for side in sides[bend.fold.joint]
    )
    spot = f" on the {trouble.spot} side" if trouble.spot else ""
    grown = scores[worst]["now"] - scores[worst]["was"] > SAME_SCORE
    return (
        f"{undo + ', and it bends worse now' if grown else undo}. The worst at {worst} is "
        f"{trouble.issue}{spot}, which a {kind} passage eases: bmaya skin {subject.name} --fold "
        f"{folds.name(bend.fold.joint)} {options(outer, inner)}"
    )


def lower_names(subject: Subject, bend: Bent) -> list[str]:
    return [subject.joints[index] for index in bend.fold.lower]


def pull_of(subject: Subject, bend: Bent, trouble: Problem) -> float:
    return max(trouble.bones.get(name, 0.0) for name in lower_names(subject, bend))


def scaled(width: float, by: float) -> float:
    return min(max(width * by, LEAST), WIDEST)
