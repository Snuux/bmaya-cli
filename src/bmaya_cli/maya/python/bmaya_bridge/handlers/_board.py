"""The pen of the motion sheet: its colors, its text, and the numbered marks of the issues."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from bmaya_bridge.handlers._images import INK
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.jointmotion import unescaped
from bmaya_bridge.motionlayout import Axis, Plot, Rect, issue_spans, number_text

if TYPE_CHECKING:
    from PySide6.QtGui import QFont, QPainter

Color = tuple[int, ...]
Point = tuple[float, float]

MUTED = (96, 102, 114)
GRID = (217, 221, 228)
AXIS_LINE = (150, 156, 166)
TRACK = (228, 231, 237)
CLIP = (194, 38, 77)
SAMPLE = (59, 116, 184)
SAMPLE_WASH = (59, 116, 184, 62)
OTHERS = (172, 178, 190)
ISSUE = (245, 154, 27)
ISSUE_WASH = (245, 154, 27, 70)
FONTS = ["Segoe UI", "Helvetica Neue", "Open Sans", "Arial"]
SMALL = 13
NORMAL = 15
PILL = 18.0
WASH_LEAST = 6.0
RUN = 25
"""Qt fills a line as one polygon, so a long one in runs of points takes half the time."""


class Spot(NamedTuple):
    """A numbered mark: where it points and the issues it stands for."""

    x: float
    numbers: list[int]


class Board:
    def __init__(self, painter: QPainter, namespace: str) -> None:
        self.painter = painter
        self.namespace = namespace
        self.gui = qt_gui()
        self.core = qt_core()
        self.fonts: dict[tuple[int, bool], QFont] = {}
        painter.setRenderHint(self.gui.QPainter.Antialiasing)

    def use_font(self, size: int, bold: bool) -> None:
        font = self.fonts.get((size, bold))
        if font is None:
            font = self.gui.QFont()
            font.setFamilies(FONTS)
            font.setPixelSize(size)
            # By default a Maya without a window spaces small letters unevenly.
            font.setHintingPreference(self.gui.QFont.PreferVerticalHinting)
            font.setWeight(self.gui.QFont.DemiBold if bold else self.gui.QFont.Normal)
            self.fonts[size, bold] = font
        self.painter.setFont(font)

    def short(self, name: str) -> str:
        """The name as the artist knows it, without the namespace all names here have."""
        return unescaped(name.replace(self.namespace, "") if self.namespace else name)

    def cut(self, names: list[str], room: float, size: int = SMALL) -> list[str]:
        """Names of one column cut to `room` pixels where they stay different from each other."""
        self.use_font(size, False)
        metrics = self.painter.fontMetrics()
        modes = self.core.Qt
        for mode in (modes.ElideMiddle, modes.ElideRight, modes.ElideLeft):
            cut = [metrics.elidedText(name, mode, int(room)) for name in names]
            if len(set(cut)) == len(set(names)):
                return cut
        return cut

    def width(self, text: str, size: int = SMALL, bold: bool = False) -> float:
        self.use_font(size, bold)
        return self.painter.fontMetrics().horizontalAdvance(text)

    def text(
        self,
        x: float,
        baseline: float,
        text: str,
        size: int = SMALL,
        color: Color = MUTED,
        bold: bool = False,
        align: str = "left",
        room: float = 0.0,
    ) -> float:
        """Writes the text at `x`, its left, middle or right by `align`, cut in the middle to
        `room` pixels. Returns the width it took."""
        self.use_font(size, bold)
        metrics = self.painter.fontMetrics()
        if room:
            text = metrics.elidedText(text, self.core.Qt.ElideMiddle, int(room))
        width = metrics.horizontalAdvance(text)
        shift = {"left": 0.0, "middle": width / 2.0, "right": width}[align]
        self.painter.setPen(self.gui.QColor(*color))
        self.painter.drawText(self.core.QPointF(x - shift, baseline), text)
        return width

    def line(self, start: Point, end: Point, color: Color, width: float = 1.0) -> None:
        self.path([start, end], color, width)

    def path(self, points: list[Point], color: Color, width: float) -> None:
        pen = self.gui.QPen(self.gui.QColor(*color), width)
        pen.setJoinStyle(self.core.Qt.RoundJoin)
        pen.setCapStyle(self.core.Qt.RoundCap if width > 1.0 else self.core.Qt.FlatCap)
        self.painter.setPen(pen)
        line = [self.core.QPointF(*point) for point in points]
        see_through = len(color) == 4
        run = len(line) if see_through else RUN
        for start in range(0, len(line) - 1, run):
            self.painter.drawPolyline(self.gui.QPolygonF(line[start : start + run + 1]))

    def fill(self, rect: Rect, color: Color, radius: float = 0.0) -> None:
        shape = self.core.QRectF(rect.left, rect.top, rect.width, rect.height)
        if not radius:
            self.painter.fillRect(shape, self.gui.QColor(*color))
            return
        self.painter.setPen(self.core.Qt.NoPen)
        self.painter.setBrush(self.gui.QColor(*color))
        self.painter.drawRoundedRect(shape, radius, radius)
        self.painter.setBrush(self.core.Qt.NoBrush)

    def dot(self, at: Point, radius: float, color: Color) -> None:
        x, y = at
        self.fill(Rect(x - radius, y - radius, x + radius, y + radius), color, radius)

    def pill_width(self, numbers: list[int]) -> float:
        return max(PILL, self.width(number_text(numbers), SMALL, True) + 11.0)

    def pill(self, x: float, y: float, numbers: list[int], color: Color = ISSUE) -> None:
        """The numbers of issues in their color, `x` and `y` in the middle."""
        half = self.pill_width(numbers) / 2.0
        ring = Rect(x - half - 2, y - PILL / 2 - 2, x + half + 2, y + PILL / 2 + 2)
        self.fill(ring, (255, 255, 255, 235), PILL / 2 + 2)
        self.fill(Rect(x - half, y - PILL / 2, x + half, y + PILL / 2), color, PILL / 2)
        self.text(x, y + 4.5, number_text(numbers), SMALL, INK, bold=True, align="middle")

    def settled(self, spots: list[Spot], left: float, right: float) -> list[Spot]:
        """The marks between `left` and `right` with those that would cover each other joined."""
        placed: list[Spot] = []
        for spot in sorted(spots):
            placed.append(self.held(spot, left, right))
            while len(placed) > 1 and self.touching(placed[-2], placed[-1]):
                after = placed.pop()
                before = placed.pop()
                count = len(before.numbers) + len(after.numbers)
                x = (before.x * len(before.numbers) + after.x * len(after.numbers)) / count
                numbers = sorted({*before.numbers, *after.numbers})
                placed.append(self.held(Spot(x, numbers), left, right))
        return placed

    def held(self, spot: Spot, left: float, right: float) -> Spot:
        half = self.pill_width(spot.numbers) / 2.0
        return spot._replace(x=min(max(spot.x, left + half), right - half))

    def touching(self, before: Spot, after: Spot) -> bool:
        halves = (self.pill_width(before.numbers) + self.pill_width(after.numbers)) / 2.0
        return after.x - before.x < halves + 3.0


def joined_strips(
    plot: Plot, axis: Axis, issues: list[tuple[int, dict[str, Any]]]
) -> list[tuple[float, float]]:
    """Where any of the issues is on a chart, so that a place they share is painted once."""
    joined: list[tuple[float, float]] = []
    for left, right in sorted(
        strip for _, issue in issues for strip in issue_strips(plot, axis, issue)
    ):
        if joined and left <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], right))
        else:
            joined.append((left, right))
    return joined


def issue_strips(plot: Plot, axis: Axis, issue: dict[str, Any]) -> list[tuple[float, float]]:
    """Where an issue is on a chart, left to right in pixels, never too thin to see."""
    strips = []
    for first, last in issue_spans(issue):
        for start, end in axis.pieces(first, last):
            left, right = plot.x(start), plot.x(end)
            if right - left < WASH_LEAST:
                middle = (left + right) / 2.0
                left = max(middle - WASH_LEAST / 2.0, plot.rect.left)
                left = min(left, plot.rect.right - WASH_LEAST)
                right = left + WASH_LEAST
            strips.append((left, right))
    return strips


def issue_spots(plot: Plot, axis: Axis, issues: list[tuple[int, dict[str, Any]]]) -> list[Spot]:
    spots = []
    for number, issue in issues:
        left, right = issue_strips(plot, axis, issue)[-1]
        spots.append(Spot((left + right) / 2.0, [number]))
    return spots
