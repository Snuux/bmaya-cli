from __future__ import annotations

import math
import re
import time
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import clients, meshcheck, skinweights, uvcheck
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    bool_param,
    cm_per_unit,
    dag_path,
    display_name,
    hex_color,
    int_param,
    resolve,
    rnd,
    rnd_list,
    scaled,
    split_by,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._rows import read_corner_normals
from bmaya_bridge.handlers._shapes import facts_of, locked_normals, shape_problems
from bmaya_bridge.handlers._skin import BUDGET, audit_skin, clusters_of
from bmaya_bridge.handlers._zone import required
from bmaya_bridge.meshcheck import Face, Vec

MAX_MESHES = 50
AREA_EPSILON = 1e-8
LENGTH_EPSILON = 1e-5
TRANSFORM_EPSILON = 1e-4
UV_EPSILON = 1e-6
SYMMETRY_TOLERANCE = 1e-3
MOVE_TOLERANCE = 1e-5
UV_MOVE_TOLERANCE = 1e-6
MARKS_KEPT = 20
AUDIT_SECONDS = 30.0
FIX_NAMES_SHOWN = 5
AXES = "xyz"

DEFAULT_NAME = re.compile(
    r"^(pCube|pSphere|pCylinder|pCone|pPlane|pTorus|pPrism|pPyramid|pPipe|pHelix|pSolid"
    r"|pDisc|pSuperShape|polySurface|group|null|transform|mesh)\d*$"
)


def meshes_under(node: str) -> list[str]:
    if cmds.nodeType(node) == "mesh":
        if cmds.getAttr(node + ".intermediateObject"):
            return []
        return [node]
    return (
        cmds.listRelatives(
            node, allDescendents=True, type="mesh", fullPath=True, noIntermediate=True
        )
        or []
    )


def target_meshes(names: str) -> tuple[list[str], str]:
    if names:
        nodes = [resolve(name.strip()) for name in names.split(",") if name.strip()]
        source = "names"
    else:
        nodes = cmds.ls(selection=True, objectsOnly=True, long=True) or []
        source = "selection"
    meshes = []
    for node in nodes:
        for mesh in meshes_under(node):
            if mesh not in meshes:
                meshes.append(mesh)
    if meshes:
        return meshes, source
    if names:
        raise BridgeError(
            "No meshes found under the given names.",
            hint="Pass mesh or group names, or none for every mesh in the scene.",
        )
    # A selection without meshes (the light just made stays selected) is no choice of meshes.
    return cmds.ls(type="mesh", long=True, noIntermediate=True) or [], "scene"


def face_stats(path: om.MDagPath) -> dict[str, int]:
    stats = {"ngons": 0, "lamina": 0, "zero_area": 0, "no_uv": 0}
    faces = om.MItMeshPolygon(path)
    while not faces.isDone():
        if faces.polygonVertexCount() > 4:
            stats["ngons"] += 1
        if faces.isLamina():
            stats["lamina"] += 1
        if faces.getArea() < AREA_EPSILON:
            stats["zero_area"] += 1
        if not faces.hasUVs():
            stats["no_uv"] += 1
        faces.next()
    return stats


def edge_stats(path: om.MDagPath) -> dict[str, int]:
    stats = {"non_manifold": 0, "border": 0, "zero_length": 0, "hard": 0}
    edges = om.MItMeshEdge(path)
    while not edges.isDone():
        connected = edges.numConnectedFaces()
        if connected > 2:
            stats["non_manifold"] += 1
        elif connected == 1:
            stats["border"] += 1
        if edges.length() < LENGTH_EPSILON:
            stats["zero_length"] += 1
        if not edges.isSmooth:
            stats["hard"] += 1
        edges.next()
    return stats


def non_manifold_verts(shape: str) -> int:
    found = cmds.polyInfo(shape, nonManifoldVertices=True) or []
    return len(cmds.ls(found, flatten=True) or [])


def material_count(shape: str) -> tuple[int, bool]:
    engines = list(dict.fromkeys(cmds.listConnections(shape, type="shadingEngine") or []))
    return len(engines), engines == ["initialShadingGroup"]


def creation_history(shape: str) -> list[str]:
    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    kept = []
    for node in history:
        if cmds.objectType(node, isAType="geometryFilter"):
            continue
        node_type = cmds.nodeType(node)
        # Materials on faces feed the shape from their shading engine.
        if node_type in ("groupId", "groupParts", "shadingEngine") or node_type in kept:
            continue
        kept.append(node_type)
    return kept


def transform_issues(transform: str) -> list[str]:
    issues = []
    translate = cmds.getAttr(transform + ".translate")[0]
    rotate = cmds.getAttr(transform + ".rotate")[0]
    scale = cmds.getAttr(transform + ".scale")[0]
    unfrozen = any(abs(v) > TRANSFORM_EPSILON for v in translate + rotate) or any(
        abs(v - 1.0) > TRANSFORM_EPSILON for v in scale
    )
    if unfrozen:
        issues.append("unfrozen transform")
    if any(v < 0 for v in scale):
        issues.append("negative scale")
    pivots = (
        cmds.getAttr(transform + ".rotatePivot")[0] + cmds.getAttr(transform + ".scalePivot")[0]
    )
    if any(abs(v) > TRANSFORM_EPSILON for v in pivots):
        issues.append("pivot not at origin")
    return issues


def name_issues(transform: str) -> list[str]:
    name = transform.rsplit("|", 1)[-1]
    issues = []
    if ":" in name:
        issues.append("namespace in name")
    leaf = name.rsplit(":", 1)[-1]
    if DEFAULT_NAME.match(leaf):
        issues.append(f"default name '{leaf}'")
    if not name.isascii():
        issues.append("non-ASCII name")
    return issues


def read_points(mesh: om.MFnMesh, space: int) -> list[Vec]:
    """Points in the scene unit: the API gives centimeters whatever the scene is set to."""
    factor = unit_per_cm()
    return [scaled((point.x, point.y, point.z), factor) for point in mesh.getPoints(space)]


def read_faces(mesh: om.MFnMesh) -> list[Face]:
    return split_by(*mesh.getVertices())


def size_of(points: list[Vec]) -> list[float]:
    if not points:
        return [0.0, 0.0, 0.0]
    return [
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    ]


def face_kinds(faces: list[Face]) -> dict[str, int]:
    kinds = {"tris": 0, "quads": 0, "ngons": 0}
    for face in faces:
        kinds["tris" if len(face) == 3 else "quads" if len(face) == 4 else "ngons"] += 1
    return kinds


def uv_stats(mesh: om.MFnMesh) -> dict[str, float]:
    us, vs = mesh.getUVs()
    low, high = -UV_EPSILON, 1.0 + UV_EPSILON
    outside = 0
    for index in range(len(us)):
        if not (low <= us[index] <= high and low <= vs[index] <= high):
            outside += 1
    uvs = [(us[index], vs[index]) for index in range(len(us))]
    face_uvs = split_by(*mesh.getAssignedUVs())
    corners = [[uvs[index] for index in face] for face in face_uvs]
    return {
        "outside": outside,
        "flipped": meshcheck.flipped_uv_faces(corners),
        "overlap": uvcheck.overlap_share(uvs, face_uvs),
    }


def parse_axis(raw: str, flag: str) -> int | None:
    if not raw:
        return None
    axis = raw.lower()
    if axis not in ("x", "y", "z"):
        raise BridgeError(
            f"Bad axis '{raw}' for {flag}.", hint=f"Pass a world axis: {flag} x, y or z."
        )
    return AXES.index(axis)


def symmetry_of(points: list[Vec], transform: str, axis: int) -> dict[str, Any]:
    at = cmds.xform(transform, query=True, worldSpace=True, rotatePivot=True)[axis]
    size = size_of(points)
    tolerance = max(1e-6, SYMMETRY_TOLERANCE * max(size))
    found = meshcheck.symmetry(points, axis, at, tolerance)
    result: dict[str, Any] = {
        "axis": AXES[axis],
        "at": rnd(at),
        "matched": found.matched,
        "unmatched": found.unmatched,
    }
    if found.sample:
        result["sample"] = [rnd_list(point) for point in found.sample]
    return result


def empty_entry(transform: str) -> dict[str, Any]:
    issues = transform_issues(transform) + name_issues(transform)
    issues += [problem.text for problem in shape_problems(transform)]
    return {
        "name": display_name(transform),
        "verts": 0,
        "tris": 0,
        "faces": {"tris": 0, "quads": 0, "ngons": 0},
        "size": [0, 0, 0],
        "uv_sets": 0,
        "materials": 0,
        "issues": issues,
    }


def audit_one(shape: str, symmetry_axis: int | None = None) -> dict[str, Any]:
    path = dag_path(shape)
    transform = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
    try:
        mesh = om.MFnMesh(path)
    except ValueError:
        return empty_entry(transform)

    tri_counts, _ = mesh.getTriangles()
    tris = int(sum(tri_counts))
    faces = face_stats(path)
    edges = edge_stats(path)
    uv_sets = mesh.getUVSetNames()
    uv_count = mesh.numUVs() if uv_sets else 0
    materials, default_material = material_count(shape)
    polygons = read_faces(mesh)
    wound = meshcheck.winding(read_points(mesh, om.MSpace.kObject), polygons)
    uvs = uv_stats(mesh) if uv_count else {}

    issues = []
    checks = [
        (faces["ngons"], "n-gons"),
        (edges["non_manifold"], "non-manifold edges"),
        (non_manifold_verts(shape), "non-manifold verts"),
        (faces["lamina"], "lamina faces"),
        (faces["zero_area"], "zero-area faces"),
        (edges["zero_length"], "zero-length edges"),
        (wound.flipped, "faces with flipped winding"),
    ]
    for count, label in checks:
        if count:
            issues.append(f"{count} {label}")
    # With the opposite flag set, shape_problems explains the stored winding instead.
    if wound.inward and not cmds.getAttr(shape + ".opposite"):
        if wound.shells == 1:
            issues.append("normals point inward")
        else:
            issues.append(f"{wound.inward} of {wound.shells} shells have normals pointing inward")
    if not uv_sets or uv_count == 0:
        issues.append("no UVs")
    elif faces["no_uv"]:
        issues.append(f"{faces['no_uv']} faces without UVs")
    if uvs.get("overlap"):
        issues.append(uvcheck.overlap_issue(uvs["overlap"]))
    if len(uv_sets) > 1:
        issues.append(f"{len(uv_sets)} UV sets")
    if materials == 0:
        issues.append("no material")
    elif default_material:
        issues.append("default material only")
    elif materials > 1:
        issues.append(f"{materials} materials")
    history = creation_history(shape)
    if history:
        issues.append("construction history: " + ", ".join(history[:5]))
    issues.extend(transform_issues(transform))
    issues.extend(name_issues(transform))
    issues.extend(problem.text for problem in shape_problems(transform))
    skin, skin_issues = audit_skin(shape)
    issues.extend(skin_issues)

    world = read_points(mesh, om.MSpace.kWorld)
    entry: dict[str, Any] = {
        "name": display_name(transform),
        "verts": mesh.numVertices,
        "tris": tris,
        "faces": face_kinds(polygons),
        "size": rnd_list(size_of(world)),
        "uv_sets": len(uv_sets),
        "materials": materials,
    }
    if edges["border"]:
        entry["open_edges"] = edges["border"]
    if edges["hard"]:
        entry["hard_edges"] = edges["hard"]
    locked = locked_normals(shape)
    if locked:
        entry["locked_normals"] = locked
    if uvs.get("outside"):
        entry["uvs_outside_01"] = uvs["outside"]
    if uvs.get("flipped"):
        entry["flipped_uv_faces"] = uvs["flipped"]
    if uvs.get("overlap"):
        entry["overlap"] = uvs["overlap"]
    color_sets = mesh.getColorSetNames()
    if color_sets:
        entry["color_sets"] = list(color_sets)
    if skin:
        entry["skin"] = skin
    if symmetry_axis is not None:
        entry["symmetry"] = symmetry_of(world, transform, symmetry_axis)
        if entry["symmetry"]["unmatched"]:
            issues.append(
                f"{entry['symmetry']['unmatched']} verts without a mirror twin across "
                f"{AXES[symmetry_axis]}"
            )
    entry["issues"] = issues
    return entry


def is_deformed(shape: str) -> bool:
    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    return any(cmds.objectType(node, isAType="geometryFilter") for node in history)


def can_freeze(shape: str, transform: str) -> bool:
    """Whether freezing or moving the pivot changes nothing but the numbers."""
    if is_deformed(shape) or len(cmds.listRelatives(shape, allParents=True) or []) > 1:
        return False
    if cmds.listRelatives(transform, children=True, type="transform"):
        return False
    for attribute in ("translate", "rotate", "scale"):
        for plug in [attribute] + [attribute + axis for axis in "XYZ"]:
            path = f"{transform}.{plug}"
            if cmds.getAttr(path, lock=True) or cmds.listConnections(path, destination=False):
                return False
    return True


def fixes_of(shape: str, issues: list[str]) -> list[tuple[str, str]]:
    """(kind of fix, node it is run on) for the issues of one mesh that a command handles."""
    transform = transform_of(shape)
    name = display_name(transform)
    found = "\n".join(issues)
    # The mesh commands take a name that holds one mesh.
    alone = len(meshes_under(transform)) == 1
    kinds = []
    if alone:
        cleanable = (
            "zero-length edges",
            "lamina faces",
            "flipped winding",
            "normals point inward",
            "opposite flag",
        )
        if "n-gons" in found:
            kinds.append("ngons")
        elif any(text in found for text in cleanable):
            kinds.append("cleanup")
        clusters = len(clusters_of(shape))
        if clusters == 1:
            if "influences" in found:
                kinds.append("max")
            if "do not add up to 1" in found:
                kinds.append("normalize")
            if "unweighted verts" in found:
                kinds.append("unweighted")
    out = [(kind, name) for kind in kinds]
    if "unused intermediate shapes" in found:
        for other in cmds.listRelatives(transform, shapes=True, type="mesh", fullPath=True) or []:
            facts = facts_of(other)
            if facts.intermediate and not facts.feeds:
                out.append(("unused", display_name(other)))
    if "construction history" in found and not is_deformed(shape):
        out.append(("history", name))
    unfrozen = "unfrozen transform" in issues
    if (unfrozen or "pivot not at origin" in issues) and can_freeze(shape, transform):
        out.append(("freeze" if unfrozen else "pivot", name))
    if alone:
        if "UVs overlap" in found:
            out.append(("overlap", name))
        if any(issue.endswith(" UV sets") for issue in issues):
            out.append(("uv_sets", name))
        if any(issue.endswith(" materials") for issue in issues):
            out.append(("materials", name))
    return out


def on_each(command: str, names: list[str]) -> str:
    """A command that takes one mesh: with its name, or NAME and the meshes to run it on."""
    if len(names) == 1:
        name = f'"{names[0]}"' if "|" in names[0] else names[0]
        return f"`bmaya {command.format(name)}`"
    listed = ", ".join(names[:FIX_NAMES_SHOWN])
    if len(names) > FIX_NAMES_SHOWN:
        listed += f" and {len(names) - FIX_NAMES_SHOWN} more"
    return f"`bmaya {command.format('NAME')}` for {listed}"


def next_step(found: list[tuple[str, str]]) -> str:
    names: dict[str, list[str]] = {}
    for kind, name in found:
        listed = names.setdefault(kind, [])
        if name not in listed:
            listed.append(name)
    commands = {
        "ngons": ("cleanup {} --ngons", "triangulates n-gons and does the rest of cleanup"),
        "cleanup": (
            "cleanup {}",
            "merges doubled vertices, deletes one face of a lamina pair, turns faces outward and "
            "clears the opposite flag",
        ),
        "max": ("skin {} --max " + str(BUDGET), "cuts the influences"),
        "normalize": ("skin {} --normalize", "makes the weights add up to 1"),
        "unweighted": ("skin {}", "lists unweighted vertices"),
        "overlap": ("uv {} -o uv.png", "draws the overlapping faces red"),
        "uv_sets": ("uv {}", "names the UV sets"),
    }
    calls = {
        "unused": ("cmds.delete({})", "deletes the unused shapes"),
        "history": ("cmds.delete({}, constructionHistory=True)", "deletes construction history"),
        "freeze": (
            "cmds.makeIdentity({0}, apply=True); cmds.xform({0}, pivots=(0, 0, 0))",
            "freezes transforms and puts pivots at the origin, the shape stays (skip for a "
            "pivot placed on purpose, like a hinge)",
        ),
        "pivot": (
            "cmds.xform({}, pivots=(0, 0, 0))",
            "puts pivots at the origin (skip for a pivot placed on purpose, like a hinge)",
        ),
    }
    out = []
    for kind in (
        "ngons",
        "cleanup",
        "max",
        "normalize",
        "unweighted",
        "unused",
        "history",
        "freeze",
        "pivot",
        "overlap",
        "uv_sets",
        "materials",
    ):
        if kind not in names:
            continue
        if kind in commands:
            command, does = commands[kind]
            out.append(f"{on_each(command, names[kind])} {does}")
        elif kind in calls:
            code, does = calls[kind]
            out.append(f'`bmaya exec "{code.format(names[kind])}"` {does}')
        else:
            out.append("`bmaya scene --materials` shows which material is on which faces")
    return "; ".join(out)


class Mark(NamedTuple):
    name: str
    points: list[Vec]
    faces: list[Face]
    tris: int
    uv_set: str
    corners: list[tuple[float, float] | None]
    unit_cm: float
    normals: np.ndarray
    triangle_corners: list[int]


MARKS: dict[tuple[str, str], Mark] = {}


def has_geometry(shape: str) -> bool:
    """False for a shape whose deformer lost its input, like a skinned mesh whose Orig
    shape was deleted: MFnMesh refuses it."""
    try:
        return om.MFnMesh(dag_path(shape)).numVertices > 0
    except (RuntimeError, ValueError):
        return False


def name_alone(mesh: str) -> str:
    """The name that stands for this mesh only: its transform's, or its own when the transform
    holds other meshes too."""
    transform = transform_of(mesh)
    return display_name(transform if meshes_under(transform) == [mesh] else mesh)


def single_mesh(name: str) -> str:
    meshes = meshes_under(resolve(name))
    if not meshes:
        raise BridgeError(
            f"'{name}' has no mesh.", hint="`bmaya scene --type mesh` lists the meshes."
        )
    if len(meshes) > 1:
        raise BridgeError(
            f"'{name}' holds {len(meshes)} meshes; this works on one mesh at a time.",
            hint="Name one of them: " + ", ".join(name_alone(mesh) for mesh in meshes[:8]) + ".",
        )
    if not has_geometry(meshes[0]):
        raise BridgeError(
            f"'{name}' has no geometry.",
            hint="A skinned mesh whose Orig shape was deleted has none: undo that delete. "
            f"`bmaya audit {name}` shows what is left.",
        )
    return meshes[0]


def transform_of(shape: str) -> str:
    return cmds.listRelatives(shape, parent=True, fullPath=True)[0]


def corner_uvs(mesh: om.MFnMesh, uv_set: str) -> list[tuple[float, float] | None]:
    """The UV of every face corner in face order; None for the corners of a face without UVs."""
    if not uv_set:
        return []
    us, vs = mesh.getUVs(uv_set)
    counts, ids = mesh.getAssignedUVs(uv_set)
    sizes = mesh.getVertices()[0]
    out: list[tuple[float, float] | None] = []
    start = 0
    for face, count in enumerate(counts):
        if count:
            out.extend((us[uv], vs[uv]) for uv in ids[start : start + count])
        else:
            out.extend([None] * sizes[face])
        start += count
    return out


def read_mark(shape: str) -> Mark:
    mesh = om.MFnMesh(dag_path(shape))
    tri_counts, _ = mesh.getTriangles()
    uv_set = mesh.currentUVSetName() if mesh.numUVs() else ""
    return Mark(
        display_name(transform_of(shape)),
        read_points(mesh, om.MSpace.kWorld),
        read_faces(mesh),
        int(sum(tri_counts)),
        uv_set,
        corner_uvs(mesh, uv_set),
        cm_per_unit(),
        read_corner_normals(shape),
        list(mesh.getTriangleOffsets()[1]),
    )


def in_current_unit(mark: Mark) -> Mark:
    """A mark read before the scene's unit changed, in the unit it has now."""
    factor = mark.unit_cm / cm_per_unit()
    if abs(factor - 1.0) < 1e-12:
        return mark
    points = [(x * factor, y * factor, z * factor) for x, y, z in mark.points]
    return mark._replace(points=points, unit_cm=cm_per_unit())


def uv_moves(before: Mark, after: Mark) -> dict[str, Any]:
    """How the UV layout changed between two marks of the same topology."""
    out: dict[str, Any] = {}
    if before.uv_set != after.uv_set:
        out["set"] = [before.uv_set or None, after.uv_set or None]
    moved = 0
    worst = 0.0
    for index in range(min(len(before.corners), len(after.corners))):
        one = before.corners[index]
        two = after.corners[index]
        if one is None or two is None:
            if one != two:
                moved += 1
            continue
        gap = ((one[0] - two[0]) ** 2 + (one[1] - two[1]) ** 2) ** 0.5
        if gap > UV_MOVE_TOLERANCE:
            moved += 1
            worst = max(worst, gap)
    out["moved"] = moved
    if worst:
        out["max_move"] = rnd(worst)
    return out


def mark_key(shape: str) -> tuple[str, str]:
    return clients.acting_client(), cmds.ls(transform_of(shape), uuid=True)[0]


def take_mark(shape: str) -> Mark:
    """Remembers the mesh as it is now, for this client, so a later `diff` has a before."""
    key = mark_key(shape)
    MARKS.pop(key, None)
    MARKS[key] = read_mark(shape)
    for old in list(MARKS)[: max(0, len(MARKS) - MARKS_KEPT)]:
        del MARKS[old]
    return MARKS[key]


def mark_stats(mark: Mark) -> dict[str, Any]:
    area, volume = meshcheck.measure(mark.points, mark.faces)
    return {
        "verts": len(mark.points),
        "tris": mark.tris,
        "faces": face_kinds(mark.faces),
        "size": rnd_list(size_of(mark.points)),
        "area": rnd(area),
        "volume": rnd(volume),
    }


def compare_marks(before: Mark, after: Mark) -> dict[str, Any]:
    result: dict[str, Any] = {"before": mark_stats(before), "after": mark_stats(after)}
    if before.faces != after.faces or len(before.points) != len(after.points):
        result["topology_changed"] = True
        return result
    result["topology_changed"] = False
    size = max(size_of(after.points) + [0.0])
    found = meshcheck.moves(before.points, after.points, max(1e-9, MOVE_TOLERANCE * size))
    result["moved"] = found.moved
    if found.box:
        result["max_move"] = rnd(found.max_move)
        result["mean_move"] = rnd(found.mean_move)
        result["moved_box"] = rnd_list(found.box[0] + found.box[1])
    uv = uv_moves(before, after)
    result["uv_changed"] = bool(uv.get("moved") or "set" in uv)
    if result["uv_changed"]:
        result["uv"] = uv
    return result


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
    if against:
        before = read_mark(single_mesh(against))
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
    if bool_param(params, "image"):
        draw_moves(shape, before, after, result, params, against)
    return result


def draw_moves(
    shape: str,
    before: Mark,
    after: Mark,
    result: dict[str, Any],
    params: dict[str, Any],
    against: str,
) -> None:
    """The views sheet of the mesh with each vertex colored by how far it moved, on a
    square-root scale so small moves still show beside a big one. A picture that cannot be
    drawn becomes a note: the numbers stay."""
    from bmaya_bridge.handlers.views import get_model_views  # views imports this module

    name = result["name"]
    if result["topology_changed"]:
        other = against or "mark"
        result["note"] = (
            f"no picture: the topology changed, so vertices do not pair up. "
            f"bmaya views {name} --compare {other} -o diff.png draws both shapes"
        )
        return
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
        sheet = get_model_views(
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


def audit_mesh(params: dict[str, Any]) -> dict[str, Any]:
    meshes, source = target_meshes(text_param(params, "names"))
    axis = parse_axis(text_param(params, "symmetry"), "--symmetry")
    deadline = time.perf_counter() + AUDIT_SECONDS
    audited = []
    fixes = []
    for shape in meshes[:MAX_MESHES]:
        if audited and time.perf_counter() > deadline:
            break
        entry = audit_one(shape, axis)
        audited.append(entry)
        if entry["issues"]:
            fixes.extend(fixes_of(shape, entry["issues"]))
    result: dict[str, Any] = {
        "source": source,
        "meshes": audited,
        "shown": len(audited),
        "total": len(meshes),
        "totals": {
            "verts": sum(entry["verts"] for entry in audited),
            "tris": sum(entry["tris"] for entry in audited),
            "with_issues": sum(1 for entry in audited if entry["issues"]),
        },
    }
    if fixes:
        result["next"] = next_step(fixes)
    return result
