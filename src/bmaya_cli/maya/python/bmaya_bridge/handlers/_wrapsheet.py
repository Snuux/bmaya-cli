"""The sheets of `bmaya wrap`: the wrapped mesh colored by its condition, and the point pairs."""

from __future__ import annotations

import math
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Any

import numpy as np
from maya import cmds
from numpy.typing import NDArray

from bmaya_bridge import softrender
from bmaya_bridge.handlers import _images, _sampling, _state, _wraptarget, viewport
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
from bmaya_bridge.handlers._rows import Box
from bmaya_bridge.handlers._wrapscene import to_world
from bmaya_bridge.handlers.mesh import single_mesh
from bmaya_bridge.projection import View, project

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.align import Similarity
    from bmaya_bridge.wrapping.engine import Placement, Result
    from bmaya_bridge.wrapping.mesh import Index, Mesh, Points
    from bmaya_bridge.wrapping.points import Frame

OFF_FROM, OFF_FULL = 0.25, 1.0
"""Where a vertex starts to show as off the target and where fully, in percent of the diagonal."""
CHANGED = 0.05
"""Vertices that moved more than this share of the largest move are the changed part."""
LOCAL = 0.6
"""A changed part longer than this share of the mesh is the whole mesh."""
CLOSE = 0.1
"""Half the size of the box around the worst spot, as a share of the mesh."""
ASKED = 1.2
"""From here on the legend says that all of the mesh had to stretch."""
LOOKED_AT = 200
"""How many vertices are enough to tell from where a spot is seen."""
FACING = 0.3
"""A view that meets the surface at a sharper angle (cosine) shows nothing of it."""
SAME_SPOT = 0.02
"""Problems closer than this share of the diagonal get one label on the sheet."""
SHEET = 2000
"""The longest side of the result's sheet: two rows of the result and two of TARGET."""
CALM_COLOR = (225, 228, 232)
UNEVEN_COLOR = (250, 190, 70)
SPOILED_COLOR = (215, 40, 40)
OFF_COLOR = (130, 60, 200)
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
LINE_MARGIN = 1.4
"""How much of a mesh is drawn around a line, against its own size."""
WHERE_MARGIN = 1.5
"""The tile with every pair of one side is this many times wider than its points lie apart: the
names stand beside the points and must stay inside."""
OVERVIEW_VIEWS = ("front", "right", "back")


@dataclass(frozen=True)
class Trace:
    """A line as it runs on the base and on the placed target, both in the base's frame."""

    name: str
    view: str
    through: list[str]
    base: Points
    target: Points


def add_spot(spots: list[tuple[Any, str]], where: Any, text: str, near: float) -> None:  # noqa: ANN401
    """One place often has several kinds of problem: they share a label, not cover each other."""
    for index, (other, label) in enumerate(spots):
        if np.linalg.norm(np.asarray(other) - where) <= near:
            spots[index] = (other, f"{label} {text}")
            return
    spots.append((where, text))


def draw(
    summary: dict[str, Any], result: Result, rest: Mesh, base: str, params: dict[str, Any]
) -> None:
    """Views of the wrapped mesh over the same views of the target, and under them the part that
    changed, the first problem or the worst spot, close, again on both.

    A vertex is colored when a polygon around it lost its shape, or when it is off the target.
    """
    from bmaya_bridge.handlers.views import get_model_views, parse_views

    shape = single_mesh(summary.get("mesh") or base)
    diagonal = float(np.linalg.norm(np.ptp(result.points, axis=0)))
    paint, legend = condition(result, diagonal)
    spots, numbers = problem_spots(summary["problems"], base, diagonal * SAME_SPOT)
    labels = [(tuple(where), text, PROBLEM_COLOR) for where, text in spots]
    for kind, own in numbers.items():
        legend.append({"name": f"{kind}: {' '.join(own)}", "color": hex_color(PROBLEM_COLOR)})

    views = text_param(params, "views") or "front,right,back"
    laid = rest.moved(to_world(result.points, base))
    first = next((np.asarray(where) for where, _ in spots), None)
    what, close = close_up(result, laid, to_world(rest.points, base), first)
    near_labels = [label for label in labels if inside(np.array([label[0]]), close)[0]]
    asked = parse_views(views)
    close_views = facing_views(laid, close, len(asked))
    columns = _wraptarget.columns_of(len(asked))
    lines = 4 * math.ceil(len(asked) / columns)
    longest = int_param(params, "max_size", 0, 0, 4000) or SHEET
    tile = min(max(longest // max(lines, columns), math.ceil(400 / columns)), 2000 // columns)
    common = {"names": shape, "style": "parts", "max_size": tile * columns}
    kept = summary.get("shape")
    weight = f"{kept['node']}.weight[{kept['index']}]" if kept else ""
    # the new target sits at weight 0; the sheet must show it at 1, without an undo step
    with undo_off():
        try:
            if weight:
                cmds.setAttr(weight, 1.0)
            whole = get_model_views(
                {**common, "views": views}, marks=dots(labels), labels=labels, paint={shape: paint}
            )
            near = get_model_views(
                {**common, "views": close_views},
                frame=close,
                marks=dots(near_labels),
                labels=near_labels,
                paint={shape: paint},
            )
        finally:
            if weight:
                cmds.setAttr(weight, 0.0)
    goal = result.placement.target
    goal = goal.moved(to_world(goal.points, base))
    everything = box_of(laid.points.min(axis=0), laid.points.max(axis=0))
    with scene_kept(), undo_off():
        beside = _wraptarget.row_of(goal, asked, tile, everything, laid.points)
        beside_near = _wraptarget.row_of(goal, close_views.split(","), tile, close, None)
    rows = [
        _images.load_opaque(whole["path"]),
        beside,
        _images.load_opaque(near["path"]),
        beside_near,
        _images.legend_strip(legend, tile * columns, tile),
    ]
    path = _images.new_image_path("wrap")
    width, height = _images.compose_sheet(
        [("", row) for row in rows],
        1,
        (rows[0].width(), rows[0].height()),
        path,
        heights=[row.height() for row in rows],
    )
    summary.update({"path": path, "width": width, "height": height, "views": whole["views"]})
    summary["close_up"] = {"of": what, "views": near["views"]}


def dots(labels: list[tuple[Any, str, softrender.Color]]) -> list[softrender.Mark]:
    return [softrender.Mark([where], color, dots=True) for where, _, color in labels]


def condition(
    result: Result, diagonal: float
) -> tuple[list[softrender.Color], list[dict[str, Any]]]:
    """The color of every vertex, and what the colors mean."""
    quality = result.quality
    off = np.clip((quality.distances - OFF_FROM) / (OFF_FULL - OFF_FROM), 0.0, 1.0)
    paint = []
    for vertex, spoiled in enumerate(quality.spoiled):
        away = off[vertex]
        if result.held[vertex] >= 1.0:
            paint.append(HELD_COLOR)
        elif away > 0:
            paint.append(softrender.mix(CALM_COLOR, OFF_COLOR, float(away)))
        elif spoiled < 0.5:
            paint.append(softrender.mix(CALM_COLOR, UNEVEN_COLOR, 2.0 * float(spoiled)))
        else:
            paint.append(softrender.mix(UNEVEN_COLOR, SPOILED_COLOR, 2.0 * float(spoiled) - 1.0))

    unit = cmds.currentUnit(query=True, linear=True)
    far = rnd(OFF_FULL / 100.0 * diagonal * unit_per_cm(), 3)
    legend = [
        {"name": "faces kept their shape", "color": hex_color(CALM_COLOR)},
        {"name": "stretched or unlike the next", "color": hex_color(UNEVEN_COLOR)},
        {"name": "spoiled", "color": hex_color(SPOILED_COLOR)},
    ]
    if quality.asked > ASKED:
        times = f"all faces share a stretch of {quality.asked:.1f} times: not painted"
        legend.append({"name": times, "color": ""})
    if off.any():
        name = f"off TARGET, full color over {far} {unit}"
        legend.append({"name": name, "color": hex_color(OFF_COLOR)})
    if quality.inner.any():
        legend.append({"name": "inner side: TARGET has none, not counted", "color": ""})
    if result.held.any():
        legend.append({"name": "held", "color": hex_color(HELD_COLOR)})
    return paint, legend


def problem_spots(
    problems: list[dict[str, Any]], base: str, near: float
) -> tuple[list[tuple[Any, str]], dict[str, list[str]]]:
    """The places of the first problems in the world, and the numbers of each kind."""
    spots: list[tuple[Any, str]] = []
    numbers: dict[str, list[str]] = {}
    for number, problem in enumerate(problems[:12], start=1):
        if "centre" in problem:
            where = to_world(np.asarray([problem["centre"]]), base)[0]
            add_spot(spots, where, f"#{number}", near)
            numbers.setdefault(problem["kind"], []).append(f"#{number}")
    return spots, numbers


def close_up(result: Result, laid: Mesh, before: Points, first: Points | None) -> tuple[str, Box]:
    """What to draw close and its box in the world: the part that changed when the rest of the
    mesh stayed, else the first problem, else the most spoiled spot."""
    points = laid.points
    moved = np.linalg.norm(points - before, axis=1)
    changed = points[moved > CHANGED * moved.max()]
    size = float(np.ptp(points, axis=0).max())
    if len(changed) and np.ptp(changed, axis=0).max() < LOCAL * size:
        return "what changed", box_of(changed.min(axis=0), changed.max(axis=0))
    if first is not None:
        return "the first problem", box_of(first - CLOSE * size, first + CLOSE * size)
    worst = np.argsort(-np.maximum(result.quality.spoiled, result.quality.distances / OFF_FULL))
    asked = worst[:LOOKED_AT]
    in_sight = asked[np.any(list(seen(laid, asked).values()), axis=0)]
    middle = points[in_sight[0] if len(in_sight) else worst[0]]
    return "the worst spot", box_of(middle - CLOSE * size, middle + CLOSE * size)


def box_of(low: Points, high: Points) -> Box:
    return tuple(low.tolist()), tuple(high.tolist())


def inside(points: Points, box: Box) -> NDArray[np.bool_]:
    held: NDArray[np.bool_] = ((points >= box[0]) & (points <= box[1])).all(axis=1)
    return held


def facing_views(laid: Mesh, box: Box, count: int) -> str:
    """The `count` straight views that see the most of the mesh inside the box."""
    inner = np.flatnonzero(inside(laid.points, box))
    asked = inner[:: max(1, len(inner) // LOOKED_AT)]
    area = {name: int(there.sum()) for name, there in seen(laid, asked).items()}
    return ",".join(sorted(area, key=lambda name: -area[name])[:count])


def seen(laid: Mesh, vertices: Index) -> dict[str, NDArray[np.bool_]]:
    """Which of the vertices every straight view sees: turned to it, with nothing in front."""
    from bmaya_bridge.wrapping.mesh import vertex_normals
    from bmaya_bridge.wrapping.surface import Surface

    up = np.eye(3)[_sampling.up_index()]
    right = np.array([1.0, 0.0, 0.0])
    front = np.cross(right, up)
    views = {
        "front": front,
        "back": -front,
        "right": right,
        "left": -right,
        "top": up,
        "bottom": -up,
    }
    surface = Surface(laid)
    normals = vertex_normals(laid)[vertices]
    reach = laid.diagonal
    out = {}
    for name, look in views.items():
        looks = np.broadcast_to(look, normals.shape)
        start = laid.points[vertices] + 0.02 * reach * looks
        covered, _, _ = surface.along(start, looks, reach, steps=48, both_ways=False)
        out[name] = (normals @ look > FACING) & ~covered
    return out


def plan_sheet(
    show: str,
    rows: list[dict[str, Any]],
    traces: list[Trace],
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

    by_name = {row["name"]: row for row in rows}
    drawn = [trace for trace in traces if not only or trace.name in only]
    for trace in drawn[:PAIRS_PER_SHEET]:
        points = [by_name[name] for name in dict.fromkeys(trace.through)]
        ready = all(row["state"] == "set" for row in points)
        for side, way, shape, moved, path_color in (
            ("base", trace.base, base_shape, None, BASE_COLOR),
            ("target", trace.target, target_shape, sim, SET_COLOR if ready else PROPOSED_COLOR),
        ):
            middle = 0.5 * (way.min(axis=0) + way.max(axis=0))
            frame = crop(middle, trace.view, 1.0)
            across = max(float(np.ptp(way @ frame.right)), float(np.ptp(way @ frame.up)))
            frame = crop(middle, trace.view, max(LINE_MARGIN * across, 0.25 * size))
            marks = [
                (np.array(row[side]), row["name"], path_color if moved is None else color(row))
                for row in points
            ]
            title = f"{trace.name} {side}"
            depth = max(float(np.ptp(way @ frame.look)), size)
            tile = _tile(frame, shape, base_shape, moved, title, depth, 0.25, marks, 1.0)
            tile["path"] = {"at": _to_scene(way, moved, base_shape).tolist(), "color": path_color}
            tiles.append(tile)

    wanted = [r for r in rows if not only or r["name"] in only]
    for suffix, group in _by_side(wanted).items():
        landed = [row for row in group if "target" in row]
        if len(landed) < 2:
            continue
        view = _widest_view(landed)
        for side, mesh, shape, moved in (
            ("base", base_mesh, base_shape, None),
            ("target", placement.target, target_shape, sim),
        ):
            spots = np.array([row[side] for row in landed])
            frame = crop(0.5 * (spots.min(axis=0) + spots.max(axis=0)), view, 1.0)
            across = max(float(np.ptp(spots @ frame.right)), float(np.ptp(spots @ frame.up)))
            frame = crop(frame.center, view, max(WHERE_MARGIN * across, 2.0 * size))
            marks = [
                (np.array(row[side]), row["name"], BASE_COLOR if moved is None else color(row))
                for row in landed
            ]
            depth = float(np.ptp(mesh.points @ frame.look))
            title = f"all{suffix} {side}"
            tiles.append(_tile(frame, shape, base_shape, moved, title, depth, 0.25, marks, 1.0))
    wanted.sort(key=lambda r: (r["state"] == "set", not r.get("check"), r.get("confidence", 1.0)))
    room = max(PAIRS_PER_SHEET - len(drawn), 0)
    for row in wanted[:room]:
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
    more = max(0, len(drawn) - PAIRS_PER_SHEET) + max(0, len(wanted) - room)
    return {"columns": 4, "tiles": tiles, "more": more}


def _by_side(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The rows by the side their name ends with, `_l` and `_r`, the rest under ``; the places
    of a face all under ` face`, so one close tile shows the whole of it."""
    from bmaya_bridge.wrapping.landmarks import kind_of

    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        suffix = row["name"][-2:] if row["name"][-2:] in ("_l", "_r") else ""
        groups.setdefault(" face" if kind_of(row["name"]) == "face" else suffix, []).append(row)
    return groups


def _widest_view(rows: list[dict[str, Any]]) -> str:
    """The straight view in which the base points of these rows lie farthest apart; of the two
    that look along one axis, the one more of the points face."""
    from bmaya_bridge.wrapping.points import VIEWS

    spots = np.array([row["base"] for row in rows])
    facing = [row["view"] for row in rows]

    def spread(view: str) -> tuple[float, int]:
        right, up, _ = (np.asarray(axis, dtype=np.float64) for axis in VIEWS[view])
        return round(float(np.ptp(spots @ right) * np.ptp(spots @ up)), 9), facing.count(view)

    return max(VIEWS, key=spread)


def _to_scene(points: Points, moved: Similarity | None, base_shape: str) -> Points:
    """Points of the base's frame where they stand in the scene; `moved` placed the target."""
    flat = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    return to_world(flat if moved is None else moved.inverse().apply(flat), base_shape)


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
        "centre": _to_scene(frame.center, moved, base_shape)[0].tolist(),
        "right": right,
        "up": up,
        "look": look,
        "width": frame.width * stretch,
        "height": frame.height * stretch,
        "depth": depth * stretch,
        "ortho": max(frame.width, frame.height) * margin * stretch,
        "grid": grid,
        "marks": [
            {
                "at": _to_scene(at, moved, base_shape)[0].tolist(),
                "text": text,
                "color": list(rgb),
            }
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
            with (
                _state.holding(viewport.shown_for(mesh), None),
                _state.holding(others_hidden([mesh]), None),
            ):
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
        if "path" in entry:
            way = [core.QPointF(*at) for at in map(pixel, entry["path"]["at"]) if at is not None]
            color = gui.QColor(*entry["path"]["color"])
            painter.setPen(gui.QPen(color, 2.0))
            painter.drawPolyline(way)
            painter.setBrush(color)
            for at in way:
                painter.drawEllipse(at, 0.5 * radius, 0.5 * radius)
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
