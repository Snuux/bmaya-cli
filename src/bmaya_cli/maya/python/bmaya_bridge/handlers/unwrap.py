"""`bmaya uv NAME --unwrap`: a new layout, cut along seams and unfolded by Unfold3D."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import seams, topology, uvcheck
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _uvwrite
from bmaya_bridge.handlers._common import (
    dag_path,
    display_name,
    int_param,
    select_only,
    split_by,
    text_param,
    undo_off,
)
from bmaya_bridge.handlers.mesh import single_mesh, transform_of
from bmaya_bridge.handlers.uv import file_nodes, refuse_too_many, texture_size, uv_report, uv_sets
from bmaya_bridge.seams import Pieces
from bmaya_bridge.topology import Edge, Vec
from bmaya_bridge.uvcheck import UV

Island = list[list[int]]

UV_SET = "map1"
# Unfold3D's time grows with the square of the islands it gets at once.
BATCH = 100
# How readily Unfold3D cuts a limb off as an island of its own: 0 never, 1 at once.
SPLIT_LIMBS = 0.5
# Corner normals this far apart, as a cosine, show as an edge: about 1 degree.
HARD = 0.99985
# An island pulled out of shape more than this (see `uvcheck.distortion`) is cut in two.
MOST_DISTORTION = 1.5
HALVINGS = 6
RING_DISTORTION = 1.35
# The share of edges with more than two faces that a layout can still take.
MOST_CROWDED = 0.2
# Hard edges that leave more islands than this per shell and per face leave crumbs.
ISLANDS_PER_SHELL = 6
ISLANDS_PER_FACE = 0.25
# The gap between islands in texels, on a texture no larger than PADDING_SIZE.
PADDING = 4.0
PADDING_SIZE = 1024
MOST_PADDING = 1.0 / 32.0
LAYOUT_MAP = 256
FOLDS_SHOWN = 5


class Rest(NamedTuple):
    """The undeformed mesh; `edges` gives the two points of each edge by its number."""

    points: list[Vec]
    faces: list[list[int]]
    sides: seams.Sides
    edges: list[Edge]


class Flat(NamedTuple):
    """An unfolded mesh, not packed yet. `folded` names each island that lies on itself by a
    face, `mirrored` are the faces turned over, `poor` the islands with either or pulled far
    out of shape."""

    source: str
    cuts: set[Edge]
    added: set[Edge]
    pieces: Pieces
    points: list[Vec]
    uvs: list[UV]
    folded: list[int]
    mirrored: list[int]
    poor: list[Island]


def read_rest(mesh: om.MFnMesh) -> Rest:
    points = [(point.x, point.y, point.z) for point in mesh.getPoints()]
    faces = _uvwrite.faces_of(mesh)
    edges = [topology.edge_key(*mesh.getEdgeVertices(edge)) for edge in range(mesh.numEdges)]
    return Rest(points, faces, seams.edge_sides(faces), edges)


@contextlib.contextmanager
def loose_mesh(points: list[Vec], faces: list[list[int]], uvs: list[UV]) -> Iterator[str]:
    """A mesh of its own in the scene, with one UV per point, gone afterwards."""
    transform = cmds.createNode("transform", name="bmaya_unwrap", skipSelect=True)
    transform = cmds.ls(transform, long=True)[0]
    try:
        parent = om.MSelectionList().add(transform).getDependNode(0)
        counts = [len(ids) for ids in faces]
        ids = [uv for face in faces for uv in face]
        mesh = om.MFnMesh()
        places = om.MPointArray([om.MPoint(*point) for point in points])
        mesh.create(places, counts, ids, parent=parent)
        mesh.setUVs([uv[0] for uv in uvs], [uv[1] for uv in uvs], UV_SET)
        mesh.assignUVs(counts, ids, UV_SET)
        yield cmds.listRelatives(transform, shapes=True, fullPath=True)[0]
    finally:
        cmds.delete(transform)


def loose_layout(shape: str) -> tuple[list[UV], list[list[int]]]:
    mesh = om.MFnMesh(dag_path(shape))
    us, vs = mesh.getUVs(UV_SET)
    uvs = [(us[index], vs[index]) for index in range(len(us))]
    return uvs, split_by(*mesh.getAssignedUVs(UV_SET))


def unfold3d(command: str, shape: str, **options: float | tuple[float, ...]) -> None:
    cmds.loadPlugin("Unfold3D", quiet=True)
    try:
        getattr(cmds, command)(shape + ".f[*]", **options)
    except RuntimeError as exc:
        reason = str(exc).strip().splitlines()[0]
        raise BridgeError(
            f"Maya could not unfold the mesh: {reason}",
            hint="`bmaya audit NAME` lists what is wrong with it and `bmaya cleanup NAME` fixes "
            "most of that; then unwrap again. The old UVs are as they were.",
        ) from exc


def in_batches(points: list[Vec], islands: list[Island]) -> Iterator[tuple[str, list[int], Island]]:
    """The islands as loose meshes, some at a time: the shape, the UV index of each of its
    points, and its faces by UV index."""
    for start in range(0, len(islands), BATCH):
        faces = [ids for island in islands[start : start + BATCH] for ids in island]
        used, local = seams.renumbered(faces)
        own = [points[uv] for uv in used]
        # Unfold3D takes the islands from the ids; the values only have to differ.
        uvs = [(x + 0.3 * y, z + 0.2 * y) for x, y, z in own]
        with loose_mesh(own, local, uvs) as shape:
            yield shape, used, faces


def hard_edges(mesh: om.MFnMesh, rest: Rest) -> set[Edge]:
    """Edges marked hard where the shading breaks. The mark alone is not enough: a mesh with
    locked normals, like most imported ones, has it on every edge."""
    normals = mesh.getNormals()
    ids = split_by(*mesh.getNormalIds())
    found = set()
    for edge, ends in enumerate(rest.edges):
        uses = rest.sides.get(ends, [])
        if mesh.isEdgeSmooth(edge) or len(uses) < 2:
            continue
        (one, at), (two, on) = uses[:2]
        after = (at + 1) % len(rest.faces[one])
        before = (on + 1) % len(rest.faces[two])
        if any(
            normals[ids[one][left]].normal() * normals[ids[two][right]].normal() < HARD
            for left, right in ((at, before), (after, on))
        ):
            found.add(ends)
    return found


def flatten(points: list[Vec], islands: list[Island]) -> dict[int, UV]:
    """Every island flat, face up, and as large as it is on the mesh: the place of each UV."""
    places: dict[int, UV] = {}
    bent = []
    for island in islands:
        flat = seams.flat_places(points, island)
        if flat is None:
            bent.append(island)
        else:
            places.update(flat)

    for shape, used, _ in in_batches(points, bent):
        unfold3d(
            "u3dUnfold",
            shape,
            iterations=1,
            pack=False,
            borderintersection=True,
            triangleflip=True,
            mapsize=1024,
            roomspace=0,
        )
        uvs = loose_layout(shape)[0]
        places.update({uv: uvs[index] for index, uv in enumerate(used)})
    for island in bent:
        places.update(seams.sized_places(points, island, places))
    return places


def mirrored_faces(uvs: list[UV], corners: list[list[int]]) -> list[int]:
    areas = [uvcheck.signed_area([uvs[uv] for uv in ids]) for ids in corners]
    least = 1e-9 * sum(map(abs, areas))
    return [face for face, area in enumerate(areas) if area < -least]


def poor_islands(
    pieces: Pieces, points: list[Vec], uvs: list[UV], bad_faces: set[int]
) -> list[Island]:
    found = []
    for members in pieces.islands:
        island = [pieces.corners[face] for face in members]
        if (
            not bad_faces.isdisjoint(members)
            or uvcheck.distortion(uvs, island, points, island) > MOST_DISTORTION
        ):
            found.append(island)
    return found


def lay_flat(rest: Rest, source: str, cuts: set[Edge], mend: bool = False) -> Flat:
    """The mesh cut along `cuts` and unfolded. `mend` cuts islands that come out badly in two."""
    added: set[Edge] = set()
    # The corners of each island by its faces: only islands cut again are unfolded again.
    known: dict[tuple[int, ...], list[UV]] = {}
    for left in reversed(range(HALVINGS + 1 if mend else 1)):
        added |= seams.disc_cuts(rest.points, rest.faces, cuts | added)
        pieces = seams.split(rest.faces, rest.sides, cuts | added)
        points = [rest.points[vertex] for vertex in pieces.vertices]
        keys = [tuple(members) for members in pieces.islands]
        new = [key for key in keys if key not in known]
        places = flatten(points, [[pieces.corners[face] for face in key] for key in new])
        for key in new:
            known[key] = [places[uv] for face in key for uv in pieces.corners[face]]
        uvs = [(0.0, 0.0)] * len(points)
        for key in keys:
            corners = [uv for face in key for uv in pieces.corners[face]]
            for index, place in enumerate(known[key]):
                uvs[corners[index]] = place

        folded = uvcheck.folds(uvs, pieces.corners)
        mirrored = mirrored_faces(uvs, pieces.corners)
        poor = poor_islands(pieces, points, uvs, {*folded, *mirrored})
        if not poor or not left:
            break
        for island in poor:
            added |= {
                topology.edge_key(pieces.vertices[one], pieces.vertices[two])
                for one, two in seams.halving_cuts(points, island)
            }
    return Flat(source, cuts, added, pieces, points, uvs, folded, mirrored, poor)


def auto_seams(rest: Rest) -> set[Edge]:
    """Seams as Unfold3D picks them, one shell at a time. It refuses a mesh with non-manifold
    edges or vertices, so it gets one that comes apart there."""
    forced = seams.forced_cuts(rest.faces, rest.sides)
    pieces = seams.split(rest.faces, rest.sides, forced)
    points = [rest.points[vertex] for vertex in pieces.vertices]
    found: set[Edge] = set()
    bent = []
    for members in pieces.islands:
        island = [pieces.corners[face] for face in members]
        if seams.flat_places(points, island) is not None:
            continue
        opened = ring_seams(points, island)
        if opened:
            found |= opened
        else:
            bent.append(island)
    for shape, _, faces in in_batches(points, bent):
        unfold3d("u3dAutoSeam", shape, splitShells=SPLIT_LIMBS, cutPipes=True)
        found |= seams.cut_edges(faces, seams.edge_sides(faces), loose_layout(shape)[1])
    return {topology.edge_key(pieces.vertices[one], pieces.vertices[two]) for one, two in found}


def ring_seams(points: list[Vec], island: Island) -> set[Edge]:
    """The two shortest ways around a ring when they lay it out well: Unfold3D cuts a ring in
    zigzags. None for other shapes."""
    if seams.sheet_of(island).handles != 1:
        return set()
    used, faces = seams.renumbered(island)
    own = [points[uv] for uv in used]
    rest = Rest(own, faces, seams.edge_sides(faces), [])
    flat = lay_flat(rest, "auto", set())
    if flat.poor or uvcheck.distortion(flat.uvs, flat.pieces.corners, own, faces) > RING_DISTORTION:
        return set()
    return {topology.edge_key(used[one], used[two]) for one, two in flat.added}


def in_crumbs(flat: Flat, rest: Rest) -> bool:
    by_shell = ISLANDS_PER_SHELL * topology.shells(rest.faces)
    return len(flat.pieces.islands) > max(by_shell, ISLANDS_PER_FACE * len(rest.faces))


def unfold(mesh: om.MFnMesh, rest: Rest, spec: str | list[Any], name: str) -> Flat:
    """The layout for a `--seams` value. Only seams Maya found itself are added to where the
    layout is poor; the caller's stay as they are."""
    if spec not in ("", "hard", "auto"):
        return lay_flat(rest, "given", seams.pick_edges(spec, rest.edges))
    if spec != "auto":
        cuts = hard_edges(mesh, rest)
        if spec and not cuts:
            raise BridgeError(
                f"'{name}' has no hard edges to cut along.",
                hint=f"Let Maya find the seams: bmaya uv {name} --unwrap --seams auto.",
            )
        if cuts:
            flat = lay_flat(rest, "hard", cuts)
            if spec or not (flat.poor or in_crumbs(flat, rest)):
                return flat
    return lay_flat(rest, "auto", auto_seams(rest), mend=True)


def packed(flat: Flat, size: int) -> list[UV]:
    gap = min(PADDING / min(size, PADDING_SIZE), MOST_PADDING)
    with loose_mesh(flat.points, flat.pieces.corners, flat.uvs) as shape:
        unfold3d(
            "u3dLayout",
            shape,
            resolution=LAYOUT_MAP,
            preScaleMode=0,
            preRotateMode=1,
            shellSpacing=gap,
            tileMargin=gap,
            packBox=(0.0, 1.0, 0.0, 1.0),
        )
        return loose_layout(shape)[0]


def refuse_unfit(shape: str, name: str) -> None:
    if cmds.referenceQuery(shape, isNodeReferenced=True):
        raise BridgeError(
            f"'{name}' is from a referenced file, and a new layout would be lost on save.",
            hint="Unwrap it in its own file; the reference brings the layout in.",
        )
    mesh = om.MFnMesh(dag_path(shape))
    if not mesh.numPolygons:
        raise BridgeError(
            f"'{name}' has no faces to unwrap.", hint="`bmaya scene --type mesh` lists the meshes."
        )
    if mesh.getHoles():
        raise BridgeError(
            f"'{name}' has faces with holes in them, which cannot be unfolded.",
            hint=f"Triangulate it first: bmaya exec \"cmds.polyTriangulate('{name}')\".",
        )


def crowded_edges(rest: Rest) -> int:
    return sum(1 for uses in rest.sides.values() if len(uses) > 2)


def refuse_crumbs(rest: Rest, name: str) -> None:
    crowded = crowded_edges(rest)
    if crowded > MOST_CROWDED * len(rest.edges):
        raise BridgeError(
            f"{crowded} of {len(rest.edges)} edges of '{name}' hold more than two faces, so its "
            "layout would come apart into single faces.",
            hint=f"`bmaya cleanup {name}` takes double faces apart; then unwrap again.",
        )


def unwrap_issues(flat: Flat, rest: Rest, flipped: int) -> list[str]:
    issues = []
    crowded = crowded_edges(rest)
    if crowded:
        issues.append(f"{crowded} edges hold more than two faces: the layout is cut there")
    opened = seams.cut_edges(rest.faces, rest.sides, flat.pieces.corners)
    idle = sorted(edge for edge in flat.cuts - opened if len(rest.sides.get(edge, [])) > 1)
    if idle:
        issues.append(
            f"{len(idle)} seam edges open nothing (vertices {idle[0][0]}-{idle[0][1]}): a seam "
            "has to reach a border or another seam"
        )
    if flat.mirrored:
        issues.append(
            f"{len(flat.mirrored)} faces came out mirrored (face {flat.mirrored[0]}): cut the "
            "island they are in with more seams"
        )
    elif flipped:
        issues.append(f"{flipped} faces counted as flipped have no area on the mesh")
    if flat.folded:
        faces = ", ".join(map(str, flat.folded[:FOLDS_SHOWN]))
        issues.append(
            f"{len(flat.folded)} islands lie on themselves (with faces {faces}): cut them with "
            "more seams"
        )
    return issues


def unwrap_uv(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    shape = single_mesh(text_param(params, "name"))
    name = display_name(transform_of(shape))
    refuse_too_many(shape)
    refuse_unfit(shape, name)
    uv_set = text_param(params, "uv_set") or uv_sets(shape)[1] or UV_SET
    size = int_param(params, "size", 0, 16, 8192) or texture_size(file_nodes(shape))
    base = _uvwrite.base_of(shape, uv_set)
    selection = cmds.ls(selection=True, long=True) or []
    clean = not cmds.file(query=True, modified=True)
    with undo_off():
        try:
            mesh = _uvwrite.mesh_at(base.entry)
            rest = read_rest(mesh)
            refuse_crumbs(rest, name)
            flat = unfold(mesh, rest, params.get("seams", ""), name)
            uvs = packed(flat, size)
        finally:
            select_only(selection)
            if clean:
                cmds.file(modified=False)
    _uvwrite.write_layout(shape, base, uv_set, uvs, flat.pieces.corners)
    seconds = round(time.perf_counter() - started, 2)

    with undo_off():
        # A polyMapCut node adds its edges to the selection when it first runs.
        select_only(selection)
        # Measured on the shape that was unfolded, not on the pose it is in now.
        unfolded = _uvwrite.mesh_at(base.entry)
        report = uv_report({**params, "uv_set": uv_set, "size": size}, unfolded)
    report["issues"] += unwrap_issues(flat, rest, report["flipped"])
    report["unwrapped"] = {
        "seams": flat.source,
        "edges": len(flat.cuts),
        "added": len(flat.added),
        "islands": len(flat.pieces.islands),
        "seconds": seconds,
    }
    return report
