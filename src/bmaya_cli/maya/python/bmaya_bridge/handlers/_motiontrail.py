"""The leg of a contact drawn as a stick at even times, on the sheet of `bmaya motion`."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

from bmaya_bridge.handlers._board import (
    AXIS_LINE,
    CLIP,
    ISSUE,
    OTHERS,
    PILL,
    Board,
    Point,
    Spot,
)
from bmaya_bridge.handlers._images import INK
from bmaya_bridge.motionlayout import Rect, issue_spans, text_number, trail_area
from bmaya_bridge.motionreport import Contact, Leg, Report

STICK_GAP = 22.0
FEWEST_STICKS = 8
KEY = 40.0
"""Room for the line before a name in the legend, with the gap to the next one."""
WIDEST_NAME = 130.0
LEAST_NAME = 40.0
LEAST_LEG = 150.0
SHRINK = 0.85
"""A trail so long that its leg would be lower than both `LEAST_LEG` pixels and this share of
the room is cut to a part of the clip."""


class Scale(NamedTuple):
    left: float
    zero: float
    size: float

    def at(self, point: Point) -> Point:
        return self.left + point[0] * self.size, self.zero - point[1] * self.size


def draw_trail(
    board: Board,
    report: Report,
    contact: Contact,
    rect: Rect,
    issues: list[tuple[int, dict[str, Any]]],
) -> None:
    leg = contact.leg
    assert leg is not None
    own = [(number, issue) for number, issue in issues if issue["node"] in leg.names]
    ground = contact_node(contact, leg)
    area = trail_area(rect)
    first, last = shown_part(report, leg, area, own)
    points = leg.points[first : last + 1]
    frames = report.frames[first : last + 1]
    scale = fitted(points, area)
    wide = span([point[0] for nodes in points for point in nodes]) * scale.size
    every = stick_step(len(points), max(FEWEST_STICKS, int(wide / STICK_GAP)))

    draw_title(board, report, contact, rect, every, (first, last))
    board.line((rect.left, area.bottom), (rect.right, area.bottom), AXIS_LINE, 1.5)
    marks = [
        mark
        for number, issue in own
        for mark in wash_issue(board, scale, frames, points, leg, number, issue)
    ]
    for index in range(0, len(points), every):
        down = any(start <= frames[index] <= end for start, end in contact.planted)
        stick = [scale.at(point) for point in points[index]]
        board.path(stick, (*CLIP, 215 if down else 85), 1.6 if down else 1.3)
    if ground != 1:
        board.path([scale.at(nodes[1]) for nodes in points], OTHERS, 2.2)
    board.path([scale.at(nodes[ground]) for nodes in points], INK, 2.2)

    for node in range(len(leg.names)):
        spots = [spot for at, spot, _ in marks if at == node]
        heights = [y for at, _, y in marks if at == node]
        for spot in board.settled(spots, rect.left, rect.right):
            y = min(heights) - PILL
            board.pill(spot.x, max(y, area.top - PILL), spot.numbers)


def contact_node(contact: Contact, leg: Leg) -> int:
    return leg.names.index(contact.name) if contact.name in leg.names else len(leg.names) - 1


def stick_step(count: int, sticks: int) -> int:
    """Every which sample gets a stick, so that the last one has a stick too when it can."""
    wanted = math.ceil(count / sticks)
    near = (wanted, max(1, wanted - 1), wanted + 1)
    return next((step for step in near if (count - 1) % step == 0), wanted)


def shown_part(
    report: Report, leg: Leg, area: Rect, issues: list[tuple[int, dict[str, Any]]]
) -> tuple[int, int]:
    """The first and the last sample to draw: one stride of a cycle, and of a long way no more
    than keeps the leg readable, around its first issue."""
    start, end = 0, len(leg.points) - 1
    at_frame = issue_spans(issues[0][1])[0][0] if issues else report.frames[0]
    first = min(end, sum(1 for frame in report.frames if frame < at_frame))
    if report.cycle:
        stride = round(report.cycle.frames / (report.frames[1] - report.frames[0]))
        start = min(first, end - 1) // stride * stride
        end = min(end, start + stride)
    most = area.width * leg.length / min(LEAST_LEG, SHRINK * area.height)

    last = first
    low, far = reach(leg.points[first])
    grown = True
    while grown:
        grown = False
        for index in (last + 1, first - 1):
            if not start <= index <= end:
                continue
            near, away = reach(leg.points[index])
            if max(far, away) - min(low, near) > most:
                continue
            low, far = min(low, near), max(far, away)
            first, last = min(first, index), max(last, index)
            grown = True
    return first, last


def reach(points: list[Point]) -> tuple[float, float]:
    along = [point[0] for point in points]
    return min(along), max(along)


def span(values: list[float]) -> float:
    return max(values) - min(values)


def fitted(points: list[list[Point]], area: Rect) -> Scale:
    along = [point[0] for nodes in points for point in nodes]
    up = [point[1] for nodes in points for point in nodes]
    size = 1.0 / max(span(along) / area.width, span(up) / area.height)
    left = area.left + (area.width - span(along) * size) / 2.0 - min(along) * size
    return Scale(left, area.bottom + min(up) * size, size)


def draw_title(
    board: Board,
    report: Report,
    contact: Contact,
    rect: Rect,
    every: int,
    part: tuple[int, int],
) -> None:
    baseline = rect.top + 16
    frames = report.frames
    x = rect.left + board.text(rect.left, baseline, "Leg trail", 16, INK, bold=True) + 10
    step = text_number(every * (frames[1] - frames[0]))
    often = "every frame" if step == "1" else f"every {step} frames"
    if part[1] - part[0] < len(frames) - 1:
        often += f" of {text_number(frames[part[0]])}–{text_number(frames[part[1]])}"

    leg = contact.leg
    assert leg is not None
    ground = contact_node(contact, leg)
    keys = [(leg.names[ground], INK)]
    if ground != 1:
        keys.insert(0, (leg.names[1], OTHERS))
    right = rect.right
    room = (right - x - board.width(often) - KEY * len(keys)) / len(keys)
    if room < LEAST_NAME:
        board.text(x, baseline, board.short(contact.name), room=right - x)
        return
    names = board.cut([board.short(name) for name, _ in keys], min(room, WIDEST_NAME))
    for name, (_, color) in zip(reversed(names), reversed(keys), strict=True):
        right -= board.text(right, baseline, name, align="right")
        board.line((right - 24, baseline - 4), (right - 7, baseline - 4), color, 2.2)
        right -= KEY
    full = f"{often}, dark while planted"
    board.text(x, baseline, full if board.width(full) <= right - x else often)


def wash_issue(
    board: Board,
    scale: Scale,
    frames: list[float],
    points: list[list[Point]],
    leg: Leg,
    number: int,
    issue: dict[str, Any],
) -> list[tuple[int, Spot, float]]:
    """Marks where the node of an issue goes while it lasts. Returns the node, the place of the
    number and the height of the place."""
    node = leg.names.index(issue["node"])
    marks = []
    for start, end in issue_spans(issue):
        way = [
            scale.at(nodes[node])
            for at, nodes in zip(frames, points, strict=True)
            if start <= at <= end
        ]
        if not way:
            continue
        if len(way) > 1:
            board.path(way, (*ISSUE, 150), 11.0)
        else:
            board.dot(way[0], 6.5, (*ISSUE, 150))
        middle = way[len(way) // 2]
        marks.append((node, Spot(middle[0], [number]), min(y for _, y in way)))
    return marks[-1:]
