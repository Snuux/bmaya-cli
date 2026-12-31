"""`bmaya diff`: what an edit changed in a mesh, vertex by vertex, or how far two surfaces are from
each other when their vertices do not pair up."""

from __future__ import annotations

import math
import time
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import meshcheck, skinweights, surfacegap
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _gapsheet, views
from bmaya_bridge.handlers._common import (
    bool_param,
    dag_path,
    hex_color,
    int_param,
    rnd,
    rnd_list,
    scene_kept,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._heat import Painted
from bmaya_bridge.handlers._skin import strongest_joint
from bmaya_bridge.handlers._zone import required
from bmaya_bridge.handlers.mesh import (
    MARKS,
    MOVE_TOLERANCE,
    Mark,
    compare_marks,
    in_current_unit,
    mark_key,
    mark_stats,
    read_mark,
    single_mesh,
    size_of,
    take_mark,
)
from bmaya_bridge.meshcheck import Face, Vec
from bmaya_bridge.nearest import Surface

MOST_TRIANGLES = 1_500_000
PLACES = 5
# Shares of the size of the mesh: the least distance listed as a place; the least one that is an
# issue when it stands out from the usual ones; one that is an issue in any case.
LEAST_LISTED = 5e-4
NOTED = 1e-3
LARGE = 5e-3
STANDS_OUT = 3.0
"""Times the distance that 95 of 100 samples are under."""
FAR_INSIDE = 0.02
"""So far from every vertex, as a share of the size of the mesh, a place is told by its face."""
BESIDE = 0.3
"""Below this cosine to the surface a point lies past an open edge and not over the surface."""
OVERVIEW = ("front", "right", "back", "left")
COLUMNS = 4
CLOSE_UPS = 2
SHEET = 2000


def move_summary(before: list[Vec], after: list[Vec], tolerance: float) -> dict[str, Any]:
    found = meshcheck.moves(before, after, tolerance)
    summary: dict[str, Any] = {"verts": len(before), "moved": found.moved}
    if found.box:
        summary["max_move"] = rnd(found.max_move)
        summary["moved_box"] = rnd_list(found.box[0] + found.box[1])
    return summary


def zone_moves(shape: str, spec: str, before: Mark, after: Mark) -> dict[str, Any]:
    """The moves inside a zone and outside it: an edit meant for one part that reached the
    rest shows under `outside`."""
    inside = required(shape, spec)
    kept = set(inside)
    outside = [vertex for vertex in range(len(after.points)) if vertex not in kept]
    tolerance = max(1e-9, MOVE_TOLERANCE * max(size_of(after.points) + [0.0]))
    zone = move_summary(
        [before.points[vertex] for vertex in inside],
        [after.points[vertex] for vertex in inside],
        tolerance,
    )
    zone["zone"] = spec
    zone["outside"] = move_summary(
        [before.points[vertex] for vertex in outside],
        [after.points[vertex] for vertex in outside],
        tolerance,
    )
    return zone


def diff_mesh(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    shape = single_mesh(name)
    against = text_param(params, "against")
    if bool_param(params, "mark"):
        if against:
            raise BridgeError(
                "--mark and --against do not go together.",
                hint="--mark remembers the mesh as it is; --against compares two meshes now.",
            )
        taken = take_mark(shape)
        return {
            "name": taken.name,
            "marked": mark_stats(taken),
            "next": f"edit the mesh, then `bmaya diff {name}` shows what changed",
        }
    after = read_mark(shape)
    other_shape = single_mesh(against) if against else ""
    if against:
        before = read_mark(other_shape)
    else:
        found = MARKS.get(mark_key(shape))
        if found is None:
            raise BridgeError(
                f"'{name}' has no mark to compare with.",
                hint=f"Take one before the edit: bmaya diff {name} --mark. To compare two "
                f"meshes as they are: bmaya diff {name} --against OTHER.",
            )
        before = in_current_unit(found)
    result = {"name": after.name, "against": before.name if against else "mark"}
    result.update(compare_marks(before, after))
    zone = text_param(params, "zone")
    if zone and not result["topology_changed"]:
        result["zone"] = zone_moves(shape, zone, before, after)
    if result["topology_changed"]:
        other = before.name if against else "the mark"
        two = Two(
            after.name,
            other,
            surface_of(after, shape),
            surface_of(before, other_shape),
            after.faces,
        )
        compare_surfaces(shape, two, result, params, before.name if against else "mark")
    elif bool_param(params, "image"):
        draw_moves(shape, before, after, result, params)
    return result


def draw_moves(
    shape: str,
    before: Mark,
    after: Mark,
    result: dict[str, Any],
    params: dict[str, Any],
) -> None:
    """The views sheet of the mesh with each vertex colored by how far it moved, on a
    square-root scale so small moves still show beside a big one. A picture that cannot be
    drawn becomes a note: the numbers stay."""
    name = result["name"]
    size = max(size_of(after.points) + [0.0])
    shares = meshcheck.move_shares(before.points, after.points, max(1e-9, MOVE_TOLERANCE * size))
    unit = cmds.currentUnit(query=True, linear=True)
    longest = result.get("max_move", 0.0)
    legend = [{"name": "did not move", "color": hex_color(skinweights.heat(0.0))}]
    if longest:
        legend += [
            {"name": f"{rnd(longest / 25.0)} {unit}", "color": hex_color(skinweights.heat(0.2))},
            {"name": f"{rnd(longest / 4.0)} {unit}", "color": hex_color(skinweights.heat(0.5))},
            {"name": f"{rnd(longest)} {unit}", "color": hex_color(skinweights.heat(1.0))},
        ]
    try:
        sheet = views.get_model_views(
            {
                "names": shape,
                "views": text_param(params, "views"),
                "style": "parts",
                "max_size": int_param(params, "max_size", 0, 0, 4000),
            },
            paint={shape: [skinweights.heat(math.sqrt(share)) for share in shares]},
            paint_legend=legend,
        )
    except BridgeError as error:
        result["note"] = (
            f"no picture: {error.message} Draw fewer views or a smaller sheet: "
            f"bmaya diff {name} -o moved.png --views front --size 800"
        )
        return
    for key in ("path", "width", "height", "views"):
        result[key] = sheet[key]
    if sheet.get("note"):
        result["note"] = sheet["note"]


class Spot(NamedTuple):
    """A place where the surfaces come apart. `own` is true when it was found from the mesh itself;
    `side` says where the mesh is, seen from the other one. `at` is on the mesh, often inside a
    face; `off` is how far from it the nearest `vertex` is. Far inside a big face the vertex says
    little: `face` is that face and `long` its size."""

    place: surfacegap.Place
    own: bool
    side: str
    vertex: int
    at: np.ndarray
    other_at: np.ndarray
    off: float
    face: int = -1
    long: float = 0.0


class Two(NamedTuple):
    """The mesh and what it is compared with as surfaces, in centimeters."""

    name: str
    other: str
    mesh: surfacegap.Mesh
    against: surfacegap.Mesh
    faces: list[Face]
    """Of the mesh, as the corners of each."""


def fan(faces: list[Face]) -> np.ndarray:
    """The triangles of faces a mark kept: a mark has no scene mesh to ask any more."""
    return np.array(
        [
            (face[0], face[corner], face[corner + 1])
            for face in faces
            for corner in range(1, len(face) - 1)
        ],
        dtype=np.int64,
    ).reshape(-1, 3)


def surface_of(mark: Mark, shape: str) -> surfacegap.Mesh:
    points = np.array(mark.points, dtype=np.float64).reshape(-1, 3) * mark.unit_cm
    if not shape:
        return surfacegap.Mesh(points, fan(mark.faces))
    corners = om.MFnMesh(dag_path(shape)).getTriangles()[1]
    return surfacegap.Mesh(points, np.array(corners, dtype=np.int64).reshape(-1, 3))


def apart_by(one: surfacegap.Mesh, other: surfacegap.Mesh) -> float:
    """How far the boxes around the two meshes are from each other, 0 when they meet."""
    low = np.maximum(one.points.min(axis=0), other.points.min(axis=0))
    high = np.minimum(one.points.max(axis=0), other.points.max(axis=0))
    return float(np.linalg.norm(np.maximum(low - high, 0.0)))


def way(side: surfacegap.Side) -> dict[str, float]:
    per_cm = unit_per_cm()
    names = ("median", "p95", "max")
    return {
        name: rnd(value * per_cm)
        for name, value in zip(names, surfacegap.usual(side.distances), strict=True)
    }


def place_row(shape: str, two: Two, spot: Spot) -> dict[str, Any]:
    """`at` is on the mesh itself, `other_at` on the other one; `distance` is between the two."""
    per_cm = unit_per_cm()
    row: dict[str, Any] = {
        "distance": rnd(spot.place.value * per_cm),
        "side": spot.side,
        "vertex": spot.vertex,
        "vertex_off": rnd(spot.off * per_cm, 2),
        "at": rnd_list(spot.at * per_cm),
        "other_at": rnd_list(spot.other_at * per_cm),
        "span": rnd(spot.place.span * per_cm, 2),
        "from": two.name if spot.own else two.other,
    }
    if spot.face >= 0:
        row["face"] = spot.face
        row["face_long"] = rnd(spot.long * per_cm, 2)
    joint = strongest_joint(shape, spot.vertex)
    if joint:
        row["near"] = joint
    return row


def spots_of(two: Two, gap: surfacegap.Gap, limit: int) -> list[Spot]:
    size = surfacegap.diagonal(gap.fine.points)
    found = []
    for side, place in surfacegap.worst_places(gap, LEAST_LISTED * size, limit):
        own = side is gap.there
        sample = side.spots[place.sample]
        hit = side.hits.points[place.sample]
        lean = float(side.lean[place.sample])
        if abs(lean) < BESIDE:
            where = "beside"
        else:
            where = "outside" if (lean > 0.0) == own else "inside"
        at, other_at = (sample, hit) if own else (hit, sample)
        away = np.linalg.norm(two.mesh.points - at, axis=1)
        vertex = int(away.argmin())
        spot = Spot(place, own, where, vertex, at, other_at, float(away[vertex]))
        if spot.off > FAR_INSIDE * size:
            face, long = face_at(two, at)
            spot = spot._replace(face=face, long=long)
        found.append(spot)
    return found


def face_at(two: Two, at: np.ndarray) -> tuple[int, float]:
    """The face of the mesh a place is in, and how long it is."""
    triangle = Surface(*two.mesh).closest(at[None]).triangles[0]
    ends = np.cumsum([len(face) - 2 for face in two.faces])
    face = int(np.searchsorted(ends, triangle, side="right"))
    return face, surfacegap.diagonal(two.mesh.points[list(two.faces[face])])


def compare_surfaces(
    shape: str, two: Two, result: dict[str, Any], params: dict[str, Any], redo: str
) -> None:
    """How far the two surfaces are from each other, for meshes whose vertices do not pair up."""
    started = time.perf_counter()
    triangles = len(two.mesh.triangles) + len(two.against.triangles)
    if triangles > MOST_TRIANGLES:
        result["note"] = (
            f"{triangles} triangles are too many to measure the surfaces: compare copies that "
            "`bmaya reduce NAME --percent 50` made smaller"
        )
        return
    unit = cmds.currentUnit(query=True, linear=True)
    per_cm = unit_per_cm()
    if away := apart_by(two.mesh, two.against):
        result["issues"] = [
            f"{two.name} and {two.other} stand {rnd(away * per_cm)} {unit} apart, so no distances "
            "are given: move a copy of one onto the other and compare again"
        ]
        return
    gap = surfacegap.between(two.mesh, two.against)
    found = spots_of(two, gap, int_param(params, "limit", PLACES, 1, 50))
    rows = [place_row(shape, two, spot) for spot in found]
    result["surface"] = {"to_other": way(gap.there), "from_other": way(gap.back), "unit": unit}
    result["worst"] = {"items": rows, "shown": len(rows)}

    size = surfacegap.diagonal(two.mesh.points)
    _, most, _ = surfacegap.usual(np.concatenate([gap.there.distances, gap.back.distances]))
    issues = []
    for spot, row in zip(found, rows, strict=True):
        value = spot.place.value
        if value >= LARGE * size or (value >= NOTED * size and value >= STANDS_OUT * most):
            issues.append(place_text(two, row, unit))
    if issues:
        result["issues"] = issues
    if rows:
        first = rows[0]
        fit = f"vtx:{first['vertex']}"
        if "face" in first:
            fit = f"near:{','.join(f'{each:g}' for each in first['at'])}:{first['face_long']:g}"
        result["next"] = (
            f"`bmaya views {two.name} --compare {redo} --fit {fit} -o place.png` "
            "shows the worst place from more sides."
        )
    if bool_param(params, "image"):
        with scene_kept():
            result.update(draw_gap(two, gap, found, params))
        result["views"] = overview(params)
    result["seconds"] = rnd(time.perf_counter() - started, 1)


def place_text(two: Two, row: dict[str, Any], unit: str) -> str:
    past = f"past the edge of {two.other}"
    where = past if row["side"] == "beside" else f"{row['side']} {two.other}"
    spot = f"at vertex {row['vertex']}"
    if row["vertex_off"]:
        spot = f"{row['vertex_off']} {unit} from vertex {row['vertex']}"
    if "face" in row:
        spot = f"inside face {row['face']}, which is {row['face_long']} {unit} long,"
    text = f"{two.name} is {row['distance']} {unit} {where} {spot}"
    if "near" in row:
        text += f" near {row['near']}"
    if row["side"] == "beside" and row["from"] == two.other:
        text = f"{two.other} goes {row['distance']} {unit} past the edge of {two.name} {spot}"
    if row["from"] == two.other:
        return f"{text} of {two.name}; the place, {row['span']} {unit} wide, is on {two.other}"
    return f"{text}, a place {row['span']} {unit} wide"


def overview(params: dict[str, Any]) -> list[str]:
    raw = text_param(params, "views")
    return views.parse_views(raw) if raw else list(OVERVIEW)


def draw_gap(
    two: Two, gap: surfacegap.Gap, found: list[Spot], params: dict[str, Any]
) -> dict[str, Any]:
    """The mesh in the colors of the distance from every side, then each place close up: the mesh
    beside the other one, from one camera."""
    seen = overview(params)
    unit = cmds.currentUnit(query=True, linear=True)
    triangles = len(gap.fine.triangles)
    others = len(two.against.triangles)
    room = views.MAX_WORK - triangles * len(seen)
    close = min(CLOSE_UPS, max(1, room // (triangles + others)), len(found))

    largest = max(float(gap.paint.max()), max((spot.place.value for spot in found), default=0.0))
    shares = gap.paint / largest if largest else None
    mesh = [Painted(gap.fine.points, gap.fine.triangles, shares)]
    count = len(two.against.points)
    back = gap.back.distances[:count] / largest if largest else None
    other = [Painted(two.against.points, two.against.triangles, back)]
    whole = _gapsheet.box_of(mesh)
    normals = surfacegap.point_normals(two.mesh)
    rings = [
        _gapsheet.Ring(spot.at, str(number + 1), normal=normals[spot.vertex])
        for number, spot in enumerate(found)
    ]
    pictures: list[_gapsheet.Picture | None] = [
        _gapsheet.Picture(mesh, whole, view, two.name if not index else "", view, rings)
        for index, view in enumerate(seen)
    ]
    pictures += [None] * (-len(pictures) % COLUMNS)
    for number, spot in enumerate(found[:close]):
        spots = np.stack([spot.at, spot.other_at])
        box = _gapsheet.box_around(spots, spot.place.span, whole)
        near = np.linalg.norm(gap.fine.points - spot.at, axis=1) <= spot.place.span
        near &= gap.paint >= 0.5 * spot.place.value
        around = gap.fine.points[near] if near.any() else spot.at[None]
        view = _gapsheet.best_view(
            [_gapsheet.Look(around, mesh), _gapsheet.Look(spot.other_at[None], other)],
            spot.at - spot.other_at,
            box,
        )
        size = f"{_gapsheet.short(spot.place.value * unit_per_cm())} {unit} {spot.side}"
        pictures += [
            _gapsheet.Picture(
                mesh,
                box,
                view,
                f"{number + 1}  {two.name}: {size}",
                f"vertex {spot.vertex}, {view}",
                [_gapsheet.Ring(spot.at)],
            ),
            _gapsheet.Picture(
                other, box, view, two.other, view, [_gapsheet.Ring(spot.other_at, start=spot.at)]
            ),
        ]
    pictures += [None] * (-len(pictures) % COLUMNS)
    longest = int_param(params, "max_size", 0, 0, 4000) or SHEET
    legend = _gapsheet.heat_legend(largest * unit_per_cm(), "on the surface")
    return _gapsheet.draw("diff", pictures, COLUMNS, longest, legend)
