"""The lines from the angle charts of `bmaya motion` to the joints on the character: which chart
stands where, so that no line crosses another. Pure Python: no maya and no Qt import. Places are
pixels of the sheet, y down.

A line leaves its chart level, under its label, bends where every other line bends and goes
straight to its joint.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import NamedTuple

Point = tuple[float, float]

CLEAR = 12.0
"""A line closer than this to a joint that is not its own reads as if it led there."""
SAME = 2.0
CROSSING = 1e6
TOUCHING = 100.0
MOVED = 1.0


class Slot(NamedTuple):
    """The place of one chart, top to bottom of its field."""

    top: float
    bottom: float


class Goal(NamedTuple):
    """Where a line goes and from where in its chart: `share` 0 is the bottom, 1 the top."""

    share: float
    joint: Point


class Leader(NamedTuple):
    start: Point
    bend: Point
    joint: Point


def leader(slot: Slot, goal: Goal, left: float, bend: float) -> Leader:
    y = slot.bottom - goal.share * (slot.bottom - slot.top)
    return Leader((left, y), (bend, y), goal.joint)


def best_order(slots: Sequence[Slot], frames: Sequence[Sequence[Goal]], bend: float) -> list[int]:
    """The goals from the top chart down in the one order that best keeps their lines apart over
    all the frames, as near as can be to the order they come in. Every joint is right of the
    bend. In a film some lines may still cross while the feet change places."""
    lines = [
        [[leader(slot, goal, bend, bend) for slot in slots] for goal in goals] for goals in frames
    ]
    known: dict[tuple[int, int, int, int], float] = {}

    def pair(upper: int, one: int, lower: int, other: int) -> float:
        key = (upper, one, lower, other)
        if key not in known:
            met = [conflict(each[one][upper], each[other][lower]) for each in lines]
            known[key] = sum(met) / len(met) + (MOVED if one > other else 0.0)
        return known[key]

    best: list[int] = []
    least = math.inf

    def fill(order: list[int], cost: float) -> None:
        """Tries every order that begins so, unless it is already worse than the best."""
        nonlocal best, least
        if cost >= least:
            return
        if len(order) == len(slots):
            best, least = order, cost
            return
        lower = len(order)
        left = [goal for goal in range(len(slots)) if goal not in order]
        added = [sum(pair(at, one, lower, goal) for at, one in enumerate(order)) for goal in left]
        for more, goal in sorted(zip(added, left, strict=True)):
            fill([*order, goal], cost + more)

    fill([], 0.0)
    return best


def leaders(slots: Sequence[Slot], goals: Sequence[Goal], left: float, bend: float) -> list[Leader]:
    """The line of each goal from the chart it stands beside, from the height of its value."""
    return [leader(slot, goal, left, bend) for slot, goal in zip(slots, goals, strict=True)]


def conflict(one: Leader, other: Leader) -> float:
    return CROSSING * crossing(one, other) + TOUCHING * (
        touching(one, other) + touching(other, one)
    )


def crossing(one: Leader, other: Leader) -> bool:
    """Whether two lines meet anywhere but at a joint they share."""
    if apart(one.joint, other.joint) <= SAME:
        return False
    return parted(one, other) and parted(other, one)


def parted(line: Leader, other: Leader) -> bool:
    """Whether the ends of the slanted part of a line lie on both sides of another line."""
    ends = [side(other.bend, other.joint, point) for point in (line.bend, line.joint)]
    return ends[0] * ends[1] <= 0.0


def touching(line: Leader, other: Leader) -> float:
    """How near a line runs by the joint of another one on the way to its own: 1 is through the
    middle of it, 0 is clear of it."""
    if apart(line.joint, other.joint) <= CLEAR:
        return 0.0
    return max(0.0, 1.0 - distance(other.joint, line.bend, line.joint) / CLEAR)


def side(start: Point, end: Point, point: Point) -> float:
    return (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])


def apart(one: Point, other: Point) -> float:
    return ((one[0] - other[0]) ** 2 + (one[1] - other[1]) ** 2) ** 0.5


def distance(point: Point, start: Point, end: Point) -> float:
    """From a point to a line between two others."""
    along = (end[0] - start[0], end[1] - start[1])
    share = ((point[0] - start[0]) * along[0] + (point[1] - start[1]) * along[1]) / (
        along[0] ** 2 + along[1] ** 2
    )
    share = min(max(share, 0.0), 1.0)
    return apart(point, (start[0] + share * along[0], start[1] + share * along[1]))
