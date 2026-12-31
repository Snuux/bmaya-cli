from __future__ import annotations

import math
import time
from typing import Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import softrender, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import (
    _clay,
    _finish,
    _highlight,
    _images,
    _pixels,
    _sampling,
    _zebra,
)
from bmaya_bridge.handlers._common import (
    bool_param,
    few,
    hex_color,
    int_param,
    rnd,
    rnd_list,
    scene_kept,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._rows import Box, Read, Row, in_unit, read_rows
from bmaya_bridge.handlers.mesh import MARKS, mark_key
from bmaya_bridge.handlers.views import (
    DRAW_SECONDS,
    MAX_WORK,
    ON_LIGHT,
    SHADED_BY_DEPTH,
    SMOOTH_WORK,
    Tile,
    annotate,
    close_up,
    drawable,
    longest_side,
    parse_style,
    parse_views,
    part_name,
    read_part,
    read_triangle_corners,
    shown_meshes,
    to_image,
    view_cameras,
)
from bmaya_bridge.nearest import Surface
from bmaya_bridge.projection import Vec, View

COMPARE_STYLES = ("parts", "xray", "silhouette", "clay", "zebra")
WITH_EDGES = ("parts", "xray")


# A break of the first is one the second has too when some vertex of each lies this close,
# as a share of the longest side of the second.
SAME_PLACE = 0.02

# The two lie on each other, and neither is moved, when half of the first's points are this close
# to the second's surface, as a share of its diagonal.
TOGETHER = 0.005
TOGETHER_SAMPLES = 2000

# A tile of the sheet is never smaller: past this the sheet grows instead.
LEAST_TILE = 300
# Past this many views a line holds two views, not one.
ONE_IN_A_LINE = 4


COMPARE_NAMES = 3


ONLY_FIRST: softrender.Color = softrender.part_color(0)


ONLY_SECOND: softrender.Color = softrender.part_color(1)


BOTH: softrender.Color = (190, 190, 190)


class Side(NamedTuple):
    """One of the two compared: per mesh what is drawn, and for the styles shaded per pixel the
    normals of the face corners, the triangles' corners and the faces."""

    name: str
    names: list[str]
    parts: list[softrender.Part]
    normals: list[np.ndarray]
    triangle_corners: list[np.ndarray]
    faces: list[_highlight.Faces]


def mesh_side(meshes: list[str], read: Read, name: str, style: str, wire: bool) -> Side:
    parts = [read_part(shape, 0, wire, read.points[0][index]) for index, shape in enumerate(meshes)]
    names = [part_name(shape) for shape in meshes]
    if style not in _pixels.STYLES:
        return Side(name, names, parts, [], [], [])

    return Side(
        name,
        names,
        parts,
        read.normals[0],
        [read_triangle_corners(shape) for shape in meshes],
        [_highlight.read_faces(shape) for shape in meshes],
    )


def mark_side(shape: str, wire: bool) -> Side:
    """The caller's `diff --mark` of the mesh, in centimeters."""
    found = MARKS.get(mark_key(shape))
    if found is None:
        name = part_name(shape)
        raise BridgeError(
            f"'{name}' has no mark to compare with.",
            hint=f"Take one before the edit: bmaya diff {name} --mark.",
        )
    factor = found.unit_cm
    points = [(x * factor, y * factor, z * factor) for x, y, z in found.points]
    counts = np.array([len(face) for face in found.faces], dtype=np.int64)
    corners = np.array([point for face in found.faces for point in face], dtype=np.int64)
    triangle_corners = np.array(found.triangle_corners, dtype=np.int64)

    edges: dict[tuple[int, int], None] = {}
    if wire:
        for face in found.faces:
            for index in range(len(face)):
                one, two = face[index], face[(index + 1) % len(face)]
                edges[(min(one, two), max(one, two))] = None

    part = softrender.Part(
        points, corners[triangle_corners].tolist(), list(edges), softrender.part_color(1)
    )
    return Side(
        f"{part_name(shape)} (mark)",
        [f"{part_name(shape)} (mark)"],
        [part],
        [found.normals],
        [triangle_corners],
        [(counts, corners)],
    )


def side_breaks(side: Side) -> list[_highlight.Break]:
    found = []
    for index, part in enumerate(side.parts):
        form = _highlight.form_of(part.points, side.faces[index], side.normals[index])
        found += _highlight.breaks_in(form, index, "", 0)
    return _highlight.most_first(found)


def only_in(
    breaks: list[_highlight.Break], others: list[_highlight.Break], reach: float
) -> list[_highlight.Break]:
    """The breaks that none of the others is within `reach` of."""
    if not others:
        return breaks
    theirs = np.array([point for each in others for point, _ in each.spots])
    only = []
    for each in breaks:
        own = np.array([point for point, _ in each.spots])
        if np.linalg.norm(own[:, None, :] - theirs[None, :, :], axis=2).min() > reach:
            only.append(each)
    return only


def draw_side(
    side: Side,
    view: View,
    pixels: int,
    style: str,
    wire: bool,
    scale: int,
    depth: float | None,
) -> softrender.Canvas:
    if style == "zebra":
        return _zebra.draw(side.parts, side.normals, side.triangle_corners, view, pixels)
    if style == "clay":
        return _clay.draw(side.parts, side.normals, side.triangle_corners, view, pixels)
    return softrender.render(
        side.parts, view, pixels, pixels, style, wire, scale, None, None, depth
    )


def lie_together(first: list[softrender.Part], second: list[softrender.Part]) -> bool:
    """Whether the two already stand in one place, so that moving one would add a difference."""
    own = np.concatenate([np.array(part.points) for part in first])
    points = np.concatenate([np.array(part.points) for part in second])
    triangles = []
    start = 0
    for part in second:
        triangles.append(np.array(part.triangles) + start)
        start += len(part.points)
    samples = own[:: max(1, len(own) // TOGETHER_SAMPLES)]
    away = Surface(points, np.concatenate(triangles)).closest(samples).distances
    return float(np.median(away)) <= TOGETHER * float(np.linalg.norm(np.ptp(points, axis=0)))


def in_frame(part: softrender.Part, box: Box) -> int:
    """How many triangles have a corner inside the box."""
    points = np.array(part.points)
    inside = ((points >= box[0]) & (points <= box[1])).all(axis=1)
    return int(inside[np.array(part.triangles).reshape(-1, 3)].any(axis=1).sum())


def without_dense_edges(side: Side, box: Box | None, tile: int) -> tuple[Side, list[str]]:
    """The side with the edges of the meshes too dense to read left out, and those meshes' names.
    `box` is the frame of a close-up, what is outside it does not count."""
    parts = []
    dense = []
    for index, part in enumerate(side.parts):
        triangles = len(part.triangles) // 3 if box is None else in_frame(part, box)
        if part.edges and not softrender.wire_fits(triangles, tile):
            part = part._replace(edges=[])
            dense.append(side.names[index])
        parts.append(part)
    return side._replace(parts=parts), dense


def names_of(meshes: list[str]) -> str:
    return few(list(dict.fromkeys(part_name(shape) for shape in meshes)), COMPARE_NAMES)


def recolor(canvas: softrender.Canvas, color: softrender.Color) -> None:
    """Silhouettes are drawn near black; in a comparison each side keeps its own color."""
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32)
    pixels[pixels == softrender.pack(softrender.SILHOUETTE)] = softrender.pack(color)


def shifted(part: softrender.Part, offset: Vec) -> softrender.Part:
    points = [(x + offset[0], y + offset[1], z + offset[2]) for x, y, z in part.points]
    return part._replace(points=points)


def center_of(box: Box) -> Vec:
    return (
        (box[0][0] + box[1][0]) / 2.0,
        (box[0][1] + box[1][1]) / 2.0,
        (box[0][2] + box[1][2]) / 2.0,
    )


def overlay(first: softrender.Canvas, second: softrender.Canvas) -> tuple[softrender.Canvas, float]:
    """Both silhouettes on one canvas: grey where both cover, a side's own color where only it
    does; also the share of covered texels where they disagree."""
    one, two = (
        np.frombuffer(canvas.depth, dtype=np.float64) != softrender.NOWHERE
        for canvas in (first, second)
    )
    out = softrender.Canvas(first.width, first.height)
    pixels = np.frombuffer(out.pixels, dtype=np.uint32)
    pixels[one & two] = softrender.pack(BOTH)
    pixels[one & ~two] = softrender.pack(ONLY_FIRST)
    pixels[two & ~one] = softrender.pack(ONLY_SECOND)
    covered = int((one | two).sum())
    return out, (int((one != two).sum()) / float(covered) if covered else 0.0)


def lighter(params: dict[str, Any], views: list[str], most: int) -> str:
    """A call that can be done; `most` is how many views of these meshes can be drawn."""
    if most:
        return f"Pass fewer --views, like --views {','.join(views[:most])}."
    first, second = (text_param(params, key).replace(",", " ") for key in ("names", "compare"))
    if second == "mark":
        return f"One view is too many already. `bmaya diff {first}` measures the edit in numbers."
    return (
        "One view is too many already. Name a part of each, or draw them one after the other "
        f"from the same side: bmaya views {first} --style shaded --views {views[0]}, then the "
        f"same with {second}."
    )


def compare_views(params: dict[str, Any]) -> dict[str, Any]:
    style = parse_style(text_param(params, "style"))
    if style not in COMPARE_STYLES:
        raise BridgeError(
            f"--compare draws parts, xray, silhouette, clay or zebra, not {style}.",
            hint="bmaya views NAME --compare OTHER --style clay",
        )
    if text_param(params, "section") or text_param(params, "light"):
        raise BridgeError(
            "--compare takes no --section or --light.", hint="bmaya views NAME --compare OTHER"
        )
    rows = params.get("rows") or text_param(params, "frames") or text_param(params, "clip")
    if rows or text_param(params, "joint") or bool_param(params, "shapes"):
        raise BridgeError(
            "--compare takes no --row, --frames, --clip, --joint or --shapes.",
            hint="bmaya views NAME --compare OTHER; --at FRAME and --with NODE.ATTR=VALUE pose "
            "both.",
        )
    views = parse_views(text_param(params, "views"))
    longest = int_param(params, "max_size", 1500, 600, 2400)
    notes: list[str] = []
    first_meshes = drawable(shown_meshes(text_param(params, "names"))[0], notes)
    target = text_param(params, "compare")
    wire = style in WITH_EDGES and not bool_param(params, "no_wire")
    by_pixel = style in _pixels.STYLES
    fit_text = text_param(params, "fit")
    per_unit = unit_per_cm()
    one_row = [Row("", [], None)]
    read = read_rows(one_row, first_meshes, fit_text, per_unit, with_normals=by_pixel)
    first = mesh_side(first_meshes, read, names_of(first_meshes), style, wire)
    if target == "mark":
        if len(first_meshes) != 1:
            raise BridgeError(
                "--compare mark compares one mesh with its mark.",
                hint="Name one mesh: bmaya views NAME --compare mark.",
            )
        second = mark_side(first_meshes[0], wire)
    else:
        second_meshes = drawable(shown_meshes(target)[0], notes)
        other = read_rows(one_row, second_meshes, "", per_unit, with_normals=by_pixel)
        second = mesh_side(second_meshes, other, names_of(second_meshes), style, wire)
        second = second._replace(
            parts=[part._replace(color=softrender.part_color(1)) for part in second.parts]
        )
    first_box = softrender.bounds(first.parts)
    second_box = softrender.bounds(second.parts)
    if first_box is None or second_box is None:
        raise BridgeError("Nothing to draw on one side.", hint="`bmaya audit` shows why.")
    offset = None
    if target != "mark" and not lie_together(first.parts, second.parts):
        a = center_of(first_box)
        b = center_of(second_box)
        offset = (a[0] - b[0], a[1] - b[1], a[2] - b[2])
        second = second._replace(parts=[shifted(part, offset) for part in second.parts])
        second_box = softrender.bounds(second.parts) or second_box
    every = first.parts + second.parts
    whole = softrender.bounds(every)
    box = whole if read.fit is None else close_up(read.fit, whole)
    scene_box = in_unit(box, per_unit)
    in_a_line = 1 if len(views) <= ONE_IN_A_LINE else 2
    columns = 3 * in_a_line
    tile = max(LEAST_TILE, longest // max(columns, math.ceil(len(views) / in_a_line)))
    triangles = softrender.triangle_count(every)
    if triangles * len(views) * 3 > MAX_WORK:
        raise BridgeError(
            f"{triangles} triangles in {len(views)} views are too many to compare in time.",
            hint=lighter(params, views, MAX_WORK // (triangles * 3)),
        )
    if wire:
        frame = None if read.fit is None else box
        first, dense_first = without_dense_edges(first, frame, tile)
        second, dense_second = without_dense_edges(second, frame, tile)
        if dense_first or dense_second:
            named = few(dense_first + dense_second, COMPARE_NAMES)
            notes.append(f"edges left out on {named}: too dense for these tiles")

    breaks = []
    shared = 0
    if style == "zebra":
        own = side_breaks(first)
        reach = SAME_PLACE * longest_side(second_box)
        breaks = only_in(own, side_breaks(second), reach)
        shared = len(own) - len(breaks)

    unit = cmds.currentUnit(query=True, linear=True)
    tiles = [Tile(name, name, False) for name in views]
    scale = 2 if triangles * len(views) * 3 <= SMOOTH_WORK else 1
    pixels = tile * scale
    images = []
    differ = {}
    deadline = time.perf_counter() + DRAW_SECONDS
    every_point = None
    around = None
    depth = None
    if read.fit is None:
        every_point = np.concatenate([np.array(part.points) for part in every]) * per_unit
    else:
        around = in_unit(whole, per_unit)
        depth = longest_side(box)
    with scene_kept(), view_cameras(tiles, scene_box, every_point, around) as cameras:
        for index, entry in enumerate(tiles):
            if time.perf_counter() > deadline:
                raise BridgeError(
                    f"Comparing stopped after {DRAW_SECONDS:g} seconds, at view {index + 1} of "
                    f"{len(tiles)}.",
                    hint="Pass fewer --views or a smaller --size, like --views front --size 900.",
                )
            view = _sampling.camera_view(cameras[entry.label], tile, tile)
            outlines = []
            sides = ((first, first_box, ONLY_FIRST), (second, second_box, ONLY_SECOND))
            for side, own_box, color in sides:
                canvas = draw_side(side, view, pixels, style, wire, scale, depth)
                outlines.append(canvas)
                if style == "silhouette":
                    recolor(canvas, color)
                else:
                    _finish.finish(canvas, view, scale, hollows=style in SHADED_BY_DEPTH)
                image = to_image(canvas, tile)
                if side is first:
                    _highlight.draw_rings(image, canvas, view, breaks, 0)
                annotate(image, view, own_box, unit, ON_LIGHT, measure=read.fit is None)
                images.append((f"{entry.label}: {side.name}", image))
            both, share = overlay(outlines[0], outlines[1])
            differ[entry.label] = rnd(share, 4)
            image = to_image(both, tile)
            annotate(image, view, box, unit, ON_LIGHT, measure=read.fit is None)
            images.append((f"{entry.label}: both", image))
    path = _images.new_image_path("compare")
    legend = [
        {"name": first.name, "color": hex_color(ONLY_FIRST)},
        {"name": second.name, "color": hex_color(ONLY_SECOND)},
        {"name": "both", "color": hex_color(BOTH)},
    ]
    footer = _images.legend_strip(legend, columns * tile, tile)
    images, heights = _images.trimmed(images, columns, tile)
    width, height = _images.compose_sheet(images, columns, (tile, tile), path, footer, heights)
    result: dict[str, Any] = {
        "path": path,
        "width": width,
        "height": height,
        "views": views,
        "style": style,
        "compare": {"first": first.name, "second": second.name, "differ": differ},
        "unit": unit,
    }
    if offset is not None:
        result["compare"]["moved"] = rnd_list(value * per_unit for value in offset)
    if style == "zebra":
        owners = [part_name(shape) for shape in first_meshes]
        result["breaks"] = _highlight.breaks_report(breaks, owners, per_unit)
        result["compare"]["breaks"] = {"both": shared}
    if fit_text:
        result["fitted"] = zonespec.brief(fit_text)
    if notes:
        result["note"] = "; ".join(notes)
    return result
