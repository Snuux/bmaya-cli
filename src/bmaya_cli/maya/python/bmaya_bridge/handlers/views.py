from __future__ import annotations

import contextlib
import math
import os
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import framespec, skinweights, softrender, statespec, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import (
    _images,
    _offscreen,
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
    hex_color,
    int_param,
    rnd,
    rnd_list,
    scaled,
    scene_kept,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers.framing import aim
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
STYLES = (*softrender.STYLES, "shaded")
AXES = "xyz"
RIG = "bmaya_views"
ORTHO_MARGIN = 1.3
SMOOTH_TILE = 800
SMOOTH_WORK = 600_000
MAX_WORK = 3_000_000
DRAW_SECONDS = 30.0
LEGEND_LIMIT = 12
NO_MATERIAL = "no material"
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


def material_triangles(shape: str) -> dict[str, list[int]]:
    """Each material of a mesh with the point indices of the triangles that wear it."""
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    engines, polygon_engine = mesh.getConnectedShaders(0)
    names = []
    for engine in engines:
        shaders = cmds.listConnections(
            om.MFnDependencyNode(engine).name() + ".surfaceShader", source=True, destination=False
        )
        names.append(shaders[0] if shaders else NO_MATERIAL)
    counts, points = mesh.getTriangles()
    split: dict[str, list[int]] = {}
    start = 0
    for polygon, count in enumerate(counts):
        index = polygon_engine[polygon]
        name = names[index] if index >= 0 else NO_MATERIAL
        split.setdefault(name, []).extend(points[start * 3 : (start + count) * 3])
        start += count
    return split


def paint_materials(
    shapes: list[str], row_parts: list[list[softrender.Part]]
) -> tuple[list[list[softrender.Part]], list[dict[str, Any]], int]:
    """Each mesh cut into one part per material, colored by material, and the legend for them."""
    splits = [material_triangles(shape) for shape in shapes]
    counts: dict[str, int] = {}
    for split in splits:
        for name in split:
            counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    colors = {name: softrender.part_color(index) for index, name in enumerate(ranked)}
    painted = [
        [
            row[index]._replace(triangles=triangles, color=colors[name])
            for index, split in enumerate(splits)
            for name, triangles in split.items()
        ]
        for row in row_parts
    ]
    legend = [
        {"name": name, "color": hex_color(colors[name]), "meshes": counts[name]}
        for name in ranked[:LEGEND_LIMIT]
    ]
    return painted, legend, len(ranked)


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
    return (scaled(box[0], scale), scaled(box[1], scale))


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


def legend_strip(parts: list[dict[str, Any]], width: int, tile: int) -> QImage:
    """The legend as a strip for the foot of the sheet, so it never covers the model."""
    gui = qt_gui()
    core = qt_core()
    font = gui.QFont()
    font.setPixelSize(max(11, tile // 45))
    metrics = gui.QFontMetrics(font)
    row = metrics.height() + 3
    cell = max(metrics.horizontalAdvance(part["name"]) for part in parts) + 34
    columns = max(1, width // cell)
    lines = math.ceil(len(parts) / columns)
    strip = gui.QImage(width, lines * row + 8, gui.QImage.Format_RGB32)
    strip.fill(gui.QColor(40, 40, 40))
    painter = gui.QPainter(strip)
    try:
        painter.setFont(font)
        painter.setPen(gui.QColor(255, 255, 255))
        for index, part in enumerate(parts):
            x = 6 + (index % columns) * cell
            y = 4 + (index // columns) * row
            painter.fillRect(core.QRectF(x, y + 2, 12, row - 5), gui.QColor(part["color"]))
            painter.drawText(core.QPointF(x + 17, y + metrics.ascent()), part["name"])
    finally:
        painter.end()
    return strip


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
    """Visibility off for the other geometry, where it can be held for a moment: a locked
    or driven visibility stays as it is rather than failing the sheet."""
    sets: list[tuple[str, object]] = []
    for path in viewport.hidden_for(cmds.ls(meshes, long=True)):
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
    (`vtx:ids`, `near:node:r`, `joint=share`, `a+b`) frames its vertices; among plain names a joint
    frames the vertices it and the joints below it move by half or more, and a joint that moves
    none, like any other node, its box and everything under it."""
    if not text:
        return [], []
    if zonespec.is_zone(text):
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


def read_rows(
    rows: list[Row], meshes: list[str], fit_text: str, per_unit: float
) -> tuple[list[list[list[Vec]]], list[dict[str, Any]], Box | None]:
    """Every row's mesh points and held state, and the box `--fit` asks for over all rows."""
    row_points: list[list[list[Vec]]] = []
    row_states: list[dict[str, Any]] = []
    fit_box: Box | None = None
    picked, plain = fit_targets(fit_text, meshes)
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
    return row_points, row_states, fit_box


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
    if text_param(params, "compare"):
        from bmaya_bridge.handlers.views_compare import compare_views  # it imports this module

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
    wire = drawn and style != "silhouette" and not bool_param(params, "no_wire")
    if wire and not softrender.wire_fits(triangles, tile):
        wire = False
        notes.append(
            f"edges left out: {triangles} triangles are too dense for {tile} px tiles; "
            "name fewer meshes, pass fewer --views or a bigger --size to see them"
        )
    scale = 2 if tile <= SMOOTH_TILE and work <= SMOOTH_WORK else 1

    per_unit = unit_per_cm()
    row_points, row_states, fit_box = read_rows(rows, meshes, fit_text, per_unit)

    parts = [
        read_part(shape, index, wire, row_points[0][index]) for index, shape in enumerate(meshes)
    ]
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
    material_total = 0
    named = [name for name in text_param(params, "names").split(",") if name.strip()]
    stacked = overlapping(meshes, row_parts[0]) if len(named) > 1 and not marks else None
    if stacked:
        notes.append(
            f"{stacked[0]} and {stacked[1]} lie over each other; "
            f"bmaya views {stacked[0]} --compare {stacked[1]} draws them side by side"
        )
    if style == "materials":
        row_parts, legend, material_total = paint_materials(meshes, row_parts)
        if material_total > len(softrender.PALETTE):
            notes.append(
                f"{material_total} materials share {len(softrender.PALETTE)} colors; "
                "name fewer meshes to tell them apart"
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
        legend = [{"name": name, "color": hex_color(colors[name])} for name in names[:LEGEND_LIMIT]]

    offscreen = bool(cmds.about(batch=True))
    hidden = others_hidden(meshes) if not drawn and source != "scene" else []
    images = []
    drawing = 0
    with (
        scene_kept(),
        view_cameras(tiles, scene_box) as cameras,
        _state.holding(hidden, None),
    ):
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
                    measure=fit_box is None,
                )
                label = f"{row.label} | {entry.label}" if row.label else entry.label
                images.append((label, image))

    path = _images.new_image_path("views")
    footer = legend_strip(legend, columns * tile, tile) if legend else None
    width, height = _images.compose_sheet(images, columns, (tile, tile), path, footer)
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
            {"label": row.label, **row_states[index]} for index, row in enumerate(rows)
        ]
    if fit_text:
        result["fitted"] = fit_text
    if light:
        result["light"] = light
    if offscreen and not drawn:
        result["offscreen"] = True
    if hidden:
        result["hidden"] = len(hidden)
    if notes:
        result["note"] = "; ".join(notes)
    return result
