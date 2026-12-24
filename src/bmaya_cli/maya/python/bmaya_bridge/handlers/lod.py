"""`bmaya lod`: how a chain of LODs compares with its source, drawn from all sides, and
levels made of the source."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import lodcheck, skinweights
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _images, _silhouette, _skin, skin
from bmaya_bridge.handlers._common import (
    bool_param,
    dag_path,
    display_name,
    float_param,
    hex_color,
    int_param,
    resolve,
    rnd,
    select_only,
    short_name,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.handlers._sampling import up_index
from bmaya_bridge.handlers.mesh import audit_one, meshes_under, transform_of
from bmaya_bridge.handlers.modeling import REDUCE_BY_PERCENT

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

# Pixels across the source's bounding sphere in the pictures the outlines are measured in.
REFERENCE = 1024
MARGIN = 1.06
# A shift is measured up to this many pixels; past it the level holds only below 8 px.
CAP = REFERENCE // 8
COLUMNS = 7
SAMPLES = 2000
CHECK_SECONDS = 60.0
FRAME = 3
# A level stands in place when its box center lies within this share of the source's
# bounding radius from the source's.
NEAR = 0.25
# What Reduce keeps besides material borders, tried in turn for every level made (see
# best_reduced). Kept seams and hard edges cost a far level its outline.
KEEPS: tuple[tuple[str, dict[str, bool]], ...] = (
    (
        "borders, seams, hard edges",
        {"keepBorder": True, "keepMapBorder": True, "keepHardEdge": True, "keepColorBorder": True},
    ),
    (
        "material borders",
        {
            "keepBorder": False,
            "keepMapBorder": False,
            "keepHardEdge": False,
            "keepColorBorder": False,
        },
    ),
)


class Geometry(NamedTuple):
    node: str
    meshes: list[str]
    points: np.ndarray
    triangles: np.ndarray
    tris: int
    verts: int
    materials: int
    bones: int


def engine_vertices(mesh: om.MFnMesh) -> int:
    """Vertices as a game engine stores them: a corner with its own normal or UV is another."""
    _, vertex_ids = mesh.getVertices()
    _, normal_ids = mesh.getNormalIds()
    try:
        _, uv_ids = mesh.getAssignedUVs()
    except RuntimeError:
        uv_ids = []
    if len(uv_ids) != len(vertex_ids):
        uv_ids = [0] * len(vertex_ids)
    return len(set(zip(vertex_ids, normal_ids, uv_ids, strict=False)))


def shading_engines(mesh: om.MFnMesh) -> set[str]:
    engines, _ = mesh.getConnectedShaders(0)
    return {om.MFnDependencyNode(engine).name() for engine in engines}


def most_influences(shape: str) -> int:
    clusters = _skin.clusters_of(shape)
    if not clusters:
        return 0
    skin = _skin.read_skin(clusters[0], shape)
    return skinweights.survey(skin.rows, skin.names, _skin.BUDGET).most


def read_geometry(node: str) -> Geometry:
    meshes = meshes_under(node)
    if not meshes:
        raise BridgeError(
            f"{display_name(node)} holds no mesh.",
            hint="Name a mesh or a group of meshes for the source and for each level.",
        )
    points = []
    triangles = []
    count = 0
    verts = 0
    engines: set[str] = set()
    bones = 0
    for shape in meshes:
        mesh = om.MFnMesh(dag_path(shape))
        world = np.array([(p.x, p.y, p.z) for p in mesh.getPoints(om.MSpace.kWorld)])
        _, corners = mesh.getTriangles()
        points.append(world.reshape(-1, 3))
        triangles.append(np.array(corners, dtype=np.int64).reshape(-1, 3) + count)
        count += len(world)
        verts += engine_vertices(mesh)
        engines |= shading_engines(mesh)
        bones = max(bones, most_influences(shape))
    joined = np.concatenate(triangles)
    return Geometry(
        node,
        meshes,
        np.concatenate(points),
        joined,
        len(joined),
        verts,
        len(engines),
        bones,
    )


def place_of(node: str) -> np.ndarray:
    matrix = om.MTransformationMatrix(dag_path(node).inclusiveMatrix())
    moved = matrix.translation(om.MSpace.kWorld)
    return np.array([moved.x, moved.y, moved.z])


def box_center(points: np.ndarray) -> np.ndarray:
    return (points.min(axis=0) + points.max(axis=0)) / 2.0


def placement(source: Geometry, level: Geometry, radius: float) -> tuple[np.ndarray, str]:
    """What to add to the level's points to stand it on the source, and how that was found:
    in place, by the roots' places when the levels stand apart, else by their box centers."""
    gap = box_center(source.points) - box_center(level.points)

    def lands(offset: np.ndarray) -> bool:
        return float(np.linalg.norm(gap - offset)) <= NEAR * radius

    if lands(np.zeros(3)):
        return np.zeros(3), ""
    by_root = place_of(source.node) - place_of(level.node)
    if lands(by_root):
        return by_root, "its root's place"
    return gap, "its box center"


def surface_gap(source: Geometry, level: Geometry, offset: np.ndarray) -> np.ndarray:
    """Distances between the two surfaces, in centimeters: from sampled level points to the
    source and from sampled source points to the level."""

    def nearest(points: np.ndarray, meshes: list[str]) -> list[float]:
        surfaces = [om.MFnMesh(dag_path(shape)) for shape in meshes]
        stride = max(1, len(points) // SAMPLES)
        found = []
        for x, y, z in points[::stride]:
            point = om.MPoint(x, y, z)
            found.append(
                min(
                    point.distanceTo(surface.getClosestPoint(point, om.MSpace.kWorld)[0])
                    for surface in surfaces
                )
            )
        return found

    level_side = nearest(level.points + offset, source.meshes)
    return np.array(level_side + nearest(source.points - offset, level.meshes))


def find_levels(source: str) -> list[str]:
    paths: dict[str, str] = {}
    for path in cmds.ls(type="transform", long=True) or []:
        paths.setdefault(short_name(path), path)
    return [paths[name] for name in lodcheck.find_levels(short_name(source), list(paths))]


def chain_source(node: str) -> str:
    """A group that holds its own chain (`rock` over `rock_LOD0` to `rock_LOD3`, as engines
    import LODs) stands for its first level."""
    inside = cmds.listRelatives(node, allDescendents=True, type="transform", fullPath=True)
    paths = {short_name(path): path for path in inside or []}
    first = lodcheck.first_level(short_name(node), list(paths))
    return paths[first] if first else node


def level_nodes(source: str, names: str) -> list[str]:
    if names:
        nodes = [resolve(name.strip()) for name in names.split(",") if name.strip()]
    else:
        nodes = find_levels(source)
    if not nodes:
        name = display_name(source)
        raise BridgeError(
            f"No LODs of {name} found by name.",
            hint=f"Name them: bmaya lod {name} {name}_lod1,{name}_lod2. Levels named "
            f"{name}_LOD1, {name}__lod1 and the like are found by themselves.",
        )
    if source in nodes:
        raise BridgeError(
            f"{display_name(source)} is the source, not one of its levels.",
            hint="Name the levels after the source: bmaya lod SOURCE LOD1,LOD2.",
        )
    for node in nodes:
        if node.startswith(source + "|") or source.startswith(node + "|"):
            raise BridgeError(
                f"{display_name(node)} and {display_name(source)} lie one inside the other: "
                "the outer one would count the inner one's triangles.",
                hint="Name a source and levels that stand apart in the outliner: "
                "bmaya lod ROCK_LOD0 ROCK_LOD1,ROCK_LOD2.",
            )
    return nodes


def frame(image: QImage) -> None:
    gui = qt_gui()
    color = gui.QColor(*_silhouette.COLORS[_silhouette.LOST])
    width, height = image.width(), image.height()
    painter = gui.QPainter(image)
    painter.fillRect(0, 0, width, FRAME, color)
    painter.fillRect(0, height - FRAME, width, FRAME, color)
    painter.fillRect(0, 0, FRAME, height, color)
    painter.fillRect(width - FRAME, 0, FRAME, height, color)
    painter.end()


def to_qimage(pixels: np.ndarray) -> QImage:
    gui = qt_gui()
    height, width = pixels.shape
    data = np.ascontiguousarray(pixels, dtype=np.uint32).tobytes()
    return gui.QImage(data, width, height, width * 4, gui.QImage.Format_RGB32).copy()


class Outlines:
    """The source's outline from each view, the source REFERENCE pixels across, for levels to
    be laid over."""

    def __init__(self, source: Geometry, views: list[str]) -> None:
        self.source = source
        self.views = views
        self.center = box_center(source.points)
        self.radius = float(np.sqrt(((source.points - self.center) ** 2).sum(axis=1)).max())
        if self.radius <= 0:
            raise BridgeError("The source has no size.", hint="`bmaya audit NAME` shows why.")
        self.canvas = int(round(REFERENCE * MARGIN))
        z_up = up_index() == 2
        up = (0.0, 0.0, 1.0) if z_up else (0.0, 1.0, 0.0)
        half = self.radius * MARGIN
        self.cameras = [
            lodcheck.ortho_view(lodcheck.view_direction(name, z_up), up, tuple(self.center), half)
            for name in views
        ]
        self.masks = [self.mask(source, np.zeros(3), index) for index in range(len(views))]
        self.areas = [float(mask.sum()) or 1.0 for mask in self.masks]

    def mask(self, geometry: Geometry, offset: np.ndarray, index: int) -> np.ndarray:
        spots = _silhouette.to_pixels(geometry.points + offset, self.cameras[index], self.canvas)
        return _silhouette.fill(spots, geometry.triangles, self.canvas)

    def shift(self, mask: np.ndarray, index: int, cap: int = CAP) -> int:
        whole = self.masks[index]
        gone = _silhouette.reach(whole & ~mask, mask, cap)
        return max(gone, _silhouette.reach(mask & ~whole, whole, cap))

    def worst_shift(self, level: Geometry, cap: int = CAP) -> int:
        """The largest shift over the views, counted up to `cap`: a level placed on the source."""
        worst = 0
        for index in range(len(self.views)):
            worst = max(worst, self.shift(self.mask(level, np.zeros(3), index), index, cap))
            if worst >= cap:
                break
        return worst


def check_settings(params: dict[str, Any]) -> tuple[float, list[str], int]:
    limit = float_param(params, "limit") or 1.0
    if not 0.25 <= limit <= 20:
        raise BridgeError(
            f"--limit {rnd(limit)} is not between 0.25 and 20 pixels.",
            hint="It is how far the outline may be off on screen: 1 is the usual.",
        )
    try:
        views = lodcheck.parse_views(text_param(params, "views"))
    except ValueError as exc:
        raise BridgeError(str(exc), hint="Leave --views out for all seven.") from exc
    return limit, views, int_param(params, "max_size", 1600, 700, 2800)


def check_lods(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    named = resolve(text_param(params, "name"))
    source_node = chain_source(named)
    nodes = level_nodes(source_node, text_param(params, "levels"))
    limit, views, longest = check_settings(params)
    outlines = Outlines(read_geometry(source_node), views)
    levels = [read_geometry(node) for node in nodes]
    notes = []
    if source_node != named:
        notes.append(
            f"{display_name(named)} holds its levels: {display_name(source_node)} is the source"
        )
    offsets = []
    for level in levels:
        offset, how = placement(outlines.source, level, outlines.radius)
        offsets.append(offset)
        if how:
            notes.append(f"{display_name(level.node)} stands apart: compared by {how}")
    result = compare_chain(outlines, levels, offsets, limit, longest, started)
    if notes:
        result["note"] = "; ".join(notes)
    return result


def compare_chain(
    outlines: Outlines,
    levels: list[Geometry],
    offsets: list[np.ndarray],
    limit: float,
    longest: int,
    started: float,
) -> dict[str, Any]:
    """The report of `bmaya lod` on levels already read: a row per level, issues, the sheet."""
    source = outlines.source
    views = outlines.views
    columns = min(COLUMNS, len(views))
    tile = longest // columns
    shifts: list[dict[str, int]] = [{} for _ in levels]
    lost = [0.0] * len(levels)
    added = [0.0] * len(levels)
    tiles: list[list[np.ndarray]] = [[] for _ in levels]
    for index, level in enumerate(levels):
        for position, view_name in enumerate(views):
            if time.perf_counter() - started > CHECK_SECONDS:
                raise BridgeError(
                    f"The check stopped after {CHECK_SECONDS:g} seconds, at "
                    f"{display_name(level.node)} from {view_name}.",
                    hint="Pass fewer --views, like --views front,right,top.",
                )
            whole = outlines.masks[position]
            mask = outlines.mask(level, offsets[index], position)
            shifts[index][view_name] = outlines.shift(mask, position)
            lost[index] += (whole & ~mask).sum() / outlines.areas[position]
            added[index] += (mask & ~whole).sum() / outlines.areas[position]
            codes = _silhouette.shrunk(_silhouette.overlay(whole, mask), tile)
            tiles[index].append(_silhouette.rgb(codes))

    count = len(views)
    area = sum(outlines.areas) / count
    per_cm = unit_per_cm()
    found: list[lodcheck.Level] = []
    rows: list[dict[str, Any]] = []
    for index, level in enumerate(levels):
        name = display_name(level.node)
        worst = max(views, key=lambda view_name: shifts[index][view_name])
        switch = lodcheck.switch_size(shifts[index][worst], REFERENCE, limit)
        summary = lodcheck.Level(
            name,
            level.tris,
            switch,
            lost[index] / count,
            added[index] / count,
            worst,
            area,
            level.materials,
        )
        found.append(summary)
        gap = surface_gap(source, level, offsets[index]) * per_cm
        row: dict[str, Any] = {
            "name": name,
            "tris": level.tris,
            "share": rnd(level.tris / float(source.tris), 3),
            "verts": level.verts,
            "materials": level.materials,
            "switch_px": switch,
            "screen": rnd(switch / float(lodcheck.SCREEN), 3),
            "worst": worst,
            "shift": shifts[index],
            "lost": rnd(summary.lost, 4),
            "added": rnd(summary.added, 4),
            "surface": {
                "p95": rnd(float(np.percentile(gap, 95)), 4),
                "max": rnd(float(gap.max()), 4),
            },
            "px_per_tri": rnd(lodcheck.facing_density(summary, REFERENCE), 1),
        }
        if level.bones:
            row["bones"] = level.bones
        rows.append(row)

    images = []
    for index, level in enumerate(levels):
        tag = lodcheck.level_tag(display_name(level.node))
        for position, view_name in enumerate(views):
            text = f"{tag} {view_name} {shifts[index][view_name]}px"
            image = _images.under_label(to_qimage(tiles[index][position]))
            if view_name == rows[index]["worst"]:
                frame(image)
            images.append((text, image))
    high = images[0][1].height()
    while len(images) % columns:
        images.append(("", to_qimage(_silhouette.rgb(np.zeros((high, tile), np.uint8)))))
    source_name = display_name(source.node)
    colors = _silhouette.COLORS
    legend = [
        {"name": "same", "color": hex_color(colors[_silhouette.BOTH])},
        {"name": f"lost: only {source_name}", "color": hex_color(colors[_silhouette.LOST])},
        {"name": "added: only the level", "color": hex_color(colors[_silhouette.ADDED])},
        {"name": f"px: outline off at {REFERENCE} px; red frame: worst", "color": ""},
    ]
    footer = _images.legend_strip(legend, columns * tile, tile)
    path = _images.new_image_path("lod")
    width, height = _images.compose_sheet(images, columns, (tile, high), path, footer)

    source_row: dict[str, Any] = {
        "name": source_name,
        "tris": source.tris,
        "verts": source.verts,
        "materials": source.materials,
        "size": rnd(2.0 * outlines.radius * per_cm, 4),
    }
    if source.bones:
        source_row["bones"] = source.bones
    return {
        "path": path,
        "width": width,
        "height": height,
        "source": source_row,
        "levels": rows,
        "unit": cmds.currentUnit(query=True, linear=True),
        "reference": REFERENCE,
        "limit": rnd(limit, 2),
        "views": views,
        "issues": lodcheck.chain_issues(source_name, source.tris, found, REFERENCE),
        "seconds": rnd(time.perf_counter() - started, 1),
    }


def issue_kind(issue: str) -> str:
    """An audit issue without its counts, to tell the source's own issues in a level."""
    return re.sub(r"\d+", "#", issue)


def new_issues(node: str, inherited: set[str]) -> list[str]:
    """What the audit finds in a level that it does not find in the source."""
    found = audit_one(meshes_under(node)[0])["issues"]
    return [issue for issue in found if issue_kind(issue) not in inherited]


def level_places(source: str, names: list[str]) -> list[str]:
    """The nodes beside the source that hold the new levels' names: --replace deletes these.
    A name the source's own path or a node outside the DAG holds is refused, since the level
    could not take it; the same name in another hierarchy is left alone."""
    holders = set(source.split("|"))
    parent = source.rsplit("|", 1)[0]
    taken = []
    for name in names:
        if name in holders:
            raise BridgeError(
                f"{name} holds the source, so it cannot be made anew.",
                hint="Rename it, or name the source after it: bmaya lod LEVEL --make.",
            )
        for path in cmds.ls(name, long=True) or []:
            if not path.startswith("|"):
                raise BridgeError(
                    f"{name} is the name of a {cmds.nodeType(path)} node; a level cannot take it.",
                    hint="Rename that node, or the source: the levels are named after it.",
                )
        if cmds.objExists(f"{parent}|{name}"):
            taken.append(f"{parent}|{name}")
    return taken


def one_mesh(node: str) -> str:
    """The one mesh shape of a source levels are made of."""
    meshes = meshes_under(node)
    if len(meshes) != 1 or transform_of(meshes[0]) != node:
        name = display_name(node)
        raise BridgeError(
            f"{name} holds {len(meshes)} meshes under it; levels are made of one mesh.",
            hint=f"Make the levels of each mesh, or combine them first: bmaya exec "
            f"\"cmds.polyUnite('{name}', name='{name}_merged', constructionHistory=False)\".",
        )
    return meshes[0]


def uuid_of(node: str) -> str:
    return cmds.ls(node, uuid=True)[0]


def path_of(uuid: str) -> str:
    found = cmds.ls(uuid, long=True)
    return found[0] if found else ""


def working_copy(source: str, shape: str, cluster: str, nodes: list[str]) -> tuple[str, int]:
    """A plain copy of the mesh beside it: no history, deformers or other children, at the
    shape it was bound in when skinned, with non-manifold vertices split (Maya does not
    reduce a mesh that has them). Returns the copy and how many vertices were split."""
    stem = short_name(source).rsplit(":", 1)[-1]
    copy = cmds.ls(cmds.duplicate(source, name=f"{stem}_lodwork")[0], long=True)[0]
    nodes.append(uuid_of(copy))
    for child in cmds.listRelatives(copy, children=True, fullPath=True) or []:
        if cmds.objectType(child) != "mesh" or cmds.getAttr(child + ".intermediateObject"):
            cmds.delete(child)
    copy_shape = meshes_under(copy)[0]
    if cluster:
        fn = _skin.skin_fn(cluster)
        bound = fn.inputShapeAtIndex(fn.indexForOutputShape(dag_path(shape).node()))
        om.MFnMesh(dag_path(copy_shape)).setPoints(om.MFnMesh(bound).getPoints())
    bowties = cmds.polyInfo(copy_shape, nonManifoldVertices=True) or []
    numbers = sorted({int(item.rsplit("[", 1)[1].rstrip("]")) for item in bowties})
    if numbers:
        cmds.polySplitVertex(
            [f"{copy_shape}.vtx[{number}]" for number in numbers], constructionHistory=False
        )
    return copy, len(numbers)


class Rung(NamedTuple):
    """A reduced copy, how far its outline strays, and what Reduce kept making it."""

    node: str
    shift: int
    kept: str


def drop(node: str, nodes: list[str]) -> None:
    nodes.remove(uuid_of(node))
    cmds.delete(node)


def reduced(work: str, share: float, keep: dict[str, bool], nodes: list[str]) -> str:
    """A copy of the working mesh with `share` of its triangles; material borders stay."""
    copy = cmds.ls(cmds.duplicate(work)[0], long=True)[0]
    nodes.append(uuid_of(copy))
    try:
        cmds.polyReduce(
            meshes_under(copy)[0],
            version=1,
            termination=REDUCE_BY_PERCENT,
            percentage=100.0 * (1.0 - share),
            keepFaceGroupBorder=True,
            replaceOriginal=True,
            constructionHistory=False,
            **keep,
        )
    except RuntimeError as exc:
        reason = str(exc).strip().splitlines()[0]
        raise BridgeError(
            f"Maya could not reduce the mesh: {reason}",
            hint="`bmaya audit NAME` lists what is wrong with it and `bmaya cleanup NAME` fixes "
            "most of that; then make the levels again.",
        ) from exc
    return copy


def best_reduced(
    work: str,
    share: float,
    outlines: Outlines,
    inherited: set[str],
    nodes: list[str],
    cap: int = CAP,
) -> Rung:
    """Of the copies with `share` of the triangles, one per way of keeping in KEEPS, the one
    whose outline lies closest to the source's among those the audit finds nothing new in
    (dropping UV seams can fold UVs); the closest when none is clean, the first on a tie."""
    tried = []
    for kept, keep in KEEPS:
        node = reduced(work, share, keep, nodes)
        tried.append(Rung(node, outlines.worst_shift(read_geometry(node), cap), kept))
    tried.sort(key=lambda rung: rung.shift)
    best = next((rung for rung in tried if not new_issues(rung.node, inherited)), tried[0])
    for rung in tried:
        if rung is not best:
            drop(rung.node, nodes)
    return best


def by_share(
    work: str,
    budget: lodcheck.Budget,
    outlines: Outlines,
    inherited: set[str],
    nodes: list[str],
) -> tuple[list[tuple[int, Rung]], list[dict[str, Any]]]:
    tris = outlines.source.tris
    made = []
    skipped = []
    for index, value in enumerate(budget.values):
        share = value / 100.0 if budget.kind == "percent" else value / float(tris)
        if share >= 1.0:
            reason = f"the source has only {tris} triangles"
            skipped.append({"asked": budget.label(index), "reason": reason})
            continue
        made.append((index, best_reduced(work, share, outlines, inherited, nodes)))
    return made, skipped


def by_screen(
    work: str,
    outlines: Outlines,
    budget: lodcheck.Budget,
    bounds: list[float],
    inherited: set[str],
    nodes: list[str],
) -> tuple[list[tuple[int, Rung]], list[dict[str, Any]]]:
    """Copies with fewer and fewer triangles, measured until even the farthest level's bound
    is passed; each level takes the fewest triangles that still hold its size."""
    loosest = max(bounds)
    cap = int(loosest) + 1
    rungs: list[Rung] = []
    for share in lodcheck.ladder_shares(outlines.source.tris):
        rungs.append(best_reduced(work, share, outlines, inherited, nodes, cap))
        if max(rung.shift for rung in rungs) > loosest:
            break
    made: list[tuple[int, Rung]] = []
    skipped = []
    picks = lodcheck.pick_from_ladder([rung.shift for rung in rungs], bounds)
    for index, pick in enumerate(picks):
        asked = budget.label(index)
        if pick is None:
            reason = (
                f"no copy under {lodcheck.LADDER_START:.0%} of the triangles holds from that "
                "size: raise --limit or ask for a smaller screen"
            )
            skipped.append({"asked": asked, "reason": reason})
        elif made and made[-1][1] == rungs[pick]:
            skipped.append({"asked": asked, "reason": "it would be the level before it again"})
        else:
            made.append((index, rungs[pick]))
    kept = {rung.node for _, rung in made}
    for rung in rungs:
        if rung.node not in kept:
            drop(rung.node, nodes)
    return made, skipped


def make_lods(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    named = resolve(text_param(params, "name"))
    source_node = chain_source(named)
    limit, views, longest = check_settings(params)
    try:
        budget = lodcheck.parse_budget(
            text_param(params, "percent"), text_param(params, "tris"), text_param(params, "screens")
        )
        bones = lodcheck.parse_bones(text_param(params, "bones"), len(budget.values))
    except ValueError as exc:
        raise BridgeError(str(exc), hint=lodcheck.BUDGET_HINT) from exc
    bounds = [lodcheck.allowed_shift(screen, REFERENCE, limit) for screen in budget.values]
    if budget.kind == "screen" and bounds[0] < lodcheck.FINEST_SHIFT:
        largest = REFERENCE * limit / (lodcheck.FINEST_SHIFT * lodcheck.SCREEN)
        raise BridgeError(
            f"--screens {budget.values[0]:g} asks for the outline within {bounds[0]:.1f} px at "
            f"{REFERENCE} px, finer than the check measures.",
            hint=f"With --limit {limit:g} the largest screen is {largest:.2f}; --limit 2 allows "
            "twice that.",
        )
    shape = one_mesh(source_node)
    source_name = display_name(source_node)
    clusters = _skin.clusters_of(shape)
    cluster = clusters[0] if clusters else ""
    if cluster:
        moved = _skin.bind_pose(cluster)
        if moved:
            raise BridgeError(
                f"The skeleton of {source_name} is not at its bind pose ({len(moved)} joints "
                f"moved: {', '.join(moved[:5])}), so the levels would be bound in another pose.",
                hint=f"Put it back first: bmaya bones {source_name} --bind, or go to a frame where "
                "it stands in it.",
            )
    names = lodcheck.level_names(short_name(source_node), len(budget.values))
    taken = level_places(source_node, names)
    if taken and not bool_param(params, "replace"):
        listed = ", ".join(display_name(path) for path in taken)
        raise BridgeError(
            f"{listed} already exist.",
            hint=f"--replace makes them anew and leaves the other levels; bmaya lod {source_name} "
            "checks them as they are.",
        )

    outlines = Outlines(read_geometry(source_node), views)
    inherited = {issue_kind(issue) for issue in audit_one(shape)["issues"]}
    most = bones or [most_influences(shape) or _skin.BUDGET] * len(budget.values)
    selection = cmds.ls(selection=True, long=True) or []
    nodes: list[str] = []
    work = ""
    try:
        work, split = working_copy(source_node, shape, cluster, nodes)
        if budget.kind == "screen":
            made, skipped = by_screen(work, outlines, budget, bounds, inherited, nodes)
        else:
            made, skipped = by_share(work, budget, outlines, inherited, nodes)
        kept: list[tuple[int, str, str]] = []
        before = outlines.source.tris
        for index, rung in made:
            tris = int(cmds.polyEvaluate(rung.node, triangle=True))
            if tris >= before:
                reason = f"Maya kept {tris} triangles, no fewer than the level before"
                skipped.append({"asked": budget.label(index), "reason": reason})
                drop(rung.node, nodes)
                continue
            kept.append((index, uuid_of(rung.node), rung.kept))
            before = tris
        if not kept:
            reasons = "; ".join(f"{entry['asked']}: {entry['reason']}" for entry in skipped)
            raise BridgeError(
                f"No level of {source_name} was made ({reasons}).",
                hint="Ask for fewer triangles: --percent 50,25 or --tris below the source's "
                f"{outlines.source.tris}.",
            )
        replaced = [display_name(path) for path in taken if cmds.objExists(path)]
        if taken:
            cmds.delete([path for path in taken if cmds.objExists(path)])
        levels = []
        for number, (index, uuid, _) in enumerate(kept):
            path = path_of(cmds.rename(path_of(uuid), names[number]))
            if cluster:
                skin.edit_skin({"name": path, "copy_from": source_node, "max": most[index]})
            levels.append(path)
    except Exception:
        leftover = [path for path in map(path_of, nodes) if path]
        if leftover:
            cmds.delete(leftover)
        raise
    finally:
        if work and cmds.objExists(work):
            cmds.delete(work)
        select_only([node for node in selection if cmds.objExists(node)])

    geometry = [read_geometry(path) for path in levels]
    zero = [np.zeros(3) for _ in levels]
    try:
        result = compare_chain(outlines, geometry, zero, limit, longest, time.perf_counter())
    except BridgeError as exc:
        raise BridgeError(
            f"The levels are made, but {exc.message[0].lower()}{exc.message[1:]}",
            hint=f"bmaya lod {source_name} --views front,right,top checks them on fewer sides; "
            "bmaya undo takes them back.",
        ) from exc
    result["seconds"] = rnd(time.perf_counter() - started, 1)
    for row, path, (index, _, held) in zip(result["levels"], levels, kept, strict=False):
        row["asked"] = budget.label(index)
        row["kept"] = held
        new = new_issues(path, inherited)
        if new:
            row["audit"] = new
    if skipped:
        result["skipped"] = skipped
    if replaced:
        result["replaced"] = replaced
    notes = []
    if source_node != named:
        notes.append(f"{display_name(named)} holds its levels: {source_name} is the source")
    if split:
        notes.append(
            f"{split} non-manifold vertices of {source_name} are split in the levels: Maya does "
            "not reduce a mesh with them"
        )
    if cmds.ls(cmds.listHistory(shape) or [], type="blendShape"):
        notes.append(
            f"the blend shapes of {source_name} are not on the levels: bmaya transfer "
            f"{source_name} LEVEL carries them"
        )
    if notes:
        result["note"] = "; ".join(notes)
    result["next"] = (
        f"The levels stand in place over {source_name}. Switch each in the engine at its "
        f"`screen` share; `bmaya lod {source_name}` checks them again after a change, "
        "`bmaya undo` takes them all back."
    )
    return result
