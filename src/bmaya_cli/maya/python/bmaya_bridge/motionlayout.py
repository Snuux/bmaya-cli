"""Where everything goes on the sheet of `bmaya motion`: the time axis, the panels, the numbers of
the issues. Pure Python: no maya and no Qt import. Places on the sheet are pixels from its top left
corner.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from typing import Any, NamedTuple

from bmaya_bridge.motioncompare import Comparison
from bmaya_bridge.motionreport import Contact, Joint, Report

WIDTH = 1920
HEIGHT = 1080
MARGIN = 28.0
BODY_TOP = 78.0
BODY_BOTTOM = 1026.0
GAP = 14.0
COLUMN_GAP = 52.0

TICK_LABELS = 46.0
"""Room left of a chart for the numbers of its vertical axis."""
HEADING = 26.0
CHART_TITLE = 20.0
CHART_GAP = 9.0
LANE = 24.0
RULER = 22.0
AXIS_LABELS = 38.0
BAR = 14.0
BAR_GAP = 6.0
BAR_NAME = 17.0
SPEED_SHARE = 1.35
"""The height of the speed chart against that of an angle chart."""
MAX_CHARTS = 8
ONE_COLUMN = 3
"""More angle charts than this take two columns where the timeline is wide."""
TWO_COLUMNS_FROM = 1000.0

STAGED_TIMELINE = 540.0
SPLIT_TIMELINE = 930.0
SIDE = 1392.0
SIDE_FILL = 0.6
"""A side column emptier than this becomes a band under the charts."""

ISSUE_TALL = 45.0
ISSUE_SHORT = 25.0
TABLE_HEAD = 26.0
TABLE_ROW = 25.0
COMPARED_ROW = 40.0
"""A row with the numbers of the samples under those of the clip."""
TABLES_SHARE = 0.6
"""What compared tables take of a block they share with the issues."""
TRAIL_MIN = 170.0
MUCH_LARGER = 1.25
"""By how much two trails side by side have to be larger: they leave the room over them empty."""
TRAIL_TITLE = 50.0
"""The title of a trail and room above the leg for a mark there."""
TRAIL_FLOOR = 14.0
TRAIL_UNDER_STAGE = 210.0

MIN_ANGLE_SPAN = 10.0
MIN_SPEED_SPAN = 20.0
STEPS = (1.0, 0.5, 0.25, 0.2)
SEAM_TYPES = ("loop_pose", "loop_speed")


class Rect(NamedTuple):
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top


class Axis(NamedTuple):
    """The horizontal axis: frames, or the phase of a cycle from 0 to 1.

    `strides` holds per frame how many strides have passed: its whole part tells the pass, the
    rest the phase. Without a cycle it holds the frames themselves."""

    frames: list[float]
    strides: list[float]
    cyclic: bool
    low: float
    high: float

    def stride(self, frame: float) -> float:
        frame = min(max(frame, self.frames[0]), self.frames[-1])
        index = min(bisect_right(self.frames, frame), len(self.frames) - 1)
        start, end = self.frames[index - 1], self.frames[index]
        share = (frame - start) / (end - start)
        return self.strides[index - 1] + share * (self.strides[index] - self.strides[index - 1])

    def place(self, frame: float) -> float:
        """Where a frame is on the axis."""
        at = self.stride(frame)
        if not self.cyclic:
            return at
        ends_a_pass = at == self.strides[-1] and at > self.strides[0] and at == math.floor(at)
        return 1.0 if ends_a_pass else at - math.floor(at)

    def pieces(self, first: float, last: float) -> list[tuple[float, float]]:
        """A range of frames on the axis: in pieces when it runs over the end of a cycle."""
        if first == last:
            return [(self.place(first), self.place(first))]
        start, end = self.stride(first), self.stride(last)
        if not self.cyclic:
            return [(start, end)]
        found = []
        for turn in range(math.floor(start), math.ceil(end)):
            found.append((max(start - turn, 0.0), min(end - turn, 1.0)))
        return found

    def curve(self, values: list[float]) -> list[list[tuple[float, float]]]:
        """The values over the axis as lines, one per pass over the cycle."""
        if not self.cyclic:
            return [list(zip(self.strides, values, strict=True))]
        lines: list[list[tuple[float, float]]] = [[]]
        turn = math.floor(self.strides[0])
        last = len(values) - 1
        for index, (at, value) in enumerate(zip(self.strides, values, strict=True)):
            if at >= turn + 1:
                before, held = self.strides[index - 1], values[index - 1]
                share = (turn + 1 - before) / (at - before)
                edge = held + share * (value - held)
                lines[-1].append((1.0, edge))
                turn += 1
                if index == last and at == turn:
                    break
                lines.append([(0.0, edge)])
            lines[-1].append((at - turn, value))
        return lines


class Plot(NamedTuple):
    """The field of a chart: what its corners stand for."""

    rect: Rect
    left: float
    right: float
    low: float
    high: float

    def x(self, place: float) -> float:
        return self.rect.left + (place - self.left) / (self.right - self.left) * self.rect.width

    def y(self, value: float) -> float:
        return self.rect.bottom - (value - self.low) / (self.high - self.low) * self.rect.height


class Places(NamedTuple):
    """The panels of the sheet. One the report has nothing for is None or empty."""

    timeline: Rect
    stage: Rect | None
    issues: Rect | None
    joints: Rect
    contacts: Rect | None
    trails: list[tuple[Contact, Rect]]


class Plan(NamedTuple):
    """The sheet laid out: the charts of the timeline over one axis, in one column or two, and
    the places of everything else. `lanes` show all issues over each column, `rulers` the frames
    of a cycle; `ends` are the lowest charts, with the numbers of the axis under them.
    `compared` goes with all joints and contacts of the report, None without samples."""

    axis: Axis
    joints: list[Joint]
    lanes: list[Plot]
    rulers: list[Plot]
    angles: list[Plot]
    bars: list[Plot]
    speed: Plot
    ends: list[Plot]
    places: Places
    compared: Comparison | None


class Needs(NamedTuple):
    """How many issues to list and how high the tables are."""

    issues: int
    joints: float
    contacts: float
    compared: bool

    def tables(self) -> float:
        return self.joints + (GAP + self.contacts if self.contacts else 0.0)

    def shortest(self) -> float:
        return HEADING + ISSUE_SHORT * self.issues + GAP if self.issues else 0.0


def time_axis(report: Report) -> Axis:
    frames = report.frames
    if report.cycle is None:
        return Axis(frames, frames, False, frames[0], frames[-1])
    strides: list[float] = []
    turn = 0
    for index, phase in enumerate(report.cycle.phase):
        if index and phase < report.cycle.phase[index - 1]:
            turn += 1
        strides.append(turn + phase)
    return Axis(frames, strides, True, 0.0, 1.0)


def issue_spans(issue: dict[str, Any]) -> list[tuple[float, float]]:
    """The frames an issue is about. A seam is about the two ends, not what is between them."""
    if "frames" in issue:
        first, last = issue["frames"]
        return [(first, first), (last, last)] if issue["type"] in SEAM_TYPES else [(first, last)]
    at = issue["frame"] if "frame" in issue else issue["first"]
    return [(at, at)]


def text_number(value: float) -> str:
    """A number as the sheet writes it: no needless zeros and a real minus sign."""
    return f"{round(value, 3) + 0.0:.10g}".replace("-", "−")


def fixed(value: float, digits: int) -> str:
    """A number for a column, where all have the same digits."""
    return f"{round(value, digits) + 0.0:.{digits}f}".replace("-", "−")


def namespace(report: Report) -> str:
    """The namespace every name on the sheet has, with its colon, so it can be left out."""
    names = [joint.name for joint in report.joints] + [contact.name for contact in report.contacts]
    names += [issue["node"] for issue in report.issues]
    spaces = {name.rpartition(":")[0] for name in names}
    only = spaces.pop() if len(spaces) == 1 else ""
    return only + ":" if only else ""


def number_text(numbers: list[int]) -> str:
    """[1, 2, 3, 7] as "1–3, 7"; of more than three parts the third and the rest are counted."""
    parts: list[list[int]] = []
    for number in sorted(numbers):
        if parts and number == parts[-1][-1] + 1:
            parts[-1].append(number)
        else:
            parts.append([number])
    most = 2 if len(parts) > 3 else 3
    shown = [str(part[0]) if len(part) == 1 else f"{part[0]}–{part[-1]}" for part in parts[:most]]
    left = sum(len(part) for part in parts[most:])
    return ", ".join(shown) + (f" +{left}" if left else "")


def round_ticks(low: float, high: float, least: int) -> list[float]:
    """Round numbers between `low` and `high`, as few as there can be but at least `least`."""
    size = 10.0 ** math.ceil(math.log10(high - low))
    while True:
        for step in STEPS:
            found = ticks(low, high, size * step)
            if len(found) >= least:
                return found
        size /= 10.0


def ticks(low: float, high: float, step: float) -> list[float]:
    first = math.ceil(low / step - 1e-9)
    last = math.floor(high / step + 1e-9)
    return [index * step for index in range(first, last + 1)]


def field(rect: Rect, axis: Axis, curves: list[list[float]], least: float) -> Plot:
    """The field that holds every curve, with air above and below. `least` keeps a joint that
    hardly moves from looking like it shakes."""
    low = min(min(values) for values in curves)
    high = max(max(values) for values in curves)
    middle = (low + high) / 2.0
    reach = max(high - low, least) * 0.56
    return Plot(rect, axis.low, axis.high, middle - reach, middle + reach)


def named_by_side(contacts: list[Contact]) -> bool:
    """Whether L and R are enough to tell the contacts apart."""
    sides = [contact.side for contact in contacts]
    return all(sides) and len(set(sides)) == len(sides)


def fastest(joints: list[Joint]) -> Joint:
    return max(joints, key=lambda joint: max(abs(speed) for speed in joint.speed))


def legs_to_draw(report: Report) -> list[Contact]:
    """The contacts with a leg, those with a problem first."""
    troubled = {issue["node"] for issue in report.issues}
    legs = [contact for contact in report.contacts if contact.leg]
    return sorted(legs, key=lambda contact: contact.name not in troubled)


def plan(report: Report, stage: bool = False, compared: Comparison | None = None) -> Plan:
    """Lays the sheet out; `stage` keeps the middle free for the character, `compared` puts its
    samples on the charts. The report has at least one joint: without any there is nothing to
    draw."""
    assert report.joints, "a motion sheet needs a joint to draw"
    joints = report.joints[:MAX_CHARTS]
    row = COMPARED_ROW if compared else TABLE_ROW
    needs = Needs(
        len(report.issues),
        table_height(len(joints), row),
        table_height(len(report.contacts), row),
        bool(compared),
    )
    matches = compared.joints[:MAX_CHARTS] if compared else [None] * len(joints)
    places = arranged(needs, legs_to_draw(report), stage)

    axis = time_axis(report)
    columns = [places.timeline]
    in_first = len(joints)
    if places.timeline.width > TWO_COLUMNS_FROM and len(joints) > ONE_COLUMN:
        columns = halves(places.timeline)
        in_first = len(joints) // 2 + 1

    lanes, rulers = [], []
    top = places.timeline.top + HEADING
    if report.issues:
        lanes = [strip(column, axis, top, LANE) for column in columns]
        top += LANE
    if one_stride(axis):
        rulers = [strip(column, axis, top, RULER) for column in columns]
        top += RULER

    bar = BAR + BAR_GAP + (0.0 if named_by_side(report.contacts) else BAR_NAME)
    bars_height = CHART_TITLE + CHART_GAP + bar * len(report.contacts) if report.contacts else 0.0
    bottom = places.timeline.bottom - AXIS_LABELS
    room = bottom - top - in_first * (CHART_TITLE + CHART_GAP)
    if len(columns) == 1:
        height = (room - bars_height - CHART_TITLE) / (in_first + SPEED_SHARE)
    else:
        height = (room + CHART_GAP) / in_first

    pitch = CHART_TITLE + height + CHART_GAP
    angles = []
    for index, (joint, match) in enumerate(zip(joints, matches, strict=True)):
        column, row = (0, index) if index < in_first else (1, index - in_first)
        place = strip(columns[column], axis, top + row * pitch + CHART_TITLE, height).rect
        curves = [joint.angle]
        if match:
            curves += [match.angle.low, match.angle.high]
        angles.append(field(place, axis, curves, MIN_ANGLE_SPAN))

    top += pitch * (len(joints) - in_first if len(columns) == 2 else in_first)
    bars = []
    if report.contacts:
        top += CHART_TITLE
        for _ in report.contacts:
            top += bar
            bars.append(strip(columns[-1], axis, top - BAR_GAP - BAR, BAR))
        top += CHART_GAP
    rect = strip(columns[-1], axis, top + CHART_TITLE, bottom - top - CHART_TITLE).rect
    curves = [joint.speed for joint in joints]
    match = matches[joints.index(fastest(joints))]
    if match:
        curves += [match.speed.low, match.speed.high]
    speed = field(rect, axis, curves, MIN_SPEED_SPAN)
    ends = [speed] if len(columns) == 1 else [angles[in_first - 1], speed]
    return Plan(axis, joints, lanes, rulers, angles, bars, speed, ends, places, compared)


def strip(column: Rect, axis: Axis, top: float, height: float) -> Plot:
    """A part of a column right of the numbers of its vertical axes."""
    rect = Rect(column.left + TICK_LABELS, top, column.right, top + height)
    return Plot(rect, axis.low, axis.high, 0.0, 1.0)


def halves(rect: Rect, first: float = 0.5) -> list[Rect]:
    """Two columns; `first` is the share of the left one."""
    middle = rect.left + first * rect.width
    return [
        rect._replace(right=middle - COLUMN_GAP / 2.0),
        rect._replace(left=middle + COLUMN_GAP / 2.0),
    ]


def arranged(needs: Needs, legs: list[Contact], stage: bool) -> Places:
    if stage:
        return around_stage(needs, legs)
    if not legs:
        return charts_only(needs)
    wide, high = trail_size(legs[0])
    beside_charts = charts_and_side(needs, legs) if wide < high else None
    return beside_charts or beside_trails(needs, legs)


def table_height(rows: int, row: float) -> float:
    return TABLE_HEAD + row * rows if rows else 0.0


def issue_height(count: int, room: float) -> float:
    """The room the list takes: two lines an issue, one line when that is too much, or all of
    `room` when even that is."""
    if not count:
        return 0.0
    for row in (ISSUE_TALL, ISSUE_SHORT):
        if HEADING + row * count <= room:
            return HEADING + row * count
    return room


def around_stage(needs: Needs, legs: list[Contact]) -> Places:
    timeline = Rect(MARGIN, BODY_TOP, STAGED_TIMELINE, BODY_BOTTOM)
    side = Rect(SIDE, BODY_TOP, WIDTH - MARGIN, BODY_BOTTOM)
    stage = Rect(timeline.right + COLUMN_GAP, BODY_TOP, side.left - COLUMN_GAP, BODY_BOTTOM)
    issues, joints, contacts, trails = side_panels(needs, side, legs)
    if legs and not trails:
        trails = [(legs[0], stage._replace(top=stage.bottom - TRAIL_UNDER_STAGE))]
        stage = stage._replace(bottom=stage.bottom - TRAIL_UNDER_STAGE - GAP)
    return Places(timeline, stage, issues, joints, contacts, trails)


def charts_and_side(needs: Needs, legs: list[Contact]) -> Places | None:
    """Wide charts and everything else beside them, for legs that stay in place; None when they
    do not fit there."""
    side = Rect(SIDE, BODY_TOP, WIDTH - MARGIN, BODY_BOTTOM)
    timeline = Rect(MARGIN, BODY_TOP, side.left - COLUMN_GAP, BODY_BOTTOM)
    issues, joints, contacts, trails = side_panels(needs, side, legs)
    return Places(timeline, None, issues, joints, contacts, trails) if trails else None


def side_panels(
    needs: Needs, side: Rect, legs: list[Contact]
) -> tuple[Rect | None, Rect, Rect | None, list[tuple[Contact, Rect]]]:
    """The issues, the tables and, when there is room under them, the trails in one column."""
    tables = needs.tables()
    room = side.height - tables - GAP
    with_trails = legs and needs.shortest() + TRAIL_MIN + GAP <= room
    issues, top = list_on_top(needs, side, room - TRAIL_MIN - GAP if with_trails else room)
    joints, contacts, top = tables_below(needs, side, top)
    trails = trail_places(legs, side._replace(top=top)) if with_trails else []
    return issues, joints, contacts, trails


def beside_trails(needs: Needs, legs: list[Contact]) -> Places:
    timeline = Rect(MARGIN, BODY_TOP, SPLIT_TIMELINE, BODY_BOTTOM)
    block = Rect(timeline.right + COLUMN_GAP, BODY_TOP, WIDTH - MARGIN, BODY_BOTTOM)
    issues, joints, contacts, top = side_by_side(needs, block, block.height - TRAIL_MIN - GAP)
    return Places(
        timeline, None, issues, joints, contacts, trail_places(legs, block._replace(top=top))
    )


def charts_only(needs: Needs) -> Places:
    whole = Rect(MARGIN, BODY_TOP, WIDTH - MARGIN, BODY_BOTTOM)
    side = whole._replace(left=SIDE)
    tables = needs.tables()
    room = side.height - tables - GAP
    if issue_height(needs.issues, room) + tables >= SIDE_FILL * side.height:
        issues, top = list_on_top(needs, side, room)
        joints, contacts, _ = tables_below(needs, side, top)
        return Places(
            whole._replace(right=side.left - COLUMN_GAP), None, issues, joints, contacts, []
        )

    _, _, _, bottom = side_by_side(needs, whole, room)
    band = whole._replace(top=whole.bottom - (bottom - whole.top) + GAP)
    issues, joints, contacts, _ = side_by_side(needs, band, room)
    return Places(whole._replace(bottom=band.top - GAP), None, issues, joints, contacts, [])


def list_on_top(needs: Needs, column: Rect, room: float) -> tuple[Rect | None, float]:
    """The list of issues at the top of a column and where the next thing starts."""
    if not needs.issues:
        return None, column.top
    bottom = column.top + issue_height(needs.issues, room)
    return column._replace(bottom=bottom), bottom + GAP


def tables_below(needs: Needs, column: Rect, top: float) -> tuple[Rect, Rect | None, float]:
    joints = column._replace(top=top, bottom=top + needs.joints)
    if not needs.contacts:
        return joints, None, joints.bottom + GAP
    contacts = column._replace(top=joints.bottom + GAP, bottom=joints.bottom + GAP + needs.contacts)
    return joints, contacts, contacts.bottom + GAP


def side_by_side(
    needs: Needs, block: Rect, room: float
) -> tuple[Rect | None, Rect, Rect | None, float]:
    """The issues on the left and the tables on the right, or the two tables, and where the
    next thing starts."""
    left, right = halves(block)
    if needs.compared:
        left, right = halves(block, 1.0 - TABLES_SHARE if needs.issues else TABLES_SHARE)
    if needs.issues:
        issues, below = list_on_top(needs, left, room)
        joints, contacts, end = tables_below(needs, right, block.top)
        return issues, joints, contacts, max(below, end)

    if not needs.contacts:
        joints = block._replace(bottom=block.top + needs.joints)
        return None, joints, None, joints.bottom + GAP
    joints = left._replace(bottom=block.top + needs.joints)
    contacts = right._replace(bottom=block.top + needs.contacts)
    return None, joints, contacts, max(joints.bottom, contacts.bottom) + GAP


def trail_places(legs: list[Contact], block: Rect) -> list[tuple[Contact, Rect]]:
    """Room for one leg or two: under each other, or side by side where that is much larger."""
    if len(legs) == 1:
        return [(legs[0], block)]
    wide, high = trail_size(legs[0])
    half = (block.height - GAP) / 2.0
    first, second = halves(block)
    under = max(wide / block.width, high / (half - TRAIL_TITLE - TRAIL_FLOOR))
    beside = max(wide / first.width, high / trail_area(first).height)
    if under <= MUCH_LARGER * beside:
        first = block._replace(bottom=block.top + half)
        second = block._replace(top=block.bottom - half)
    if min(first.height, second.height) < TRAIL_MIN:
        return [(legs[0], block)]
    return [(legs[0], first), (legs[1], second)]


def trail_area(rect: Rect) -> Rect:
    """Where the leg is drawn on the place of a trail; its bottom is the ground."""
    return rect._replace(top=rect.top + TRAIL_TITLE, bottom=rect.bottom - TRAIL_FLOOR)


def trail_size(contact: Contact) -> tuple[float, float]:
    """How far the leg of a contact goes and how high it is, in scene units."""
    leg = contact.leg
    assert leg is not None
    along = [point[0] for points in leg.points for point in points]
    up = [point[1] for points in leg.points for point in points]
    return max(along) - min(along), max(up) - min(up)


def one_stride(axis: Axis) -> bool:
    """Whether every place on a cycle's axis is one frame, so frames can be written over it."""
    return axis.cyclic and axis.strides[-1] - axis.strides[0] <= 1.0 + 1e-6
