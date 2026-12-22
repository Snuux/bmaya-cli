from __future__ import annotations

import itertools
import math
import time
from collections.abc import Callable
from typing import Any

import maya.api.OpenMaya as om
from maya import cmds, mel

from bmaya_bridge import meshcheck, occlusion, undoable
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    bool_param,
    cm_per_unit,
    display_name,
    float_param,
    int_param,
    rnd,
    select_only,
    split_by,
    text_param,
)
from bmaya_bridge.handlers._skin import run_undoable
from bmaya_bridge.handlers.mesh import (
    audit_one,
    dag_path,
    mark_stats,
    read_faces,
    read_mark,
    read_points,
    single_mesh,
    size_of,
    take_mark,
    target_meshes,
    transform_of,
)

REMESH_TARGETS = ("tris", "quads")
RETOPO_MAX_TRIS = 200000
RETOPO_MIN_FACES = 50
REMESH_MAX_TRIS = 500000
# polyRemesh makes about this many triangles per unit of area over the edge length squared.
REMESH_DENSITY = 8.5
MERGE_SHARE = 1e-5
CLEANUP_TOLERANCE = "1e-05"
REDUCE_BY_PERCENT = 0
REDUCE_BY_TRIANGLES = 2
CONFORM = 2
REVERSE = 0
AO_SET = "ao"
AO_RAYS = 16
AO_REACH_CM = 100.0
AO_GRID = 128
AO_LISTED = 50
# Rays start this share of the reach off the surface.
AO_OFFSET = 1e-3


def edited(name: str, command: str, edit: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
    """Runs one mesh edit and reports the mesh before and after it.

    The mesh is marked first, so `bmaya diff NAME` still answers when the reply is lost.
    """
    shape = single_mesh(name)
    transform = transform_of(shape)
    before = take_mark(shape)
    selection = cmds.ls(selection=True, long=True) or []
    try:
        used = edit(shape)
    finally:
        select_only([node for node in selection if cmds.objExists(node)])
    shape = single_mesh(transform)
    result: dict[str, Any] = {"name": before.name}
    result.update(used)
    result["before"] = mark_stats(before)
    result["after"] = mark_stats(read_mark(shape))
    result["issues"] = audit_one(shape)["issues"]
    result["next"] = (
        f"`bmaya views {name}` shows the result, `bmaya undo` takes this {command} back"
    )
    return result


def triangle_count(shape: str) -> int:
    return int(cmds.polyEvaluate(shape, triangle=True))


def remesh_mesh(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    target = text_param(params, "to").lower() or "tris"
    if target not in REMESH_TARGETS:
        raise BridgeError(
            f"Unknown remesh target '{target}'.",
            hint="--to tris gives even triangles, --to quads a clean quad mesh.",
        )
    edge = float_param(params, "edge")
    faces = int_param(params, "faces", 0, RETOPO_MIN_FACES, 1000000)
    if target == "tris" and faces:
        raise BridgeError(
            "--faces goes with --to quads.", hint="For triangles give the edge length: --edge 0.5."
        )
    if target == "quads" and edge is not None:
        raise BridgeError(
            "--edge goes with --to tris.", hint="For quads give the face count: --faces 800."
        )

    def to_tris(shape: str) -> dict[str, Any]:
        mesh = om.MFnMesh(dag_path(shape))
        area, _ = meshcheck.measure(read_points(mesh, om.MSpace.kWorld), read_faces(mesh))
        if edge is not None and edge <= 0:
            raise BridgeError(
                "The edge length must be above zero.", hint="Like --edge 0.5, in scene units."
            )
        if area <= 0:
            raise BridgeError("The mesh has no surface to remesh.", hint="`bmaya audit` shows why.")
        # Without --edge the mesh keeps about the triangle count it has.
        same_density = math.sqrt(REMESH_DENSITY * area / max(1, triangle_count(shape)))
        length = edge if edge is not None else same_density
        expected = int(REMESH_DENSITY * area / (length * length))
        if expected > REMESH_MAX_TRIS:
            shortest = math.sqrt(REMESH_DENSITY * area / REMESH_MAX_TRIS)
            raise BridgeError(
                f"An edge of {rnd(length, 6)} would make about {expected} triangles; "
                f"the most is {REMESH_MAX_TRIS}.",
                hint=f"The mesh's surface is {rnd(area)} square units: pass --edge "
                f"{rnd(shortest, 4)} or more. `bmaya object {name}` gives its size.",
            )
        cmds.polyRemesh(
            shape,
            maxEdgeLength=length,
            useRelativeValues=False,
            worldSpace=True,
            constructionHistory=False,
        )
        return {"to": "tris", "edge": rnd(length)}

    def to_quads(shape: str) -> dict[str, Any]:
        tris = triangle_count(shape)
        if tris > RETOPO_MAX_TRIS:
            raise BridgeError(
                f"{tris} triangles are too many to retopologize in time; "
                f"the most is {RETOPO_MAX_TRIS}.",
                hint=f"Thin it first: bmaya reduce {name} --tris {RETOPO_MAX_TRIS // 2}.",
            )
        wanted = faces or max(RETOPO_MIN_FACES, tris // 2)
        cmds.polyRetopo(
            shape,
            targetFaceCount=wanted,
            preserveHardEdges=bool_param(params, "keep_hard_edges"),
            replaceOriginal=True,
            constructionHistory=False,
        )
        return {"to": "quads", "faces_asked": wanted}

    return edited(name, "remesh", to_tris if target == "tris" else to_quads)


def reduce_mesh(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    tris = int_param(params, "tris", 0, 4, 100000000)
    percent = float_param(params, "percent")
    if bool(tris) == (percent is not None):
        raise BridgeError(
            "Give the target as --tris or as --percent, one of them.",
            hint=f"bmaya reduce {name or 'NAME'} --tris 2000 for a triangle budget, or "
            "--percent 50 to keep half of the triangles.",
        )
    if percent is not None and not 0 < percent < 100:
        raise BridgeError(
            f"--percent {rnd(percent)} is not between 0 and 100.",
            hint="It is the share of triangles to keep: --percent 50 halves the mesh.",
        )

    def reduce(shape: str) -> dict[str, Any]:
        options: dict[str, Any] = {
            "version": 1,
            "keepBorder": bool_param(params, "keep_borders"),
            "keepMapBorder": bool_param(params, "keep_uvs"),
            "keepHardEdge": bool_param(params, "keep_hard_edges"),
            "keepQuadsWeight": 1.0 if bool_param(params, "keep_quads") else 0.0,
            "replaceOriginal": True,
            "constructionHistory": False,
        }
        if tris:
            have = triangle_count(shape)
            if tris >= have:
                raise BridgeError(
                    f"The mesh already has {have} triangles, not more than the {tris} asked.",
                    hint="Pass a lower --tris, or --percent.",
                )
            cmds.polyReduce(shape, termination=REDUCE_BY_TRIANGLES, triangleCount=tris, **options)
            return {"tris_asked": tris}
        cmds.polyReduce(shape, termination=REDUCE_BY_PERCENT, percentage=100.0 - percent, **options)
        return {"percent": rnd(percent)}

    return edited(name, "reduce", reduce)


def is_inside_out(shape: str) -> bool:
    mesh = om.MFnMesh(dag_path(shape))
    wound = meshcheck.winding(read_points(mesh, om.MSpace.kObject), read_faces(mesh))
    return wound.inward * 2 > wound.shells


def merge_points(shape: str, distance: float) -> int:
    """Merges the vertices on the same spot, except those of two faces that lie on each other,
    like the two sides of a double-sided card: welded, they become lamina faces. Returns how
    many faces that left unwelded."""
    mesh = om.MFnMesh(dag_path(shape))
    points = read_points(mesh, om.MSpace.kWorld)
    spots = same_spots(points, distance)
    faces = read_faces(mesh)
    twins: dict[frozenset[int], list[int]] = {}
    for index, face in enumerate(faces):
        key = frozenset(spots[vertex] for vertex in face)
        if len(key) > 2:
            twins.setdefault(key, []).append(index)
    apart: set[int] = set()
    kept = 0
    for found in twins.values():
        # Faces that already share their vertices are lamina as they are.
        if len({frozenset(faces[index]) for index in found}) > 1:
            kept += len(found)
            for index in found:
                apart.update(faces[index])
    merged = [shape]
    if apart:
        merged = [f"{shape}.vtx[{index}]" for index in range(len(points)) if index not in apart]
    if merged:
        cmds.polyMergeVertex(merged, distance=distance, texture=False, constructionHistory=False)
    return kept


def same_spots(points: list[meshcheck.Vec], distance: float) -> list[int]:
    """For each point the first point within `distance` of it."""
    size = 4 * distance
    cells: dict[tuple[int, ...], list[int]] = {}
    found = []
    for index, point in enumerate(points):
        reach = [
            {math.floor((value - distance) / size), math.floor((value + distance) / size)}
            for value in point
        ]
        near = next(
            (
                other
                for cell in itertools.product(*reach)
                for other in cells.get(cell, ())
                if math.dist(point, points[other]) <= distance
            ),
            None,
        )
        if near is None:
            home = tuple(math.floor(value / size) for value in point)
            cells.setdefault(home, []).append(index)
            near = index
        found.append(near)
    return found


def cleanup_mesh(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    merge = float_param(params, "merge")
    if merge is not None and merge < 0:
        raise BridgeError(
            "--merge must be a distance above zero.", hint="Like --merge 0.001, in scene units."
        )
    ngons = "1" if bool_param(params, "ngons") else "0"

    def cleanup(shape: str) -> dict[str, Any]:
        # The flag only changes how Maya draws the faces; files get them as stored.
        opposite = bool(cmds.getAttr(shape + ".opposite"))
        if opposite:
            cmds.setAttr(shape + ".opposite", False)
        mesh = om.MFnMesh(dag_path(shape))
        size = max(size_of(read_points(mesh, om.MSpace.kWorld)))
        distance = merge if merge is not None else max(1e-9, size * MERGE_SHARE)
        double_sided = merge_points(shape, distance)
        transform = transform_of(shape)
        # Maya's Cleanup works on the selection; `edited` puts the caller's selection back.
        # It also leaves a Maya with a window in component mode with the mesh hilited.
        component_mode = cmds.selectMode(query=True, component=True)
        hilited = cmds.ls(hilite=True, long=True) or []
        cmds.select(transform, replace=True)
        arguments = [
            "0",  # all meshes
            "1",  # 1 cleans the selection, 2 only selects, 0 does neither
            "0",  # history
            "0",  # four-sided faces
            ngons,
            "0",  # concave
            "0",  # holed
            "0",  # non-planar
            # Off: deletes faces under 1e-5 square cm, real ones too, and leaves holes.
            "0",  # zero-area faces
            CLEANUP_TOLERANCE,
            "1",  # zero-length edges
            CLEANUP_TOLERANCE,
            "0",  # zero-area UV faces
            CLEANUP_TOLERANCE,
            "0",  # shared UVs
            # Off: pulls faces apart far from the bad edge (cards, cubes sharing an edge).
            "0",  # non-manifold
            "1",  # lamina
            "1",  # invalid components
        ]
        quoted = ",".join(f'"{value}"' for value in arguments)
        mel.eval(f"polyCleanupArgList 4 {{{quoted}}}")
        now_hilited = cmds.ls(hilite=True, long=True) or []
        added = [node for node in now_hilited if node not in hilited]
        if added:
            cmds.hilite(added, unHilite=True)
        if not component_mode and cmds.selectMode(query=True, component=True):
            cmds.selectMode(object=True)
        shape = single_mesh(transform)
        cmds.polyNormal(shape, normalMode=CONFORM, userNormalMode=0, constructionHistory=False)
        reversed_normals = is_inside_out(shape)
        if reversed_normals:
            cmds.polyNormal(shape, normalMode=REVERSE, userNormalMode=0, constructionHistory=False)
        result = {"merge": rnd(distance, 6), "normals_reversed": reversed_normals}
        if opposite:
            result["opposite_cleared"] = True
        if double_sided:
            result["double_sided"] = double_sided
        return result

    return edited(name, "cleanup", cleanup)


def visible_meshes() -> list[str]:
    meshes = cmds.ls(type="mesh", long=True, noIntermediate=True) or []
    return [mesh for mesh in meshes if dag_path(mesh).isVisible()]


def merged(shapes: list[str]) -> om.MObject:
    """All the meshes as one mesh of world space triangles, outside the scene: one grid to
    cast into is far quicker than a ray per mesh."""
    points: list[om.MPoint] = []
    corners: list[int] = []
    for shape in shapes:
        mesh = om.MFnMesh(dag_path(shape))
        offset = len(points)
        corners.extend(offset + vertex for vertex in mesh.getTriangles()[1])
        # Copies: the items of a returned MPointArray die with it.
        points.extend(om.MPoint(point) for point in mesh.getPoints(om.MSpace.kWorld))
    data = om.MFnMeshData().create()
    om.MFnMesh().create(om.MPointArray(points), [3] * (len(corners) // 3), corners, parent=data)
    return data


class Bake:
    """One mesh's face corner colors, written undoably by `bake_occlusion`."""

    def __init__(self, shape: str, values: list[float]) -> None:
        self.shape = shape
        mesh = om.MFnMesh(dag_path(shape))
        counts, corners = mesh.getVertices()
        self.faces = om.MIntArray([face for face, count in enumerate(counts) for _ in range(count)])
        self.verts = corners
        self.colors = om.MColorArray([om.MColor((value, value, value, 1.0)) for value in values])
        self.modifier = om.MDGModifier()

    def write(self) -> None:
        # With history the modifier adds a polyColorPerVertex node, so the colors outlast
        # the next evaluation of the mesh; undoIt removes that node again.
        self.modifier = om.MDGModifier()
        mesh = om.MFnMesh(dag_path(self.shape))
        mesh.setFaceVertexColors(
            self.colors, self.faces, self.verts, self.modifier, om.MFnMesh.kRGB
        )
        self.modifier.doIt()


def open_share(
    blocker: om.MFnMesh,
    grid: om.MMeshIsectAccelParams,
    start: occlusion.Vec,
    directions: list[occlusion.Vec],
    reach_cm: float,
) -> float:
    origin = om.MFloatPoint(*start)
    blocked = 0
    for direction in directions:
        if blocker.anyIntersection(
            origin,
            om.MFloatVector(*direction),
            om.MSpace.kObject,
            reach_cm,
            False,
            accelParams=grid,
        ):
            blocked += 1
    return 1.0 - blocked / len(directions)


def bake_occlusion(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    meshes, _ = target_meshes(text_param(params, "names"))
    by = text_param(params, "by")
    occluders = target_meshes(by)[0] if by else visible_meshes()
    reach = float_param(params, "reach")
    if reach is not None and reach <= 0:
        raise BridgeError(
            "--reach must be a distance above zero.", hint="Like --reach 0.5, in scene units."
        )
    reach_cm = reach * cm_per_unit() if reach is not None else AO_REACH_CM
    rays = int_param(params, "rays", AO_RAYS, 4, 256)
    color_set = text_param(params, "set") or AO_SET
    limit = int_param(params, "limit", AO_LISTED, 1, 100000)
    if not occluders:
        raise BridgeError(
            "No visible mesh to block the rays.", hint="Name the occluders: --by floor,walls."
        )
    data = merged(occluders)
    blocker = om.MFnMesh(data)
    grid = blocker.uniformGridParams(AO_GRID, AO_GRID, AO_GRID)
    directions = occlusion.hemisphere(rays)
    unit = 1.0 / cm_per_unit()
    bakes = []
    items = []
    every: list[float] = []
    for shape in meshes:
        mesh = om.MFnMesh(dag_path(shape))
        points = [(point.x, point.y, point.z) for point in mesh.getPoints(om.MSpace.kWorld)]
        counts, corner_vertex = mesh.getVertices()
        normals = mesh.getNormals(om.MSpace.kWorld)
        found = occlusion.samples(
            list(corner_vertex), [tuple(normals[index]) for index in mesh.getNormalIds()[1]]
        )
        vertex_normals = mesh.getVertexNormals(False, om.MSpace.kWorld)
        values = []
        for at, vertex in enumerate(found.vertex):
            normal = found.normal[at]
            start = occlusion.origin(
                points[vertex], normal, tuple(vertex_normals[vertex]), reach_cm * AO_OFFSET
            )
            values.append(
                open_share(blocker, grid, start, occlusion.turned(directions, normal), reach_cm)
            )
        every.extend(values)
        bakes.append(Bake(shape, [values[sample] for sample in found.of_corner]))
        longest = occlusion.longest_edge(points, split_by(counts, corner_vertex)) * unit
        items.append(
            {
                "name": display_name(transform_of(shape)),
                "samples": len(values),
                "min": rnd(min(values, default=1.0), 3),
                "mean": rnd(sum(values) / max(1, len(values)), 3),
                "longest_edge": rnd(longest),
            }
        )
    restore = []
    for bake in bakes:
        sets = cmds.polyColorSet(bake.shape, query=True, allColorSets=True) or []
        if color_set in sets:
            if not cmds.listHistory(bake.shape, pruneDagObjects=True):
                old = om.MFnMesh(dag_path(bake.shape)).getFaceVertexColors(color_set)
                restore.append((bake, old))
        else:
            cmds.polyColorSet(bake.shape, create=True, colorSet=color_set, representation="RGB")
        cmds.polyColorSet(bake.shape, currentColorSet=True, colorSet=color_set)

    def write() -> None:
        for bake in bakes:
            bake.write()

    def take_back() -> None:
        for bake in reversed(bakes):
            bake.modifier.undoIt()
        for bake, old in restore:
            om.MFnMesh(dag_path(bake.shape)).setFaceVertexColors(old, bake.faces, bake.verts)

    run_undoable(undoable.Step(do=write, undo=take_back))
    reach_shown = reach_cm * unit
    wide = [item for item in items if item["longest_edge"] > reach_shown / 2]
    issues = []
    if wide:
        names = ", ".join(item["name"] for item in wide[:5])
        more = f" and {len(wide) - 5} more" if len(wide) > 5 else ""
        issues.append(
            f"{len(wide)} meshes have edges longer than half the reach ({names}{more}): their "
            "faces get occlusion only at the corners, so it shows as gradients across them"
        )
    return {
        "set": color_set,
        "reach": rnd(reach_shown),
        "rays": rays,
        "occluders": len(occluders),
        "min": rnd(min(every, default=1.0), 3),
        "mean": rnd(sum(every) / max(1, len(every)), 3),
        "max": rnd(max(every, default=1.0), 3),
        "meshes": items[:limit],
        "shown": min(limit, len(items)),
        "total": len(items),
        "seconds": rnd(time.perf_counter() - started, 2),
        "issues": issues,
        "next": "`bmaya undo` takes the bake back",
    }
