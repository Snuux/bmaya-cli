from __future__ import annotations

from itertools import combinations

import pytest
from bmaya_bridge import bendlayout
from bmaya_bridge.motionlayout import HEIGHT, MARGIN, WIDTH, Rect

ELEVEN = 11
"""Places a body with fingers and toes has in the table."""


def overlap(one: Rect, other: Rect) -> bool:
    across = min(one.right, other.right) - max(one.left, other.left)
    down = min(one.bottom, other.bottom) - max(one.top, other.top)
    return across > 0.01 and down > 0.01


def apart(rects: list[Rect]) -> None:
    for one, other in combinations(rects, 2):
        assert not overlap(one, other), (one, other)


def inside(rect: Rect, whole: Rect) -> bool:
    left, top = rect.left >= whole.left - 0.01, rect.top >= whole.top - 0.01
    return left and top and rect.right <= whole.right + 0.01 and rect.bottom <= whole.bottom + 0.01


@pytest.mark.parametrize("shots", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("troubles", [0, 1, 40])
@pytest.mark.parametrize("changes", [None, (0, 0), (0, 3), (31, 22)])
def test_nothing_on_the_sheet_covers_anything_else(
    shots: int, troubles: int, changes: tuple[int, int] | None
) -> None:
    found = bendlayout.places(shots, troubles, ELEVEN, changes)
    cards = [rect for card in found.cards for rect in card]
    more = [found.more] if found.more else []
    alone = [found.heading, found.legend, found.figures, *cards, *found.rows, *more]
    alone += [found.table, *found.changes]
    page = Rect(MARGIN, 0.0, WIDTH - MARGIN, HEIGHT)
    apart(alone)
    assert all(inside(rect, page) for rect in alone)
    assert all(rect.width > 0 and rect.height > 0 for rect in alone)
    text = bendlayout.CARD_LINE * bendlayout.CARD_LINES
    assert all(card.text.height >= text for card in found.cards)
    assert len(found.cards) == shots and len(found.changes) == (2 if changes else 0)
    assert bool(found.rows) == bool(troubles)
    assert len(found.rows) == troubles or found.more


@pytest.mark.parametrize(
    "sizes",
    [[(60.0, 180.0)], [(180.0, 180.0)] * 4, [(70.0, 215.0), (200.0, 90.0), (60.0, 180.0)]],
)
def test_bodies_stand_on_one_floor_in_one_scale(sizes: list[tuple[float, float]]) -> None:
    area = bendlayout.places(4, 20, ELEVEN, None).figures
    per_cm, found = bendlayout.figure_row(sizes, area)
    apart([rect for place in found for rect in place])
    assert len({place.body.bottom for place in found}) == 1
    for (width, high), place in zip(sizes, found, strict=True):
        assert inside(place.body, area) and inside(place.caption, area)
        assert place.body.width == pytest.approx(per_cm * width)
        assert place.body.height == pytest.approx(per_cm * high)


@pytest.mark.parametrize(
    "heights", [[0.5], [0.5, 0.5, 0.5, 0.5], [0.0, 0.01, 0.99, 1.0], [0.9, 0.1, 0.5, 0.3]]
)
def test_names_of_bones_stay_in_the_picture_and_off_each_other(heights: list[float]) -> None:
    picture = bendlayout.cards(4, 600.0)[2].picture
    widths = [bendlayout.PLATE_MOST, 60.0, 90.0, 120.0][: len(heights)]
    goals = [(picture.left + 40.0, picture.top + share * picture.height) for share in heights]
    found = bendlayout.plates(picture, widths, goals)
    apart(found)
    assert all(inside(plate, picture) for plate in found)
    assert [plate.width for plate in found] == pytest.approx(widths)
    # Their bones are one above another, so names in another order would cross their lines.
    order = sorted(range(len(goals)), key=lambda index: goals[index][1])
    tops = [found[index].top for index in order]
    assert len(set(heights)) < len(heights) or tops == sorted(tops)
    assert bendlayout.focus(picture, max(widths)).right < min(plate.left for plate in found)


def test_the_table_holds_its_rows_and_columns() -> None:
    table = bendlayout.places(4, 9, ELEVEN, (5, 5)).table
    assert inside(bendlayout.table_row(table, ELEVEN - 1), table)
    columns = bendlayout.columns(table, 6)
    assert columns[0][0] == table.left + bendlayout.PLACE_ROOM
    assert columns[-1][1] == pytest.approx(table.right)


@pytest.mark.parametrize(
    ("names", "ends"),
    [
        (["rig:Def_arm_l_JNT", "rig:Def_leg_r_JNT"], ("rig:Def_", "_JNT")),
        (["thumb1_l", "thumb2_l", "hips"], ("", "")),
        (["arm_l", "arm_r"], ("arm_", "")),
        (["upperarm_r", "lowerarm_r"], ("", "_r")),
        (["a_b", "a_b_c"], ("a_", "")),
        (["hips"], ("", "")),
        ([], ("", "")),
    ],
)
def test_what_all_names_share_is_left_out(names: list[str], ends: tuple[str, str]) -> None:
    first, last = bendlayout.shared_ends(names)
    assert (first, last) == ends
    assert all(len(name) > len(first) + len(last) for name in names)
