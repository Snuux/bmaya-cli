"""The character in the middle of the sheet of `bmaya motion`, at one frame or at each frame of a
film.

`staged` gets everything ready once: the skeleton, its meshes alone in the scene, a camera that
sees every frame, and the order of the charts. `draw_frame` then draws one frame over a copy of
the finished sheet.
"""

from __future__ import annotations

import contextlib
import itertools
import math
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import framespec, motioncamera, motionfigure, motionlayout, motionleaders
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _motionsheet, _sampling
from bmaya_bridge.handlers._board import CLIP, NORMAL, Board, Point
from bmaya_bridge.handlers._common import frame, scene_kept, unit_per_cm
from bmaya_bridge.handlers._images import INK, PAPER
from bmaya_bridge.handlers._motionreport import Body, Measured, is_joint
from bmaya_bridge.handlers._offscreen import ogs_picture, picture_settings
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.handlers._rows import read_points
from bmaya_bridge.handlers._state import holding, parse_frame
from bmaya_bridge.handlers.bones import bind_matrices
from bmaya_bridge.handlers.framing import close_in, placed_camera
from bmaya_bridge.handlers.viewport import offscreen_drawing
from bmaya_bridge.handlers.views import hideable, others_hidden
from bmaya_bridge.motioncheck import reference_size
from bmaya_bridge.motioncompare import Comparison, in_order
from bmaya_bridge.motionfigure import Bone
from bmaya_bridge.motionlayout import Plan, Plot, Rect, fixed, round_ticks, text_number, ticks
from bmaya_bridge.motionleaders import Goal, Leader, Slot
from bmaya_bridge.motionreport import Joint, Report
from bmaya_bridge.projection import Vec, View, project, to_camera

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

LIGHT = "soft"
LENS = 20.0
"""The camera sees this many degrees: a long lens, so that near and far limbs compare."""
CLOSE_MARGIN = 1.02

LABEL_GAP = 12.0
LABEL_ROOM = 150.0
AIR = 56.0
"""Between the labels and the character, for the lines to spread."""
CAPTION = 44.0
NAME_SIZE = 14
MARK = (84, 90, 104)
WHITE = (255, 255, 255)
FLOOR = (176, 183, 195)
TILES = 8
"""At least so many tiles of the ground the character is high."""
FRAMES_A_TILE = 3.0
"""The ground takes at least so many frames to go by a tile: with fewer it seems to go back."""
MESH_SAMPLES = 8
ORDER_SAMPLES = 24

SheetAt = Callable[[int], "QImage"]


class Figure(NamedTuple):
    """The character: its nodes over the clip, the bones to draw and its meshes."""

    body: Body
    bones: list[Bone]
    meshes: list[str]


class Floor(NamedTuple):
    """The grid on the ground, in cm. `middle` is under the character as the camera sees it,
    `tile` is per axis, and `gone` how far the ground has gone by the camera at each frame."""

    middle: np.ndarray
    tile: np.ndarray
    gone: np.ndarray


class Stage(NamedTuple):
    """What stays the same from frame to frame. `report` has its joints in the order of the
    charts in `plan`; `ends` holds per joint the nodes its line goes to the middle of.

    `view` is that of the camera at `stand`, in scene units. It moves along `path`, in cm, without
    turning, so a point is seen at a frame where the point less the path is seen from `stand`."""

    report: Report
    plan: Plan
    figure: Figure
    ends: list[tuple[str, str]]
    camera: str
    stand: Vec
    path: np.ndarray
    view: View
    picture: Rect
    floor: Floor


def frame_index(report: Report, asked: str) -> int:
    """The place of the frame to show among those sampled."""
    if not asked:
        return motionfigure.default_frame(report)
    at = parse_frame(asked)
    frames = report.frames
    nearest = min(range(len(frames)), key=lambda index: abs(frames[index] - at))
    if abs(frames[nearest] - at) > 1e-3:
        raise BridgeError(
            f"Frame {frame(at)} is not one of the frames of this report, "
            f"{framespec.as_spec(frames)}.",
            hint=f"The nearest one is --at {frame(frames[nearest])}.",
        )
    return nearest


def figure_of(measured: Measured) -> Figure | None:
    """The skeleton the measured joints are in; None when they are in none."""
    skeletons = [body for body in measured.bodies if is_joint(next(iter(body.nodes)))]
    if not skeletons:
        return None
    nodes = {path: node for body in skeletons for path, node in body.nodes.items()}
    rest = {path: place for body in skeletons for path, place in body.rest.items()}

    joints = [path for path in nodes if is_joint(path)]
    _, clusters = bind_matrices(joints)
    weighted: set[str] = set()
    shapes = cmds.listRelatives(joints, shapes=True, noIntermediate=True, fullPath=True) or []
    below = cmds.listRelatives(joints, allDescendents=True, fullPath=True, type="mesh") or []
    for cluster in clusters:
        moving = cmds.skinCluster(cluster, query=True, weightedInfluence=True) or []
        weighted.update(cmds.ls(moving, long=True))
        shapes += cmds.skinCluster(cluster, query=True, geometry=True) or []
    meshes = [
        shape
        for shape in cmds.ls(shapes + below, long=True, type="mesh", noIntermediate=True)
        if _sampling.dag_path(shape).isVisible()
    ]

    measured_paths = [path for body in skeletons for path in body.measured]
    feet = [path for body in skeletons for path in body.contacts]
    up = _sampling.up_index()
    bones = motionfigure.drawn_bones(nodes, rest, measured_paths, feet, weighted, up)
    body = Body(nodes, rest, measured_paths, feet)
    return Figure(body, bones, list(dict.fromkeys(meshes))) if bones else None


@contextlib.contextmanager
def sheets(
    measured: Measured,
    compared: Comparison | None,
    ground: float,
    indices: list[int],
    width: int,
) -> Iterator[SheetAt]:
    """Draws the sheet at any of these frames, each time over the same charts and before the same
    camera. What has no skeleton is not drawn, and its charts take the whole width. `ground` is in
    cm. The scene is as before when it ends."""
    figure = figure_of(measured)
    with contextlib.ExitStack() as stack:
        stage = None
        report = measured.report
        if figure:
            stage = stack.enter_context(staged(measured, compared, figure, ground, indices))
            report, plan = stage.report, stage.plan
        else:
            plan = motionlayout.plan(report, compared=compared)
        blank = _motionsheet.draw(report, plan, width)

        def paint(index: int) -> QImage:
            image = blank.copy()
            if stage:
                draw_frame(image, stage, index)
                return image
            with board_over(image, report) as board:
                draw_marks(board, report, plan, index)
            return image

        yield paint


@contextlib.contextmanager
def staged(
    measured: Measured,
    compared: Comparison | None,
    figure: Figure,
    ground: float,
    indices: list[int],
) -> Iterator[Stage]:
    """The character alone before a camera that sees it whole at all these frames."""
    body = figure.body
    up = _sampling.up_index()
    report = measured.report
    ends = [line_end(figure, joint) for joint in report.joints[: motionlayout.MAX_CHARTS]]
    first = motionfigure.top_down(body.rest, [start for start, _ in ends], up)
    report, compared = joints_first(report, compared, first)
    plan = motionlayout.plan(report, stage=True, compared=compared)
    ends = [ends[at] for at in first]

    sides = {joint.side for joint in plan.joints}
    trunk = figure.bones[0].start
    toward = motionfigure.look_from(body.nodes, body.rest, body.contacts, trunk, sides, up, indices)
    path = camera_path(figure, report, up)
    with scene_kept(), picture_settings({}), contextlib.ExitStack() as stack:
        points = figure_points(figure, ends, report.frames, path, indices, (toward, up))
        camera = stack.enter_context(placed_camera(place_before(points, toward)))
        close_in(camera, points * unit_per_cm(), CLOSE_MARGIN)
        if figure.meshes:
            lights = hideable(cmds.ls(lights=True, long=True) or [])
            stack.enter_context(holding(others_hidden(figure.meshes) + lights, None))
            stack.enter_context(offscreen_drawing(camera, LIGHT))

        view = _sampling.camera_view(camera, 1, 1)
        stage = Stage(
            report=report,
            plan=plan,
            figure=figure,
            ends=ends,
            camera=camera,
            stand=tuple(cmds.xform(camera, query=True, worldSpace=True, translation=True)),
            path=path,
            view=view,
            picture=fitted(points, view, figure_area(plan)),
            floor=floor_under(figure, measured, points, path, indices, ground, up),
        )
        seen = [goals(stage, index) for index in framespec.thin(indices, ORDER_SAMPLES)]
        order = motionleaders.best_order(slots(plan), seen, bend_of(plan))
        report, compared = joints_first(report, compared, order)
        yield stage._replace(
            report=report,
            plan=motionlayout.plan(report, stage=True, compared=compared),
            ends=[ends[at] for at in order],
        )


def camera_path(figure: Figure, report: Report, up: int) -> np.ndarray:
    body = figure.body
    trunk = body.nodes[figure.bones[0].start].positions
    size = reference_size([place.position for place in body.rest.values()])
    step = report.frames[1] - report.frames[0]
    return np.array(motioncamera.follow(trunk, size, up, report.fps / step, report.loop))


def floor_under(
    figure: Figure,
    measured: Measured,
    points: np.ndarray,
    path: np.ndarray,
    indices: list[int],
    ground: float,
    up: int,
) -> Floor:
    """The grid goes with the ground of a cycle in place. Under one that walks away it stands in
    the world whatever its feet do, for them to be seen to slip."""
    nodes = figure.body.nodes
    ends = np.array([nodes[bone.end].positions for bone in figure.bones])
    places = (ends - path)[:, indices].reshape(-1, 3)
    middle = (places.min(axis=0) + places.max(axis=0)) / 2.0
    middle[up] = ground

    frames = np.array(measured.report.frames)
    gone = path if path.any() else np.outer(frames[0] - frames, measured.belt)
    fastest = np.abs(np.diff(gone, axis=0)).max(axis=0)
    travel = np.abs(gone[-1] - gone[0])
    tile = np.full(3, round_ticks(0.0, float(np.ptp(points, axis=0).max()), TILES)[1])
    for axis in range(3):
        while len(indices) > 1 and tile[axis] < FRAMES_A_TILE * fastest[axis]:
            tile[axis] *= 2.0
        if measured.report.loop and travel[axis] > tile[axis]:
            # Whole tiles a cycle, for the grid not to jump when the film starts over.
            tile[axis] = travel[axis] / int(travel[axis] / tile[axis])
    return Floor(middle, tile, gone)


def joints_first(
    report: Report, compared: Comparison | None, first: list[int]
) -> tuple[Report, Comparison | None]:
    """The report with the joints at these places before the others, and its samples with them."""
    order = first + [at for at in range(len(report.joints)) if at not in first]
    report = report._replace(joints=[report.joints[at] for at in order])
    return report, in_order(compared, order) if compared else None


def line_end(figure: Figure, joint: Joint) -> tuple[str, str]:
    path = next(path for path, node in figure.body.nodes.items() if node.name == joint.name)
    if joint.kind == "ground":
        return path, motionfigure.tilted_part(figure.bones, path)
    return path, path


def figure_points(
    figure: Figure,
    ends: list[tuple[str, str]],
    frames: list[float],
    path: np.ndarray,
    indices: list[int],
    sight: tuple[Vec, int],
) -> np.ndarray:
    """Every point of the character that has to be in the picture as the camera sees it, in cm:
    the joints at all these frames, and the meshes at those where the joints reach furthest."""
    nodes = figure.body.nodes
    used = {path for bone in figure.bones for path in bone[:2]} | {path for path, _ in ends}
    joints = (np.array([nodes[name].positions for name in used]) - path)[:, indices]
    clouds = [joints.reshape(-1, 3)]
    if figure.meshes:
        for index in reaching(joints, indices, sight):
            cmds.currentTime(frames[index], update=True)
            clouds += [np.array(read_points(shape)) - path[index] for shape in figure.meshes]
    return np.concatenate(clouds)


def reaching(joints: np.ndarray, indices: list[int], sight: tuple[Vec, int]) -> list[int]:
    """The frames in which the joints go furthest to a side of the picture, and some between."""
    toward, up = sight
    high = np.eye(3)[up]
    found = set(framespec.thin(indices, MESH_SAMPLES))
    for along in (joints @ np.cross(high, toward), joints @ high):
        found |= {indices[along.min(axis=0).argmin()], indices[along.max(axis=0).argmax()]}
    return sorted(found)


def place_before(points: np.ndarray, toward: Vec) -> dict[str, object]:
    """A camera on that side of the points and turned to them; `close_in` brings it nearer."""
    middle = (points.min(axis=0) + points.max(axis=0)) / 2.0 * unit_per_cm()
    away = float(np.ptp(points, axis=0).max()) * unit_per_cm() * 4.0
    return {"at": (middle + np.array(toward) * away).tolist(), "to": middle.tolist(), "fov": LENS}


def figure_area(plan: Plan) -> Rect:
    stage = plan.places.stage
    assert stage is not None
    return Rect(bend_of(plan) + AIR, stage.top + 6.0, stage.right, stage.bottom - CAPTION)


def fitted(points: np.ndarray, view: View, area: Rect) -> Rect:
    """Where the square picture of the view goes for the points to fill the area."""
    matrix = np.array(view.inverse).reshape(4, 4)
    seen = points @ matrix[:3, :3] + matrix[3, :3]
    across = seen[:, 0] / -seen[:, 2]
    high = seen[:, 1] / -seen[:, 2]
    u = (across - view.left) / (view.right - view.left)
    v = 1.0 - (high - view.bottom) / (view.top - view.bottom)
    side = min(area.width / float(np.ptp(u)), area.height / float(np.ptp(v)))
    left = (area.left + area.right) / 2.0 - side * float(u.min() + u.max()) / 2.0
    top = (area.top + area.bottom) / 2.0 - side * float(v.min() + v.max()) / 2.0
    return Rect(left, top, left + side, top + side)


def bend_of(plan: Plan) -> float:
    return plan.places.timeline.right + LABEL_GAP + LABEL_ROOM


def slots(plan: Plan) -> list[Slot]:
    return [Slot(plot.rect.top, plot.rect.bottom) for plot in plan.angles]


def goals(stage: Stage, index: int) -> list[Goal]:
    """Where the line of each chart goes at a frame, and the height of the value it leaves from."""
    found = []
    for joint, plot, ends in zip(stage.plan.joints, stage.plan.angles, stage.ends, strict=True):
        share = (joint.angle[index] - plot.low) / (plot.high - plot.low)
        middle = sum(joint_place(stage, path, index) for path in ends) / 2.0
        found.append(Goal(share, on_sheet(stage, middle)))
    return found


def joint_place(stage: Stage, path: str, index: int) -> np.ndarray:
    """Where the camera sees a joint at a frame, in cm."""
    return np.array(stage.figure.body.nodes[path].positions[index]) - stage.path[index]


def on_sheet(stage: Stage, point: np.ndarray) -> Point:
    x, y, z = point.tolist()
    pixel = project((x, y, z), stage.view, 1, 1)
    assert pixel is not None, "the camera stands before everything it shows"
    left, top, right, _ = stage.picture
    return left + pixel[0] * (right - left), top + pixel[1] * (right - left)


@contextlib.contextmanager
def board_over(image: QImage, report: Report) -> Iterator[Board]:
    """A pen on a finished sheet, in the places of its plan whatever its size."""
    painter = qt_gui().QPainter(image)
    scale = image.width() / motionlayout.WIDTH
    painter.scale(scale, scale)
    try:
        yield Board(painter, motionlayout.namespace(report))
    finally:
        painter.end()


def draw_frame(image: QImage, stage: Stage, index: int) -> None:
    """The character at a frame over a finished sheet, and the frame marked on its charts."""
    report, plan = stage.report, stage.plan
    picture = None
    if stage.figure.meshes:
        side = math.ceil(stage.picture.width * image.width() / motionlayout.WIDTH)
        moved = np.array(stage.stand) + stage.path[index] * unit_per_cm()
        cmds.xform(stage.camera, worldSpace=True, translation=moved.tolist())
        picture = clean_edges(ogs_picture(stage.camera, report.frames[index], (side, side)))

    left = plan.places.timeline.right + 6.0
    lines = motionleaders.leaders(slots(plan), goals(stage, index), left, bend_of(plan))
    with board_over(image, report) as board:
        draw_marks(board, report, plan, index)
        draw_ground(board, stage, index)
        if picture:
            board.painter.setRenderHint(board.gui.QPainter.SmoothPixmapTransform)
            place = stage.picture
            where = board.core.QRectF(place.left, place.top, place.width, place.height)
            board.painter.drawImage(where, picture)
        # A far joint that is not measured would read as one of a red bone it lies over.
        draw_bones(board, stage, index, lit=False)
        draw_joints(board, stage, index, lit=False)
        draw_bones(board, stage, index, lit=True)
        draw_lines(board, lines)
        draw_joints(board, stage, index, lit=True)
        draw_labels(board, stage, lines, index)
        draw_caption(board, stage, index)


def clean_edges(rendered: QImage) -> QImage:
    """The picture without a bright rim. The renderer mixes an edge with black before it makes
    the colors those of the screen, so there they are lighter than what they cover; they are
    taken from the solid pixels beside."""
    kind = qt_gui().QImage
    image = rendered.convertToFormat(kind.Format_ARGB32)
    wide, high = image.width(), image.height()
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(high, wide, 4).copy()
    rows, columns = np.nonzero((pixels[..., 3] > 0) & (pixels[..., 3] < 255))
    edge = pixels[rows, columns].astype(float)
    cover = edge[:, 3:] / 255.0

    solid = np.zeros((len(rows), 1))
    color = np.zeros((len(rows), 3))
    for down, right in itertools.product((-1, 0, 1), repeat=2):
        near = pixels[np.clip(rows + down, 0, high - 1), np.clip(columns + right, 0, wide - 1)]
        counts = near[:, 3:] == 255
        solid += counts
        color += near[:, :3] * counts
    alone = np.minimum(edge[:, :3] * np.sqrt(cover), edge[:, 3:])
    pixels[rows, columns, :3] = np.where(solid, color / np.maximum(solid, 1.0) * cover, alone)
    made = kind(pixels.tobytes(), wide, high, wide * 4, kind.Format_ARGB32_Premultiplied)
    return made.copy()


def draw_marks(board: Board, report: Report, plan: Plan, index: int) -> None:
    """The frame on everything that has a time axis, and the values it has there."""
    place = plan.axis.place(report.frames[index])
    fast = motionlayout.fastest(plan.joints)
    curves = [joint.angle for joint in plan.joints] + [fast.speed]
    charts = [*plan.angles, plan.speed]
    for plot in charts + plan.bars:
        x = plot.x(place)
        board.line((x, plot.rect.top), (x, plot.rect.bottom), (*PAPER, 200), 4.0)
        board.line((x, plot.rect.top), (x, plot.rect.bottom), MARK, 1.6)
    for plot, values in zip(charts, curves, strict=True):
        at = plot.x(place), plot.y(values[index])
        board.dot(at, 7.0, PAPER)
        board.dot(at, 5.0, CLIP)
    _motionsheet.draw_numbers(board, report, plan)

    for ruler in plan.rulers:
        written = _motionsheet.ruler_marks(ruler, plan.axis)
        draw_flag(board, ruler, ruler.rect.top + 13, place, report.frames[index], written)
    if not plan.axis.cyclic:
        for plot in plan.ends:
            written = _motionsheet.axis_marks(plot, plan.axis)
            draw_flag(board, plot, plot.rect.bottom + 17, place, report.frames[index], written)


def draw_flag(
    board: Board,
    plot: Plot,
    baseline: float,
    place: float,
    at: float,
    written: list[tuple[float, str]],
) -> None:
    """The number of the frame on an axis, in place of the numbers `written` there."""
    text = text_number(at)
    half = board.width(text, bold=True) / 2.0 + 6.0
    x = min(max(plot.x(place), plot.rect.left + half - 4), plot.rect.right - half + 4)
    top, bottom = baseline - 13.5, baseline + 4.5
    for other, number in written:
        reach = board.width(number) / 2.0 + 1.0
        if abs(other - x) < half + reach:
            board.fill(Rect(other - reach, top, other + reach, bottom), PAPER)
    board.fill(Rect(x - half, top, x + half, bottom), INK, 4)
    board.text(x, baseline, text, color=PAPER, bold=True, align="middle")


def draw_ground(board: Board, stage: Stage, index: int) -> None:
    """A grid on the ground that fades away from the character to the edges of its part of the
    sheet. There is none under a character too high above it."""
    up = _sampling.up_index()
    level = [axis for axis in range(3) if axis != up]
    middle, tile, gone = stage.floor
    center = on_sheet(stage, middle)
    above = on_sheet(stage, middle + np.eye(3)[up])
    area = figure_area(stage.plan)
    wide, high = (area.width + AIR) / 2.0, area.bottom + CAPTION - center[1]
    if high <= 0.0:
        return

    def faded(at: Point) -> float:
        out = ((at[0] - center[0]) / wide) ** 2 + ((at[1] - center[1]) / high) ** 2
        return min(max(2.0 - 2.0 * out, 0.0), 1.0)

    reach = wide / math.dist(center, above)
    for along, across in (level, level[::-1]):
        by = float(gone[index][across])
        side = float(middle[across])
        for place in ticks(side + by - reach, side + by + reach, float(tile[across])):
            away = place - by - side
            half = math.sqrt(max(reach**2 - away**2, 0.0))
            points = np.tile(middle, (25, 1))
            points[:, along] += np.linspace(-half, half, 25)
            points[:, across] += away
            seen = [on_sheet(stage, point) for point in points]
            for start, end in zip(seen, seen[1:], strict=False):
                board.line(start, end, (*FLOOR, round(255 * faded(end))), 1.0)


def draw_lines(board: Board, lines: list[Leader]) -> None:
    for line in lines:
        board.path(list(line), (*PAPER, 200), 4.0)
    for line in lines:
        board.path(list(line), INK, 1.3)


def draw_bones(board: Board, stage: Stage, index: int, lit: bool) -> None:
    """The bones of the measured joints, or the others, the near ones last."""
    core = WHITE if stage.figure.meshes else INK

    def depth(bone: Bone) -> float:
        ends = [joint_place(stage, path, index).tolist() for path in bone[:2]]
        return sum(to_camera(end, stage.view.inverse)[2] for end in ends)

    for bone in sorted((bone for bone in stage.figure.bones if bone.lit == lit), key=depth):
        start, end = (on_sheet(stage, joint_place(stage, path, index)) for path in bone[:2])
        board.line(start, end, WHITE if lit else INK, 7.0 if lit else 5.0)
        board.line(start, end, CLIP if lit else core, 4.0 if lit else 2.6)


def draw_joints(board: Board, stage: Stage, index: int, lit: bool) -> None:
    """The measured joints and the ends of their bones, or the others."""
    bones = stage.figure.bones
    measured = {*stage.figure.body.measured, *(bone.start for bone in bones if bone.lit)}
    on_lit = measured | {bone.end for bone in bones if bone.lit}
    joints = dict.fromkeys(path for bone in bones for path in bone[:2])
    for path in joints:
        if (path in on_lit) == lit:
            at = on_sheet(stage, joint_place(stage, path, index))
            board.dot(at, 6.0, CLIP if path in measured else INK)
            board.dot(at, 4.0, WHITE)


def draw_labels(board: Board, stage: Stage, lines: list[Leader], index: int) -> None:
    joints = stage.plan.joints
    values = [degrees(joint.angle[index]) for joint in joints]
    # The room of the widest value there is, for the names to be cut alike at every frame.
    widest = [degrees(value) for joint in joints for value in (min(joint.angle), max(joint.angle))]
    taken = max(board.width(value, NORMAL, True) for value in widest) + 8.0
    names = [_motionsheet.joint_label(board, joint) for joint in joints]
    names = board.cut(names, lines[0].bend[0] - lines[0].start[0] - 8.0 - taken, NAME_SIZE)
    for name, value, joint, line in zip(names, values, joints, lines, strict=True):
        left, y = line.start
        board.dot((left, y), 3.5, CLIP)
        board.text(line.bend[0], y - 6, value, NORMAL, INK, bold=True, align="right")
        board.text(left + 8, y - 6, name, NAME_SIZE, INK)
        if joint.kind == "ground":
            board.dot(line.joint, 4.5, WHITE)
            board.dot(line.joint, 3.0, CLIP)


def degrees(value: float) -> str:
    return fixed(value, 1) + "°"


def draw_caption(board: Board, stage: Stage, index: int) -> None:
    """The frame under the character, and the issues it is in."""
    report = stage.report
    at = report.frames[index]
    phase = f"phase {fixed(report.cycle.phase[index], 2)}" if report.cycle else ""
    numbers = [
        number
        for number, issue in enumerate(report.issues, start=1)
        if any(first <= at <= last for first, last in motionlayout.issue_spans(issue))
    ]
    # It begins where the widest number of a frame has it, so that it stands still in a film.
    title = max(board.width(caption(each), 16, True) for each in report.frames) + 12.0
    wide = title + (board.width(phase, NORMAL) + 12.0 if phase else 0.0) - 12.0
    area = figure_area(stage.plan)
    x = (area.left + area.right - wide) / 2.0
    baseline = area.bottom + CAPTION - 8.0
    pill = board.pill_width(numbers) if numbers else 0.0
    end = x + wide + (12.0 + pill if numbers else 0.0)
    board.fill(Rect(x - 10, baseline - 19, end + 10, baseline + 9), PAPER, 6)
    board.text(x, baseline, caption(at), 16, INK, bold=True)
    if phase:
        board.text(x + title, baseline, phase, NORMAL)
    if numbers:
        board.pill(end - pill / 2.0, baseline - 5.0, numbers)


def caption(at: float) -> str:
    return f"Frame {text_number(at)}"
