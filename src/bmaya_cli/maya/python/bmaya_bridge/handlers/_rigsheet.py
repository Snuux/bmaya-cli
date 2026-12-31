"""The sheet of `rig --limits`: the character in the worst states, its bones before and after, the
joint that fails ringed."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import riglimits, softrender
from bmaya_bridge.handlers import _clay, _finish, _images, _riglimbs, _sampling, views
from bmaya_bridge.handlers._board import CLIP, INK, ISSUE, MUTED, SAMPLE, Board
from bmaya_bridge.handlers._common import hex_color, rnd, unit_per_cm
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.handlers._rigtrip import Trouble, is_turn, joint_name, measured
from bmaya_bridge.handlers._rows import Box, in_unit, read_corner_normals, read_points
from bmaya_bridge.handlers._skin import clusters_of
from bmaya_bridge.projection import Vec, View, project

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

TILES = 6
LARGEST_TILE = 900
AROUND_LIMB = 0.25
TITLE = 17
DETAIL = 15
CAPTION = 58
# A side view hides the other half of the body, so it has to show the trouble clearly better.
VIEW_WEIGHTS = {"front": 1.0, "left": 0.85, "right": 0.85, "top": 0.7}


class State(NamedTuple):
    """What a tile shows, in centimeters."""

    points: list[list[Vec]]
    normals: list[np.ndarray]
    control: np.ndarray


def draw(
    troubles: list[Trouble], furthest: list[Trouble], finder: _riglimbs.Finder, longest: int
) -> dict[str, Any]:
    chosen = (troubles or furthest)[:TILES]
    columns = min(len(chosen), 2 if len(chosen) in (2, 4) else 3)
    tile = min(longest // columns, LARGEST_TILE)
    meshes, note = shown_meshes(finder, len(chosen))
    tiles = [
        ("", tile_of(trouble, finder, meshes, tile, number + 1))
        for number, trouble in enumerate(chosen)
    ]
    path = _images.new_image_path("rig")
    footer = _images.legend_strip(legend(bool(troubles)), columns * tile, tile)
    lines = math.ceil(len(tiles) / columns)
    heights = [tile + CAPTION] * lines
    width, height = _images.compose_sheet(
        tiles, columns, (tile, tile + CAPTION), path, footer, heights
    )
    result: dict[str, Any] = {"path": path, "width": width, "height": height}
    if note:
        result["note"] = note
    return result


def legend(failing: bool) -> list[dict[str, Any]]:
    entries = [
        ("the limb before", SAMPLE),
        ("the limb in this state", CLIP),
        ("the control", INK),
    ]
    if failing:
        entries.append(("how far the joint is off", ISSUE))
    return [{"name": name, "color": hex_color(color)} for name, color in entries]


def shown_meshes(finder: _riglimbs.Finder, tiles: int) -> tuple[list[str], str]:
    """The visible meshes that follow the skeleton."""
    joints = set(finder.skeleton.paths)
    meshes = []
    work = 0
    left = 0
    for shape in cmds.ls(type="mesh", long=True, noIntermediate=True) or []:
        if not _sampling.dag_path(shape).isVisible() or not follows(shape, joints):
            continue
        triangles = int(cmds.polyEvaluate(shape, triangle=True)) * tiles
        if work + triangles > views.MAX_WORK:
            left += 1
            continue
        work += triangles
        meshes.append(shape)
    note = f"meshes too heavy for the picture, left out: {left}" if left else ""
    return meshes, note


def follows(shape: str, joints: set[str]) -> bool:
    if any(shape.startswith(joint + "|") for joint in joints):
        return True
    influences: list[str] = []
    for cluster in clusters_of(shape):
        influences += cmds.ls(cmds.skinCluster(cluster, query=True, influence=True), long=True)
    return not joints.isdisjoint(influences)


def hold(trouble: Trouble, finder: _riglimbs.Finder, meshes: list[str]) -> State:
    """Walks the control the way it went when the trouble was found, and reads the scene there."""
    dags = [finder.skeleton.dags[joint] for joint in trouble.part.joints]
    with _riglimbs.lifted(trouble.control) as control:
        for values in trouble.trail:
            control.set(values)
            _riglimbs.read_pose(dags)
        return State(
            [read_points(shape) for shape in meshes],
            [read_corner_normals(shape) for shape in meshes],
            _riglimbs.place_of(trouble.control),
        )


def tile_of(
    trouble: Trouble, finder: _riglimbs.Finder, meshes: list[str], tile: int, number: int
) -> QImage:
    state = hold(trouble, finder, meshes)
    limb = trouble.part.limb
    drawn = sorted({joint for chain in limb.chains for joint in chain} | {trouble.find.joint})
    drawn += [int(limb.parents[joint]) for joint in drawn if limb.parents[joint] >= 0]
    spots = np.vstack([trouble.find.was.at[drawn], trouble.find.now.at[drawn], state.control[None]])
    box = around(spots, finder.size)
    whole = views.points_box(state.points) if meshes else None

    entry = views.Tile("state", best_view(trouble, finder), False)
    per_unit = unit_per_cm()
    with views.view_cameras(
        [entry], in_unit(box, per_unit), None, in_unit(whole or box, per_unit)
    ) as cameras:
        view = _sampling.camera_view(cameras[entry.label], tile, tile)
    image = body(state, meshes, view, tile)
    return captioned(image, trouble, state, finder, view, number)


def around(spots: np.ndarray, size: float) -> Box:
    room = AROUND_LIMB * size / 2.0
    low = spots.min(axis=0) - room
    high = spots.max(axis=0) + room
    return tuple(low.tolist()), tuple(high.tolist())


def best_view(trouble: Trouble, finder: _riglimbs.Finder) -> str:
    """The side that shows best how far the joint is off, and how the limb lies."""
    joint = trouble.find.joint
    gap = trouble.find.now.at[joint] - place_before(trouble)
    chain = max(trouble.part.limb.chains, key=len)
    line = trouble.find.now.at[chain[-1]] - trouble.find.now.at[chain[0]]
    up = _sampling.up_index()
    middle = float(finder.rest.at[:, 0].mean())
    side = "left" if trouble.find.was.at[joint][0] < middle else "right"
    hidden = {"front": 3 - up, side: 0, "top": up}

    def shown(name: str) -> float:
        seen = 0.0
        for vector, weight in ((gap, 1.0), (line, 0.5)):
            length = float(np.linalg.norm(vector))
            if length > 1e-6:
                flat = np.delete(vector, hidden[name])
                seen += weight * float(np.linalg.norm(flat)) / length
        return seen * VIEW_WEIGHTS[name]

    return max(hidden, key=shown)


def place_before(trouble: Trouble) -> np.ndarray:
    """Where the joint should be: on its parent as it is now, or where it was a step before."""
    find, limb = trouble.find, trouble.part.limb
    over = int(limb.parents[find.joint])
    if find.what != riglimits.PULLED or over < 0:
        return find.was.at[find.joint]
    return find.now.at[over] + limb.sockets[find.joint] @ find.now.axes[over]


def body(state: State, meshes: list[str], view: View, tile: int) -> QImage:
    if not meshes:
        gui = qt_gui()
        image = gui.QImage(tile, tile, gui.QImage.Format_RGB32)
        image.fill(gui.QColor(*_images.PAPER))
        return image
    scale = 2 if tile <= views.SMOOTH_TILE else 1
    parts = [
        views.read_part(shape, index, False, state.points[index])
        for index, shape in enumerate(meshes)
    ]
    corners = [views.read_triangle_corners(shape) for shape in meshes]
    canvas = _clay.draw(parts, state.normals, corners, view, tile * scale)
    _finish.finish(canvas, view, scale)
    return views.to_image(canvas, tile)


def captioned(
    image: QImage,
    trouble: Trouble,
    state: State,
    finder: _riglimbs.Finder,
    view: View,
    number: int,
) -> QImage:
    gui = qt_gui()
    tile = image.width()
    out = gui.QImage(tile, tile + CAPTION, gui.QImage.Format_RGB32)
    out.fill(gui.QColor(*_images.PAPER))
    painter = gui.QPainter(out)
    try:
        painter.drawImage(0, CAPTION, image)
        painter.setClipRect(0, CAPTION, tile, tile)
        painter.translate(0, CAPTION)
        board = Board(painter, "")
        draw_limb(board, trouble, state, view, tile)
        painter.resetTransform()
        painter.setClipping(False)
        title, detail = caption(trouble, finder)
        board.text(14, 24, f"{number}  {title}", TITLE, INK, bold=True, room=tile - 28)
        board.text(14, 46, detail, DETAIL, MUTED, room=tile - 28)
    finally:
        painter.end()
    return out


def caption(trouble: Trouble, finder: _riglimbs.Finder) -> tuple[str, str]:
    unit = cmds.currentUnit(query=True, linear=True)
    find, limb = trouble.find, trouble.part.limb
    turn = is_turn(trouble.direction)
    at = f"{measured(find.offset, turn)} {'deg' if turn else unit}"
    title = f"{trouble.name}  {trouble.direction} {at}"
    joint = joint_name(trouble.part, find.joint, finder)
    size = f"{measured(find.size)} {unit}"
    if find.what == riglimits.PULLED:
        over = joint_name(trouble.part, int(limb.parents[find.joint]), finder)
        return title, f"{joint} is {size} off {over}"
    if find.what == riglimits.JUMP:
        return title, f"{joint} jumps {size}, turns {rnd(find.degrees, 0)} deg"
    if find.what == riglimits.NOT_BACK:
        return title, f"{joint} comes back {size} off, turned {rnd(find.degrees, 0)} deg"
    return title, "nothing came apart; the limb at the end of its reach"


def draw_limb(board: Board, trouble: Trouble, state: State, view: View, tile: int) -> None:
    find, limb = trouble.find, trouble.part.limb

    def pixel(at: np.ndarray) -> tuple[float, float]:
        return project(tuple(at.tolist()), view, tile, tile) or (0.0, 0.0)

    bones = {
        (one, other)
        for chain in limb.chains
        for one, other in zip(chain[:-1], chain[1:], strict=True)
    }
    top = {chain[0] for chain in limb.chains} | {find.joint}
    bones |= {(int(limb.parents[joint]), joint) for joint in top if limb.parents[joint] >= 0}
    for pose, color, width in ((find.was, SAMPLE, 2.5), (find.now, CLIP, 4.0)):
        for one, other in sorted(bones):
            board.line(pixel(pose.at[one]), pixel(pose.at[other]), color, width)
        for joint in sorted({joint for bone in bones for joint in bone}):
            board.dot(pixel(pose.at[joint]), width + 1.0, color)

    x, y = pixel(state.control)
    for color, width in ((_images.PAPER, 6.0), (INK, 2.5)):
        board.line((x - 8, y), (x + 8, y), color, width)
        board.line((x, y - 8), (x, y + 8), color, width)
    if find.what:
        joint = pixel(trouble.find.now.at[find.joint])
        board.line(pixel(place_before(trouble)), joint, ISSUE, 3.0)
        ring(board, joint)


def ring(board: Board, at: tuple[float, float]) -> None:
    painter = board.painter
    painter.setBrush(board.core.Qt.NoBrush)
    for color, width in ((softrender.BACKGROUND, 6.5), (ISSUE, 3.5)):
        painter.setPen(board.gui.QPen(board.gui.QColor(*color), width))
        painter.drawEllipse(board.core.QPointF(*at), 15.0, 15.0)
