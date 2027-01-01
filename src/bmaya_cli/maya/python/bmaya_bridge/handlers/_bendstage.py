"""The bodies and the close-ups on the sheet of `bmaya skin --bend`, with the lines from a trouble
to its place and from the names of the bones to the bones."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np

from bmaya_bridge import bendlayout, bendreport, bendview, bodyposes
from bmaya_bridge.bendadvice import Advice
from bmaya_bridge.bendlayout import Card, Places
from bmaya_bridge.bendview import Bone, Close, Figure, Shot, Stage
from bmaya_bridge.handlers._bend import Measured, in_pose
from bmaya_bridge.handlers._bendpicture import clay_picture, heat_color
from bmaya_bridge.handlers._board import ISSUE, MUTED, NORMAL, SMALL, Board, Color, Point
from bmaya_bridge.handlers._common import unit_per_cm
from bmaya_bridge.handlers._images import INK, PAPER
from bmaya_bridge.motionlayout import HEIGHT, MARGIN, SIDE, Rect, fixed

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

WHITE = (255, 255, 255)
FLOOR = (176, 183, 195)
BACKDROP = (226, 229, 236)
TITLE_SIZE = 16
TEXT_SIZE = 14
WHITE_FROM = 2.6
"""Numbers from this score on are white, for the color under them is dark."""
TILES = 8
FADES = 16
HAZE = 0.9
"""Skin so many heights of a close-up behind its middle begins to go pale."""
EDGE = 6.0

TITLES = {"thin": "Thin", "bulge": "Bulge", "crease": "Crease", "tear": "Tear", "twist": "Twist"}
WORDS = {
    "volume": "keeps {} % of its volume",
    "bulge": "stands off by {} % of the radius",
    "crease": "folds by {}°",
    "stretch": "stretches {} times",
}

Row = dict[str, Any]
OnSheet = Callable[[np.ndarray], Point]


class Drawn(NamedTuple):
    """The pictures of a sheet, ready to be drawn: the close-ups in the order of the shots, the
    bodies in the order of their poses, and what to do about each shot. `rows` are the troubles of
    the list, then what else has a close-up: that has no number."""

    rows: list[Row]
    shots: list[Shot]
    stages: dict[str, Stage]
    closes: list[Close]
    figures: list[Figure]
    advice: list[Advice]


def looked_at(
    measured: Measured, rows: list[Row], poses: list[str], old: bendreport.Report | None
) -> Drawn:
    """Which troubles get a picture, and the sides they are seen from. With `poses` these and no
    other are drawn, each with the places it is hardest on, however well they bear it."""
    skin = measured.skin
    advised = {(row["place"], row["issue"], row["pose"]): None for row in rows}
    advised = {key: measured.advice[key[:2]] for key in advised}
    shots = bendview.pick_shots(rows, bendlayout.MAX_SHOTS)
    if poses:
        before = bendreport.scores(old.cells) if old else {}
        by_pose = {}
        for pose in poses:
            by_pose[pose] = []
            for problem, advice in in_pose(measured, pose):
                was = before.get((problem.place, problem.measure, pose))
                row = bendreport.problem_row(problem, was=was[0] if was else None)
                by_pose[pose].append(row)
                advised.setdefault((problem.place, problem.issue, pose), advice)
        rows, shots = bendview.shots_of(rows, by_pose, bendlayout.MAX_SHOTS)
    stages = {}
    figures = []
    closes = {}
    for pose in dict.fromkeys(shot.pose for shot in shots):
        posed, moves = measured.posed[pose], measured.moves[pose]
        stages[pose] = bendview.stage_of(skin, pose, measured.cells, posed, moves)
        own = [shot for shot in shots if shot.pose == pose]
        troubles = [
            bendview.trouble_of(skin, rows[shot.rows[0]], measured.cells, posed, moves)
            for shot in own
        ]
        figures.append(bendview.figure_of(stages[pose], troubles))
        for shot, trouble in zip(own, troubles, strict=True):
            closes[shots.index(shot)] = bendview.close_up(stages[pose], rows[shot.rows[0]], trouble)
    first = [rows[shot.rows[0]] for shot in shots]
    advice = [advised[row["place"], row["issue"], row["pose"]] for row in first]
    return Drawn(rows, shots, stages, [closes[i] for i in range(len(shots))], figures, advice)


def draw_stage(board: Board, places: Places, drawn: Drawn, scale: float) -> None:
    """`scale` is how many pixels of the picture make one of the layout."""
    spots = draw_figures(board, places.figures, drawn, scale)
    lines = []
    for card, spot in zip(places.cards, spots, strict=True):
        x = card.head.left + bendlayout.PLATE / 2.0
        lines.append([(x, card.head.bottom), (x, places.figures.bottom - bendlayout.CAPTION), spot])
    draw_lines(board, lines)
    for spot in spots:
        draw_spot(board, spot)
    draw_captions(board, places.figures, drawn, [line[0][0] for line in lines])

    for card, shot, close, advice in zip(
        places.cards, drawn.shots, drawn.closes, drawn.advice, strict=True
    ):
        own = [drawn.rows[index] for index in shot.rows]
        advised = set(advice.bones.values()) if own[0]["score"] > 1.0 else set()
        draw_close(board, card.picture, drawn.stages[shot.pose], close, own[0], advised, scale)
        draw_words(board, card, own, advice)


def figure_places(area: Rect, drawn: Drawn) -> tuple[float, list[bendlayout.FigurePlace]]:
    sizes = []
    for figure in drawn.figures:
        wide, high, _ = (figure.high - figure.low).tolist()
        sizes.append((wide, high))
    return bendlayout.figure_row(sizes, area)


def draw_figures(board: Board, area: Rect, drawn: Drawn, scale: float) -> list[Point]:
    """Draws the bodies and returns where the trouble of every shot is."""
    per_cm, places = figure_places(area, drawn)
    spots: dict[int, Point] = {}
    for figure, place in zip(drawn.figures, places, strict=True):
        axes = figure.eye.axes
        corner = np.array([place.body.left, place.body.bottom])

        def on_sheet(
            point: np.ndarray,
            axes: np.ndarray = axes,
            low: np.ndarray = figure.low,
            corner: np.ndarray = corner,
        ) -> Point:
            across, up = ((point @ axes - low)[:2] * per_cm).tolist()
            return corner[0] + across, corner[1] - up

        draw_floor(board, figure, on_sheet)
        middle = axes @ ((figure.low + figure.high) / 2.0)
        half = float((figure.high - figure.low)[:2].max()) / 2.0 + 2.0 / per_cm
        side = math.ceil(2.0 * half * per_cm * scale)
        stage = figure.stage
        picture = clay_picture(stage.sight, stage.heat, figure.eye, middle, half, side)
        put(board, picture, on_sheet(middle), half * per_cm)

        own = [index for index, shot in enumerate(drawn.shots) if shot.pose == stage.pose]
        spots.update(zip(own, map(on_sheet, figure.spots), strict=True))
    return [spots[index] for index in range(len(drawn.shots))]


def put(board: Board, picture: QImage, middle: Point, half: float) -> None:
    x, y = middle
    board.painter.setRenderHint(board.gui.QPainter.SmoothPixmapTransform)
    board.painter.drawImage(board.core.QRectF(x - half, y - half, 2.0 * half, 2.0 * half), picture)


def draw_floor(board: Board, figure: Figure, on_sheet: OnSheet) -> None:
    """A grid under the body that fades away from it."""
    points, body = figure.stage.sight.points, figure.stage.skin.body
    side = np.cross(body.up, body.front)
    level = np.stack([side, body.front])
    flat = points @ level.T
    middle = (flat.min(axis=0) + flat.max(axis=0)) / 2.0 @ level
    middle = middle + (points @ body.up).min() * body.up
    high = float(np.ptp(points @ body.up))
    reach = 0.6 * max(float(np.ptp(flat, axis=0).max()), 0.45 * high)
    tile = high / TILES

    count = int(reach / tile)
    shares = np.linspace(-1.0, 1.0, FADES + 1)
    board.painter.save()
    board.painter.setClipRect(board.core.QRectF(MARGIN, 0, SIDE - MARGIN - 20, HEIGHT))
    for along, across in (level, level[::-1]):
        for number in range(-count, count + 1):
            away = number * tile
            half = math.sqrt(reach**2 - away**2)
            line = [middle + away * across + half * share * along for share in shares]
            seen = [on_sheet(point) for point in line]
            for index, (start, end) in enumerate(zip(seen, seen[1:], strict=False)):
                between = half * (shares[index] + shares[index + 1]) / 2.0
                faded = 1.0 - (between**2 + away**2) / reach**2
                board.line(start, end, (*FLOOR, round(255 * max(faded, 0.0))), 1.0)
    board.painter.restore()


def draw_captions(board: Board, area: Rect, drawn: Drawn, lines: list[float]) -> None:
    """The names of the poses under the bodies, clear of the lines that go up there."""
    _, places = figure_places(area, drawn)
    for figure, place in zip(drawn.figures, places, strict=True):
        text = bodyposes.with_degrees(figure.stage.pose)
        half = board.width(text, TITLE_SIZE, True) / 2.0 + 8.0
        x = (place.caption.left + place.caption.right) / 2.0
        for line in lines:
            if abs(line - x) < half:
                x = line + half
        board.text(x, place.caption.bottom - 8.0, text, TITLE_SIZE, INK, bold=True, align="middle")


def draw_lines(board: Board, lines: list[list[Point]]) -> None:
    for line in lines:
        board.path(line, (*PAPER, 220), 4.0)
    for line in lines:
        board.path(line, INK, 1.3)


def draw_spot(board: Board, at: Point) -> None:
    board.dot(at, 6.5, WHITE)
    board.dot(at, 4.5, ISSUE)


def draw_close(
    board: Board,
    picture: Rect,
    stage: Stage,
    close: Close,
    row: Row,
    advised: set[str],
    scale: float,
) -> None:
    names = [board.short(name) for name in row["bones"]]
    names = board.cut(names, bendlayout.PLATE_MOST - 60.0)
    shares = [f"{share:.0%}" for share in row["bones"].values()]
    widths = [
        board.width(name, SMALL, True) + board.width(share, SMALL, True) + 24.0
        for name, share in zip(names, shares, strict=True)
    ]
    room = bendlayout.focus(picture, max(widths, default=0.0))
    per_cm = min(room.width / (2.0 * close.wide), picture.height / (2.0 * close.high))
    axes = close.eye.axes
    center = (room.left + room.right) / 2.0, (picture.top + picture.bottom) / 2.0

    def on_sheet(point: np.ndarray) -> Point:
        across, up = (((point - close.middle) @ axes)[:2] * per_cm).tolist()
        return center[0] + across, center[1] - up

    aside = (picture.left + picture.right) / 2.0 - center[0]
    half = max(picture.width, picture.height) / 2.0
    drawn = clay_picture(
        close.sight,
        stage.heat,
        close.eye,
        close.middle + aside / per_cm * close.eye.across,
        half / per_cm,
        math.ceil(2.0 * half * scale),
        (HAZE * close.high, BACKDROP),
    )
    board.painter.save()
    window = board.gui.QPainterPath()
    frame = board.core.QRectF(picture.left, picture.top, picture.width, picture.height)
    window.addRoundedRect(frame, 8, 8)
    board.painter.setClipPath(window)
    board.fill(picture, BACKDROP)
    put(board, drawn, (center[0] + aside, center[1]), half)
    joints = [joint.name for joint in stage.skin.body.joints]
    pulling = [joints.index(name) for name in row["bones"]]
    draw_bones(board, close, pulling, on_sheet)
    board.painter.restore()

    goals = [goal(close, joint, stage, on_sheet, picture) for joint in pulling]
    plates = bendlayout.plates(picture, widths, goals)
    lines = [
        [(plate.left, (plate.top + plate.bottom) / 2.0), at]
        for plate, at in zip(plates, goals, strict=True)
    ]
    x = picture.left + bendlayout.PLATE / 2.0
    spot = on_sheet(close.spot)
    draw_lines(board, [*lines, [(x, picture.top), (x, picture.top + 10.0), spot]])
    for at in goals:
        board.dot(at, 3.4, INK)
    draw_spot(board, spot)
    for bone, plate, name, share in zip(row["bones"], plates, names, shares, strict=True):
        named = bone in advised
        board.fill(plate, INK if named else (*PAPER, 240), 5)
        color = PAPER if named else INK
        baseline = plate.top + 15.5
        board.text(plate.left + 8, baseline, name, SMALL, color, bold=named)
        board.text(plate.right - 8, baseline, share, SMALL, color, bold=True, align="right")


def draw_bones(board: Board, close: Close, pulling: list[int], on_sheet: OnSheet) -> None:
    """The bones round the place, those that pull it dark."""

    def near(bone: Bone) -> float:
        return float((bone.start + bone.end) @ close.eye.toward)

    bones = sorted(close.bones, key=near)
    for bone in bones:
        if bone.joint not in pulling:
            board.line(on_sheet(bone.start), on_sheet(bone.end), INK, 4.4)
            board.line(on_sheet(bone.start), on_sheet(bone.end), WHITE, 2.2)
    for bone in bones:
        if bone.joint in pulling:
            board.line(on_sheet(bone.start), on_sheet(bone.end), WHITE, 7.5)
            board.line(on_sheet(bone.start), on_sheet(bone.end), INK, 4.5)
    for bone in bones:
        board.dot(on_sheet(bone.start), 4.6, INK)
        board.dot(on_sheet(bone.start), 2.8, WHITE)


def goal(close: Close, joint: int, stage: Stage, on_sheet: OnSheet, picture: Rect) -> Point:
    """Where the line of a bone goes: the middle of what is seen of it, or the edge of the
    picture on its side."""
    own = [bone for bone in stage.bones if bone.joint == joint]
    start = end = stage.joints[joint]
    if own:
        nearest = min(own, key=lambda bone: bendview.away(close.middle, bone))
        start, end = nearest.start, nearest.end
    shares = np.linspace(0.0, 1.0, 41)[:, None]
    points = np.array(on_sheet(start)) * (1.0 - shares) + np.array(on_sheet(end)) * shares
    low = np.array([picture.left, picture.top]) + EDGE
    high = np.array([picture.right, picture.bottom]) - EDGE
    held = ((points > low) & (points < high)).all(axis=1)
    if held.any():
        x, y = points[held].mean(axis=0).tolist()
        return x, y
    kept = points.clip(low, high)
    x, y = kept[np.linalg.norm(points - kept, axis=1).argmin()].tolist()
    return x, y


def draw_words(board: Board, card: Card, own: list[Row], advice: Advice) -> None:
    """Over a close-up what is wrong there, under it by how much and what to do."""
    row, head = own[0], card.head
    numbers = [each["n"] for each in own if "n" in each]
    middle = head.top + 17.0
    # The line from the body comes down here, with or without a number.
    pill = board.pill_width(numbers) if numbers else bendlayout.PLATE
    if numbers:
        board.pill(head.left + pill / 2.0, middle, numbers)
    else:
        board.dot((head.left + pill / 2.0, middle), 4.5, INK)
    x = head.left + pill + 8.0
    right = head.right - draw_score(board, head.right, middle + 5.0, row["score"]) - 10.0
    past = row["score"] > 1.0
    titles = (
        list(dict.fromkeys(TITLES[each["issue"]] for each in own)) if past else ["Within usual"]
    )
    x += board.text(x, middle + 5.0, ", ".join(titles[:2]), TITLE_SIZE, INK, bold=True) + 9.0
    board.text(x, middle + 5.0, where(row), NORMAL, INK, room=right - x)

    text = card.text
    lines = [words(row)]
    if past:
        lines += [advice.text(board.short), command(board, advice, text.width)]
    for index, line in enumerate(lines):
        color = INK if index == 1 else MUTED
        baseline = text.top + 17.0 + bendlayout.CARD_LINE * index
        board.text(text.left, baseline, line, TEXT_SIZE, color, room=text.width)


def draw_score(board: Board, right: float, baseline: float, score: float) -> float:
    """How many times worse than usual, on its color. Returns the width it took."""
    text = f"{fixed(score, bendreport.DIGITS['score'])}×"
    width = board.width(text, NORMAL, True) + 14.0
    chip = Rect(right - width, baseline - 16.0, right, baseline + 6.0)
    under, color = washed(score)
    board.fill(chip, under, 5)
    board.text(right - 7.0, baseline, text, NORMAL, color, bold=True, align="right")
    return width


def washed(score: float) -> tuple[Color, Color]:
    """The heat color of a score, light where it is little, and one to write on it."""
    heat = heat_color(np.array(score))
    share = float(np.interp(score, (1.0, 2.0, 3.0), (0.45, 0.65, 0.92)))
    mixed = heat * share + np.array(PAPER) * (1.0 - share)
    red, green, blue = mixed.astype(int).tolist()
    return (red, green, blue), INK if score < WHITE_FROM else WHITE


def where(row: Row) -> str:
    return f"{row['place']} {row['spot']}" if "spot" in row else row["place"]


def words(row: Row) -> str:
    measure = bendreport.measure_of(row)
    digits = bendreport.DIGITS[measure]
    text = WORDS[measure].format(fixed(row[measure], digits))
    if "was" in row:
        text += f", was {fixed(row['was'], digits)}"
    return f"{text}, usual {fixed(row['usual'], digits)}"


def command(board: Board, advice: Advice, room: float) -> str:
    """The flags that mend a trouble, with … for what has no room; the reply has them whole."""
    if advice.command == "--bind":
        return "--bind, for the whole mesh"
    if advice.zone.startswith("vtx:"):
        advice = advice._replace(zone="vtx:…")
    holders = tuple(map(board.short, advice.holders))
    text = advice._replace(holders=holders).flags(unit_per_cm())
    if board.width(text, TEXT_SIZE) <= room:
        return text
    return advice._replace(holders=("…",)).flags(unit_per_cm())
