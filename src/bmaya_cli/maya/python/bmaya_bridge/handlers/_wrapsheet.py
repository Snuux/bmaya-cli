"""The sheets of `bmaya wrap`: the wrapped mesh colored by distance, and the point pairs."""

from __future__ import annotations

import math
from types import ModuleType
from typing import TYPE_CHECKING, Any

import numpy as np
from maya import cmds

from bmaya_bridge import skinweights, softrender
from bmaya_bridge.handlers import _images, _sampling, _state, viewport
from bmaya_bridge.handlers._common import (
    hex_color,
    int_param,
    rnd,
    scene_kept,
    text_param,
    undo_off,
    unit_per_cm,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers._wrapscene import to_world
from bmaya_bridge.handlers.mesh import single_mesh
from bmaya_bridge.projection import View, project

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.align import Similarity
    from bmaya_bridge.wrapping.engine import Placement, Result
    from bmaya_bridge.wrapping.mesh import Mesh, Points
    from bmaya_bridge.wrapping.points import Frame

HEAT_FULL = 1.0
"""Distance, in percent of the base diagonal, drawn fully red on the sheet."""
SAME_SPOT = 0.02
"""Problems closer than this share of the diagonal get one label on the sheet."""
HELD_COLOR = (150, 150, 150)
PROBLEM_COLOR = (200, 30, 30)
BASE_COLOR = (40, 120, 255)
SET_COLOR = (30, 170, 70)
PROPOSED_COLOR = (235, 150, 20)
CHECK_COLOR = (220, 40, 40)
POINT_LEGEND = (
    ("point on BASE", BASE_COLOR),
    ("set", SET_COLOR),
    ("proposed", PROPOSED_COLOR),
    ("proposed, check it", CHECK_COLOR),
)
PAIRS_PER_SHEET = 8
OVERVIEW_VIEWS = ("front", "right", "back")


def add_spot(spots: list[tuple[Any, str]], where: Any, text: str, near: float) -> None:  # noqa: ANN401
    """One place often has several kinds of problem: they share a label, not cover each other."""
    for index, (other, label) in enumerate(spots):
        if np.linalg.norm(np.asarray(other) - where) <= near:
            spots[index] = (other, f"{label} {text}")
            return
    spots.append((where, text))


def draw(summary: dict[str, Any], result: Result, base: str, params: dict[str, Any]) -> None:
    """Views of the wrapped mesh, each vertex colored by its distance to the target."""
    from bmaya_bridge.handlers.views import get_model_views

    shape = single_mesh(summary.get("mesh") or base)
    distances = result.quality.distances
    paint = [skinweights.heat(math.sqrt(min(d / HEAT_FULL, 1.0))) for d in distances]
    held = result.held if len(result.held) == len(paint) else np.zeros(len(paint))
    for i in np.flatnonzero(held >= 1.0):
        paint[i] = HELD_COLOR
    unit = cmds.currentUnit(query=True, linear=True)
    percent = float(np.linalg.norm(np.ptp(result.points, axis=0))) / 100.0 * unit_per_cm()
    legend = [
        {"name": "on the target", "color": hex_color(skinweights.heat(0.0))},
        {
            "name": f"{rnd(HEAT_FULL * percent / 4, 3)} {unit}",
            "color": hex_color(skinweights.heat(0.5)),
        },
        {
            "name": f"{rnd(HEAT_FULL * percent, 3)} {unit} or more",
            "color": hex_color(skinweights.heat(1.0)),
        },
    ]
    if held.any():
        legend.append({"name": "held", "color": hex_color(HELD_COLOR)})
    spots: list[tuple[Any, str]] = []
    numbers: dict[str, list[str]] = {}
    near = float(np.linalg.norm(np.ptp(result.points, axis=0))) * SAME_SPOT
    for number, problem in enumerate(summary["problems"][:12], start=1):
        if "centre" in problem:
            where = to_world(np.asarray([problem["centre"]]), base)[0]
            add_spot(spots, where, f"#{number}", near)
            numbers.setdefault(problem["kind"], []).append(f"#{number}")
    labels = [(tuple(where), text, PROBLEM_COLOR) for where, text in spots]
    marks = [softrender.Mark([where], color, dots=True) for where, _, color in labels]
    for kind, spots in numbers.items():
        legend.append({"name": f"{kind}: {' '.join(spots)}", "color": hex_color(PROBLEM_COLOR)})
    kept = summary.get("shape")
    weight = f"{kept['node']}.weight[{kept['index']}]" if kept else ""
    # the new target sits at weight 0; the sheet must show it at 1, without an undo step
    with undo_off():
        try:
            if weight:
                cmds.setAttr(weight, 1.0)
            sheet = get_model_views(
                {
                    "names": shape,
                    "views": text_param(params, "views") or "front,right,back",
                    "style": "parts",
                    "max_size": int_param(params, "max_size", 0, 0, 4000),
                },
                marks=marks,
                labels=labels,
                paint={shape: paint},
                paint_legend=legend,
            )
        finally:
            if weight:
                cmds.setAttr(weight, 0.0)
    for key in ("path", "width", "height", "views"):
        summary[key] = sheet[key]


def plan_sheet(
    show: str,
    rows: list[dict[str, Any]],
    base_mesh: Mesh,
    placement: Placement,
    base_shape: str,
    target_shape: str,
    only: list[str],
    size: float,
) -> dict[str, Any]:
    """Tiles for `draw_points` to draw: cameras and marks in world space."""
    from bmaya_bridge.wrapping.mesh import vertex_normals
    from bmaya_bridge.wrapping.points import crop, overview
    from bmaya_bridge.wrapping.surface import Surface

    sim = placement.fit.transform
    unit = base_mesh.diagonal
    tiles: list[dict[str, Any]] = []
    surface = Surface(placement.target)

    def color(row: dict[str, Any]) -> tuple[int, int, int]:
        if row["state"] == "set":
            return SET_COLOR
        return CHECK_COLOR if row.get("check") else PROPOSED_COLOR

    if show == "overview":
        base_normals = vertex_normals(base_mesh)
        for mesh, shape, moved in (
            (base_mesh, base_shape, None),
            (placement.target, target_shape, sim),
        ):
            for view in OVERVIEW_VIEWS:
                frame = overview(mesh.points, view)
                marks = []
                for row in rows:
                    key = "base" if moved is None else "target"
                    if key not in row:
                        continue
                    at = np.array(row[key])
                    if moved is None:
                        normal = surface_normal(base_mesh, base_normals, at)
                    else:
                        normal = surface.normals[surface.closest(at[None]).triangles[0]]
                    if normal @ frame.look > 0.2:
                        continue
                    text = row["name"] if moved is None else _tag(row)
                    marks.append((at, text, BASE_COLOR if moved is None else color(row)))
                depth = 0.5 * float(np.ptp(mesh.points @ frame.look)) + 0.05 * unit
                title = f"{'base' if moved is None else 'target'} {view}"
                tiles.append(_tile(frame, shape, base_shape, moved, title, depth, 0.1, marks, 1.12))
        return {"columns": 3, "tiles": tiles}

    wanted = [r for r in rows if not only or r["name"] in only]
    wanted.sort(key=lambda r: (r["state"] == "set", not r.get("check"), r.get("confidence", 1.0)))
    for row in wanted[:PAIRS_PER_SHEET]:
        view = row["view"]
        base_frame = crop(np.array(row["base"]), view, size)
        tiles.append(
            _tile(
                base_frame,
                base_shape,
                base_shape,
                None,
                f"{row['name']} base",
                size,
                0.25,
                [(np.array(row["base"]), row["name"], BASE_COLOR)],
                1.0,
            )
        )
        if "target" in row:
            target_frame = crop(np.array(row["target"]), view, size)
            tiles.append(
                _tile(
                    target_frame,
                    target_shape,
                    base_shape,
                    sim,
                    f"{row['name']} target {_tag(row, named=False)}",
                    size,
                    0.25,
                    [(np.array(row["target"]), row["name"], color(row))],
                    1.0,
                )
            )
    return {"columns": 4, "tiles": tiles, "more": max(0, len(wanted) - PAIRS_PER_SHEET)}


def surface_normal(mesh: Mesh, normals: Points, at: Points) -> Points:
    nearest = int(np.argmin(np.linalg.norm(mesh.points - at, axis=1)))
    return np.asarray(normals[nearest])


def _tag(row: dict[str, Any], named: bool = True) -> str:
    name = f"{row['name']} " if named else ""
    if row["state"] == "set":
        return f"{name}set"
    mark = " CHECK" if row.get("check") else ""
    return f"{name}{row.get('confidence', 0):.2f}{mark}"


def _tile(
    frame: Frame,
    shape: str,
    base_shape: str,
    moved: Similarity | None,
    title: str,
    depth: float,
    grid: float,
    marks: list[tuple[Points, str, tuple[int, int, int]]],
    margin: float,
) -> dict[str, Any]:
    """One picture: a camera on `frame` (in the base's frame) and its marks, all in world space.

    `moved` is the target's placement: the target is drawn where it stands in
    the scene, so the camera goes where the base-frame camera would be if the
    target were placed.
    """
    inverse = moved.inverse() if moved is not None else None

    def to_scene(p: Points) -> Points:
        q = np.asarray(p, dtype=np.float64).reshape(-1, 3)
        if inverse is not None:
            q = inverse.apply(q)
        return to_world(q, base_shape)

    origin = to_world(np.zeros((1, 3)), base_shape)[0]

    def direction(v: Points) -> tuple[list[float], float]:
        q = np.asarray(v, dtype=np.float64).reshape(1, 3)
        if inverse is not None:
            q = inverse.apply_vectors(q) * inverse.scale
        world = to_world(q, base_shape)[0] - origin
        length = float(np.linalg.norm(world))
        return (world / max(length, 1e-12)).tolist(), length

    right, stretch = direction(frame.right)
    up, _ = direction(frame.up)
    look, _ = direction(frame.look)
    return {
        "mesh": shape,
        "title": title,
        "centre": to_scene(frame.center)[0].tolist(),
        "right": right,
        "up": up,
        "look": look,
        "width": frame.width * stretch,
        "height": frame.height * stretch,
        "depth": depth * stretch,
        "ortho": max(frame.width, frame.height) * margin * stretch,
        "grid": grid,
        "marks": [
            {"at": to_scene(at)[0].tolist(), "text": text, "color": list(rgb)}
            for at, text, rgb in marks
        ],
    }


def draw_points(summary: dict[str, Any], plan: dict[str, Any], params: dict[str, Any]) -> None:
    """The sheet `plan_sheet` laid out: each tile a gridded straight view of one mesh."""
    tiles = plan["tiles"]
    columns = int(plan["columns"])
    tile = max(240, int_param(params, "max_size", 1600, 400, 4000) // columns)
    light = viewport.parse_light("")
    offscreen = bool(cmds.about(batch=True))
    from bmaya_bridge.handlers.views import others_hidden

    by_mesh: dict[str, list[int]] = {}
    for index, entry in enumerate(tiles):
        by_mesh.setdefault(entry["mesh"], []).append(index)
    drawn: dict[int, Any] = {}
    with scene_kept():
        for mesh, indices in by_mesh.items():
            # hiding the rest of a busy scene takes seconds; once per mesh, not per tile
            with _state.holding(others_hidden([mesh]), None):
                for index in indices:
                    drawn[index] = point_tile(tiles[index], tile, light, offscreen)
    images = [
        (entry["title"], _images.under_label(drawn[index])) for index, entry in enumerate(tiles)
    ]
    legend = [{"name": name, "color": hex_color(color)} for name, color in POINT_LEGEND]
    path = _images.new_image_path("wrap_points")
    footer = _images.legend_strip(legend, columns * tile, tile)
    width, height = _images.compose_sheet(
        images, columns, (tile, images[0][1].height()), path, footer
    )
    summary.update({"path": path, "width": width, "height": height})
    if plan.get("more"):
        summary["not_drawn"] = plan["more"]


def point_tile(entry: dict[str, Any], tile: int, light: str, offscreen: bool) -> Any:  # noqa: ANN401
    """One tile through a temporary orthographic camera on the tile's frame."""
    look = np.asarray(entry["look"], dtype=float)
    look /= np.linalg.norm(look)
    right = np.asarray(entry["right"], dtype=float)
    right -= look * (right @ look)
    right /= np.linalg.norm(right)
    up = np.cross(-look, right)
    depth = float(entry["depth"])
    position = np.asarray(entry["centre"], dtype=float) - look * depth
    camera = cmds.ls(cmds.camera(orthographic=True)[0], long=True)[0]
    try:
        shape = cmds.listRelatives(camera, shapes=True, fullPath=True)[0]
        cmds.setAttr(shape + ".renderable", False)
        matrix = [*right, 0.0, *up, 0.0, *(-look), 0.0, *position, 1.0]
        cmds.xform(camera, worldSpace=True, matrix=[float(v) for v in matrix])
        # setAttr takes the scene's unit; the tile and the xform matrix are in centimetres
        unit = unit_per_cm()
        cmds.setAttr(shape + ".orthographicWidth", float(entry["ortho"]) * unit)
        cmds.setAttr(shape + ".nearClipPlane", max(depth * 0.01, 0.001) * unit)
        cmds.setAttr(shape + ".farClipPlane", depth * 2.0 * unit)
        from bmaya_bridge.handlers.views import shaded_tile

        image = shaded_tile(camera, light, tile, offscreen)
        view = _sampling.camera_view(camera, tile, tile, overscan=not offscreen)
        mark_tile(image, view, entry, (right, up), tile)
    finally:
        cmds.delete(camera)
    return image


def mark_tile(
    image: Any,  # noqa: ANN401
    view: View,
    entry: dict[str, Any],
    axes: tuple[Any, Any],
    tile: int,
) -> None:
    """The U,V grid with its numbers, then each point as a dot with a label that dodges others."""
    gui = qt_gui()
    core = qt_core()
    right, up = axes
    centre = np.asarray(entry["centre"], dtype=float)
    width, height, step = float(entry["width"]), float(entry["height"]), float(entry["grid"])

    def pixel(point: Any) -> tuple[float, float] | None:  # noqa: ANN401
        return project(tuple(float(v) for v in point), view, tile, tile)

    def at(u: float, v: float) -> Any:  # noqa: ANN401
        return centre + right * (u - 0.5) * width + up * (0.5 - v) * height

    painter = gui.QPainter(image)
    try:
        painter.setRenderHint(gui.QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(max(10, tile // 34))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        count = round(1.0 / step)
        last_x = last_y = -1e9

        def number(x: float, y: float, text: str) -> None:
            box = core.QRectF(
                x - 2, y - metrics.ascent(), metrics.horizontalAdvance(text) + 4, metrics.height()
            )
            painter.fillRect(box, gui.QColor(0, 0, 0, 150))
            painter.setPen(gui.QColor(255, 255, 160))
            painter.drawText(core.QPointF(x, y), text)

        # difference darkens the light mesh and the grey behind it alike
        painter.setCompositionMode(gui.QPainter.CompositionMode_Difference)
        painter.setPen(gui.QPen(gui.QColor(60, 60, 60), 1.0))
        for k in range(count + 1):
            t = k * step
            for a, b in ((at(t, 0.0), at(t, 1.0)), (at(0.0, t), at(1.0, t))):
                pa, pb = pixel(a), pixel(b)
                if pa and pb:
                    painter.drawLine(core.QPointF(*pa), core.QPointF(*pb))
        painter.setCompositionMode(gui.QPainter.CompositionMode_SourceOver)

        for k in range(count + 1):
            t = k * step
            text = f"{t:g}"
            top, left = pixel(at(t, 0.0)), pixel(at(0.0, t))
            if top and 0 < k < count:
                x = top[0] - metrics.horizontalAdvance(text) / 2
                if x > last_x + 4:  # a narrow side view has no room for every number
                    number(x, max(top[1] - 3, metrics.ascent() + 24), text)
                    last_x = x + metrics.horizontalAdvance(text)
            if left and 0 < k < count and left[1] > last_y + metrics.height():
                number(max(left[0] + 3, 2.0), left[1] - 2, text)
                last_y = left[1]

        radius = max(3.0, tile / 110)
        spots = [(mark, pixel(mark["at"])) for mark in entry["marks"]]
        shown = [(mark, where) for mark, where in spots if where is not None]
        size = 2 * radius
        taken = [
            core.QRectF(where[0] - radius, where[1] - radius, size, size) for _, where in shown
        ]
        for mark, where in shown:
            box = label_box(core, metrics, mark["text"], where, radius, tile, taken)
            taken.append(box)
            color = gui.QColor(*mark["color"])
            if abs(box.center().y() - where[1]) > metrics.height() / 2:
                near = box.left() if box.left() > where[0] else box.right()
                painter.setPen(gui.QPen(color, 1.0))
                painter.drawLine(core.QPointF(*where), core.QPointF(near, box.center().y()))
            painter.fillRect(box, gui.QColor(255, 255, 255, 200))
            painter.setPen(color)
            baseline = box.top() + metrics.ascent()
            painter.drawText(core.QPointF(box.left() + 3, baseline), mark["text"])

        painter.setPen(gui.QPen(gui.QColor(255, 255, 255), 1.5))
        for mark, where in shown:
            painter.setBrush(gui.QColor(*mark["color"]))
            painter.drawEllipse(core.QPointF(*where), radius, radius)
    finally:
        painter.end()


def label_box(
    core: ModuleType,
    metrics: Any,  # noqa: ANN401
    text: str,
    where: tuple[float, float],
    radius: float,
    tile: int,
    taken: list[Any],
) -> Any:  # noqa: ANN401
    """The nearest free place for a label beside its dot, inside the tile."""
    width, height = metrics.horizontalAdvance(text) + 6, metrics.height()
    right = min(where[0] + radius + 3, tile - width)
    left = max(where[0] - radius - 3 - width, 0.0)
    top = where[1] - height / 2
    boxes = [
        core.QRectF(x, top + shift * height, width, height)
        for shift in (0, 1, -1, 2, -2, 3, -3, 4, -4)
        for x in (right, left)
    ]
    inside = [box for box in boxes if box.top() >= 0 and box.bottom() <= tile]
    free = [box for box in inside if not any(box.intersects(other) for other in taken)]
    return (free or inside)[0]
