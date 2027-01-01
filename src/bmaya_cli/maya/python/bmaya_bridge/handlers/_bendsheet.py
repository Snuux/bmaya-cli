"""The sheet of `bmaya skin --bend -o`: the body in the poses that hurt its skin most, a close-up of
each trouble there with the bones that pull it, all troubles in words and the table by place.

`_bendstage` draws the pictures, this module the rest. Every number comes rounded from
`bendreport`, as the reply has it.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from bmaya_bridge import bendlayout, bendreport, bodyposes, motionlayout
from bmaya_bridge.bendlayout import Places
from bmaya_bridge.bendreport import Report
from bmaya_bridge.handlers import _bendstage
from bmaya_bridge.handlers._bend import Measured
from bmaya_bridge.handlers._bendpicture import HEAT, heat_color
from bmaya_bridge.handlers._bendstage import (
    TEXT_SIZE,
    TITLES,
    Row,
    draw_score,
    washed,
    where,
    words,
)
from bmaya_bridge.handlers._board import (
    AXIS_LINE,
    ISSUE,
    MUTED,
    NORMAL,
    SAMPLE,
    SMALL,
    TRACK,
    Board,
)
from bmaya_bridge.handlers._images import INK, PAPER
from bmaya_bridge.handlers._motionsheet import HEADING_SIZE, RULE, TITLE_SIZE
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.jointmotion import unescaped
from bmaya_bridge.motionlayout import HEIGHT, MARGIN, WIDTH, Rect, fixed, number_text

if TYPE_CHECKING:
    from PySide6.QtGui import QImage, QPainter

HEADS = {
    "score": "worst, ×",
    "volume": "volume, %",
    "bulge": "bulge, %",
    "crease": "crease, °",
    "stretch": "stretch, ×",
    "twist": "twist, ×",
}
FEWEST_LISTED = 4
"""So many troubles are in the list even when they are no worse than usual."""
STEPS = (1.0, 2.0, 3.0, 4.0)


class BoneBoard(Board):
    """A board that writes the names of bones without what all of them share."""

    def __init__(self, painter: QPainter, report: Report) -> None:
        super().__init__(painter, "")
        self.ends = bendlayout.shared_ends([joint.name for joint in report.joints])

    def short(self, name: str) -> str:
        first, last = self.ends
        return super().short(name[len(first) : len(name) - len(last)])


def draw(
    measured: Measured,
    rows: list[Row],
    table: list[Row],
    changes: dict[str, Any] | None,
    old: Report | None,
    against: str,
    poses: list[str],
    width: int,
) -> tuple[QImage, list[int], list[Row]]:
    """The sheet, the numbers of the troubles that have a close-up, and which place in which pose
    each close-up shows. `rows` are those of `bendreport.problem_rows`, `table` those of
    `place_rows` and `changes` what `compare` gives; `old` is the report compared with, from the
    file `against`. `poses` are those the caller asked to see."""
    gui = qt_gui()
    scale = width / WIDTH
    # On a 32-bit picture Qt for Windows tints the edges of letters.
    image = gui.QImage(width, round(HEIGHT * scale), gui.QImage.Format_RGB888)
    image.fill(gui.QColor(*PAPER))
    counts = (len(changes["worse"]), len(changes["better"])) if changes else None
    deepest = not poses and not bendreport.to_mend(rows)
    if deepest:
        known = {cell.pose for cell in measured.cells}
        poses = [pose for pose in bodyposes.DEEPEST if pose in known][: bendlayout.MAX_SHOTS]
    drawn = _bendstage.looked_at(measured, rows, poses, old)
    bad = sum(row["score"] > 1.0 for row in rows)
    listed = max(bad, min(len(rows), FEWEST_LISTED))
    places = bendlayout.places(len(drawn.shots), listed, len(table), counts)
    in_shots = [[drawn.rows[index] for index in shot.rows] for shot in drawn.shots]
    pictured = sorted(row["n"] for own in in_shots for row in own if "n" in row)
    firsts = [own[0] for own in in_shots]
    told = [{key: row[key] for key in ("pose", "place", "score")} for row in firsts]

    painter = gui.QPainter(image)
    painter.scale(scale, scale)
    try:
        board = BoneBoard(painter, measured.report)
        draw_header(board, measured.report, rows, old, against)
        count, whole = len(drawn.figures), len(measured.report.poses)
        note = f"the {count} of {whole} that hurt this skin most"
        if deepest:
            note = f"the {count} deepest of {whole}: this skin holds, see it at its hardest"
        elif poses:
            note = f"{count} of {whole}, by name"
        draw_heading(board, places, note)
        _bendstage.draw_stage(board, places, drawn, scale)
        draw_troubles(board, places, rows, pictured)
        draw_table(board, places.table, measured.report, table)
        if changes:
            draw_changes(board, places.changes, changes, against)
        cut = [
            row.get("n", row["pose"])
            for row, close in zip(firsts, drawn.closes, strict=True)
            if close.cut
        ]
        draw_footer(board, against, cut)
    finally:
        painter.end()
    return image, pictured, told


def draw_header(
    board: Board, report: Report, rows: list[Row], old: Report | None, against: str
) -> None:
    left, right = MARGIN, WIDTH - MARGIN
    scene = os.path.basename(report.scene) or "untitled scene"
    facts = [scene, report.skin, f"{report.verts} vertices"]
    taken = board.text(right, 43, "   ·   ".join(facts), NORMAL, align="right", room=900)

    count = bendreport.to_mend(rows)
    limit = f"over {bendreport.HOLDS:g}× usual"
    listed = sum(row["score"] > 1.0 for row in rows)
    verdict = f"{listed} trouble{'' if listed == 1 else 's'}, {count} of them {limit}"
    if count == listed:
        verdict = f"{count} trouble{'' if count == 1 else 's'} {limit}"
    if not count:
        verdict = f"holds: nothing {limit}"
    width = board.width(verdict, NORMAL, True) + 26
    before = before_text(old, os.path.basename(against)) if old else ""
    told = board.width(before, NORMAL)
    room = right - left - taken - width - told - 80
    x = left + board.text(left, 45, report.mesh, TITLE_SIZE, INK, bold=True, room=room) + 20
    board.fill(Rect(x, 23, x + width, 49), ISSUE if count else TRACK, 13)
    board.text(x + width / 2, 41, verdict, NORMAL, INK, bold=True, align="middle")
    board.text(x + width + 14, 41, before, NORMAL, SAMPLE)
    board.line((left, 61), (right, 61), RULE, 1.6)


def before_text(old: Report, name: str) -> str:
    rows = bendreport.problem_rows(old)
    count = bendreport.to_mend(rows)
    worst = fixed(rows[0]["score"], bendreport.DIGITS["score"]) if rows else "0"
    return f"{count} over {bendreport.HOLDS:g}× in {name}, the worst {worst}×"


def draw_heading(board: Board, places: Places, note: str) -> None:
    heading, legend = places.heading, places.legend
    x = heading.left
    x += board.text(x, heading.top + 14, "Extreme poses", HEADING_SIZE, INK, bold=True) + 10
    board.text(x, heading.top + 14, note, room=heading.right - x)

    title = "times worse than usual"
    x = legend.left + board.width(title) + 12
    board.text(legend.left, heading.top + 14, title)
    low, high = HEAT[0][0], HEAT[-1][0]
    bar = Rect(x, heading.top + 1, legend.right, heading.top + 9)
    gradient = board.gui.QLinearGradient(bar.left, 0.0, bar.right, 0.0)
    for score, _ in HEAT:
        color = [int(part) for part in heat_color(score).tolist()]
        gradient.setColorAt((score - low) / (high - low), board.gui.QColor(*color))
    shape = board.core.QRectF(bar.left, bar.top, bar.width, bar.height)
    board.painter.fillRect(shape, gradient)
    for step in STEPS:
        at = bar.left + (step - low) / (high - low) * bar.width
        board.line((at, bar.bottom), (at, bar.bottom + 3), MUTED)
        board.text(at, bar.bottom + 15, f"{step:.0f}×", align="middle")


def draw_troubles(board: Board, places: Places, rows: list[Row], pictured: list[int]) -> None:
    rect = places.troubles
    x = rect.left
    x += board.text(x, rect.top + 14, "Troubles", HEADING_SIZE, INK, bold=True) + 10
    board.text(x, rect.top + 14, "each in its worst pose, with the bones that pull it")
    for row, place in zip(rows, places.rows, strict=False):
        left, right = place.left + 36, place.right
        baseline = place.top + 17
        color = ISSUE if row["n"] in pictured else TRACK
        board.pill(place.left + 14, baseline - 5, [row["n"]], color)
        x = left + board.text(left, baseline, TITLES[row["issue"]], NORMAL, INK, bold=True) + 9
        end = right - draw_score(board, right, baseline, row["score"]) - 12
        also = f" and {row['also']}" if "also" in row else ""
        board.text(x, baseline, where(row) + also, NORMAL, INK, room=end - x)

        baseline += 18
        pose = bodyposes.with_degrees(row["pose"])
        end = right - board.text(right, baseline, pose, TEXT_SIZE, INK, align="right") - 12
        board.text(left, baseline, words(row), TEXT_SIZE, room=end - left)
        draw_bone_names(board, left, right, baseline + 17, row["bones"])
    if places.more:
        left_out = sum(row["score"] > 1.0 for row in rows[len(places.rows) :])
        text = f"and {left_out} more worse than usual"
        board.text(rect.left + 36, places.more.top + 16, text, TEXT_SIZE)


def draw_bone_names(
    board: Board, left: float, right: float, baseline: float, bones: dict[str, float]
) -> None:
    """Each name cut to its part of the line, never its share."""
    if not bones:
        return
    room = (right - left) / len(bones)
    shares = [f"{share:.0%}" for share in bones.values()]
    taken = max(board.width(share, SMALL, True) for share in shares) + 18.0
    names = [board.short(name) for name in bones]
    x = left
    for name, share in zip(board.cut(names, room - taken), shares, strict=True):
        x += board.text(x, baseline, name) + 4.0
        x += board.text(x, baseline, share, SMALL, INK, bold=True) + 12.0


def draw_table(board: Board, rect: Rect, report: Report, table: list[Row]) -> None:
    """A number that is worse than usual stands on its color; in blue what it was."""
    worst = bendreport.worst_at(report)
    columns = bendlayout.columns(rect, len(HEADS))
    board.line((rect.left, rect.top), (rect.right, rect.top), RULE, 1.6)
    board.text(rect.left, rect.top + 17, "Place")
    for (_, right), head in zip(columns, HEADS.values(), strict=True):
        board.text(right - 5, rect.top + 17, head, align="right")

    for index, row in enumerate(table):
        place = bendlayout.table_row(rect, index)
        baseline = place.top + 17
        room = bendlayout.PLACE_ROOM - 8
        board.text(place.left, baseline, row["place"], NORMAL, INK, room=room)
        for (left, right), name in zip(columns, HEADS, strict=True):
            if name not in row:
                board.text(right - 5, baseline, "–", NORMAL, align="right")
                continue
            score = row["score"] if name == "score" else worst[row["place"]][name][1]
            color = INK
            if round(score, bendreport.DIGITS["score"]) > 1.0:
                under, color = washed(score)
                board.fill(Rect(left + 2, place.top + 1, right, place.bottom - 1), under, 3)
            digits = bendreport.DIGITS[name]
            text = fixed(row[name], digits)
            taken = board.text(right - 5, baseline, text, NORMAL, color, align="right")
            before = row.get("was", {}).get(name)
            if before is not None:
                edge = right - 5 - taken - 5
                shade = SAMPLE if color == INK else (*color, 200)
                board.text(edge, baseline, fixed(before, digits), color=shade, align="right")
    under = rect.top + motionlayout.TABLE_HEAD - 3
    board.line((rect.left, under), (rect.right, under), AXIS_LINE)
    board.line((rect.left, rect.bottom), (rect.right, rect.bottom), RULE, 1.6)


def draw_changes(board: Board, places: list[Rect], changes: dict[str, Any], against: str) -> None:
    for rect, name in zip(places, ("worse", "better"), strict=True):
        rows = changes[name]
        x = rect.left
        title, note = changes_words(name, len(rows), changes["within_usual"][name])
        x += board.text(x, rect.top + 14, title, HEADING_SIZE, INK, bold=True) + 10
        board.text(x, rect.top + 14, note)
        shown = rows[: bendlayout.CHANGES_SHOWN]
        for index, row in enumerate(shown):
            baseline = rect.top + motionlayout.HEADING + bendlayout.CHANGE_ROW * index + 14
            also = f" and {row['also']}" if "also" in row else ""
            board.text(rect.left, baseline, row["place"] + also, TEXT_SIZE, INK, room=170)
            board.text(rect.left + 180, baseline, row["measure"], TEXT_SIZE)
            digits = bendreport.DIGITS[row["measure"]]
            x = rect.left + 288
            board.text(x, baseline, fixed(row["was"], digits), TEXT_SIZE, SAMPLE, align="right")
            now = f"→  {fixed(row['now'], digits)}"
            board.text(x + 8, baseline, now, TEXT_SIZE, INK, bold=True)
            board.text(rect.right, baseline, row["pose"], TEXT_SIZE, align="right", room=130)


def changes_words(way: str, count: int, within: int) -> tuple[str, str]:
    """The heading over the troubles that got worse or better, and what is said beside it."""
    shown = min(count, bendlayout.CHANGES_SHOWN)
    told = [f"the first {shown} of {count}"] if shown < count else []
    if within:
        told.append(f"and {within} within usual")
    title = "Got worse than usual" if way == "worse" else "Troubles that got better"
    if not count:
        title = "Nothing got worse than usual" if way == "worse" else "No trouble got better"
    return title, ", ".join(told)


def draw_footer(board: BoneBoard, against: str, cut: list[int | str]) -> None:
    baseline = HEIGHT - 20
    text = (
        "Usual is what the skins of three bodies made by hand come to. "
        "The advice is about the bones with dark names."
    )
    if against:
        text += f" Blue is {os.path.basename(against)}."
    if cut:
        numbers = [name for name in cut if isinstance(name, int)]
        names = [name for name in cut if isinstance(name, str)]
        told = ", ".join([number_text(numbers)] * bool(numbers) + names)
        text += f" In {told} the limb in front is cut away."
    shared = [unescaped(end) for end in board.ends if end]
    if shared:
        text += f" Bones are named without {' and '.join(shared)}."
    board.text(MARGIN, baseline, text, room=WIDTH - 2 * MARGIN)
