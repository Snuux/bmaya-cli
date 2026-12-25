"""The lines from the angle charts of `bmaya motion` to the joints on the character: which chart
stands where, so that no line crosses another. Pure Python: no maya and no Qt import. Places are
pixels of the sheet, y down.

A line leaves its chart level, under its label, bends where every other line bends and goes
straight to its joint.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from itertools import combinations
from typing import NamedTuple

Point = tuple[float, float]

CLEAR = 12.0
"""A line closer than this to a joint that is not its own reads as if it led there."""
SAME = 2.0
CROSSING = 1e6
TOUCHING = 100.0
MOVED = 1.0
MIDDLE = 0.5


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


def best_order(slots: Sequence[Slot], goals: Sequence[Goal], bend: float) -> list[int]:
    """The goals from the top chart down in the order that keeps their lines apart, as near as
    can be to the order they come in. Every joint is right of the bend."""
    lines = [[leader(slot, goal, bend, bend) for slot in slots] for goal in goals]
    known: dict[tuple[int, int, int, int], float] = {}

    def cost(order: list[int]) -> float:
        total = 0.0
        for (upper, one), (lower, other) in combinations(enumerate(order), 2):
            key = (upper, one, lower, other)
            if key not in known:
                known[key] = conflict(lines[one][upper], lines[other][lower])
            total += known[key] + (MOVED if one > other else 0.0)
        return total

    def total_length(order: list[int]) -> float:
        return sum(apart(*lines[goal][place][1:]) for place, goal in enumerate(order))

    given = list(range(len(goals)))
    shortest = lowered(given, total_length)
    order = min((lowered(start, cost) for start in (given, shortest)), key=cost)
    if goals != level(goals) and tangled([lines[goal][at] for at, goal in enumerate(order)]):
        return best_order(slots, level(goals), bend)
    return order


def leaders(slots: Sequence[Slot], goals: Sequence[Goal], left: float, bend: float) -> list[Leader]:
    """The line of each goal from the chart it stands beside: from the height of its value, or
    from the middle of the chart when lines from the values would cross."""
    found = [leader(slot, goal, left, bend) for slot, goal in zip(slots, goals, strict=True)]
    if goals != level(goals) and tangled(found):
        return leaders(slots, level(goals), left, bend)
    return found


def level(goals: Sequence[Goal]) -> list[Goal]:
    """The goals with every line leaving the middle of its chart. From places that do not depend
    on the goal the shortest lines never cross."""
    return [goal._replace(share=MIDDLE) for goal in goals]


def tangled(lines: list[Leader]) -> bool:
    return any(crossing(one, other) for one, other in combinations(lines, 2))


def lowered(order: list[int], cost: Callable[[list[int]], float]) -> list[int]:
    """The order after exchanging two charts for as long as that lowers the cost."""
    while True:
        best = min(exchanges(order), key=cost, default=order)
        if cost(best) >= cost(order):
            return order
        order = best


def exchanges(order: list[int]) -> list[list[int]]:
    """Every order with two charts exchanged."""
    found = []
    for one, other in combinations(range(len(order)), 2):
        changed = list(order)
        changed[one], changed[other] = order[other], order[one]
        found.append(changed)
    return found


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
