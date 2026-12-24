"""A checker on the UVs of meshes, for `views --style checker`: how a texture will lie on them. A
color per UV island, an F that is mirrored only where the UVs are, and lines on the seams."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import softrender, uvcheck
from bmaya_bridge.handlers import _pixels
from bmaya_bridge.handlers._common import dag_path, few, hex_color, listing, rnd, split_by
from bmaya_bridge.handlers.uv import read_layout, shell_of_faces, uv_sets
from bmaya_bridge.projection import View
from bmaya_bridge.uvcheck import Layout

TEXTURE_PIXELS = 1024
MOST_CELLS = 256
# The usual cell is about this share of the model's longest side.
CELLS_ACROSS = 14
# The shares of the surface whose cells are smaller than the least, the usual and the largest one.
SPREAD = (0.05, 0.5, 0.95)
MESHES_SHOWN = 30
NAMES_SHOWN = 3

# Not red and grey, which are the seams and the faces without UVs, and not the two pale ones,
# which look like the light cells of others.
ISLAND_COLORS = softrender.PALETTE[:3] + softrender.PALETTE[4:7] + softrender.PALETTE[8:10]
NO_UVS = softrender.PALETTE[7]
SEAM: softrender.Color = (226, 38, 54)
# How much paper is in the light and in the dark tone of an island's color.
LIGHT_TINT = 0.8
DARK_TINT = 0.3
# How far a seam goes to either side: a share of the tile, and pixels of the picture at least.
SEAM_SHARE = 0.0015
SEAM_LEAST = 0.7
# Brightness where the surface turns away from the eye.
EDGE_ON = 0.65
# The strokes of the F in a cell: left, right, bottom and top. Right is +U and up is +V.
STROKES = ((0.31, 0.43, 0.2, 0.8), (0.43, 0.71, 0.68, 0.8), (0.43, 0.63, 0.44, 0.56))
# The F is gone in cells of so many pixels of the picture, and whole in cells of so many.
LETTER_PIXELS = (7.0, 11.0)

# UVs that agree to so many decimals are one point: a hundredth of a texel.
UV_DIGITS = 5
# A triangle whose area on the texture is under this, or under this share of its longest side
# squared, is a point or a line there: rounding alone gives it an area.
NO_AREA = 1e-12
THIN = 1e-6


class Corners(NamedTuple):
    """The face corners of a mesh, one after the other: vertex, face, the next corner of the face,
    and UV. `mapped` says per face whether it has UVs that are numbers."""

    vertex: np.ndarray
    face: np.ndarray
    following: np.ndarray
    uv: np.ndarray
    mapped: np.ndarray


class Unwrap(NamedTuple):
    """The UVs of one mesh. Per triangle: its corners' `uvs`, its signed `areas` on the texture,
    its `island` (-1 without UVs), and which of its edges, by the corner across from it, and which
    of its corners lie on a seam. `beside` are the pairs of islands that share an edge."""

    uvs: np.ndarray
    areas: np.ndarray
    island: np.ndarray
    seam_edges: np.ndarray
    seam_ends: np.ndarray
    beside: list[tuple[int, int]]
    seams: int
    islands: int
    mirrored: int
    faces: int
    without: int


class Cells(NamedTuple):
    """How many cells cross the texture and the side of one on the model, in the scene's unit: the
    usual one and the ends of the spread."""

    across: int
    usual: float
    least: float
    largest: float


class Checker(NamedTuple):
    """What `draw` needs for every triangle of the parts, and the words for the sheet and the
    reply. `uvs` count cells; `tones` are the colors of the light cells, the dark ones, the F;
    `widths` are in centimeters on the model."""

    uvs: np.ndarray
    tones: np.ndarray
    widths: np.ndarray
    seam_edges: np.ndarray
    seam_ends: np.ndarray
    legend: list[dict[str, Any]]
    report: dict[str, Any]


def plan(
    shapes: list[str],
    names: list[str],
    parts: list[softrender.Part],
    triangle_corners: list[np.ndarray],
    longest: float,
    per_unit: float,
) -> Checker:
    """`longest` is the longest side of the model in centimeters, like the points of the parts."""
    unwraps = [read_unwrap(shape, triangle_corners[index]) for index, shape in enumerate(shapes)]
    areas = np.concatenate([each.areas for each in unwraps])
    surface, widths = np.concatenate([sizes(part) for part in parts]).T
    cells = measure(areas, surface, longest, per_unit)

    tones = np.concatenate(island_tones(unwraps))
    flat = areas == 0.0
    tones[flat] = tones[flat, :2].mean(axis=1, keepdims=True)

    return Checker(
        np.concatenate([each.uvs for each in unwraps]) * (cells.across if cells else 1),
        tones,
        widths,
        np.concatenate([each.seam_edges for each in unwraps]),
        np.concatenate([each.seam_ends for each in unwraps]),
        legend_of(unwraps, names, cells),
        report_of(unwraps, names, cells, longest * per_unit),
    )


def measure(
    areas: np.ndarray, surface: np.ndarray, longest: float, per_unit: float
) -> Cells | None:
    """None when no triangle has an area both on the texture and on the model."""
    measured = (areas != 0.0) & (surface > 0.0)
    if not measured.any():
        return None

    # The length on the model that the whole width of the texture covers.
    lengths = np.sqrt(surface[measured] / np.abs(areas[measured]))
    order = np.argsort(lengths)
    reached = np.cumsum(surface[measured][order])
    places = np.searchsorted(reached, np.array(SPREAD) * reached[-1])
    least, usual, largest = lengths[order][places].tolist()

    wanted = 2 ** round(math.log2(CELLS_ACROSS * usual / longest))
    across = max(1, min(MOST_CELLS, wanted))
    side = per_unit / across
    return Cells(across, usual * side, least * side, largest * side)


def sizes(part: softrender.Part) -> np.ndarray:
    """Per triangle, its area on the model and its width: how far the corner across from its
    longest side is from that side."""
    corners = np.array(part.points)[np.array(part.triangles, dtype=np.int64).reshape(-1, 3)]
    sides = np.roll(corners, -1, axis=1) - corners
    doubled = np.linalg.norm(np.cross(sides[:, 0], sides[:, 1]), axis=1)
    longest = np.linalg.norm(sides, axis=2).max(axis=1)
    return np.column_stack([doubled / 2.0, doubled / np.maximum(longest, NO_AREA)])


def read_unwrap(shape: str, triangle_corners: np.ndarray) -> Unwrap:
    layout = read_layout(shape, uv_sets(shape)[1])
    corners = corners_of(layout)
    triangles = triangle_corners.reshape(-1, 3)
    faces = corners.face[triangles[:, 0]]
    uvs = corners.uv[triangles]
    areas = uv_areas(uvs)

    turned = np.bincount(faces, areas, minlength=len(corners.mapped)) < 0.0
    points = joined(corners)
    # A mirrored face next to one that is not makes an island of its own, seam or no seam.
    sheets = points * 2 + turned[corners.face]
    spots = np.zeros((2 * len(points), 2))
    spots[sheets] = corners.uv
    with_uvs = corners.mapped[corners.face]
    counts = np.bincount(corners.face[with_uvs], minlength=len(corners.mapped))
    face_uvs = split_by(counts, sheets[with_uvs].tolist())
    shells = uvcheck.shells(spots.tolist(), face_uvs, layout.points, layout.face_points)
    islands = np.array(shell_of_faces(shells, len(counts)))
    starts, seams, beside = find_seams(corners, points, islands)

    # A mesh with a negative scale shows its texture mirrored where the UVs are not.
    reflected = dag_path(shape).inclusiveMatrix().det4x4() < 0.0
    mirrored = [
        shell for shell in shells if shell.uv_area > NO_AREA and turned[shell.faces[0]] != reflected
    ]
    return Unwrap(
        uvs,
        areas,
        islands[faces],
        *seams_on(triangles, corners, starts),
        beside,
        seams,
        len(shells),
        len(mirrored),
        len(corners.mapped),
        int((~corners.mapped).sum()),
    )


def corners_of(layout: Layout) -> Corners:
    counts = np.array([len(ids) for ids in layout.face_points])
    vertex = np.array([each for ids in layout.face_points for each in ids])
    face = np.repeat(np.arange(len(counts)), counts)

    following = np.arange(len(face)) + 1
    ends = np.cumsum(counts)
    following[ends - 1] = ends - counts

    uv = np.full((len(face), 2), np.nan)
    listed = np.array([len(ids) > 0 for ids in layout.face_uvs])
    used = [layout.uvs[each] for ids in layout.face_uvs for each in ids]
    uv[listed[face]] = np.array(used, dtype=np.float64).reshape(-1, 2)
    mapped = np.logical_and.reduceat(np.isfinite(uv).all(axis=1), ends - counts)
    return Corners(vertex, face, following, np.where(mapped[face][:, None], uv, 0.0), mapped)


def uv_areas(uvs: np.ndarray) -> np.ndarray:
    """Per triangle, negative when it is turned over and 0 when it is a point or a line."""
    one = uvs[:, 1] - uvs[:, 0]
    two = uvs[:, 2] - uvs[:, 0]
    areas = (one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]) / 2.0
    longest = np.maximum((one**2).sum(axis=1), (two**2).sum(axis=1))
    return np.where(np.abs(areas) > NO_AREA + THIN * longest, areas, 0.0)


def joined(corners: Corners) -> np.ndarray:
    """A number per corner, the same where the corners of a vertex have the same UV. Files often
    bring a UV per normal, so its index says nothing about the texture."""
    keys = np.column_stack([corners.vertex, np.round(corners.uv, UV_DIGITS)])
    return np.unique(keys, axis=0, return_inverse=True)[1].reshape(-1)


def find_seams(
    corners: Corners, points: np.ndarray, islands: np.ndarray
) -> tuple[np.ndarray, int, list[tuple[int, int]]]:
    """Per corner, whether the edge to the next one is a seam: its faces have other UVs there. Also
    the number of such edges, and the pairs of islands with an edge between them."""
    here = np.flatnonzero(corners.mapped[corners.face])
    after = corners.following[here]
    low = np.minimum(corners.vertex[here], corners.vertex[after])
    high = np.maximum(corners.vertex[here], corners.vertex[after])
    _, first, edge = np.unique(
        low * (corners.vertex.max() + 1) + high, return_index=True, return_inverse=True
    )

    ends = np.sort(np.column_stack([points[here], points[after]]), axis=1)
    across = first[edge]
    seam = np.bincount(edge, (ends != ends[across]).any(axis=1), minlength=len(first)) > 0
    starts = np.zeros(len(points), dtype=bool)
    starts[here] = seam[edge]

    owner = islands[corners.face[here]]
    pairs = np.sort(np.column_stack([owner, owner[across]]), axis=1)
    beside = np.unique(pairs[pairs[:, 0] != pairs[:, 1]], axis=0)
    return starts, int(seam.sum()), [(one, two) for one, two in beside.tolist()]


def seams_on(
    triangles: np.ndarray, corners: Corners, starts: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Per triangle, which of its edges, by the corner across from it, are seams, and which of its
    corners touch one. `starts` is as `find_seams` gives it."""
    start = np.roll(triangles, -1, axis=1)
    end = np.roll(triangles, -2, axis=1)
    forth = starts[start] & (corners.following[start] == end)
    back = starts[end] & (corners.following[end] == start)

    touched = np.zeros(corners.vertex.max() + 1, dtype=bool)
    touched[corners.vertex[starts]] = True
    touched[corners.vertex[corners.following[starts]]] = True
    mapped = corners.mapped[corners.face[triangles]]
    return forth | back, touched[corners.vertex[triangles]] & mapped


def island_tones(unwraps: list[Unwrap]) -> list[np.ndarray]:
    """Per mesh, the three tones of every triangle."""
    tones = []
    drawn = 0
    for unwrap in unwraps:
        colors = island_colors(unwrap, drawn)
        drawn += unwrap.islands
        rows = [
            (
                softrender.mix(color, softrender.BACKGROUND, LIGHT_TINT),
                softrender.mix(color, softrender.BACKGROUND, DARK_TINT),
                softrender.mix(color, softrender.EDGE, 0.2),
            )
            for color in colors
        ]
        # Index -1, a triangle without UVs, takes the last row.
        rows.append((NO_UVS, NO_UVS, NO_UVS))
        tones.append(np.array(rows, dtype=np.float64)[unwrap.island])
    return tones


def island_colors(unwrap: Unwrap, drawn: int) -> list[softrender.Color]:
    """A color per island, after the `drawn` ones of other meshes: the next one that no island
    beside it has."""
    near: list[list[int]] = [[] for _ in range(unwrap.islands)]
    for one, two in unwrap.beside:
        near[two].append(one)

    count = len(ISLAND_COLORS)
    colors: list[softrender.Color] = []
    for island in range(unwrap.islands):
        taken = {colors[other] for other in near[island]}
        wanted = [ISLAND_COLORS[(drawn + island + turn) % count] for turn in range(count)]
        colors.append(next((color for color in wanted if color not in taken), wanted[0]))
    return colors


def places(length: float) -> int:
    """How many decimals keep two digits of a length."""
    return max(0, 1 - math.floor(math.log10(length)))


def without_cells(unwraps: list[Unwrap]) -> int:
    """How many triangles have UVs that are a point or a line on the texture."""
    return sum(int(((each.areas == 0.0) & (each.island >= 0)).sum()) for each in unwraps)


def legend_of(unwraps: list[Unwrap], names: list[str], cells: Cells | None) -> list[dict[str, Any]]:
    remarks = []
    if cells:
        unit = cmds.currentUnit(query=True, linear=True)
        usual, least, largest = (
            rnd(side, places(side)) for side in (cells.usual, cells.least, cells.largest)
        )
        spread = f" ({least} to {largest})" if least != largest else ""
        share = f"{TEXTURE_PIXELS // cells.across} px of {TEXTURE_PIXELS}"
        if cells.across == 1:
            share = "the whole texture"
        remarks += [
            f"1 cell = {share} = {usual} {unit}{spread}",
            "F: up is +V, reversed if mirrored",
        ]
    if without_cells(unwraps):
        remarks.append("no cells: UVs without area")

    legend = [{"name": text, "color": ""} for text in remarks]
    if any(each.seams for each in unwraps):
        legend.append({"name": "UV seam", "color": hex_color(SEAM)})
    bare = []
    for index, each in enumerate(unwraps):
        if each.without == each.faces:
            bare.append(names[index])
        elif each.without:
            bare.append(f"{names[index]} ({each.without} faces)")
    if bare:
        legend.append({"name": f"no UVs: {few(bare, NAMES_SHOWN)}", "color": hex_color(NO_UVS)})
    return legend


def report_of(
    unwraps: list[Unwrap], names: list[str], cells: Cells | None, longest: float
) -> dict[str, Any]:
    counts: dict[str, Any] = {}
    if cells:
        digits = max(4, places(cells.usual) + 2)
        counts = {
            "cells": cells.across,
            "px": TEXTURE_PIXELS // cells.across,
            "cell": rnd(cells.usual, digits),
            "from": rnd(cells.least, digits),
            "to": rnd(cells.largest, digits),
        }
    counts["islands"] = sum(each.islands for each in unwraps)
    counts["seams"] = sum(each.seams for each in unwraps)

    bare = []
    mirrored = []
    for index, each in enumerate(unwraps):
        if each.without:
            some = {"faces": each.without} if each.without < each.faces else {}
            bare.append({"mesh": names[index], **some})
        if each.mirrored:
            mirrored.append({"mesh": names[index], "islands": each.mirrored})

    report: dict[str, Any] = {"checker": counts}
    if bare:
        report["no_uv"] = listing(bare, MESHES_SHOWN)
    if mirrored:
        report["flipped"] = listing(mirrored, MESHES_SHOWN)
    report["note"] = note_of(unwraps, cells, longest)
    return report


def note_of(unwraps: list[Unwrap], cells: Cells | None, longest: float) -> str:
    if not any(each.islands for each in unwraps):
        return "no UVs to draw a checker on; `bmaya guide uv` shows how to make them"

    palette = "the UVs cover next to nothing of the texture, as for a palette of plain colors"
    if not cells:
        return palette
    notes = []
    if cells.usual > longest / 2.0:
        notes.append(f"a cell is bigger than half the model: {palette}")
    flat = without_cells(unwraps)
    if flat:
        notes.append(f"{flat} triangles are a point or a line on the texture: drawn without cells")
    return "; ".join(notes)


def draw(
    parts: list[softrender.Part],
    normals: list[np.ndarray],
    triangle_corners: list[np.ndarray],
    checker: Checker,
    view: View,
    size: int,
    scale: int,
) -> softrender.Canvas:
    """The parts in their checker. `normals` and `triangle_corners` are as for `_zebra.draw`;
    `scale` is how many canvas pixels make one of the picture."""
    spots, kept = _pixels.in_front(parts, view, size)
    turned = _pixels.by_triangle(normals, triangle_corners)[kept] @ _pixels.rotation(view)
    uvs = checker.uvs[kept]
    rises = _pixels.slopes(spots, uvs, view)
    tones = checker.tones[kept]
    seam_edges = checker.seam_edges[kept]
    seam_ends = checker.seam_ends[kept]
    reach = max(SEAM_LEAST * scale, SEAM_SHARE * size)

    canvas = _pixels.nearest(spots, size)
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32)
    for seen in _pixels.seen(canvas, spots, view):
        at, steps = _pixels.values_at(seen, uvs, rises)
        tone = cell_tones(at, steps, tones[seen.triangles], scale)
        facing = _pixels.facing(seen, turned[seen.triangles], view, size)[2]
        tone *= _pixels.light(facing, seen.areas, EDGE_ON)[:, None]

        line = seam_share(seen, seam_edges, seam_ends, reach)
        tone += (np.array(SEAM) - tone) * line[:, None]
        pixels[seen.pixels] = _pixels.packed(tone)

    zoom = _pixels.weights(spots, view).max(axis=1) * size / (view.right - view.left)
    narrow = checker.widths[kept] * zoom < 2.0 * reach
    draw_seams(canvas, spots, seam_edges & narrow[:, None], reach)
    return canvas


def draw_seams(
    canvas: softrender.Canvas, spots: np.ndarray, edges: np.ndarray, reach: float
) -> None:
    """Lines on the seams of triangles that are narrower than the line, on whatever is beside them:
    `seam_share` alone would leave holes there."""
    starts = np.roll(spots, -1, axis=1)[edges]
    sides = np.roll(spots, -2, axis=1)[edges] - starts
    if not len(sides):
        return

    thickness = max(1, round(2.0 * reach))
    # `draw_line` thickens a line to one side only.
    back = (thickness - 1) / 2.0
    steep = np.abs(sides[:, 1:2]) > np.abs(sides[:, :1])
    starts = starts - np.where(steep, (back, 0.0, 0.0), (0.0, back, 0.0))

    bias = float(np.ptp(spots[:, :, 2])) * softrender.DEPTH_BIAS
    color = softrender.pack(SEAM)
    for start, end in np.stack([starts, starts + sides], axis=1).tolist():
        softrender.draw_line(canvas, tuple(start), tuple(end), color, thickness, bias)

    uncovered = np.frombuffer(canvas.depth) == softrender.NOWHERE
    np.frombuffer(canvas.pixels, dtype=np.uint32)[uncovered] = softrender.pack(
        softrender.BACKGROUND
    )


def cell_tones(at: np.ndarray, steps: np.ndarray, tones: np.ndarray, scale: int) -> np.ndarray:
    """The color of every pixel before light and seams: `at` is where it lies, in cells, `steps`
    how far the next pixel is, and `tones` are those of its triangle."""
    across, up = (
        _pixels.stripe(at[:, axis] / 2.0 - 0.25, steps[:, axis] / 2.0, NO_AREA) for axis in (0, 1)
    )
    light = across * up + (1.0 - across) * (1.0 - up)
    tone = tones[:, 1] + (tones[:, 0] - tones[:, 1]) * light[:, None]

    gone, whole = LETTER_PIXELS
    side = 1.0 / np.maximum(steps.max(axis=1) * scale, NO_AREA)
    lettered = np.flatnonzero((np.floor(at).sum(axis=1) % 2 == 0) & (side > gone))
    ink = letter_share(at[lettered] % 1.0, steps[lettered])
    ink *= np.clip((side[lettered] - gone) / (whole - gone), 0.0, 1.0)
    tone[lettered] += (tones[lettered, 2] - tone[lettered]) * ink[:, None]
    return tone


def letter_share(at: np.ndarray, steps: np.ndarray) -> np.ndarray:
    """How much of each pixel the F covers; `at` is the place in the cell."""
    steps = np.maximum(steps, NO_AREA)
    covered = np.zeros(len(at))
    for left, right, bottom, top in STROKES:
        covered += overlap(at[:, 0], steps[:, 0], left, right) * overlap(
            at[:, 1], steps[:, 1], bottom, top
        )
    return covered


def overlap(at: np.ndarray, width: np.ndarray, low: float, high: float) -> np.ndarray:
    """How much of a stretch `width` long around `at` lies between two places."""
    return (np.clip(at + width / 2.0, low, high) - np.clip(at - width / 2.0, low, high)) / width


def seam_share(seen: _pixels.Seen, edges: np.ndarray, ends: np.ndarray, reach: float) -> np.ndarray:
    """How much of each pixel a seam covers that goes `reach` canvas pixels to either side. It is
    measured on the triangle the pixel shows, so a seam behind it, or on the other side of a thin
    wall, stays hidden. The ends count too: a triangle may touch the seam with a corner alone."""
    share = np.zeros(len(seen.pixels))
    beside = np.flatnonzero((edges | ends).any(axis=1)[seen.triangles])
    triangles = seen.triangles[beside]
    spots = seen.spots[beside]

    sides = np.roll(spots, -2, axis=1) - np.roll(spots, -1, axis=1)
    to_edges = np.abs(seen.areas[beside]) / np.hypot(sides[:, :, 0], sides[:, :, 1])
    to_ends = np.hypot(spots[:, :, 0] - seen.x[beside, None], spots[:, :, 1] - seen.y[beside, None])
    nearest = np.minimum(
        np.where(edges[triangles], to_edges, np.inf), np.where(ends[triangles], to_ends, np.inf)
    )
    share[beside] = np.clip(reach + 0.5 - nearest.min(axis=1), 0.0, 1.0)
    return share
