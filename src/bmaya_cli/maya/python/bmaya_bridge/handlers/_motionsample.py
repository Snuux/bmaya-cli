"""The samples of `bmaya motion --against` on its sheet: blue under the red of the clip, their
numbers under its numbers. The numbers are those of the reply, from `motioncompare`."""

from __future__ import annotations

from typing import Any, NamedTuple

from bmaya_bridge.handlers._board import CLIP, SAMPLE, SAMPLE_WASH, SMALL, Board
from bmaya_bridge.handlers._images import INK
from bmaya_bridge.motioncompare import (
    Band,
    Comparison,
    JointMatch,
    bare,
    contact_against,
    departures,
    joint_against,
    sample_entry,
)
from bmaya_bridge.motionlayout import Axis, Plan, Plot, Rect, fixed, text_number
from bmaya_bridge.motionreport import Report, joint_entry

LINE = 2.0
STANCE = 4.0
KEY = 24.0
"""The line before a name in the legend, with the gap after it."""
KEY_GAP = 18.0
WIDEST_NAME = 260.0
LEAST_MARK = 6.0
UNDER = 15.0
"""From a number in a table down to that of the samples."""


class Beside(NamedTuple):
    """What the samples say to a cell of a table; `out` when the clip is out of their range."""

    text: str = ""
    out: bool = False


def draw_band(board: Board, plot: Plot, axis: Axis, samples: Band) -> None:
    """The range of several samples with their middle, or the line of the only one."""
    count = len(samples.middle)
    axis = axis._replace(frames=axis.frames[:count], strides=axis.strides[:count])

    def lines(values: list[float]) -> list[list[tuple[float, float]]]:
        return [
            [(plot.x(place), plot.y(value)) for place, value in line] for line in axis.curve(values)
        ]

    if samples.low != samples.high:
        board.painter.setPen(board.core.Qt.NoPen)
        board.painter.setBrush(board.gui.QColor(*SAMPLE_WASH))
        for under, over in zip(lines(samples.low), lines(samples.high), strict=True):
            edge = [board.core.QPointF(*point) for point in [*under, *reversed(over)]]
            board.painter.drawPolygon(board.gui.QPolygonF(edge))
        board.painter.setBrush(board.core.Qt.NoBrush)
    for line in lines(samples.middle):
        board.path(line, SAMPLE, LINE)


def draw_furthest(board: Board, plot: Plot, axis: Axis, match: JointMatch) -> None:
    """A line from the clip to the samples where the two are furthest apart."""
    values, samples = match.joint.angle, match.angle
    off = departures(values, samples)
    worst = max(range(len(off)), key=lambda index: abs(off[index]))
    x = plot.x(axis.place(axis.frames[worst]))
    start, end = plot.y(values[worst]), plot.y(values[worst] - off[worst])
    if abs(end - start) >= LEAST_MARK:
        board.line((x, start), (x, end), INK, 1.4)
        board.dot((x, start), 2.6, INK)
        board.dot((x, end), 2.6, INK)


def draw_shift(board: Board, right: float, baseline: float, match: JointMatch) -> float:
    """Says over a chart how far its samples were moved. Returns where the room left ends."""
    shifts = [shift for shift in match.shifts if shift is not None]
    moved = ranged([min(shifts), max(shifts)], 1, "°") if shifts else ""
    if moved in ("", "0.0°"):
        return right
    several = len(match.shifts) > 1
    who = f"{len(shifts)} of {len(match.shifts)}" if several else "blue"
    text = f"{who} moved {moved}"
    return right - board.text(right, baseline, text, color=SAMPLE, align="right") - 12


def draw_stances(board: Board, plan: Plan, compared: Comparison) -> None:
    """When the samples stand, as a thin line under the bar of each contact."""
    for match, plot in zip(compared.contacts, plan.bars, strict=True):
        for first, last in match.planted if match else []:
            for start, end in plan.axis.pieces(first, last):
                top = plot.rect.bottom + 1.0
                board.fill(Rect(plot.x(start), top, plot.x(end), top + STANCE), SAMPLE)


def draw_legend(board: Board, report: Report, compared: Comparison, room: Rect) -> float:
    """The colors named at the right end of a heading. Returns where the room left ends."""
    each = min((room.width - 2 * (KEY + KEY_GAP)) / 2.0, WIDEST_NAME)
    several = len(compared.names) > 1
    names = ", ".join(compared.names)
    if several:
        count = f"{len(compared.names)} samples"
        names = f"{count}: {names}"
        if board.width(names) > each:
            names = count
    right = room.right
    for name, color in ((names, SAMPLE), (report.clip or "this clip", CLIP)):
        right -= board.text(right, room.bottom, name, color=INK, align="right", room=each)
        key = Rect(right - KEY, room.bottom - 9, right - 6, room.bottom)
        if color == SAMPLE and several:
            board.fill(key, SAMPLE_WASH)
        middle = (key.top + key.bottom) / 2.0
        board.line((key.left, middle), (key.right, middle), color, 2.2)
        right -= KEY + KEY_GAP
    return right


def legend_words(report: Report, compared: Comparison) -> tuple[str, str]:
    """What the foot of the sheet says of the colors, and the sentences after it."""
    alone = len(compared.names) == 1
    who = compared.names[0] if alone else f"the range of {len(compared.names)} samples"
    more = " A red number is out of the range under it."
    if alone:
        more = " A red number differs from the blue one under it."
        end = sample_entry(compared.aligned[0], report).get("to")
        if end is not None:
            more += f" {who} lasts to frame {text_number(end)}."
    moved = [aligned.sample.name for aligned in compared.aligned if not aligned.same_skeleton]
    if moved:
        those = moved[0] if len(moved) == 1 else f"{len(moved)} of them"
        more += f" Another skeleton: {those}, moved to the same mean."
    return f", blue is {who}", more


def ranged(value: float | list[float], digits: int, unit: str = "") -> str:
    """A number of one sample, or the lowest and the highest of several."""

    def written(number: float) -> str:
        return fixed(number, digits) if digits else text_number(number)

    if not isinstance(value, list):
        return written(value) + unit
    low, high = (written(number) for number in value)
    if low == high:
        return low + unit
    return f"{low}{' to ' if '−' in low + high else '–'}{high}{unit}"


def joint_table(
    board: Board, report: Report, plan: Plan
) -> tuple[list[str], list[float], list[list[str]], list[list[Beside]]]:
    """Heads, widths, rows and what goes under them, for `draw_table`."""
    compared = plan.compared
    assert compared
    alone = len(compared.names) == 1
    heads = ["Joint", "min", "max", "peak °/s", "off by", "at frame"]
    rows = []
    under = []
    for joint, match in zip(plan.joints, compared.joints, strict=False):
        own = joint_entry(joint, report.frames)
        name = board.short(joint.name) + (" tilt" if joint.kind == "ground" else "")
        cells = [name, f"{fixed(own['min'], 1)}°", f"{fixed(own['max'], 1)}°"]
        cells.append(text_number(own["peak_speed"]))
        if match is None:
            rows.append([*cells, "", ""])
            under.append([Beside("no pair"), *[Beside()] * 5])
            continue
        entry = joint_against(match, report.frames, alone)
        sign = "+" if entry["off"] > 0 else ""
        at = text_number(entry["at"]) if "at" in entry else ""
        rows.append([*cells, f"{sign}{fixed(entry['off'], 1)}°", at])
        pair = match.names[0] if alone and bare(match.names[0]) != bare(joint.name) else ""
        numbers = [
            numbers_beside(entry, [key], digits, unit)
            for key, digits, unit in (("min", 1, "°"), ("max", 1, "°"), ("peak_speed", 0, ""))
        ]
        under.append([Beside(pair), *numbers, Beside(), Beside()])
    return heads, [92.0, 88.0, 86.0, 64.0, 62.0], rows, under


def contacts_beside(compared: Comparison) -> list[list[Beside]]:
    alone = len(compared.names) == 1
    under = []
    for match in compared.contacts:
        if match is None:
            under.append([Beside("no pair"), *[Beside()] * 3])
            continue
        entry = contact_against(match, alone)
        share = entry["sample"]["share"]
        percent = [100.0 * value for value in share] if isinstance(share, list) else 100.0 * share
        stands = [
            f"{text_number(first)}–{text_number(last)}"
            for first, last in entry["sample"]["planted"]
        ]
        under.append(
            [
                Beside(),
                Beside(ranged(percent, 0, "%"), "share" in entry.get("outside", [])),
                Beside(", ".join(stands) if len(stands) <= 2 else f"{len(stands)} times"),
                numbers_beside(entry, ["slide"], match.lengths),
            ]
        )
    return under


def numbers_beside(
    entry: dict[str, Any], names: list[str], digits: int = 0, unit: str = ""
) -> Beside:
    """The samples' numbers of an entry of the reply by their names."""
    known = [name for name in names if name in entry.get("sample", {})]
    text = ", ".join(ranged(entry["sample"][name], digits, unit) for name in known)
    return Beside(text, any(name in entry.get("outside", []) for name in known))


def draw_beside(
    board: Board,
    edges: list[float],
    baseline: float,
    cells: list[str],
    under: list[Beside],
    room: float,
) -> None:
    """The numbers of a row, red and bold where they are out of the range written under them."""
    for index, (edge, cell, (text, out)) in enumerate(zip(edges, cells, under, strict=True)):
        align = "right" if index else "left"
        if index:
            board.text(edge, baseline, cell, 15, CLIP if out else INK, bold=out, align=align)
        width = 0.0 if index else room
        board.text(edge, baseline + UNDER, text, SMALL, SAMPLE, align=align, room=width)


def draw_fact(board: Board, right: float, baseline: float, text: str, beside: Beside) -> float:
    """A fact at the foot of the sheet with the samples' numbers after it. Returns its width."""
    width = 0.0
    if beside.text:
        width = board.text(right, baseline, f"({beside.text})", color=SAMPLE, align="right") + 6
    color = CLIP if beside.out else INK
    return width + board.text(
        right - width, baseline, text, color=color, bold=beside.out, align="right"
    )
