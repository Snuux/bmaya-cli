from __future__ import annotations

import time
from typing import Any

import numpy as np
from maya import cmds

from bmaya_bridge import softrender, uvcheck
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _finish, _images, _sampling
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
from bmaya_bridge.handlers._rows import Box, in_unit
from bmaya_bridge.handlers.mesh import MARKS, mark_key
from bmaya_bridge.handlers.views import (
    DRAW_SECONDS,
    MAX_WORK,
    ON_LIGHT,
    SMOOTH_WORK,
    Tile,
    annotate,
    drawable,
    parse_style,
    parse_views,
    part_name,
    read_part,
    shown_meshes,
    to_image,
    view_cameras,
)
from bmaya_bridge.projection import Vec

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
    per_unit = unit_per_cm()
    scene_box = in_unit(box, per_unit)
    tile = longest // max(3, len(views))
    triangles = softrender.triangle_count(first + second)
    if triangles * len(views) * 3 > MAX_WORK:
        raise BridgeError(
            f"{triangles} triangles in {len(views)} views are too many to compare in time.",
            hint=lighter(params, views, MAX_WORK // (triangles * 3)),
        )
    if wire and not softrender.wire_fits(triangles, tile):
        wire = False
        first = [part._replace(edges=[]) for part in first]
        second = [part._replace(edges=[]) for part in second]
        notes.append("edges left out: too dense for these tiles")
    first_name = names_of(first_meshes)
    unit = cmds.currentUnit(query=True, linear=True)
    tiles = [Tile(name, name, False) for name in views]
    scale = 2 if triangles * len(views) * 3 <= SMOOTH_WORK else 1
    pixels = tile * scale
    images = []
    differ = {}
    deadline = time.perf_counter() + DRAW_SECONDS
    every_point = np.concatenate([np.array(part.points) for part in first + second]) * per_unit
    with scene_kept(), view_cameras(tiles, scene_box, every_point) as cameras:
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
                canvas = softrender.render(parts, view, pixels, pixels, style, wire, scale)
                outlines.append(canvas)
                if style == "silhouette":
                    recolor(canvas, color)
                else:
                    _finish.finish(canvas, view, scale, hollows=style == "parts")
                image = to_image(canvas, tile)
                annotate(image, view, own_box, unit, ON_LIGHT)
                images.append((f"{entry.label}: {name}", image))
            both, share = overlay(outlines[0], outlines[1])
            differ[entry.label] = rnd(share, 4)
            image = to_image(both, tile)
            annotate(image, view, box, unit, ON_LIGHT)
            images.append((f"{entry.label}: both", image))
    path = _images.new_image_path("compare")
    legend = [
        {"name": first_name, "color": hex_color(ONLY_FIRST)},
        {"name": second_name, "color": hex_color(ONLY_SECOND)},
        {"name": "both", "color": hex_color(BOTH)},
    ]
    footer = _images.legend_strip(legend, 3 * tile, tile)
    images, heights = _images.trimmed(images, 3, tile)
    width, height = _images.compose_sheet(images, 3, (tile, tile), path, footer, heights)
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
