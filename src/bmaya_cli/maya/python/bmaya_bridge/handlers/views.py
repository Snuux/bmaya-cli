from __future__ import annotations

import contextlib
import math
import os
import time
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import framespec, skinweights, softrender, statespec, uvcheck, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import (
    _sampling,
    _skin,
    _state,
    _timeline,
    _zone,
    framing,
    viewport,
)
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    int_param,
    rnd,
    rnd_list,
    scene_kept,
    text_param,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers.framing import aim
from bmaya_bridge.handlers.mesh import MARKS, has_geometry, mark_key, target_meshes
from bmaya_bridge.projection import Vec, View, project

if TYPE_CHECKING:
    from PySide6.QtGui import QImage, QPainter

VIEWS = ("front", "back", "left", "right", "top", "bottom", "persp", "persp-back")
DEFAULT_VIEWS = ("front", "right", "top", "persp")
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
STYLES = (*softrender.STYLES, "shaded")
AXES = "xyz"
RIG = "bmaya_views"
ORTHO_MARGIN = 1.3
SMOOTH_TILE = 800
SMOOTH_WORK = 600_000
MAX_WORK = 3_000_000
DRAW_SECONDS = 30.0
LEGEND_LIMIT = 12
MAX_ROWS = 8
ROW_LABEL = 48
FIT_SHARE = 0.25
MEASURE_GAP = 14
ON_LIGHT = (70, 70, 70)
ON_DARK = (235, 235, 235)

Box = tuple[Vec, Vec]
Label = tuple[Vec, str, tuple[int, int, int]]


class Tile(NamedTuple):
    label: str
    view: str
    section: bool


class Row(NamedTuple):
    label: str
    sets: list[tuple[str, object]]
    frame: float | None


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
        raise BridgeError(
            f"Unknown view '{unknown[0] if unknown else raw}'.",
            hint="Use --views with names from: " + ", ".join(VIEWS) + ", or --views all.",
        )
    return list(dict.fromkeys(names))


def parse_style(raw: str) -> str:
    style = raw.lower() or "parts"
    if style not in STYLES:
        raise BridgeError(
            f"Unknown style '{raw}'.",
            hint="Use --style parts (a color per mesh, edges on top), silhouette, xray "
            "(see through to the inside), weights --joint J (one joint's skin weights), "
            "influence (a color per joint) or shaded (Maya's own render with materials).",
        )
    return style


def skin_rows(shape: str) -> list[skinweights.Row] | None:
    clusters = _skin.clusters_of(shape)
    if not clusters:
        return None
    return _skin.read_skin(clusters[0], shape).rows


def joint_named(joint: str, counts: dict[str, int]) -> str:
    if joint in counts:
        return joint
    matches = [name for name in counts if name.rsplit("|", 1)[-1].rsplit(":", 1)[-1] == joint]
    if len(matches) == 1:
        return matches[0]
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    raise BridgeError(
        f"'{joint}' is not an influence of these meshes." if joint else "Which joint?",
        hint="--style weights shows one joint's weights: --joint "
        + (ranked[0] if ranked else "NAME")
        + ". The influences, most vertices first: "
        + ", ".join(ranked[:LEGEND_LIMIT])
        + (f" and {len(ranked) - LEGEND_LIMIT} more" if len(ranked) > LEGEND_LIMIT else "")
        + ".",
    )


def hex_color(color: softrender.Color) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


def colored_parts(
    meshes: list[str], parts: list[softrender.Part], style: str, joint: str
) -> tuple[list[softrender.Part], list[dict[str, Any]], dict[str, Any]]:
    """Parts painted with skin weights, the legend for them and what the result reports."""
    rows_by_mesh = [skin_rows(shape) for shape in meshes]
    if all(rows is None for rows in rows_by_mesh):
        raise BridgeError(
            "None of these meshes is skinned.",
            hint="`bmaya skin` lists the skinned meshes; --style parts draws any mesh.",
        )
    counts: dict[str, int] = {}
    for rows in rows_by_mesh:
        for row in rows or []:
            for name in row:
                counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    unskinned = any(rows is None for rows in rows_by_mesh)
    painted = []
    report: dict[str, Any] = {}
    if style == "weights":
        joint = joint_named(joint, counts)
        for index, rows in enumerate(rows_by_mesh):
            if rows is None:
                colors = [skinweights.NO_SKIN] * len(parts[index].points)
            else:
                colors = [skinweights.heat(row.get(joint, 0.0)) for row in rows]
            painted.append(parts[index]._replace(colors=colors))
        legend = [
            {"name": f"{joint} {share:g}", "color": hex_color(skinweights.heat(share))}
            for share in (1.0, 0.75, 0.5, 0.25, 0.0)
        ]
        report["joint"] = joint
    else:
        palette = {name: softrender.part_color(index) for index, name in enumerate(ranked)}
        for index, rows in enumerate(rows_by_mesh):
            if rows is None:
                colors = [skinweights.NO_SKIN] * len(parts[index].points)
            else:
                colors = [skinweights.mixed_color(row, palette) for row in rows]
            painted.append(parts[index]._replace(colors=colors))
        legend = [
            {"name": name, "color": hex_color(palette[name])} for name in ranked[:LEGEND_LIMIT]
        ]
        report["influences"] = {
            "items": legend,
            "shown": len(legend),
            "total": len(ranked),
        }
        if len(ranked) > len(softrender.PALETTE):
            report["note"] = (
                f"{len(ranked)} influences share {len(softrender.PALETTE)} colors; "
                "name fewer meshes or use --style weights --joint J for one joint"
            )
    if unskinned:
        legend = legend + [{"name": "no skin", "color": hex_color(skinweights.NO_SKIN)}]
    return painted, legend, report


def parse_section(raw: str, box: Box) -> Section | None:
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
    low, high = box[0][axis], box[1][axis]
    if not value.strip():
        return Section(axis, (low + high) / 2.0)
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


def read_points(shape: str) -> list[Vec]:
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    return [(point.x, point.y, point.z) for point in mesh.getPoints(om.MSpace.kWorld)]


def read_part(shape: str, index: int, with_edges: bool) -> softrender.Part:
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    points = read_points(shape)
    _, triangles = mesh.getTriangles()
    edges = []
    if with_edges:
        edges = [tuple(mesh.getEdgeVertices(edge)) for edge in range(mesh.numEdges)]
    return softrender.Part(points, list(triangles), edges, softrender.part_color(index))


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
def view_cameras(tiles: list[Tile], box: Box) -> Iterator[dict[str, str]]:
    """A temporary camera per tile, by label, framed on the box; deleted after."""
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
            for shape in cmds.listRelatives(camera, shapes=True, fullPath=True) or []:
                cmds.setAttr(shape + ".renderable", False)
            aim(camera, ([*box[0]], [*box[1]]), (1, 1))
            if ortho:
                frame_ortho(camera, box)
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


def in_unit(box: Box, scale: float) -> Box:
    low, high = box
    return (
        (low[0] * scale, low[1] * scale, low[2] * scale),
        (high[0] * scale, high[1] * scale, high[2] * scale),
    )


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
    per_pixel = (view.right - view.left) / tile * _sampling.linear_scale()
    painter.setPen(gui.QPen(gui.QColor(*color), 1.2))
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


def draw_legend(painter: QPainter, parts: list[dict[str, Any]], tile: int) -> None:
    gui = qt_gui()
    core = qt_core()
    metrics = painter.fontMetrics()
    row = metrics.height() + 3
    width = max(metrics.horizontalAdvance(part["name"]) for part in parts) + 28
    left = tile - width - 4
    painter.fillRect(core.QRectF(left, 4, width, row * len(parts) + 4), gui.QColor(0, 0, 0, 150))
    for index, part in enumerate(parts):
        y = 6 + index * row
        painter.fillRect(core.QRectF(left + 6, y + 2, 12, row - 5), gui.QColor(part["color"]))
        painter.setPen(gui.QColor(255, 255, 255))
        painter.drawText(core.QPointF(left + 23, y + metrics.ascent()), part["name"])


def draw_labels(painter: QPainter, view: View, labels: list[Label], tile: int) -> None:
    gui = qt_gui()
    core = qt_core()
    metrics = painter.fontMetrics()
    for point, text, color in labels:
        pixel = project(point, view, tile, tile)
        if pixel is None:
            continue
        width = metrics.horizontalAdvance(text) + 6
        box = core.QRectF(pixel[0] + 6, pixel[1] - metrics.height() / 2.0, width, metrics.height())
        painter.fillRect(box, gui.QColor(255, 255, 255, 190))
        painter.setPen(gui.QColor(*color))
        painter.drawText(core.QPointF(box.left() + 3, box.top() + metrics.ascent()), text)


def annotate(
    image: QImage,
    view: View,
    box: Box,
    unit: str,
    color: tuple[int, int, int],
    legend: list[dict[str, Any]],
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
        if legend:
            draw_legend(painter, legend, image.width())
    finally:
        painter.end()


def cut_box(box: Box, section: Section) -> Box:
    high = list(box[1])
    high[section.axis] = section.position
    return box[0], (high[0], high[1], high[2])


def shaded_tile(camera: str, light: str, tile: int, offscreen: bool) -> QImage:
    def shoot(render: viewport.RenderFrame, view: tuple[int, int], decorate: object) -> dict:
        path = viewport.new_image_path("view")
        render(cmds.currentTime(query=True), path, (tile, tile))
        return {"path": path}

    capture = viewport.capture_offscreen if offscreen else viewport.capture_panel
    path = capture(camera, (tile, tile), light, None, shoot)["path"]
    try:
        return viewport.load_opaque(path)
    finally:
        if os.path.isfile(path):
            os.remove(path)


def clip_at(camera: str, section: Section) -> None:
    """Moves the near clip plane of a camera on the plus side of the axis onto the cut."""
    position = cmds.xform(camera, query=True, worldSpace=True, translation=True)
    shape = cmds.listRelatives(camera, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".nearClipPlane", max(1e-3, position[section.axis] - section.position))


def row_label(text: str) -> str:
    if len(text) <= ROW_LABEL:
        return text
    return text[: ROW_LABEL - 3] + "..."


def plan_rows(params: dict[str, Any]) -> list[Row]:
    """A row of tiles per `--row` state or per frame; one unnamed row without either."""
    texts = [str(text) for text in params.get("rows") or []]
    chosen = _timeline.resolve_frames(params)
    if texts and chosen:
        raise BridgeError(
            "--row and --frames (or --clip) both pick the rows.",
            hint="Use one of them; --with holds values on every row.",
        )
    if chosen:
        frames = framespec.thin(chosen.values, MAX_ROWS)
        return [Row(f"frame {framespec.label(at)}", [], at) for at in frames]
    if len(texts) > MAX_ROWS:
        raise BridgeError(
            f"{len(texts)} rows are more than the {MAX_ROWS} a sheet holds.",
            hint="Split them over two `bmaya views` calls.",
        )
    rows = [
        Row(row_label(text.strip() or "as is"), statespec.parse_row(text), None) for text in texts
    ]
    return rows or [Row("", [], None)]


def grown(box: Box | None, other: Box | None) -> Box | None:
    if box is None or other is None:
        return box or other
    return (
        (min(box[0][0], other[0][0]), min(box[0][1], other[0][1]), min(box[0][2], other[0][2])),
        (max(box[1][0], other[1][0]), max(box[1][1], other[1][1]), max(box[1][2], other[1][2])),
    )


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


def fit_targets(text: str, meshes: list[str]) -> tuple[list[list[int]], list[str]]:
    """Per mesh, the vertices a zone holds, and the nodes framed by their own box. A zone
    (`#ids`, `@node:r`, `joint>share`, `a+b`) frames its vertices; among plain names a joint
    frames the vertices it and the joints below it move by half or more, and a joint that moves
    none, like any other node, its box and everything under it."""
    if not text:
        return [], []
    if any(mark in text for mark in "#@>+"):
        zones = zonespec.parse(text)
        picked = [_zone.vertices(shape, zones) for shape in meshes]
        if not any(picked):
            raise BridgeError(
                f"The zone '{text}' holds no vertex of these meshes.", hint=zonespec.ZONE_HINT
            )
        return picked, []
    paths = framing.fit_nodes(text)
    joints = [each for each in paths if cmds.nodeType(each) == "joint"]
    zones = [zonespec.Zone("joint", node=each) for each in joints]
    picked = [_zone.vertices(shape, zones) for shape in meshes] if zones else []
    moving = joints if any(picked) else []
    return picked, [each for each in paths if each not in moving]


def padded(fit: Box, whole: Box) -> Box:
    """The fit box, at least a quarter of the whole model on each axis, so a joint shows
    the mesh around it."""
    least = FIT_SHARE * max(whole[1][axis] - whole[0][axis] for axis in range(3))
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
    if text_param(params, "compare"):
        return compare_views(params)
    longest = int_param(params, "max_size", 1600, 400, 2000)
    style = parse_style(text_param(params, "style"))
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
    rows = plan_rows(params)
    fit_text = text_param(params, "fit")
    section_text = text_param(params, "section")
    tile_count = len(views) + (1 if section_text else 0)
    if len(rows) > 1:
        columns = tile_count
        tile = longest // max(columns, len(rows))
    else:
        columns = tile_count if tile_count <= 3 else math.ceil(math.sqrt(tile_count))
        tile = longest // columns
    triangles = sum(int(cmds.polyEvaluate(shape, triangle=True)) for shape in meshes)
    work = triangles * tile_count * len(rows)
    drawn = style != "shaded"
    if drawn and work > MAX_WORK:
        raise BridgeError(
            f"{triangles} triangles in {tile_count} views are too many to draw in time.",
            hint="Name fewer meshes, pass fewer --views, or use --style shaded, "
            "which Maya renders on the GPU.",
        )
    wire = drawn and style != "silhouette" and not bool_param(params, "no_wire")
    if wire and not softrender.wire_fits(triangles, tile):
        wire = False
        notes.append(
            f"edges left out: {triangles} triangles are too dense for {tile} px tiles; "
            "name fewer meshes, pass fewer --views or a bigger --size to see them"
        )
    scale = 2 if tile <= SMOOTH_TILE and work <= SMOOTH_WORK else 1

    row_points: list[list[list[Vec]]] = []
    row_states: list[dict[str, Any]] = []
    fit_box: Box | None = None
    picked, plain = fit_targets(fit_text, meshes)
    per_unit = _sampling.linear_scale()
    for row in rows:
        with _state.holding(row.sets, row.frame) as report:
            points = [read_points(shape) for shape in meshes]
            if plain:
                found = framing.bounds(plain, [cmds.currentTime(query=True)])
                found_box = (
                    (found[0][0], found[0][1], found[0][2]),
                    (found[1][0], found[1][1], found[1][2]),
                )
                fit_box = grown(fit_box, in_unit(found_box, 1.0 / per_unit))
        for index, vertices in enumerate(picked):
            for vertex in vertices:
                spot = points[index][vertex]
                fit_box = grown(fit_box, (spot, spot))
        row_points.append(points)
        row_states.append(report)

    parts = [read_part(shape, index, wire) for index, shape in enumerate(meshes)]
    painted: dict[str, Any] = {}
    legend: list[dict[str, Any]] = []
    if style in softrender.COLORED:
        parts, legend, painted = colored_parts(meshes, parts, style, joint)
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
        for points in row_points
    ]
    row_boxes = [softrender.bounds(each) for each in row_parts]
    named = [name for name in text_param(params, "names").split(",") if name.strip()]
    stacked = overlapping(meshes, row_parts[0]) if len(named) > 1 and not marks else None
    if stacked:
        notes.append(
            f"{stacked[0]} and {stacked[1]} lie over each other; "
            f"bmaya views {stacked[0]} --compare {stacked[1]} draws them side by side"
        )
    whole: Box | None = None
    for each in row_boxes:
        whole = grown(whole, each)
    if whole is None:
        raise BridgeError("The meshes have no points to draw.", hint="`bmaya audit` shows why.")
    box = frame or whole
    if fit_box is not None:
        box = padded(fit_box, whole)
    scene_box = in_unit(box, per_unit)
    section = parse_section(section_text, scene_box)
    tiles = plan_tiles(views, section)
    deadline = time.perf_counter() + DRAW_SECONDS

    unit = cmds.currentUnit(query=True, linear=True)
    names = list(dict.fromkeys(part_name(shape) for shape in meshes))
    if drawn and style in ("parts", "xray") and not paint:
        colors: dict[str, softrender.Color] = {}
        for index, shape in enumerate(meshes):
            colors.setdefault(part_name(shape), parts[index].color)
        legend = [
            {"name": name, "color": "#{:02x}{:02x}{:02x}".format(*colors[name])}
            for name in names[:LEGEND_LIMIT]
        ]

    offscreen = bool(cmds.about(batch=True))
    images = []
    drawing = 0
    with scene_kept(), view_cameras(tiles, scene_box) as cameras:
        for row_index, row in enumerate(rows):
            shown_parts = row_parts[row_index]
            row_box = box if frame or fit_box is not None else row_boxes[row_index] or box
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
                    canvas = softrender.render(
                        cut.parts if entry.section and cut else shown_parts,
                        view,
                        tile * scale,
                        tile * scale,
                        style,
                        wire,
                        scale,
                        cut.outline if entry.section and cut else None,
                        marks,
                    )
                    image = to_image(canvas, tile)
                    ink = ON_LIGHT
                else:
                    if entry.section and section:
                        clip_at(camera, section)
                    with _state.holding(row.sets, row.frame):
                        image = shaded_tile(camera, light, tile, offscreen)
                    view = _sampling.camera_view(camera, tile, tile, overscan=not offscreen)
                    ink = ON_DARK
                first = drawing == 1
                annotate(
                    image,
                    view,
                    seen,
                    unit,
                    ink,
                    legend if first else [],
                    labels,
                    measure=fit_box is None,
                )
                label = f"{row.label} | {entry.label}" if row.label else entry.label
                images.append((label, image))

    path = viewport.new_image_path("views")
    width, height = viewport.compose_sheet(images, columns, (tile, tile), path)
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
        result["total"] = len(names)
    if section:
        result["section"] = {"axis": AXES[section.axis], "at": rnd(section.position)}
    if rows[0].label:
        result["rows"] = [
            {"label": row.label, **row_states[index]} for index, row in enumerate(rows)
        ]
    if fit_text:
        result["fitted"] = fit_text
    if light:
        result["light"] = light
    if offscreen and not drawn:
        result["offscreen"] = True
    if notes:
        result["note"] = "; ".join(notes)
    return result


COMPARE_STYLES = ("parts", "xray", "silhouette")
COMPARE_NAMES = 3
ONLY_FIRST: softrender.Color = softrender.part_color(0)
ONLY_SECOND: softrender.Color = softrender.part_color(1)
BOTH: softrender.Color = (190, 190, 190)


def mark_part(shape: str, with_edges: bool) -> softrender.Part:
    """The caller's `diff --mark` of the mesh as a part to draw, in centimeters."""
    found = MARKS.get(mark_key(shape))
    if found is None:
        name = part_name(shape)
        raise BridgeError(
            f"'{name}' has no mark to compare with.",
            hint=f"Take one before the edit: bmaya diff {name} --mark.",
        )
    factor = found.unit_cm
    points = [(x * factor, y * factor, z * factor) for x, y, z in found.points]
    triangles: list[int] = []
    edges: dict[tuple[int, int], None] = {}
    for face in found.faces:
        flat = flattened([points[point] for point in face])
        for first, second, third in uvcheck.triangles(flat):
            triangles.extend((face[first], face[second], face[third]))
        for index in range(len(face)):
            one, two = face[index], face[(index + 1) % len(face)]
            edges[(min(one, two), max(one, two))] = None
    return softrender.Part(
        points, triangles, list(edges) if with_edges else [], softrender.part_color(1)
    )


def flattened(corners: list[Vec]) -> list[tuple[float, float]]:
    """A face's corners on the plane it mostly lies in, so a concave n-gon is cut into
    triangles inside it, as Maya does, and not fanned from its first corner."""
    nx = ny = nz = 0.0
    count = len(corners)
    for index in range(count):
        x0, y0, z0 = corners[index]
        x1, y1, z1 = corners[(index + 1) % count]
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    drop = max(range(3), key=lambda axis: abs((nx, ny, nz)[axis]))
    keep = [axis for axis in range(3) if axis != drop]
    return [(corner[keep[0]], corner[keep[1]]) for corner in corners]


def names_of(meshes: list[str]) -> str:
    names = list(dict.fromkeys(part_name(shape) for shape in meshes))
    if len(names) <= COMPARE_NAMES:
        return ", ".join(names)
    return ", ".join(names[:COMPARE_NAMES]) + f" and {len(names) - COMPARE_NAMES} more"


def recolor(canvas: softrender.Canvas, color: softrender.Color) -> None:
    """Silhouettes are drawn near black; in a comparison each side keeps its own color."""
    old = softrender.pack(softrender.SILHOUETTE)
    new = softrender.pack(color)
    pixels = canvas.pixels
    for index in range(len(pixels)):
        if pixels[index] == old:
            pixels[index] = new


def shifted(part: softrender.Part, offset: Vec) -> softrender.Part:
    points = [(x + offset[0], y + offset[1], z + offset[2]) for x, y, z in part.points]
    return part._replace(points=points)


def center_of(box: Box) -> Vec:
    return (
        (box[0][0] + box[1][0]) / 2.0,
        (box[0][1] + box[1][1]) / 2.0,
        (box[0][2] + box[1][2]) / 2.0,
    )


def overlay(
    first: Sequence[float], second: Sequence[float], size: int
) -> tuple[softrender.Canvas, float]:
    """Both silhouettes, given by their depth buffers, on one canvas: grey where both cover,
    a side's own color where only it does; also the share of covered texels where they
    disagree."""
    out = softrender.Canvas(size, size)
    both = only = 0
    for index in range(size * size):
        one = first[index] != softrender.NOWHERE
        two = second[index] != softrender.NOWHERE
        if one and two:
            out.pixels[index] = softrender.pack(BOTH)
            both += 1
        elif one:
            out.pixels[index] = softrender.pack(ONLY_FIRST)
            only += 1
        elif two:
            out.pixels[index] = softrender.pack(ONLY_SECOND)
            only += 1
    covered = both + only
    return out, (only / float(covered) if covered else 0.0)


def compare_views(params: dict[str, Any]) -> dict[str, Any]:
    style = parse_style(text_param(params, "style"))
    if style not in COMPARE_STYLES:
        raise BridgeError(
            f"--compare draws parts, xray or silhouette, not {style}.",
            hint="bmaya views NAME --compare OTHER --style silhouette",
        )
    if text_param(params, "section") or text_param(params, "light"):
        raise BridgeError(
            "--compare takes no --section or --light.", hint="bmaya views NAME --compare OTHER"
        )
    views = parse_views(text_param(params, "views"))
    longest = int_param(params, "max_size", 1500, 600, 2400)
    notes: list[str] = []
    first_meshes = drawable(shown_meshes(text_param(params, "names"))[0], notes)
    target = text_param(params, "compare")
    wire = style != "silhouette" and not bool_param(params, "no_wire")
    first = [read_part(shape, 0, wire) for shape in first_meshes]
    if target == "mark":
        if len(first_meshes) != 1:
            raise BridgeError(
                "--compare mark compares one mesh with its mark.",
                hint="Name one mesh: bmaya views NAME --compare mark.",
            )
        second = [mark_part(first_meshes[0], wire)]
        second_name = f"{part_name(first_meshes[0])} (mark)"
    else:
        second_meshes = drawable(shown_meshes(target)[0], notes)
        second = [
            read_part(shape, 0, wire)._replace(color=softrender.part_color(1))
            for shape in second_meshes
        ]
        second_name = names_of(second_meshes)
    first_box = softrender.bounds(first)
    second_box = softrender.bounds(second)
    if first_box is None or second_box is None:
        raise BridgeError("Nothing to draw on one side.", hint="`bmaya audit` shows why.")
    offset = (0.0, 0.0, 0.0)
    if target != "mark":
        a = center_of(first_box)
        b = center_of(second_box)
        offset = (a[0] - b[0], a[1] - b[1], a[2] - b[2])
        second = [shifted(part, offset) for part in second]
        second_box = softrender.bounds(second) or second_box
    box = softrender.bounds(first + second)
    per_unit = _sampling.linear_scale()
    scene_box = in_unit(box, per_unit)
    tile = longest // max(3, len(views))
    triangles = softrender.triangle_count(first + second)
    if triangles * len(views) * 3 > MAX_WORK:
        raise BridgeError(
            f"{triangles} triangles in {len(views)} views are too many to compare in time.",
            hint="Pass fewer --views, like --views front,right.",
        )
    if wire and not softrender.wire_fits(triangles, tile):
        wire = False
        first = [part._replace(edges=[]) for part in first]
        second = [part._replace(edges=[]) for part in second]
        notes.append("edges left out: too dense for these tiles")
    first_name = names_of(first_meshes)
    unit = cmds.currentUnit(query=True, linear=True)
    tiles = [Tile(name, name, False) for name in views]
    images = []
    differ = {}
    deadline = time.perf_counter() + DRAW_SECONDS
    with scene_kept(), view_cameras(tiles, scene_box) as cameras:
        for index, entry in enumerate(tiles):
            if time.perf_counter() > deadline:
                raise BridgeError(
                    f"Comparing stopped after {DRAW_SECONDS:g} seconds, at view {index + 1} of "
                    f"{len(tiles)}.",
                    hint="Pass fewer --views or a smaller --size, like --views front --size 900.",
                )
            view = _sampling.camera_view(cameras[entry.label], tile, tile)
            outlines = []
            sides = (
                (first_name, first, first_box, ONLY_FIRST),
                (second_name, second, second_box, ONLY_SECOND),
            )
            for name, parts, own_box, color in sides:
                canvas = softrender.render(parts, view, tile, tile, style, wire)
                if style == "silhouette":
                    outlines.append(canvas.depth)
                    recolor(canvas, color)
                else:
                    plain = softrender.render(parts, view, tile, tile, "silhouette", False)
                    outlines.append(plain.depth)
                image = to_image(canvas, tile)
                annotate(image, view, own_box, unit, ON_LIGHT, [])
                images.append((f"{entry.label}: {name}", image))
            both, share = overlay(outlines[0], outlines[1], tile)
            differ[entry.label] = rnd(share, 4)
            legend = [
                {"name": first_name, "color": hex_color(ONLY_FIRST)},
                {"name": second_name, "color": hex_color(ONLY_SECOND)},
                {"name": "both", "color": hex_color(BOTH)},
            ]
            image = to_image(both, tile)
            annotate(image, view, box, unit, ON_LIGHT, legend)
            images.append((f"{entry.label}: both", image))
    path = viewport.new_image_path("compare")
    width, height = viewport.compose_sheet(images, 3, (tile, tile), path)
    result: dict[str, Any] = {
        "path": path,
        "width": width,
        "height": height,
        "views": views,
        "style": style,
        "compare": {
            "first": first_name,
            "second": second_name,
            "moved": rnd_list(value * per_unit for value in offset),
            "differ": differ,
        },
        "unit": unit,
    }
    if notes:
        result["note"] = "; ".join(notes)
    return result
