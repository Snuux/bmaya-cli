"""Where everything goes on the sheet of `bmaya skin --bend`: the bodies in their poses, under them
a close-up of each trouble with the names of the bones that pull it, beside them all troubles in
words, the table by place and what changed. Pure Python: no maya and no Qt import. Places on the
sheet are pixels from its top left corner.
"""

from __future__ import annotations

import os
from typing import NamedTuple

from bmaya_bridge import motionleaders
from bmaya_bridge.motionlayout import (
    BODY_BOTTOM,
    BODY_TOP,
    GAP,
    HEADING,
    MARGIN,
    SIDE,
    TABLE_HEAD,
    TABLE_ROW,
    WIDTH,
    Rect,
)
from bmaya_bridge.motionleaders import Goal, Point, Slot

STAGE = Rect(MARGIN, BODY_TOP, SIDE - 40.0, BODY_BOTTOM)
MAX_SHOTS = 4
FEWEST_COLUMNS = 3
"""One or two close-ups are no wider than three would be."""
LEGEND = 372.0

CARD_GAP = 16.0
CARD_HEAD = 34.0
CARD_PICTURE = 300.0
CARD_LINE = 20.0
CARD_LINES = 2
CARDS = CARD_HEAD + CARD_PICTURE + CARD_LINE * CARD_LINES + 6.0

FIGURE_GAP = 40.0
CAPTION = 36.0

PLATE = 22.0
PLATE_GAP = 5.0
PLATE_EDGE = 8.0
PLATE_MOST = 150.0
"""The widest plate: longer names of bones are cut."""
AIR = 14.0

TROUBLE_ROW = 60.0
MORE_ROW = 22.0
CHANGE_ROW = 20.0
CHANGES_SHOWN = 4
PLACE_ROOM = 92.0


SEPARATORS = "_: ."


class Card(NamedTuple):
    head: Rect
    picture: Rect
    text: Rect


class Places(NamedTuple):
    """`more` is the line that counts the troubles left out; `changes` are the lists of what got
    worse and what got better."""

    heading: Rect
    legend: Rect
    figures: Rect
    cards: list[Card]
    troubles: Rect
    rows: list[Rect]
    more: Rect | None
    table: Rect
    changes: list[Rect]


class FigurePlace(NamedTuple):
    body: Rect
    caption: Rect


def shared_ends(names: list[str]) -> tuple[str, str]:
    """How all names begin and end, as whole words with their separator: a namespace, a prefix, a
    suffix. They tell nothing on the sheet and take the room of what does."""
    if len(names) < 2:
        return "", ""
    first = os.path.commonprefix(names)
    while first and first[-1] not in SEPARATORS:
        first = first[:-1]
    rest = [name[len(first) :][::-1] for name in names]
    last = os.path.commonprefix(rest)
    while last and last[-1] not in SEPARATORS:
        last = last[:-1]
    return first, last[::-1]


def places(shots: int, troubles: int, rows: int, changes: tuple[int, int] | None) -> Places:
    """`rows` are those of the table, `changes` how much got worse and how much better."""
    top = STAGE.bottom - CARDS
    heading = Rect(STAGE.left, STAGE.top, STAGE.right - LEGEND - GAP, STAGE.top + HEADING)
    right, bottom = WIDTH - MARGIN, BODY_BOTTOM

    lists: list[Rect] = []
    for count in reversed(changes or ()):
        high = HEADING + CHANGE_ROW * min(count, CHANGES_SHOWN)
        lists.insert(0, Rect(SIDE, bottom - high, right, bottom))
        bottom -= high + GAP / 2.0
    if lists:
        bottom -= GAP / 2.0

    table = Rect(SIDE, bottom - TABLE_HEAD - TABLE_ROW * rows, right, bottom)
    told = Rect(SIDE, STAGE.top, right, table.top - GAP)
    first = told.top + HEADING
    fits = int((told.bottom - first + 0.5) / TROUBLE_ROW)
    more = None
    if troubles > fits:
        fits = int((told.bottom - first - MORE_ROW + 0.5) / TROUBLE_ROW)
        line = first + fits * TROUBLE_ROW
        more = Rect(SIDE, line, right, line + MORE_ROW)
    shown = [
        Rect(SIDE, first + index * TROUBLE_ROW, right, first + (index + 1) * TROUBLE_ROW)
        for index in range(min(troubles, fits))
    ]
    return Places(
        heading,
        Rect(STAGE.right - LEGEND, STAGE.top, STAGE.right, heading.bottom),
        Rect(STAGE.left, heading.bottom, STAGE.right, top),
        cards(shots, top),
        told,
        shown,
        more,
        table,
        lists,
    )


def cards(count: int, top: float) -> list[Card]:
    columns = max(count, FEWEST_COLUMNS)
    width = (STAGE.width - CARD_GAP * (columns - 1)) / columns
    start = STAGE.left + (columns - count) * (width + CARD_GAP) / 2.0
    found = []
    for index in range(count):
        left = start + index * (width + CARD_GAP)
        whole = Rect(left, top, left + width, STAGE.bottom)
        picture = whole._replace(top=top + CARD_HEAD, bottom=top + CARD_HEAD + CARD_PICTURE)
        found.append(
            Card(whole._replace(bottom=picture.top), picture, whole._replace(top=picture.bottom))
        )
    return found


def figure_row(sizes: list[tuple[float, float]], area: Rect) -> tuple[float, list[FigurePlace]]:
    """The bodies on one floor in one scale: pixels to a cm, and where each goes. `sizes` are
    their widths and heights in cm."""
    if not sizes:
        return 1.0, []
    floor = area.bottom - CAPTION
    total = sum(width for width, _ in sizes)
    scale = min(
        (area.width - FIGURE_GAP * len(sizes)) / total,
        (floor - area.top) / max(high for _, high in sizes),
    )
    spare = (area.width - scale * total) / len(sizes)
    found = []
    left = area.left
    for width, high in sizes:
        right = left + scale * width + spare
        body = Rect(left + spare / 2.0, floor - scale * high, right - spare / 2.0, floor)
        found.append(FigurePlace(body, Rect(left, floor, right, area.bottom)))
        left = right
    return scale, found


def focus(picture: Rect, plate: float) -> Rect:
    """What the names of the bones, the widest of them `plate`, leave free of a close-up."""
    taken = plate + PLATE_EDGE + AIR if plate else 0.0
    return picture._replace(right=picture.right - taken)


def plates(picture: Rect, widths: list[float], goals: list[Point]) -> list[Rect]:
    """The names of the bones down the right side of a close-up, each about as high as its bone,
    in the order in which their lines cross least."""
    right = picture.right - PLATE_EDGE
    step = PLATE + PLATE_GAP
    top, bottom = picture.top + PLATE_EDGE, picture.bottom - PLATE_EDGE
    tops: list[float] = []
    for index, y in enumerate(sorted(y for _, y in goals)):
        least = tops[-1] + step if tops else top
        most = bottom - PLATE - step * (len(goals) - 1 - index)
        tops.append(min(max(y - PLATE / 2.0, least), most))

    slots = [Slot(y, y + PLATE) for y in tops]
    # The order is found for joints right of their names, and here they are left of them.
    mirrored = [Goal(0.5, (-x, y)) for x, y in goals]
    order = motionleaders.best_order(slots, [mirrored], max(widths, default=0.0) - right)
    return [
        Rect(right - widths[goal], tops[order.index(goal)], right, tops[order.index(goal)] + PLATE)
        for goal in range(len(goals))
    ]


def columns(table: Rect, count: int) -> list[tuple[float, float]]:
    """The left and right edges of the columns with numbers."""
    step = (table.width - PLACE_ROOM) / count
    left = table.left + PLACE_ROOM
    return [(left + index * step, left + (index + 1) * step) for index in range(count)]


def table_row(table: Rect, index: int) -> Rect:
    top = table.top + TABLE_HEAD + index * TABLE_ROW
    return Rect(table.left, top, table.right, top + TABLE_ROW)
