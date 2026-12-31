from __future__ import annotations

import contextlib
import math
import os
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import softrender, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import (
    _checker,
    _clay,
    _finish,
    _highlight,
    _images,
    _offscreen,
    _paint,
    _pixels,
    _sampling,
    _state,
    _zebra,
    viewport,
)
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    hex_color,
    int_param,
    rnd,
    rnd_list,
    scene_kept,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers._rows import (
    MAX_ROWS,
    Box,
    grown,
    in_unit,
    plan_rows,
    read_points,
    read_rows,
)
from bmaya_bridge.handlers.framing import aim, close_in, zoom_in
from bmaya_bridge.handlers.mesh import has_geometry, target_meshes
from bmaya_bridge.projection import Vec, View, project

if TYPE_CHECKING:
    from PySide6.QtGui import QImage, QPainter

VIEWS = ("front", "back", "left", "right", "top", "bottom", "persp", "persp-back")
DEFAULT_VIEWS = ("front", "right", "top", "persp")
# Names agents have guessed for a view, and what the error offers instead.
GUESSED_VIEWS = {"side": "left or right", "perspective": "persp"}
# Camera rotations in a Y-up world; a Z-up scene turns the whole rig.
ROTATIONS = {
    "front": (0.0, 0.0, 0.0),
    "back": (0.0, 180.0, 0.0),
    "right": (0.0, 90.0, 0.0),
    "left": (0.0, -90.0, 0.0),
    "top": (-90.0, 0.0, 0.0),
    "bottom": (90.0, 0.0, 0.0),
    "persp": (-25.0, 35.0, 0.0),
    "persp-back": (-25.0, 215.0, 0.0),
}
# The view whose camera sits on the plus side of each world axis, by up axis.
SECTION_VIEWS = {1: ("right", "top", "front"), 2: ("right", "back", "top")}
STYLES = (*softrender.STYLES, *_pixels.STYLES, "shaded")
WIRELESS = ("silhouette", *_pixels.STYLES)
# In the other styles a color is the message, and a darker one would say something else.
SHADED_BY_DEPTH = ("parts", "materials", "clay")
AXES = "xyz"
RIG = "bmaya_views"
ORTHO_MARGIN = 1.3
SMOOTH_TILE = 800
SMOOTH_WORK = 600_000
MAX_WORK = 3_000_000
DRAW_SECONDS = 30.0
FIT_STAND = 0.25
"""A perspective camera of a close-up stands where it would see this share of the model."""
FIT_LEAST = 0.005
FIT_POINT = 0.1
"""Shares of the model that a small place and a place without a size are framed with."""
MEASURE_GAP = 14
ON_LIGHT = (104, 112, 126)
ON_DARK = (235, 235, 235)

Label = tuple[Vec, str, tuple[int, int, int]]


class Tile(NamedTuple):
    label: str
    view: str
    section: bool


class Section(NamedTuple):
    axis: int
    position: float


def parse_views(raw: str) -> list[str]:
    if not raw:
        return list(DEFAULT_VIEWS)
    if raw.lower() == "all":
        return list(VIEWS)
    names = [name.strip().lower() for name in raw.split(",") if name.strip()]
    unknown = [name for name in names if name not in VIEWS]
    if unknown or not names:
        wrong = unknown[0] if unknown else raw
        meant = GUESSED_VIEWS.get(wrong)
        raise BridgeError(
            f"Unknown view '{wrong}'.",
            hint=(f"Did you mean {meant}? " if meant else "")
            + "Use --views with names from: "
            + ", ".join(VIEWS)
            + ", or --views all.",
        )
    return list(dict.fromkeys(names))


def parse_style(raw: str) -> str:
    style = raw.lower() or "parts"
    if style not in STYLES:
        raise BridgeError(
            f"Unknown style '{raw}'.",
            hint="Use --style parts (a color per mesh, edges on top), silhouette, xray "
            "(see through to the inside), materials (a color per material), "
            "weights --joint J (one joint's skin weights), "
            "influence (a color per joint), wire (edges alone), clay (plain grey under a soft "
            "light), zebra (reflection stripes, to see dents and creases), "
            "checker (squares on the UVs, to see how a texture lies) "
            "or shaded (Maya's own render with materials).",
        )
    return style


def parse_section(raw: str, box: Box, whole: Box) -> Section | None:
    """The cut that `--section` names: through the middle of the box, or anywhere in the whole."""
    if not raw:
        return None
    name, _, value = raw.lower().partition("=")
    name = name.strip()
    if name not in AXES or len(name) != 1:
        raise BridgeError(
            f"Bad section '{raw}'.",
            hint="Pass a world axis, with a position if the middle is not what you want: "
            "--section x or --section y=12.5.",
        )
    axis = AXES.index(name)
    if not value.strip():
        return Section(axis, (box[0][axis] + box[1][axis]) / 2.0)
    low, high = whole[0][axis], whole[1][axis]
    try:
        position = float(value)
    except ValueError as exc:
        raise BridgeError(
            f"Bad section position '{value}'.", hint="A number, like --section x=0.5."
        ) from exc
    if not low < position < high:
        raise BridgeError(
            f"A section at {name}={rnd(position)} misses the model, which spans "
            f"{rnd(low)} to {rnd(high)} on {name}.",
            hint=f"Pick a position inside that span, or --section {name} for the middle.",
        )
    return Section(axis, position)


def shown_meshes(names: str) -> tuple[list[str], str]:
    meshes, source = target_meshes(names)
    if source == "scene":
        meshes = [mesh for mesh in meshes if _sampling.dag_path(mesh).isVisible()]
    if not meshes:
        raise BridgeError(
            "No meshes to draw.",
            hint="Name the meshes or groups to look at: bmaya views NAME. "
            "`bmaya scene --type mesh` lists them.",
        )
    return meshes, source


def drawable(meshes: list[str], notes: list[str]) -> list[str]:
    kept = [shape for shape in meshes if has_geometry(shape)]
    empty = [part_name(shape) for shape in meshes if shape not in kept]
    if empty and not kept:
        raise BridgeError(
            f"{', '.join(empty[:5])} {'has' if len(empty) == 1 else 'have'} no geometry to draw.",
            hint="A skinned mesh whose Orig shape was deleted has none: undo that delete, or "
            "`bmaya audit NAME` to see what is left.",
        )
    if empty:
        notes.append(f"left out, no geometry: {', '.join(empty[:5])}")
    return kept


def read_triangle_corners(shape: str) -> np.ndarray:
    """The face corner at every item of the triangles `read_part` reads."""
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    return np.array(mesh.getTriangleOffsets()[1], dtype=np.int64)


def read_part(
    shape: str, index: int, with_edges: bool, points: list[Vec] | None = None
) -> softrender.Part:
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    if points is None:
        points = read_points(shape)
    _, triangles = mesh.getTriangles()
    edges = []
    if with_edges:
        edges = [tuple(mesh.getEdgeVertices(edge)) for edge in range(mesh.numEdges)]
    return softrender.Part(points, list(triangles), edges, softrender.part_color(index))


def triangles_in(meshes: list[str], points: list[list[Vec]], box: Box) -> int:
    """How many triangles reach into the box; the points are those of each mesh."""
    count = 0
    for shape, own in zip(meshes, points, strict=True):
        spots = np.array(own)
        inside = ((spots >= box[0]) & (spots <= box[1])).all(axis=1)
        _, triangles = om.MFnMesh(_sampling.dag_path(shape)).getTriangles()
        count += int(inside[np.array(triangles).reshape(-1, 3)].any(axis=1).sum())
    return count


def points_box(points: list[list[Vec]]) -> Box | None:
    """The box of the points of several meshes."""
    return softrender.bounds([softrender.Part(own, [], [], (0, 0, 0)) for own in points])


def part_name(shape: str) -> str:
    return display_name(cmds.listRelatives(shape, parent=True, fullPath=True)[0])


def corners(box: Box) -> list[Vec]:
    low, high = box
    return [
        (x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])
    ]


def frame_ortho(camera: str, box: Box) -> None:
    """Tightens an orthographic camera onto what it sees of the box, not the box's sphere."""
    matrix = cmds.xform(camera, query=True, worldSpace=True, matrix=True)
    reach = 0.0
    center = [(box[0][axis] + box[1][axis]) / 2.0 for axis in range(3)]
    for corner in corners(box):
        offset = [corner[axis] - center[axis] for axis in range(3)]
        for row in (0, 4):
            along = sum(offset[axis] * matrix[row + axis] for axis in range(3))
            reach = max(reach, abs(along))
    shape = cmds.listRelatives(camera, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".orthographicWidth", max(reach, 1e-3) * 2.0 * ORTHO_MARGIN)


@contextlib.contextmanager
def view_cameras(
    tiles: list[Tile], box: Box, points: np.ndarray | None = None, whole: Box | None = None
) -> Iterator[dict[str, str]]:
    """A temporary camera per tile, by label, framed on the box, or a perspective one on the
    points when they are given; deleted after. When the box is a close-up of `whole`, no camera
    stands so near that the rest of the model is cut open."""
    size = longest_side(whole) if whole else 0.0
    apart = padded(box, 2.0 * size)
    near = padded(box, FIT_STAND * size)
    rig = cmds.group(empty=True, name=RIG)
    try:
        rig = cmds.ls(rig, long=True)[0]
        if _sampling.up_index() == 2:
            cmds.setAttr(rig + ".rotateX", 90.0)
        cameras = {}
        for entry in tiles:
            ortho = not entry.view.startswith("persp")
            camera = cmds.camera(orthographic=ortho)[0]
            camera = cmds.ls(cmds.parent(camera, rig)[0], long=True)[0]
            cmds.setAttr(camera + ".rotate", *ROTATIONS[entry.view], type="double3")
            aim(camera, ([*apart[0]], [*apart[1]]), (1, 1))
            if ortho:
                frame_ortho(camera, box)
            else:
                filled = np.array(corners(near)) if points is None else points
                close_in(camera, filled, ORTHO_MARGIN)
                if whole:
                    zoom_in(camera, np.array(corners(box)), ORTHO_MARGIN)
            cameras[entry.label] = camera
        yield cameras
    finally:
        if cmds.objExists(rig):
            cmds.delete(rig)


def to_image(canvas: softrender.Canvas, tile: int) -> QImage:
    gui = qt_gui()
    core = qt_core()
    data = canvas.pixels.tobytes()
    image = gui.QImage(
        data, canvas.width, canvas.height, canvas.width * 4, gui.QImage.Format_RGB32
    ).copy()
    if canvas.width == tile:
        return image
    return image.scaled(tile, tile, core.Qt.IgnoreAspectRatio, core.Qt.SmoothTransformation)


def length_text(value: float, unit: str) -> str:
    return f"{rnd(value, 2)} {unit}"


def draw_measures(
    painter: QPainter, view: View, box: Box, tile: int, unit: str, color: tuple[int, int, int]
) -> None:
    """Width and height of the box as this orthographic view sees it, as dimension lines."""
    gui = qt_gui()
    core = qt_core()
    pixels = [project(corner, view, tile, tile) for corner in corners(box)]
    xs = [pixel[0] for pixel in pixels if pixel is not None]
    ys = [pixel[1] for pixel in pixels if pixel is not None]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    per_pixel = (view.right - view.left) / tile * unit_per_cm()
    painter.setPen(gui.QPen(gui.QColor(*color), 1.0))
    metrics = painter.fontMetrics()

    below = min(tile - metrics.height() - 4, bottom + MEASURE_GAP)
    painter.drawLine(core.QPointF(left, below), core.QPointF(right, below))
    for x in (left, right):
        painter.drawLine(core.QPointF(x, below - 4), core.QPointF(x, below + 4))
    text = length_text((right - left) * per_pixel, unit)
    painter.drawText(
        core.QPointF(
            (left + right - metrics.horizontalAdvance(text)) / 2.0, below + metrics.ascent() + 2
        ),
        text,
    )

    beside = max(metrics.height() + 4, left - MEASURE_GAP)
    painter.drawLine(core.QPointF(beside, top), core.QPointF(beside, bottom))
    for y in (top, bottom):
        painter.drawLine(core.QPointF(beside - 4, y), core.QPointF(beside + 4, y))
    text = length_text((bottom - top) * per_pixel, unit)
    painter.save()
    painter.translate(beside - 4, (top + bottom + metrics.horizontalAdvance(text)) / 2.0)
    painter.rotate(-90)
    painter.drawText(core.QPointF(0, 0), text)
    painter.restore()


def draw_labels(painter: QPainter, view: View, labels: list[Label], tile: int) -> None:
    gui = qt_gui()
    core = qt_core()
    metrics = painter.fontMetrics()
    for point, text, color in labels:
        pixel = project(point, view, tile, tile)
        if pixel is None:
            continue
        width = metrics.horizontalAdvance(text) + 14
        high = metrics.height() + 2
        box = core.QRectF(pixel[0] + 6, pixel[1] - high / 2.0, width, high)
        painter.setPen(gui.QPen(gui.QColor(*color), 1.8))
        painter.setBrush(gui.QColor(255, 255, 255, 235))
        painter.drawRoundedRect(box, high / 2.0, high / 2.0)
        painter.setPen(gui.QColor(*_images.INK))
        painter.drawText(box, core.Qt.AlignCenter, text)


def annotate(
    image: QImage,
    view: View,
    box: Box,
    unit: str,
    color: tuple[int, int, int],
    labels: list[Label] | None = None,
    measure: bool = True,
) -> None:
    gui = qt_gui()
    painter = gui.QPainter(image)
    try:
        painter.setRenderHint(gui.QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(max(11, image.width() // 45))
        painter.setFont(font)
        if view.ortho and measure:
            draw_measures(painter, view, box, image.width(), unit, color)
        if labels:
            draw_labels(painter, view, labels, image.width())
    finally:
        painter.end()


def cut_box(box: Box, section: Section) -> Box:
    high = list(box[1])
    high[section.axis] = section.position
    return box[0], (high[0], high[1], high[2])


def shaded_tile(camera: str, light: str, tile: int, offscreen: bool) -> QImage:
    def shoot(render: viewport.RenderFrame, view: tuple[int, int], decorate: object) -> dict:
        path = _images.new_image_path("view")
        render(cmds.currentTime(query=True), path, (tile, tile))
        return {"path": path}

    capture = viewport.capture_offscreen if offscreen else viewport.capture_panel
    path = capture(camera, (tile, tile), light, None, shoot)["path"]
    try:
        return _images.load_opaque(path)
    finally:
        if os.path.isfile(path):
            os.remove(path)


def others_hidden(meshes: list[str]) -> list[tuple[str, object]]:
    """Visibility off for the other geometry."""
    return hideable(viewport.hidden_for(cmds.ls(meshes, long=True)))


def hideable(paths: list[str]) -> list[tuple[str, object]]:
    """Visibility off for the shapes, where it can be held for a moment: a locked or driven
    visibility stays as it is rather than failing the sheet."""
    sets: list[tuple[str, object]] = []
    for path in paths:
        try:
            _state.check(path + ".visibility")
        except BridgeError:
            continue
        sets.append((path + ".visibility", False))
    return sets


def clip_at(camera: str, section: Section) -> None:
    """Moves the near clip plane of a camera on the plus side of the axis onto the cut."""
    position = cmds.xform(camera, query=True, worldSpace=True, translation=True)
    shape = cmds.listRelatives(camera, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".nearClipPlane", max(1e-3, position[section.axis] - section.position))


def overlapping(meshes: list[str], parts: list[softrender.Part]) -> tuple[str, str] | None:
    """Two meshes whose boxes share more than half of the smaller one."""
    boxes = [softrender.bounds([part]) for part in parts]
    for first in range(len(parts)):
        for second in range(first + 1, len(parts)):
            one, two = boxes[first], boxes[second]
            if one is None or two is None or part_name(meshes[first]) == part_name(meshes[second]):
                continue
            shared = 1.0
            smaller = 1.0
            for axis in range(3):
                shared *= max(
                    0.0, min(one[1][axis], two[1][axis]) - max(one[0][axis], two[0][axis])
                )
                smaller *= max(1e-9, min(one[1][axis] - one[0][axis], two[1][axis] - two[0][axis]))
            if shared > 0.5 * smaller:
                return part_name(meshes[first]), part_name(meshes[second])
    return None


def longest_side(box: Box) -> float:
    return max(box[1][axis] - box[0][axis] for axis in range(3))


def close_up(fit: Box, whole: Box) -> Box:
    """What a sheet with `--fit` shows: the place itself, no side less than half of its longest
    one, so that a flat place seen from its edge still has something around it."""
    size = longest_side(fit)
    model = longest_side(whole)
    share = FIT_LEAST if size > model * 1e-4 else FIT_POINT
    return padded(fit, max(size / 2.0, share * model))


def padded(fit: Box, least: float) -> Box:
    """The box, made at least that long on each axis about its middle."""
    low = []
    high = []
    for axis in range(3):
        middle = (fit[0][axis] + fit[1][axis]) / 2.0
        half = max(fit[1][axis] - fit[0][axis], least) / 2.0
        low.append(middle - half)
        high.append(middle + half)
    return (low[0], low[1], low[2]), (high[0], high[1], high[2])


def plan_tiles(views: list[str], section: Section | None) -> list[Tile]:
    tiles = [Tile(name, name, False) for name in views]
    if section:
        axis = AXES[section.axis]
        view = SECTION_VIEWS[_sampling.up_index()][section.axis]
        tiles.append(Tile(f"section {axis}={rnd(section.position, 3)}", view, True))
    return tiles


def dense_note(triangles: int, drawings: int, section: bool) -> str:
    """What the switch from the default style to `shaded` leaves out of the picture."""
    missing = "edges, part colors" + (", the red cut line" if section else "")
    return (
        f"drawn as --style shaded: {triangles} triangles in {drawings} views are too many for "
        f"the parts style. Not in the picture: {missing}, the dark of reversed faces; "
        "name fewer meshes or pass fewer --views to see them"
    )


def get_model_views(
    params: dict[str, Any],
    marks: list[softrender.Mark] | None = None,
    labels: list[Label] | None = None,
    frame: Box | None = None,
    paint: dict[str, list[softrender.Color]] | None = None,
    paint_legend: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The views sheet; `marks` and `labels` draw extra lines, dots and words over it,
    `frame` is the box the cameras frame instead of the whole meshes, and `paint` colors
    each vertex of the named shapes (with `paint_legend` as the legend)."""
    style = parse_style(text_param(params, "style"))
    _highlight.refuse_misuse(params, style)
    if text_param(params, "compare"):
        from bmaya_bridge.handlers.views_compare import compare_views  # it imports this module

        return compare_views(params)
    longest = int_param(params, "max_size", 1600, 400, 2000)
    views = parse_views(text_param(params, "views"))
    light = viewport.parse_light(text_param(params, "light"))
    if light and style != "shaded":
        raise BridgeError(
            "--light goes with --style shaded; the other styles are drawn without lights.",
            hint="bmaya views NAME --style shaded --light soft",
        )
    joint = text_param(params, "joint")
    if joint and style != "weights":
        raise BridgeError(
            "--joint goes with --style weights.",
            hint=f"bmaya views NAME --style weights --joint {joint}",
        )
    meshes, source = shown_meshes(text_param(params, "names"))
    notes: list[str] = []
    meshes = drawable(meshes, notes)
    fit_text = text_param(params, "fit")
    section_text = text_param(params, "section")
    tile_count = len(views) + (1 if section_text else 0)
    triangles = sum(int(cmds.polyEvaluate(shape, triangle=True)) for shape in meshes)
    per_unit = unit_per_cm()
    rows = plan_rows(params)
    sweep = None
    most_rows = min(MAX_ROWS, MAX_WORK // max(1, triangles * tile_count))
    if bool_param(params, "shapes") and most_rows:
        sweep = _highlight.sweep_shapes(meshes, most_rows, fit_text, per_unit)
        rows = sweep.rows
    if len(rows) > 1:
        columns = tile_count
        tile = longest // max(columns, len(rows))
    else:
        columns = tile_count if tile_count <= 3 else math.ceil(math.sqrt(tile_count))
        tile = longest // columns
    drawings = tile_count * len(rows)
    work = triangles * drawings
    if style != "shaded" and work > MAX_WORK:
        if text_param(params, "style"):
            raise BridgeError(
                f"{triangles} triangles in {drawings} views are too many to draw in time.",
                hint="Name fewer meshes, pass fewer --views, or use --style shaded, "
                "which Maya renders on the GPU.",
            )
        style = "shaded"
        notes.append(dense_note(triangles, drawings, bool(section_text)))
    drawn = style != "shaded"
    if style == "wire" and bool_param(params, "no_wire"):
        raise BridgeError(
            "--style wire draws nothing but the edges, and --no-wire leaves them out.",
            hint="bmaya views NAME --style clay draws the form without edges.",
        )
    wire = drawn and style not in WIRELESS and not bool_param(params, "no_wire")
    scale = 2 if tile <= SMOOTH_TILE and work <= SMOOTH_WORK else 1

    zebra = style == "zebra"
    by_pixel = style in _pixels.STYLES
    breaks = []
    if sweep:
        read = sweep.read
        breaks = sweep.breaks
    else:
        read = read_rows(rows, meshes, fit_text, per_unit, with_normals=by_pixel)
        if zebra:
            breaks = _highlight.find_breaks(meshes, rows, read)

    row_boxes = [points_box(points) for points in read.points]
    whole: Box | None = None
    for each in row_boxes:
        whole = grown(whole, each)
    if whole is None:
        raise BridgeError("The meshes have no points to draw.", hint="`bmaya audit` shows why.")
    box = frame or whole
    if read.fit is not None:
        box = close_up(read.fit, whole)
    in_sight = triangles
    if box is not whole:
        in_sight = max(triangles_in(meshes, points, box) for points in read.points)
    if style == "wire" and not softrender.wire_fits(in_sight, tile):
        raise BridgeError(
            f"{in_sight} triangles are too dense for edges in {tile} px tiles.",
            hint="Frame a place with --fit ZONE, name fewer meshes, pass fewer --views or a "
            "bigger --size.",
        )
    if wire and not softrender.wire_fits(in_sight, tile):
        wire = False
        notes.append(
            f"edges left out: {in_sight} triangles are too dense for {tile} px tiles; "
            "name fewer meshes, pass fewer --views or a bigger --size to see them"
        )

    parts = [
        read_part(shape, index, wire, read.points[0][index]) for index, shape in enumerate(meshes)
    ]
    triangle_corners = [read_triangle_corners(shape) for shape in meshes] if by_pixel else []
    painted: dict[str, Any] = {}
    legend: list[dict[str, Any]] = []
    if style in softrender.COLORED:
        parts, legend, painted = _paint.colored_parts(meshes, parts, style, joint)
    if paint:
        by_path = {cmds.ls(shape, long=True)[0]: colors for shape, colors in paint.items()}
        parts = [
            part._replace(colors=by_path.get(cmds.ls(meshes[index], long=True)[0]))
            for index, part in enumerate(parts)
        ]
        legend = list(paint_legend or [])
        style = "weights"
    row_parts = [
        [part._replace(points=points[index]) for index, part in enumerate(parts)]
        for points in read.points
    ]
    material_total = 0
    named = [name for name in text_param(params, "names").split(",") if name.strip()]
    stacked = overlapping(meshes, row_parts[0]) if len(named) > 1 and not marks else None
    if stacked:
        notes.append(
            f"{stacked[0]} and {stacked[1]} lie over each other; "
            f"bmaya views {stacked[0]} --compare {stacked[1]} draws them side by side"
        )
    if style == "materials":
        row_parts, legend, material_total = _paint.paint_materials(meshes, row_parts)
        if material_total > len(softrender.PALETTE):
            notes.append(
                f"{material_total} materials share {len(softrender.PALETTE)} colors; "
                "name fewer meshes to tell them apart"
            )
    scene_box = in_unit(box, per_unit)
    section = parse_section(section_text, scene_box, in_unit(whole, per_unit))
    if style == "checker":
        drawn_box = box if read.fit is not None else row_boxes[0] or box
        owners = [part_name(shape) for shape in meshes]
        checker = _checker.plan(
            meshes, owners, row_parts[0], triangle_corners, longest_side(drawn_box), per_unit
        )
        legend, painted = checker.legend, checker.report
    tiles = plan_tiles(views, section)
    deadline = time.perf_counter() + DRAW_SECONDS

    unit = cmds.currentUnit(query=True, linear=True)
    names = list(dict.fromkeys(part_name(shape) for shape in meshes))
    if drawn and style in ("parts", "xray", "wire") and not paint:
        colors: dict[str, softrender.Color] = {}
        for index, shape in enumerate(meshes):
            colors.setdefault(part_name(shape), parts[index].color)
        legend = [
            {"name": name, "color": hex_color(colors[name])}
            for name in names[: _paint.LEGEND_LIMIT]
        ]

    every_point = None
    if frame is None and read.fit is None:
        every_point = np.concatenate([np.array(each) for row in read.points for each in row])
        every_point = every_point * per_unit
    around = in_unit(whole, per_unit) if read.fit is not None else None
    offscreen = bool(cmds.about(batch=True))
    hidden = others_hidden(meshes) if not drawn and source != "scene" else []
    overdrawn = [softrender.CUT, *(mark.color for mark in marks or [])]
    images = []
    drawing = 0
    with (
        scene_kept(),
        view_cameras(tiles, scene_box, every_point, around) as cameras,
        _state.holding(hidden, None),
    ):
        for row_index, row in enumerate(rows):
            shown_parts = row_parts[row_index]
            row_box = box if frame or read.fit is not None else row_boxes[row_index] or box
            cut = None
            if section and drawn:
                cut = softrender.cut(shown_parts, section.axis, section.position / per_unit)
            for entry in tiles:
                camera = cameras[entry.label]
                seen = row_box
                if entry.section and section:
                    seen = cut_box(row_box, Section(section.axis, section.position / per_unit))
                drawing += 1
                if drawn and time.perf_counter() > deadline:
                    raise BridgeError(
                        f"Drawing stopped after {DRAW_SECONDS:g} seconds, at tile {drawing} of "
                        f"{len(tiles) * len(rows)}.",
                        hint="Name fewer meshes, pass fewer --views, --row or a smaller --size, "
                        "or use --style shaded, which Maya renders on the GPU.",
                    )
                if drawn:
                    view = _sampling.camera_view(camera, tile, tile)
                    pixels = tile * scale
                    normals = read.normals[row_index] if by_pixel else []
                    if zebra:
                        canvas = _zebra.draw(shown_parts, normals, triangle_corners, view, pixels)
                    elif style == "clay":
                        canvas = _clay.draw(shown_parts, normals, triangle_corners, view, pixels)
                    elif style == "checker":
                        canvas = _checker.draw(
                            shown_parts, normals, triangle_corners, checker, view, pixels, scale
                        )
                    else:
                        canvas = softrender.render(
                            cut.parts if entry.section and cut else shown_parts,
                            view,
                            pixels,
                            pixels,
                            style,
                            wire,
                            scale,
                            cut.outline if entry.section and cut else None,
                            marks,
                            longest_side(box) if around else None,
                        )
                    if style != "silhouette":
                        hollows = style in SHADED_BY_DEPTH
                        _finish.finish(canvas, view, scale, hollows, overdrawn)
                    image = to_image(canvas, tile)
                    _highlight.draw_rings(image, canvas, view, breaks, row_index)
                    ink = ON_LIGHT
                else:
                    if entry.section and section:
                        clip_at(camera, section)
                    with (
                        _state.holding(row.sets, row.frame),
                        _offscreen.picture_settings(params, row.sets),
                    ):
                        image = shaded_tile(camera, light, tile, offscreen)
                    view = _sampling.camera_view(camera, tile, tile, overscan=not offscreen)
                    ink = ON_DARK
                annotate(
                    image,
                    view,
                    seen,
                    unit,
                    ink,
                    labels,
                    measure=read.fit is None and frame is None,
                )
                label = f"{row.label} | {entry.label}" if row.label else entry.label
                images.append((label, image))

    path = _images.new_image_path("views")
    footer = _images.legend_strip(legend, columns * tile, tile) if legend else None
    images, heights = _images.trimmed(images, columns, tile, alike=len(rows) > 1)
    width, height = _images.compose_sheet(images, columns, (tile, tile), path, footer, heights)
    result: dict[str, Any] = {
        "path": path,
        "width": width,
        "height": height,
        "views": [entry.label for entry in tiles],
        "style": style,
        "source": source,
        "size": rnd_list(scene_box[1][axis] - scene_box[0][axis] for axis in range(3)),
        "unit": unit,
        "up": AXES[_sampling.up_index()],
        "meshes": len(names),
        "triangles": triangles,
    }
    if drawn:
        result["wire"] = wire
    if painted:
        note = painted.pop("note", "")
        if note:
            notes.append(note)
        result.update(painted)
    elif legend:
        result["parts"] = legend
        result["shown"] = len(legend)
        result["total"] = material_total or len(names)
    if section:
        result["section"] = {"axis": AXES[section.axis], "at": rnd(section.position)}
    if rows[0].label:
        result["rows"] = [
            {"label": row.label, **read.states[index]} for index, row in enumerate(rows)
        ]
    if zebra:
        owners = [part_name(shape) for shape in meshes]
        result["breaks"] = _highlight.breaks_report(breaks, owners, per_unit)
    if sweep:
        result["shapes"] = sweep.report
    if fit_text:
        result["fitted"] = zonespec.brief(fit_text)
    if light:
        result["light"] = light
    if offscreen and not drawn:
        result["offscreen"] = True
    if hidden:
        result["hidden"] = len(hidden)
    if notes:
        result["note"] = "; ".join(notes)
    return result
