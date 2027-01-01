"""One control taken along every way it can go, out and back, with the worst it did to its limb."""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

import numpy as np

from bmaya_bridge import riglimits
from bmaya_bridge.handlers import _riglimbs
from bmaya_bridge.handlers._common import cm_per_unit, display_name, rnd, unit_per_cm
from bmaya_bridge.handlers._riglimbs import IK, POLE, Control, Finder, Part
from bmaya_bridge.riglimits import Find

AROUND = "around"
"""With its sign: the two ways a pole goes round its limb."""
BENT = 0.6
"""How far from its top, in lengths of the limb, the end of a bent limb is taken."""
BENT_FROM = 0.3
OFF_POLE = 25.0

Way = Callable[[float], dict[str, float]]


class Trouble(NamedTuple):
    """The worst find of one kind on one control. `trail` are the channel values that lead to it
    from where the control stands, `others` the other directions it shows in."""

    control: str
    name: str
    part: Part
    direction: str
    find: Find
    rank: float
    trail: list[dict[str, float]]
    others: list[str]


class Tested(NamedTuple):
    """`aside` are the joints of the skeleton that left their place as they are meant to."""

    name: str
    part: Part
    pull: float
    stretch: float
    troubles: list[Trouble]
    furthest: Trouble | None
    aside: dict[int, float]


def is_turn(direction: str) -> bool:
    return direction[1:] == AROUND or direction[1:].startswith("r")


def measured(size: float, turn: bool = False) -> float | int:
    """Centimeters as a number in the scene unit, to about a tenth of a millimeter; degrees of a
    `turn` as they are."""
    if turn:
        return rnd(size, 2)
    return rnd(size * unit_per_cm(), 4 if cm_per_unit() > 10.0 else 2)


def joint_name(part: Part, index: int, finder: Finder) -> str:
    return display_name(finder.skeleton.paths[part.joints[index]])


def ways_of(control: Control, part: Part, finder: Finder) -> dict[str, tuple[Way, float, int]]:
    """Per direction, how to go there, how far and in how many steps."""
    found: dict[str, tuple[Way, float, int]] = {}
    reach = riglimits.REACH * part.limb.length
    if part.kind == IK:
        for name, way in control.ways().items():
            found[name] = (way, reach, riglimits.STEPS)
        if len(part.runs) == 1:
            found.update(inward(control, part, finder))
    if part.kind == POLE:
        found.update(rounds(control, part, reach))
    if part.turns and part.kind != POLE:
        for name, way in control.spins().items():
            found[name] = (way, riglimits.TURN, riglimits.TURN_STEPS)
    return found


def inward(control: Control, part: Part, finder: Finder) -> dict[str, tuple[Way, float, int]]:
    """The ways that take the end of the limb to a place where it is well bent, one on each side
    of its top. Any rig turns over near its pole, so what leads there is left out."""
    chain = part.limb.chains[0]
    start, end = part.rest.at[chain[0]], part.rest.at[chain[-1]]
    pole = finder.pole_of(part.joints[chain[0]])
    found: dict[str, tuple[Way, float, int]] = {}
    if len(control.places) < 3:
        return found
    for index, axis in enumerate(_riglimbs.AXES):
        for sign, way in (("+", 1.0), ("-", -1.0)):
            goal = start + np.eye(3)[index] * way * BENT * part.limb.length
            size = float(np.linalg.norm(goal - end))
            on_way = [end + (goal - end) * share for share in np.linspace(0.0, 1.0, 13)]
            near = min(float(np.linalg.norm(at - start)) for at in on_way)
            if size < BENT_FROM * part.limb.length or near < BENT_FROM * part.limb.length:
                continue
            if pole:
                line = _riglimbs.place_of(pole) - start
                if min(riglimits.angle(at - start, line) for at in on_way) < OFF_POLE:
                    continue
            unit = (goal - end) / size
            found[f"to {sign}{axis}"] = (
                lambda offset, unit=unit: control.shifted(unit * offset),
                size,
                riglimits.STEPS,
            )
    return found


def rounds(control: Control, part: Part, reach: float) -> dict[str, tuple[Way, float, int]]:
    """The way of a pole round its limb. A pole that cannot go there goes along its channels."""
    chain = part.limb.chains[0]
    start, end = part.rest.at[chain[0]], part.rest.at[chain[-1]]
    at = _riglimbs.place_of(control.path)
    apart = float(np.linalg.norm(end - start))
    if (
        len(control.places) < 3
        or apart < riglimits.FOLDED * part.limb.length
        or riglimits.off_line(at, start, end) < riglimits.LEAST_JUMP * part.limb.length
    ):
        return {name: (way, reach, riglimits.STEPS) for name, way in control.ways().items()}

    def around(degrees: float) -> dict[str, float]:
        return control.shifted(riglimits.circle(at, start, end, degrees) - at)

    return {
        "+" + AROUND: (around, riglimits.ROUND, riglimits.ROUND_STEPS),
        "-" + AROUND: (lambda size: around(-size), riglimits.ROUND, riglimits.ROUND_STEPS),
    }


def test_control(control: Control, part: Part, finder: Finder) -> Tested:
    dags = [finder.skeleton.dags[joint] for joint in part.joints]
    worst: dict[str, Trouble] = {}
    pull = 0.0
    stretch = 1.0
    aside = np.zeros(len(part.joints))
    furthest: Trouble | None = None
    for direction, (way, end, count) in ways_of(control, part, finder).items():
        offsets = allowed(control, way, riglimits.steps(end, count))
        if len(offsets) < 2:
            continue

        def pose_at(offset: float, way: Way = way) -> riglimits.Pose:
            control.set(way(offset))
            return _riglimbs.read_pose(dags)

        trip = riglimits.travel(pose_at, part.limb, offsets, linear=not is_turn(direction))
        pull = max(pull, trip.pull)
        stretch = max(stretch, trip.stretch)
        aside = np.maximum(aside, trip.aside)
        for find in trip.finds:
            trail = [way(offset) for offset in walked(find, offsets)]
            rank = riglimits.rank(find, part.limb)
            others: list[str] = []
            old = worst.get(find.what)
            if old:
                if old.rank >= rank:
                    worst[find.what] = old._replace(others=[*old.others, direction])
                    continue
                others = [*old.others, old.direction]
            worst[find.what] = Trouble(
                control.path, control.name, part, direction, find, rank, trail, others
            )

        gone = float(riglimits.moved(part.rest, trip.end).max())
        if furthest is None or gone > furthest.rank:
            joint = part.limb.chains[0][-1]
            shown = Find("", joint, gone, 0.0, offsets[-1], part.rest, trip.end)
            trail = [way(offset) for offset in offsets]
            furthest = Trouble(control.path, control.name, part, direction, shown, gone, trail, [])
    control.set({})
    troubles = sorted(worst.values(), key=lambda each: -each.rank)
    gone = np.flatnonzero(aside >= riglimits.LEAST_PULL * part.limb.length)
    meant = {part.joints[index]: float(aside[index]) for index in gone}
    return Tested(control.name, part, pull, stretch, troubles, furthest, meant)


def allowed(control: Control, way: Way, offsets: list[float]) -> list[float]:
    """The offsets up to where a limit of the control's channels stops it."""
    kept = []
    for offset in offsets:
        if not control.set(way(offset)):
            break
        kept.append(offset)
    control.set({})
    return kept


def walked(find: Find, offsets: list[float]) -> list[float]:
    """The offsets the control went through to get to the find."""
    if find.returning:
        return [*offsets, *(offset for offset in reversed(offsets) if offset >= find.offset)]
    return [*(offset for offset in offsets if offset < find.offset), find.offset]
