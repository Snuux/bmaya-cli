"""The places where a highlight breaks, for `views --style zebra`: the list in the reply, the rings
in the picture, and `--shapes`, the check of every blend shape."""

from __future__ import annotations

import time
from itertools import zip_longest
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import softrender
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _breaks, _pixels, _sampling, _state
from bmaya_bridge.handlers._common import (
    bool_param,
    listing,
    rnd,
    rnd_list,
    scaled,
    text_param,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers._rows import (
    Read,
    Row,
    read_corner_normals,
    read_points,
    read_rows,
)
from bmaya_bridge.projection import Vec, View

if TYPE_CHECKING:
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage

BREAKS_SHOWN = 12
VERTS_SHOWN = 10
SHAPES_SHOWN = 60
NAMES_SHOWN = 200
# Leaves the bridge time to draw the sheet before it answers with a Timeout.
SWEEP_SECONDS = 25.0
BASE_FORM = "base form"
RING = (226, 38, 54)

Faces = tuple[np.ndarray, np.ndarray]


class Break(NamedTuple):
    """One place, as the mesh is in its row: `row` is None when the sheet had no room for it.
    `spots` are the points, in centimeters, and the normals of `vertex` and of those around it."""

    label: str
    row: int | None
    mesh: int
    place: _breaks.Place
    vertex: int
    spots: list[tuple[Vec, Vec]]


class Form(NamedTuple):
    """A mesh in one state and how far each of its normals is off."""

    mesh: _breaks.Mesh
    off: np.ndarray
    links: _breaks.Links


class Sweep(NamedTuple):
    rows: list[Row]
    read: Read
    breaks: list[Break]
    report: dict[str, Any]


def refuse_misuse(params: dict[str, Any], style: str) -> None:
    section = text_param(params, "section")
    if section and style in _pixels.STYLES:
        raise BridgeError(
            f"--section does not go with --style {style}.",
            hint=f"bmaya views NAME --style xray --section {section}",
        )
    if not bool_param(params, "shapes"):
        return
    if style != "zebra":
        raise BridgeError(
            "--shapes goes with --style zebra.", hint="bmaya views NAME --style zebra --shapes"
        )
    if params.get("rows") or text_param(params, "frames") or text_param(params, "clip"):
        raise BridgeError(
            "--shapes picks the rows itself, so it takes no --row, --frames or --clip.",
            hint="bmaya views NAME --style zebra --shapes; --at FRAME and --with NODE.ATTR=VALUE "
            "check the shapes in another pose.",
        )


def read_faces(shape: str) -> Faces:
    """The corner count of every face and the vertex of every corner."""
    counts, corners = om.MFnMesh(_sampling.dag_path(shape)).getVertices()
    return np.array(counts, dtype=np.int64), np.array(corners, dtype=np.int64)


def form_of(points: list[Vec], faces: Faces, normals: np.ndarray) -> Form:
    mesh = _breaks.Mesh(np.array(points), faces[0], faces[1], normals)
    off, links = _breaks.measure(mesh)
    return Form(mesh, off, links)


def read_form(shape: str, faces: Faces) -> Form:
    return form_of(read_points(shape), faces, read_corner_normals(shape))


def moved(form: Form, base: Form) -> bool:
    return not np.array_equal(form.mesh.points, base.mesh.points)


def breaks_in(
    form: Form, index: int, label: str, row: int | None, base: Form | None = None
) -> list[Break]:
    places = _breaks.places(form.off, form.links, base.off if base else None)
    if not places:
        return []

    points = form.mesh.points
    normals = _breaks.summed(form.mesh.corners, form.mesh.normals, len(points))
    found = []
    for vertex, place in _breaks.culprits(places, form.mesh, form.links):
        near = [vertex, *place.verts[:VERTS_SHOWN]]
        spots = [(tuple(points[each].tolist()), tuple(normals[each].tolist())) for each in near]
        found.append(Break(label, row, index, place, vertex, spots))
    return found


def most_first(breaks: list[Break]) -> list[Break]:
    return sorted(breaks, key=lambda each: _breaks.stands_out(each.place), reverse=True)


def find_breaks(meshes: list[str], rows: list[Row], read: Read) -> list[Break]:
    """Every row measured on its own points and normals."""
    faces = [read_faces(shape) for shape in meshes]
    found = []
    for number, row in enumerate(rows):
        for index in range(len(meshes)):
            form = form_of(read.points[number][index], faces[index], read.normals[number][index])
            found += breaks_in(form, index, row.label, number)
    return most_first(found)


def weights_of(meshes: list[str]) -> dict[str, list[int]]:
    """Every blend shape weight that acts on the meshes, with the numbers of those meshes."""
    found: dict[str, list[int]] = {}
    for index, shape in enumerate(meshes):
        history = cmds.listHistory(shape, pruneDagObjects=True) or []
        for node in cmds.ls(history, type="blendShape") or []:
            for target in cmds.listAttr(node + ".weight", multi=True) or []:
                found.setdefault(f"{node}.{target}", []).append(index)
    return found


def split_weights(plugs: list[str]) -> tuple[list[str], list[dict[str, str]]]:
    """The weights that can be held for a moment, and the others with the reason."""
    free = []
    stuck = []
    for plug in plugs:
        try:
            _state.check(plug)
        except BridgeError as error:
            why = error.message
            value = cmds.getAttr(plug)
            if value:
                why += f" It stays at {rnd(value)} in every row."
            stuck.append({"shape": plug, "why": why})
        else:
            free.append(plug)
    return free, stuck


def sweep_shapes(meshes: list[str], most_rows: int, fit_text: str, per_unit: float) -> Sweep:
    """The meshes with every blend shape at 0, then with each one alone at 1, where only the breaks
    the first form does not have count. The rows are that form and the worst broken shapes."""
    owners = weights_of(meshes)
    if not owners:
        raise BridgeError(
            "None of these meshes has blend shapes.",
            hint="Leave out --shapes to check the mesh as it is: bmaya views NAME --style zebra",
        )
    free, unchecked = split_weights(list(owners))
    faces = [read_faces(shape) for shape in meshes]
    deadline = time.perf_counter() + SWEEP_SECONDS

    # Holding a weight reads every weight of its node, so all of them are held once, around it all.
    rest: list[tuple[str, object]] = [(plug, 0.0) for plug in free if cmds.getAttr(plug)]
    with _state.holding(rest, None):
        base = [read_form(shape, faces[index]) for index, shape in enumerate(meshes)]
        broken: dict[str, list[Break]] = {}
        for plug in free:
            if time.perf_counter() > deadline:
                why = f"No time left after {SWEEP_SECONDS:g} s."
                unchecked.append({"shape": plug, "why": why})
                continue
            with _state.holding([(plug, 1.0)], None):
                forms = {index: read_form(meshes[index], faces[index]) for index in owners[plug]}
            if not any(moved(form, base[index]) for index, form in forms.items()):
                unchecked.append({"shape": plug, "why": "At 1 it moves no vertex."})
                continue
            found = []
            for index, form in forms.items():
                found += breaks_in(form, index, plug, None, base[index])
            if found:
                broken[plug] = most_first(found)

        worst = sorted(broken, key=lambda plug: largest_off(broken[plug]), reverse=True)
        drawn = worst[: most_rows - 1]
        rows = [Row(BASE_FORM, [], None), *(Row(plug, [(plug, 1.0)], None) for plug in drawn)]
        read = read_rows(rows, meshes, fit_text, per_unit, with_normals=True)

    for row, plug in enumerate(drawn, start=1):
        broken[plug] = [each._replace(row=row) for each in broken[plug]]
    own = [each for index, form in enumerate(base) for each in breaks_in(form, index, BASE_FORM, 0)]
    # The worst place of every broken shape first, so that a long list names each of them.
    ranks = zip_longest(*(broken[plug] for plug in worst))
    breaks = [each for rank in ranks for each in rank if each] + most_first(own)

    named = [
        {"shape": plug, "breaks": len(broken[plug]), "off": largest_off(broken[plug])}
        for plug in worst
    ]
    report: dict[str, Any] = {
        "checked": len(owners) - len(unchecked),
        "broken": listing(named, SHAPES_SHOWN),
        "unchecked": listing(unchecked, NAMES_SHOWN),
    }
    if len(drawn) < len(worst):
        report["not_drawn"] = listing(worst[len(drawn) :], NAMES_SHOWN)
    return Sweep(rows, read, breaks, report)


def largest_off(breaks: list[Break]) -> float:
    return rnd(max(each.place.off for each in breaks), 1)


def breaks_report(breaks: list[Break], names: list[str], per_unit: float) -> dict[str, Any]:
    """`names` has the name of every mesh; places are given in scene units."""
    items = []
    for number, each in enumerate(breaks, start=1):
        item: dict[str, Any] = {"n": number, "mesh": names[each.mesh]}
        if each.label:
            item["row"] = each.label
        item["at"] = rnd_list(scaled(each.spots[0][0], per_unit))
        item["vertex"] = each.vertex
        item["verts"] = each.place.verts[:VERTS_SHOWN]
        if len(each.place.verts) > VERTS_SHOWN:
            item["count"] = len(each.place.verts)
        item["off"] = rnd(each.place.off, 1)
        item["around"] = rnd(each.place.around, 1)
        items.append(item)
    return listing(items, BREAKS_SHOWN)


def draw_rings(
    image: QImage, canvas: softrender.Canvas, view: View, breaks: list[Break], row: int
) -> None:
    """A thin ring with its number at every listed break of the row that this view sees."""
    here = {
        number: each
        for number, each in enumerate(breaks[:BREAKS_SHOWN], start=1)
        if each.row == row
    }
    if not here:
        return

    depth = np.frombuffer(canvas.depth).reshape(canvas.height, canvas.width)
    covered = depth[depth != softrender.NOWHERE]
    bias = softrender.DEPTH_BIAS * (covered.max() - covered.min())
    share = image.width() / canvas.width
    spots = {}
    for number, each in here.items():
        # A vertex pushed in hides in its own dent, while the vertices around it show the break.
        placed = softrender.place(each.spots[0][0], view, canvas.width, canvas.height)
        if placed and any(seen(point, normal, depth, bias, view) for point, normal in each.spots):
            spots[number] = (placed[0][0] * share, placed[0][1] * share)
    if not spots:
        return

    gui = qt_gui()
    core = qt_core()
    radius = max(6.0, image.width() / 60.0)
    rings = {
        number: core.QRectF(x - radius, y - radius, 2 * radius, 2 * radius)
        for number, (x, y) in spots.items()
    }
    painter = gui.QPainter(image)
    try:
        painter.setRenderHint(gui.QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(max(10, image.width() // 50))
        font.setBold(True)
        painter.setFont(font)
        for width, color in ((5.0, gui.QColor(255, 255, 255, 235)), (2.2, gui.QColor(*RING))):
            painter.setPen(gui.QPen(color, width))
            for ring in rings.values():
                painter.drawEllipse(ring)

        metrics = painter.fontMetrics()
        taken = list(rings.values())
        for number, ring in rings.items():
            high = metrics.height()
            size = (max(high, metrics.horizontalAdvance(str(number)) + 10), high)
            box = free_box(ring, size, taken, image)
            taken.append(box)
            painter.setPen(gui.QPen(gui.QColor(255, 255, 255), 1.5))
            painter.setBrush(gui.QColor(*RING))
            painter.drawRoundedRect(box, high / 2.0, high / 2.0)
            painter.drawText(box, core.Qt.AlignCenter, str(number))
    finally:
        painter.end()


def seen(point: Vec, normal: Vec, depth: np.ndarray, bias: float, view: View) -> bool:
    """Whether the point faces the view, is inside the picture and has nothing in front of it."""
    height, width = depth.shape
    placed = softrender.place(point, view, width, height)
    if placed is None:
        return False
    (x, y, nearness), camera = placed
    if not (0 <= x < width and 0 <= y < height):
        return False

    eye = np.array([0.0, 0.0, 1.0]) if view.ortho else -np.array(camera)
    faces = np.array(normal) @ _pixels.rotation(view) @ eye > 0
    return bool(faces and nearness + bias >= depth[int(y), int(x)])


def free_box(ring: QRectF, size: tuple[float, float], taken: list[QRectF], image: QImage) -> QRectF:
    """Room for a number beside its ring that covers no other ring or number, if there is any."""
    core = qt_core()
    width, height = size
    middle = ring.center()
    beside = middle.y() - height / 2.0
    across = middle.x() - width / 2.0
    corners = (
        (ring.right() + 2, beside),
        (ring.left() - width - 2, beside),
        (across, ring.top() - height - 1),
        (across, ring.bottom() + 1),
    )
    boxes = [core.QRectF(x, y, width, height) for x, y in corners]
    whole = core.QRectF(0, 0, image.width(), image.height())
    for box in boxes:
        if whole.contains(box) and not any(box.intersects(other) for other in taken):
            return box
    return boxes[0]
