"""`bmaya skin MESH --fix ZONE --bones JOINTS`: new weights for a bad part of a skin.

The caller says which joints may pull the zone; its weights then go on from the skin round it.
The math is in `bmaya_bridge.skinning`, which needs scipy; nothing here imports it before
`_scipy.load`, so the bridge starts and works in a Maya without scipy.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import maya.api.OpenMaya as om
import numpy as np

from bmaya_bridge import bendreport, skinweights, undoable
from bmaya_bridge.bendreport import Report
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _keep, _scipy
from bmaya_bridge.handlers._common import (
    cm_per_unit,
    dag_path,
    few,
    int_param,
    number_text,
    rnd,
    text_param,
    undo_off,
    unit_per_cm,
)
from bmaya_bridge.handlers._fixzone import (
    HOLDS,
    LEAST_TOLD,
    Asked,
    Asking,
    Subject,
    component_of,
    measured,
    read_subject,
    ring,
    selected_verts,
)
from bmaya_bridge.handlers._skin import BUDGET, run_undoable, skin_fn
from bmaya_bridge.handlers.skin import MOST_BUDGET, skinned_mesh
from bmaya_bridge.skinmemory import Step

POSES_SHOWN = 3
WIDEST = 1e6
STRANGERS_SHOWN = 5
NARROWER = 0.8
MOSTLY = 0.5
# The hand-made skins of three bodies change up to 0.8 of the weight along one edge, but next
# to an armpit or a groin that was fixed in full less than this.
STEEP = 0.7
# A place that came out worse with less than this at the border was fixed too wide in all but
# one of the tries on those bodies; with more, always too narrow.
EVEN = 0.5


def fix_skin(params: dict[str, Any]) -> dict[str, Any]:
    limit = int_param(params, "limit", POSES_SHOWN, 1, 1000)
    role = text_param(params, "role")
    grow = growth(params)
    shape, cluster = skinned_mesh(text_param(params, "name"))
    _scipy.load(("skinning.fill", "skinning.zone"), "bmaya skin --fix")

    subject = read_subject(shape, cluster)
    kept = _keep.read(cluster, shape)
    selected = selected_verts(shape)
    with undo_off():
        before = measured(subject, role)
    asking = Asking(subject, before, selected)
    first = asking.read(
        text_param(params, "zone"), grow, text_param(params, "pin"), text_param(params, "bones")
    )
    parts = asking.with_twin(first, text_param(params, "mirror"))
    asked = np.logical_or.reduce([part.zone for part in parts])
    pinned = int(sum(part.pinned.sum() for part in parts))
    if text_param(params, "free"):
        kept = _keep.freed(kept, asked & _keep.zone_of(asking, text_param(params, "free")))
    _keep.refuse_all_held(kept, asked, "--fix")
    parts = [part for part in (without(part, kept.held) for part in parts) if part.zone.any()]
    zone = np.logical_or.reduce([part.zone for part in parts])
    after, notes = filled(subject, parts, int_param(params, "max", 0, 1, MOST_BUDGET))
    write(subject, np.flatnonzero(zone), after)
    step = _keep.spelled(Step.of("fix_skin", params), selected)
    by_hand = _keep.changed(kept, zone, after, step, asked)
    with undo_off():
        now = measured(subject, role) if before else None

    result = told_zone(subject, parts, zone, pinned, after, before)
    if by_hand:
        result["by_hand"] = by_hand
    result["border"] = told_border(subject, parts, zone, after)
    if before and now:
        result["poses"] = told_poses(before.report, now.report, result["zone"]["places"], limit)
    else:
        notes.append(
            "the poses were not compared: no limb, neck or spine was recognised in the skeleton"
        )
    if notes:
        result["notes"] = notes
    more = limb_radius(before, first) / 2.0 if before else grow
    both = asking.both_sides(text_param(params, "zone"))
    result["next"] = next_step(subject, result, grow, more, both)
    return result


def without(part: Asked, held: np.ndarray) -> Asked:
    """The artist's own vertices are pinned: the zone goes on from them as from the skin round."""
    return part._replace(zone=part.zone & ~held, pinned=part.pinned | (part.zone & held))


def growth(params: dict[str, Any]) -> float:
    grow = number_text(params, "grow") or 0.0
    if not 0.0 <= grow < WIDEST:
        raise BridgeError(
            f"--grow {grow} is not a distance.",
            hint="It widens the zone along the surface, in scene units: --grow 6.",
        )
    return grow * cm_per_unit()


def budget(subject: Subject, parts: list[Asked]) -> int:
    """As many influences as the skin round the zone has: with fewer a step would show there."""
    beside = np.logical_or.reduce([ring(subject, part.zone) for part in parts])
    used = (subject.weights[beside] > skinweights.NO_WEIGHT).sum(axis=1)
    return max([BUDGET, *used.tolist()])


def filled(subject: Subject, parts: list[Asked], given: int) -> tuple[np.ndarray, list[str]]:
    from bmaya_bridge.skinning.fill import fill, tidied

    most = given or budget(subject, parts)
    weights = subject.weights
    notes = []
    for part in parts:
        gaps = subject.gaps(np.ones(len(weights), bool), part.bones)
        found = fill(subject.mesh, weights, part.zone, np.array(part.bones), gaps)
        weights = found.weights
        weights[part.zone] = tidied(weights[part.zone], most)
        for index in found.by_distance.tolist():
            bone = part.bones[index]
            notes.append(by_distance(subject.joints[bone], weights[part.zone, bone].mean()))
        if len(found.loose):
            notes.append(
                f"{len(found.loose)} vertices stand apart from the skin that these joints hold "
                "round the zone: they took the weights of the nearest skin that they do hold"
            )
    return weights, list(dict.fromkeys(notes))


def by_distance(joint: str, share: float) -> str:
    if share < LEAST_TOLD:
        return (
            f"{joint} got nothing: no vertex round the zone has weight of it, and the zone is "
            "far from it"
        )
    return (
        f"{joint} has no weight round the zone, so it came in by distance, most where the skin "
        f"is nearest to it: {share:.2f} on average"
    )


def write(subject: Subject, verts: np.ndarray, weights: np.ndarray) -> None:
    """Touches these vertices alone; one step of undo gives them back every digit they had."""

    def put(rows: np.ndarray) -> Callable[[], None]:
        values = om.MDoubleArray(rows[verts].ravel().tolist())

        def run() -> None:
            columns = om.MIntArray(list(range(len(subject.joints))))
            skin_fn(subject.cluster).setWeights(
                dag_path(subject.shape), component_of(verts), columns, values, False
            )

        return run

    run_undoable(undoable.Step(do=put(weights), undo=put(subject.weights)))


def told_zone(
    subject: Subject,
    parts: list[Asked],
    zone: np.ndarray,
    pinned: int,
    after: np.ndarray,
    before: _bend.Measured | None,
) -> dict[str, Any]:
    places = {}
    for place, verts in before.skin.places.items() if before else ():
        inside = int(zone[verts].sum())
        if inside:
            places[place] = inside

    allowed = {bone for part in parts for bone in part.bones}
    was, now = (rows[zone].mean(axis=0) for rows in (subject.weights, after))
    bones = {
        subject.joints[bone]: {"was": rnd(was[bone], 2), "now": rnd(now[bone], 2)}
        for bone in np.argsort(-np.maximum(was, now), kind="stable").tolist()
        if bone in allowed or was[bone] >= LEAST_TOLD
    }
    changed = np.abs(after - subject.weights).max(axis=1) > skinweights.CHANGE_TOLERANCE
    return {
        "name": subject.name,
        "skin": subject.cluster,
        "zone": {
            "verts": int(zone.sum()),
            "pinned": pinned,
            "places": dict(sorted(places.items(), key=lambda item: -item[1])),
        },
        "changed": int(changed.sum()),
        "most_per_vertex": int((after[zone] > 0.0).sum(axis=1).max()),
        "bones": bones,
    }


def told_border(
    subject: Subject, parts: list[Asked], zone: np.ndarray, after: np.ndarray
) -> dict[str, Any]:
    """How steeply the weights change across the border, before and after, and just outside;
    `others` are the joints not asked for that hold the skin there, `others_hold` the most that
    they have of one vertex. Skin of the other arm or leg is no neighbour that the zone should
    pass into: how much changes there is told apart, in `other_side`."""
    from bmaya_bridge.skinning.fill import steps

    a, b = subject.a, subject.b
    beside = np.logical_or.reduce([ring(subject, part.zone) for part in parts])
    asked = {bone for part in parts for bone in part.bones}
    twins = [i for i, _ in enumerate(subject.joints) if i not in asked and subject.twin(i) in asked]
    foreign = ~zone & (after[:, twins].sum(axis=1) >= MOSTLY)
    own = ~foreign[a] & ~foreign[b]
    crossing = zone[a] != zone[b]
    outside = ~zone[a] & ~zone[b] & (beside[a] | beside[b])
    told: dict[str, Any] = {}
    for key, rows, picked in (
        ("was", subject.weights, crossing & own),
        ("now", after, crossing & own),
        ("outside", after, outside & own),
    ):
        found = steps(rows, a[picked], b[picked])
        told[key] = rnd(found.max(), 2) if len(found) else 0
    past = np.logical_or.reduce([part.across for part in parts])
    over = past[a] | past[b]
    round_it = (crossing | outside) & own
    near, far = (
        steps(after, a[edges], b[edges]).max(initial=0.0)
        for edges in (round_it & ~over, round_it & over)
    )
    if far > STEEP and far >= near:
        told["goes_over"] = True
    if (crossing & ~own).any():
        there = crossing & ~own
        told["other_side"] = rnd(steps(after, a[there], b[there]).max(), 2)

    others: dict[str, float] = {}
    hold = 0.0
    for part in parts:
        known = [*part.bones, *twins]
        rows = np.delete(after[ring(subject, part.zone)], known, axis=1)
        names = np.delete(np.array(subject.joints), known).tolist()
        hold = max(hold, float(rows.sum(axis=1).max(initial=0.0)))
        for name, most in zip(names, rows.max(axis=0, initial=0.0).tolist(), strict=True):
            if most >= HOLDS:
                others[name] = max(others.get(name, 0.0), rnd(most, 2))
    if others:
        told["others"] = dict(sorted(others.items(), key=lambda item: -item[1]))
        told["others_hold"] = rnd(hold, 2)
    return told


def told_poses(old: Report, new: Report, places: dict[str, int], limit: int) -> dict[str, Any]:
    changes = _bend.changes_told(bendreport.compare(old, new), limit)
    was, now = bendreport.place_scores(old), bendreport.place_scores(new)
    return {
        "verdict": bendreport.verdict(old, new),
        "score": {
            place: {
                "was": bendreport.shown("score", was[place]),
                "now": bendreport.shown("score", now[place]),
            }
            for place in places
        },
        "better": changes["better"],
        "worse": changes["worse"],
    }


def limb_radius(before: _bend.Measured, asked: Asked) -> float:
    """That of the place which has most of the zone."""
    held = {place: asked.zone[verts].sum() for place, verts in before.skin.places.items()}
    return before.skin.radius[max(held, key=lambda place: held[place])]


def next_step(subject: Subject, result: dict[str, Any], grow: float, more: float, both: str) -> str:
    """`more` is how much wider a zone that is too small gets, `both` is the zone together with
    its image on the other side."""
    border = result["border"]
    jump = max(border["now"], border["outside"])
    wider, narrower = (
        f"--grow {round(width * unit_per_cm(), 1)}" for width in (grow + more, grow * NARROWER)
    )
    undo = "`bmaya undo` takes the fix back"
    done = f"{undo}; `bmaya skin {subject.name} --bend` shows what is worst now."
    scores = result["poses"]["score"] if "poses" in result else {}
    spoiled = [place for place, score in scores.items() if score["now"] > max(score["was"], 1.0)]
    most_of_it = next(iter(scores.values()), None)
    if most_of_it and most_of_it["now"] <= 1.0 and not spoiled:
        return done
    if border["now"] > STEEP and border.get("others_hold", 0.0) > STEEP / 2:
        names = few(list(border["others"]), STRANGERS_SHOWN)
        return (
            f"{undo}: joints that are not in --bones hold skin right next to the zone, so a step "
            f"stays there. Add those that belong: {names}."
        )
    if "goes_over" in border:
        return (
            f"{undo}: the weights still jump where the other side of the body begins, and --grow "
            f"does not go over to it. Fix both at once: --fix {both}, with the joints of both."
        )
    if jump > STEEP:
        return (
            f"{undo}: the weights still jump at the edge of the zone, so the trouble goes on "
            f"past it. Fix it again with {wider}."
        )
    if spoiled:
        worse = f"{undo}: {spoiled[0]} bends worse than before"
        if jump > EVEN:
            return f"{worse}, so the zone may leave out some of the trouble. Try {wider}."
        likely = f"{narrower}, then " if grow else ""
        return f"{worse}, though the weights pass evenly. Try {likely}{wider}, or other --bones."
    return done
