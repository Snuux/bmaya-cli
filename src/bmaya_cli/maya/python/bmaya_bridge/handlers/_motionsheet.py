"""The sheet of `bmaya motion`: a `motionreport.Report` drawn as one picture.

`motionlayout.plan` says where everything goes and `draw` draws it. The time axis and the charts
stay in the plan, so more can be drawn over the sheet in the same places.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from bmaya_bridge import motionlayout, motionreport
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._board import (
    AXIS_LINE,
    CLIP,
    GRID,
    ISSUE,
    ISSUE_WASH,
    MUTED,
    NORMAL,
    OTHERS,
    PILL,
    SMALL,
    TRACK,
    Board,
    issue_spots,
    joined_strips,
)
from bmaya_bridge.handlers._images import INK, PAPER, new_image_path
from bmaya_bridge.handlers._motionsample import (
    Beside,
    contacts_beside,
    draw_band,
    draw_beside,
    draw_fact,
    draw_furthest,
    draw_legend,
    draw_shift,
    draw_stances,
    joint_table,
    legend_words,
    numbers_beside,
)
from bmaya_bridge.handlers._motiontrail import draw_trail
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.handlers.plot import tick_step
from bmaya_bridge.motioncompare import Comparison, JointMatch, cycle_against
from bmaya_bridge.motionlayout import Axis, Plan, Plot, Rect, fixed, round_ticks, text_number, ticks
from bmaya_bridge.motionreport import Contact, Joint, Report

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

HEADING_SIZE = 16
TITLE_SIZE = 27
RULE = (70, 76, 88)
BAR_COLORS = (INK, (140, 146, 158))
NAME_ROOM = 320.0
TICK_ROOM = 24.0
FACT_GAP = " " * 6

Issues = list[tuple[int, dict[str, Any]]]

WORDS = {
    "flip": ("Flip", "turns {turn}° in one frame"),
    "pop": ("Pop", ""),
    "loop_pose": ("Loop seam", "ends {move} {unit} and {turn}° away from its start"),
    "loop_speed": ("Loop speed", "ends at {speed_in} {unit}/s, starts at {speed_out} {unit}/s"),
    "bone_length": ("Bone length", "{min} to {max} {unit}, {why}"),
    "foot_slide": ("Foot slide", "slides {slide} {unit} while planted"),
    "below_ground": ("Below ground", "{depth} {unit} under the ground"),
    "euler_jump": ("Euler jump", "{attr} jumps {delta}° between two keys"),
    "clip_edge": ("Edge without keys", "channels with no key at the clip's {edge}: {attrs}"),
    "subframe_keys": ("Keys between frames", "{count} keys, the first at {first}"),
    "stray_keys": ("Stray keys", "{count} keys outside every clip, the first at {first}"),
}
POP_MOVE = "moves {move} {unit} in one frame, usually {usual}"
POP_TURN = "turns {turn}° in one frame, usually {usual}°"


def write(image: QImage, tag: str = "motion") -> dict[str, Any]:
    """Writes a sheet into a file and says where it is, as a reply does."""
    path = new_image_path(tag)
    if not image.save(path, "PNG"):
        raise BridgeError(f"Could not write the sheet to {path}.")
    return {"path": path, "width": image.width(), "height": image.height()}


def draw(report: Report, plan: Plan, width: int = motionlayout.WIDTH) -> QImage:
    """The sheet `width` pixels wide. The places in the plan are those of a sheet as wide as
    `motionlayout.WIDTH`: to draw more over a wider one, scale the painter the same way."""
    gui = qt_gui()
    scale = width / motionlayout.WIDTH
    # On a 32-bit picture Qt for Windows tints the edges of letters.
    image = gui.QImage(width, round(motionlayout.HEIGHT * scale), gui.QImage.Format_RGB888)
    image.fill(gui.QColor(*PAPER))
    painter = gui.QPainter(image)
    painter.scale(scale, scale)
    try:
        board = Board(painter, motionlayout.namespace(report))
        issues = list(enumerate(report.issues, start=1))
        places = plan.places
        draw_header(board, report)
        draw_timeline(board, report, plan, issues)
        if places.issues:
            draw_issues(board, places.issues, issues, report.unit)
        if plan.compared:
            draw_table(board, places.joints, *joint_table(board, report, plan))
        else:
            draw_joint_table(board, places.joints, plan.joints, report.frames)
        if places.contacts:
            draw_contact_table(board, places.contacts, report, plan.compared)
        for contact, rect in places.trails:
            draw_trail(board, report, contact, rect, issues)
        draw_footer(board, report, plan.compared)
    finally:
        painter.end()
    return image


def draw_header(board: Board, report: Report) -> None:
    scene = os.path.basename(report.scene) or "untitled scene"
    left, right = motionlayout.MARGIN, motionlayout.WIDTH - motionlayout.MARGIN
    facts = [f"frames {frame_range(report.frames[0], report.frames[-1])}"]
    if report.clip:
        facts.insert(0, scene)
    if board.namespace:
        facts.append(f"namespace {board.namespace[:-1]}")
    if report.loop:
        facts.append("loop")
    taken = board.text(right, 43, "   ·   ".join(facts), NORMAL, align="right", room=800)

    title = report.clip or scene
    room = right - left - taken - 200
    x = left + board.text(left, 45, title, TITLE_SIZE, INK, bold=True, room=room) + 20
    count = len(report.issues)
    verdict = f"{count} issue{'' if count == 1 else 's'}" if count else "no issues"
    width = board.width(verdict, NORMAL, True) + 26
    chip = Rect(x, 23, x + width, 49)
    board.fill(chip, ISSUE if count else TRACK, 13)
    board.text(x + width / 2, 41, verdict, NORMAL, INK, bold=True, align="middle")
    board.line((left, 61), (right, 61), RULE, 1.6)


def draw_footer(board: Board, report: Report, compared: Comparison | None) -> None:
    baseline = motionlayout.HEIGHT - 20
    left, right = motionlayout.MARGIN, motionlayout.WIDTH - motionlayout.MARGIN
    marks = ", orange marks its issues" if report.issues else ""
    sample, more = legend_words(report, compared) if compared else ("", "")
    board.text(left, baseline, f"Red is this clip{sample}{marks}.{more}")

    beside = cycle_against(report, compared) if compared and report.cycle else {}
    seconds = (report.frames[-1] - report.frames[0]) / report.fps
    facts: list[tuple[str, list[str]]] = [(f"length {text_number(seconds)} s", [])]
    if report.cycle:
        entry = motionreport.cycle_entry(report.cycle, bool(report.contacts), report.unit)
        cycle = {name: text_number(value) for name, value in entry.items()}
        length = f"cycle {cycle['frames']} frames, {cycle['seconds']} s"
        facts = [(length, ["frames", "seconds"])]
        if "leg" in cycle:
            stride = f"stride {cycle['stride']} {report.unit}, {cycle['stride_to_leg']} of the leg"
            facts.append((stride, ["stride", "stride_to_leg"]))
            facts.append((f"leg {cycle['leg']} {report.unit}", []))
        elif "stride" in cycle:
            facts.append((f"stride {cycle['stride']} {report.unit}", ["stride"]))
    facts.append((f"{text_number(report.fps)} fps", []))
    gap = board.width(FACT_GAP)
    for text, names in reversed(facts):
        right -= draw_fact(board, right, baseline, text, numbers_beside(beside, names)) + gap


def frame_range(first: float, last: float) -> str:
    if first == last:
        return text_number(first)
    if first < 0:
        return f"{text_number(first)} to {text_number(last)}"
    return f"{text_number(first)}–{text_number(last)}"


def draw_timeline(board: Board, report: Report, plan: Plan, issues: Issues) -> None:
    rect = plan.places.timeline
    note = "degrees from the rest pose"
    if len(plan.joints) < len(report.joints):
        note += f", the first {len(plan.joints)} of {len(report.joints)} joints"
    x = plan.angles[0].rect.left
    x += board.text(x, rect.top + 14, "Joint angles", HEADING_SIZE, INK, bold=True) + 10
    right = rect.right
    if plan.compared:
        right = draw_legend(board, report, plan.compared, Rect(x, rect.top, right, rect.top + 14))
    if not plan.compared or board.width(note) <= right - x:
        board.text(x, rect.top + 14, note, room=right - x)

    for lane in plan.lanes:
        draw_lane(board, lane, plan.axis, issues)
    for ruler in plan.rulers:
        draw_ruler(board, ruler, plan.axis)
    matches = plan.compared.joints if plan.compared else [None] * len(plan.joints)
    for joint, plot, match in zip(plan.joints, plan.angles, matches, strict=False):
        own = [(number, issue) for number, issue in issues if issue["node"] == joint.name]
        draw_angle(board, plot, plan.axis, joint, own, match)
    if plan.bars:
        draw_contacts(board, report.contacts, plan, issues)
        if plan.compared:
            draw_stances(board, plan, plan.compared)
    draw_speed(board, plan, issues)
    draw_axis_labels(board, report, plan)


def draw_lane(board: Board, lane: Plot, axis: Axis, issues: Issues) -> None:
    """Every issue on one line over the charts: many are about a node that has no chart."""
    middle = lane.rect.top + 11
    board.text(lane.rect.left - 8, middle + 5, "issues", color=INK, bold=True, align="right")
    board.fill(Rect(lane.rect.left, middle - 3, lane.rect.right, middle + 3), TRACK, 3)
    for left, right in joined_strips(lane, axis, issues):
        board.fill(Rect(left, middle - 3, right, middle + 3), ISSUE, 3)
    for spot in board.settled(issue_spots(lane, axis, issues), lane.rect.left, lane.rect.right):
        board.pill(spot.x, middle, spot.numbers)


def draw_ruler(board: Board, ruler: Plot, axis: Axis) -> None:
    baseline = ruler.rect.top + 13
    board.text(ruler.rect.left - 10, baseline, "frame", align="right")
    for x, text in ruler_marks(ruler, axis):
        board.text(x, baseline, text, align="middle")


def ruler_marks(ruler: Plot, axis: Axis) -> list[tuple[float, str]]:
    """The frames written over a cycle and where."""
    step = tick_step(axis.frames[-1] - axis.frames[0], int(ruler.rect.width))
    marks: list[tuple[float, str]] = []
    for frame in ticks(axis.frames[0], axis.frames[-1], step):
        x = ruler.x(axis.place(frame))
        if all(abs(x - other) > TICK_ROOM for other, _ in marks):
            marks.append((x, text_number(frame)))
    return marks


def axis_marks(plot: Plot, axis: Axis) -> list[tuple[float, str]]:
    """The numbers written under a chart and where."""
    return [
        (plot.x(place), f"{place:.1f}" if axis.cyclic else text_number(place))
        for place in axis_ticks(axis, plot.rect.width)
    ]


def axis_ticks(axis: Axis, width: float) -> list[float]:
    if axis.cyclic:
        return [index / 10.0 for index in range(11)]
    return ticks(axis.low, axis.high, tick_step(axis.high - axis.low, int(width)))


def draw_field(board: Board, plot: Plot, axis: Axis, degrees: str) -> None:
    rect = plot.rect
    for place in axis_ticks(axis, rect.width):
        board.line((plot.x(place), rect.top), (plot.x(place), rect.bottom), GRID)
    least = min(4, max(2, int(rect.height / 45)))
    for value in round_ticks(plot.low, plot.high, least):
        y = plot.y(value)
        board.line((rect.left, y), (rect.right, y), AXIS_LINE if value == 0 else GRID)
        board.text(rect.left - 8, y + 4.5, text_number(value) + degrees, align="right")
    board.line((rect.left, rect.top), (rect.left, rect.bottom), AXIS_LINE)
    board.line((rect.left, rect.bottom), (rect.right, rect.bottom), AXIS_LINE)


def draw_angle(
    board: Board,
    plot: Plot,
    axis: Axis,
    joint: Joint,
    issues: Issues,
    match: JointMatch | None,
) -> None:
    rect = plot.rect
    baseline = rect.top - 6
    half = rect.width / 2.0
    name = board.short(joint.name)
    x = rect.left
    x += board.text(x, baseline, name, 14, INK, bold=True, room=half) + 9
    against = (
        f"relative to {board.short(joint.parent)}" if joint.parent else "relative to the world"
    )
    about = "tilt to the ground" if joint.kind == "ground" else against
    right = draw_shift(board, rect.right, baseline, match) if match else rect.right
    board.text(x, baseline, about, room=right - x)
    wash(board, plot, axis, issues)
    draw_field(board, plot, axis, "°")
    if match:
        draw_band(board, plot, axis, match.angle)
    draw_curve(board, plot, axis, joint.angle, CLIP, 2.2)
    if match:
        draw_furthest(board, plot, axis, match)
    number(board, plot, axis, joint.angle, issues)


def draw_curve(
    board: Board,
    plot: Plot,
    axis: Axis,
    values: list[float],
    color: tuple[int, ...],
    width: float,
) -> None:
    for line in axis.curve(values):
        board.path([(plot.x(place), plot.y(value)) for place, value in line], color, width)


def wash(board: Board, plot: Plot, axis: Axis, issues: Issues) -> None:
    for left, right in joined_strips(plot, axis, issues):
        board.fill(Rect(left, plot.rect.top, right, plot.rect.bottom), ISSUE_WASH)


def number(board: Board, plot: Plot, axis: Axis, values: list[float], issues: Issues) -> None:
    """The numbers of the issues, at the top or at the bottom, whichever the curve is away from."""
    rect = plot.rect
    drawn = [(plot.x(place), plot.y(value)) for line in axis.curve(values) for place, value in line]
    for spot in board.settled(issue_spots(plot, axis, issues), rect.left, rect.right):
        reach = board.pill_width(spot.numbers) / 2.0 + rect.width / len(values)
        near = [y for x, y in drawn if abs(x - spot.x) <= reach]
        above = min(near) - rect.top > rect.bottom - max(near)
        y = rect.top + PILL / 2 + 3 if above else rect.bottom - PILL / 2 - 3
        board.pill(spot.x, y, spot.numbers)


def draw_numbers(board: Board, report: Report, plan: Plan) -> None:
    """The numbers of the issues once more, over what was drawn on the charts after them."""
    issues = list(enumerate(report.issues, start=1))
    fast = motionlayout.fastest(plan.joints)
    for joint, plot in zip(plan.joints, plan.angles, strict=True):
        own = [(at, issue) for at, issue in issues if issue["node"] == joint.name]
        number(board, plot, plan.axis, joint.angle, own)
    number(board, plan.speed, plan.axis, fast.speed, speed_issues(issues, fast))
    for contact, plot in zip(report.contacts, plan.bars, strict=True):
        bar_numbers(board, plot, plan.axis, contact, issues)


def bar_numbers(board: Board, plot: Plot, axis: Axis, contact: Contact, issues: Issues) -> None:
    rect = plot.rect
    own = [(at, issue) for at, issue in issues if on_ground(issue, contact)]
    for spot in board.settled(issue_spots(plot, axis, own), rect.left, rect.right):
        board.pill(spot.x, (rect.top + rect.bottom) / 2.0, spot.numbers)


def draw_contacts(board: Board, contacts: list[Contact], plan: Plan, issues: Issues) -> None:
    by_side = motionlayout.named_by_side(contacts)
    first = plan.bars[0].rect
    top = first.top - (0.0 if by_side else motionlayout.BAR_NAME)
    board.text(first.left, top - 7, "On the ground", 14, INK, bold=True)

    for index, (contact, plot) in enumerate(zip(contacts, plan.bars, strict=True)):
        rect = plot.rect
        if by_side:
            letter = contact.side.upper()
            board.text(rect.left - 8, rect.bottom - 2, letter, 14, INK, align="right")
        else:
            board.text(rect.left, rect.top - 4, board.short(contact.name), room=rect.width)
        board.fill(rect, TRACK)
        for first_frame, last_frame in contact.planted:
            for start, end in plan.axis.pieces(first_frame, last_frame):
                bar = rect._replace(left=plot.x(start), right=plot.x(end))
                board.fill(bar, BAR_COLORS[index % 2])

        own = [(number, issue) for number, issue in issues if on_ground(issue, contact)]
        for left, right in joined_strips(plot, plan.axis, own):
            board.fill(Rect(left, rect.top, right, rect.bottom), ISSUE)
        bar_numbers(board, plot, plan.axis, contact, issues)


def on_ground(issue: dict[str, Any], contact: Contact) -> bool:
    return issue["node"] == contact.name and issue["type"] in ("foot_slide", "below_ground")


def speed_issues(issues: Issues, fast: Joint) -> Issues:
    return [
        (number, issue)
        for number, issue in issues
        if issue["node"] == fast.name and issue["type"] in ("flip", "pop")
    ]


def draw_speed(board: Board, plan: Plan, issues: Issues) -> None:
    plot = plan.speed
    rect = plot.rect
    fast = motionlayout.fastest(plan.joints)
    baseline = rect.top - 6
    x = rect.left
    x += board.text(x, baseline, "Angular speed", 14, INK, bold=True) + 9
    x += board.text(x, baseline, "°/s") + 18
    if len(plan.joints) > 1:
        words = ", the fastest"
        room = rect.right - x - board.width(words) - 140
        board.line((x, baseline - 4), (x + 18, baseline - 4), CLIP, 2.2)
        x += 24
        x += board.text(x, baseline, joint_label(board, fast), room=room)
        x += board.text(x, baseline, words) + 16
        board.line((x, baseline - 4), (x + 18, baseline - 4), OTHERS, 1.6)
        board.text(x + 24, baseline, "the others")

    own = speed_issues(issues, fast)
    wash(board, plot, plan.axis, own)
    draw_field(board, plot, plan.axis, "")
    for joint in plan.joints:
        if joint is not fast:
            draw_curve(board, plot, plan.axis, joint.speed, OTHERS, 1.3)
    match = plan.compared.joints[plan.joints.index(fast)] if plan.compared else None
    if match:
        draw_band(board, plot, plan.axis, match.speed)
    draw_curve(board, plot, plan.axis, fast.speed, CLIP, 2.2)
    number(board, plot, plan.axis, fast.speed, own)


def draw_axis_labels(board: Board, report: Report, plan: Plan) -> None:
    axis = plan.axis
    title = "frame"
    if axis.cyclic:
        title = "phase of the cycle"
        if report.contacts:
            title += f", 0 when {board.short(report.contacts[0].name)} lands"
        strides = round(axis.strides[-1] - axis.strides[0])
        if strides > 1:
            title += f"; {strides} strides over each other"

    for plot in plan.ends:
        rect = plot.rect
        for x, text in axis_marks(plot, axis):
            board.text(x, rect.bottom + 17, text, align="middle")
        board.text(rect.right, rect.bottom + 35, title, align="right", room=rect.width)


def issue_words(issue: dict[str, Any], unit: str) -> tuple[str, str]:
    """What an issue is called on the sheet, and what is wrong in one line."""
    title, words = WORDS[issue["type"]]
    if issue["type"] == "pop":
        words = POP_MOVE if "move" in issue else POP_TURN
    values = {
        key: text_number(value) if isinstance(value, (int, float)) else value
        for key, value in issue.items()
    }
    detail = words.format(unit=unit, **values)
    if "children" in issue:
        below = "1 node" if issue["children"] == 1 else f"{values['children']} nodes"
        detail += f"; {below} below it too"
    return title, detail


def draw_issues(board: Board, rect: Rect, issues: Issues, unit: str) -> None:
    board.text(rect.left, rect.top + 14, "Issues", HEADING_SIZE, INK, bold=True)
    top = rect.top + motionlayout.HEADING
    tall = top + motionlayout.ISSUE_TALL * len(issues) <= rect.bottom + 0.5
    row = motionlayout.ISSUE_TALL if tall else motionlayout.ISSUE_SHORT
    fits = int((rect.bottom - top + 0.5) / row)
    shown = issues if len(issues) <= fits else issues[: fits - 1]
    for index, (number, issue) in enumerate(shown):
        baseline = top + index * row + 17
        title, detail = issue_words(issue, unit)
        spans = motionlayout.issue_spans(issue)
        first, last = spans[0][0], spans[-1][1]
        where = f"frame{'' if first == last else 's'} {frame_range(first, last)}"
        board.pill(rect.left + 14, baseline - 5, [number])
        x = rect.left + 36
        x += board.text(x, baseline, title, NORMAL, INK, bold=True) + 9
        right = rect.right - board.text(rect.right, baseline, where, 14, INK, align="right") - 12
        board.text(x, baseline, board.short(issue["node"]), NORMAL, INK, room=right - x)
        if tall:
            board.text(rect.left + 36, baseline + 18, detail, 14, room=rect.width - 36)
    if len(shown) < len(issues):
        baseline = top + len(shown) * row + 17
        board.text(rect.left + 36, baseline, f"and {len(issues) - len(shown)} more", 14)


def draw_table(
    board: Board,
    rect: Rect,
    heads: list[str],
    widths: list[float],
    rows: list[list[str]],
    beside: list[list[Beside]] | None = None,
) -> None:
    """The first column is a name and takes the room `widths` of the others leave. In a wide
    place the others spread. `beside` has what the samples say to every cell, for under it."""
    height = motionlayout.COMPARED_ROW if beside else motionlayout.TABLE_ROW
    spread = max(1.0, (rect.width - NAME_ROOM) / sum(widths))
    widths = [width * spread for width in widths]
    edges = [rect.right - sum(widths[index + 1 :]) for index in range(len(widths))]
    board.line((rect.left, rect.top), (rect.right, rect.top), RULE, 1.6)
    under = rect.top + motionlayout.TABLE_HEAD - 3
    room = rect.width - sum(widths) - 6
    names = board.cut([row[0] for row in rows], room, NORMAL)
    for index, cells in enumerate([heads, *rows]):
        size = NORMAL if index else SMALL
        color = INK if index else MUTED
        baseline = rect.top + 17
        if index:
            baseline = rect.top + motionlayout.TABLE_HEAD + height * (index - 1) + 17
        name = names[index - 1] if index else cells[0]
        board.text(rect.left, baseline, name, size, color)
        if index and beside:
            draw_beside(board, [rect.left, *edges], baseline, cells, beside[index - 1], room)
            continue
        for edge, cell in zip(edges, cells[1:], strict=True):
            board.text(edge, baseline, cell, size, color, align="right")
    board.line((rect.left, under), (rect.right, under), AXIS_LINE)
    board.line((rect.left, rect.bottom), (rect.right, rect.bottom), RULE, 1.6)


def joint_label(board: Board, joint: Joint) -> str:
    """The name of an angle: a foot has two, against the shin and against the ground."""
    return board.short(joint.name) + (" tilt" if joint.kind == "ground" else "")


def draw_joint_table(board: Board, rect: Rect, joints: list[Joint], frames: list[float]) -> None:
    heads = ["Joint", "min", "max", "range", "peak °/s", "at frame"]
    rows = []
    for joint in joints:
        entry = motionreport.joint_entry(joint, frames)
        rows.append(
            [
                joint_label(board, joint),
                f"{fixed(entry['min'], 1)}°",
                f"{fixed(entry['max'], 1)}°",
                f"{fixed(entry['max'] - entry['min'], 1)}°",
                text_number(entry["peak_speed"]),
                text_number(entry["peak_at"]),
            ]
        )
    draw_table(board, rect, heads, [60.0, 56.0, 56.0, 70.0, 62.0], rows)


def draw_contact_table(
    board: Board, rect: Rect, report: Report, compared: Comparison | None
) -> None:
    heads = ["Contact", "on the ground", "frames", f"slide, {report.unit}"]
    rows = []
    for contact in report.contacts:
        entry = motionreport.contact_entry(contact, report.unit)
        stands = [frame_range(first, last) for first, last in entry["planted"]]
        frames = ", ".join(stands) if len(stands) <= 2 else f"{len(stands)} times"
        slide = fixed(entry["slide"], motionreport.entry_digits(report.unit))
        rows.append([board.short(contact.name), f"{entry['share']:.0%}", frames, slide])
    beside = contacts_beside(compared) if compared else None
    draw_table(board, rect, heads, [96.0, 118.0, 76.0], rows, beside)
