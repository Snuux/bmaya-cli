from __future__ import annotations

import json
import os
from typing import Any

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import skinweights, undoable
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _dress, _keep, _shapenodes, _stray
from bmaya_bridge.handlers._common import (
    bool_param,
    cm_per_unit,
    display_name,
    int_param,
    listing,
    number_text,
    resolve,
    rnd,
    select_only,
    short_name,
    text_param,
    written,
)
from bmaya_bridge.handlers._skin import (
    AXES,
    BUDGET,
    METHODS,
    Mirror,
    bind_pose,
    clusters_of,
    dag_path,
    influence_names,
    new_bind_pose,
    new_cluster,
    parse_mirror,
    read_skin,
    run_undoable,
    skin_fn,
    skin_issues,
    vertex_count,
    write_undoable,
)
from bmaya_bridge.handlers.mesh import meshes_under, single_mesh, transform_of
from bmaya_bridge.skinmemory import Step
from bmaya_bridge.skinweights import Row

MOST_BUDGET = 32
INFLUENCES_SHOWN = 30
VERTS_SHOWN = 200
NAMES_SHOWN = 10
MESHES_SHOWN = 50
PLANE_SHARE = 1e-4
SEARCH_SHARE = 0.05
NORMALIZE = {0: "none", 1: "interactive", 2: "post"}


def mesh_report(shape: str, budget: int, limit: int, verts_spec: str) -> tuple[dict[str, Any], str]:
    """What `bmaya skin` says about one mesh, and what to do next."""
    entry: dict[str, Any] = {"name": display_name(transform_of(shape))}
    clusters = clusters_of(shape)
    if not clusters:
        entry["skin"] = None
        entry["verts"] = vertex_count(shape)
        return entry, ""
    skin = read_skin(clusters[0], shape)
    found = skinweights.survey(skin.rows, skin.names, budget)
    moved = bind_pose(skin.cluster)
    entry.update(
        {
            "skin": skin.cluster,
            "verts": len(skin.rows),
            "influences": {
                **listing(found.influences, limit),
                "with_weight": len(found.influences) - len(found.unused),
            },
            "most_per_vertex": found.most,
            "max_influences": cmds.getAttr(skin.cluster + ".maxInfluences"),
            "method": METHODS.get(cmds.getAttr(skin.cluster + ".skinningMethod"), "other"),
            "normalize": NORMALIZE.get(cmds.getAttr(skin.cluster + ".normalizeWeights"), "other"),
            "bind_pose": {"at": not moved, "moved": listing(moved, NAMES_SHOWN)},
        }
    )
    if found.unused:
        entry["unused"] = listing(found.unused, NAMES_SHOWN)
    entry.update(_keep.report(skin.cluster, shape))
    shapes = _shapenodes.report(shape, skin.names, _keep.dense(skin.rows, skin.names))
    if shapes:
        entry["shapes"] = listing(shapes, NAMES_SHOWN)
    entry["issues"] = skin_issues(skin.cluster, shape, found, budget)
    stray = _stray.report(skin.cluster, shape)
    if stray:
        entry["issues"].append(stray.issue)
        entry["stray"] = stray.rows
    picked = skinweights.samples(found)
    if picked:
        entry["sample"] = picked
    if verts_spec:
        ids = skinweights.vertex_ids(verts_spec, len(skin.rows))
        rows = [
            {"vertex": vertex, "weights": skinweights.rounded_row(skin.rows[vertex], 4)}
            for vertex in ids
        ]
        entry["rows"] = listing(rows, VERTS_SHOWN)
    return entry, stray.next if stray else ""


def report_meshes(names: str) -> tuple[list[str], str]:
    if names:
        shapes = []
        for name in [name.strip() for name in names.split(",") if name.strip()]:
            for shape in meshes_under(resolve(name)):
                if shape not in shapes:
                    shapes.append(shape)
        if not shapes:
            raise BridgeError(
                "No meshes found under the given names.",
                hint="Pass mesh or group names; `bmaya scene --type mesh` lists them.",
            )
        return shapes, "names"
    selected = cmds.ls(selection=True, objectsOnly=True, long=True) or []
    shapes = []
    for node in selected:
        for shape in meshes_under(node):
            if shape not in shapes and clusters_of(shape):
                shapes.append(shape)
    if shapes:
        return shapes, "selection"
    skinned = []
    for cluster in cmds.ls(type="skinCluster") or []:
        for item in cmds.skinCluster(cluster, query=True, geometry=True) or []:
            for shape in cmds.ls(item, long=True, type="mesh") or []:
                if shape not in skinned:
                    skinned.append(shape)
    if not skinned:
        raise BridgeError(
            "No skinned meshes in the scene.",
            hint="Bind a body to its skeleton: bmaya skin MESH --bind ROOT. Clothes take the "
            "weights of the body under them: bmaya skin CLOTHES --copy-from BODY.",
        )
    return skinned, "scene"


def get_skin_info(params: dict[str, Any]) -> dict[str, Any]:
    budget = int_param(params, "max", BUDGET, 1, MOST_BUDGET)
    limit = int_param(params, "limit", INFLUENCES_SHOWN, 1, 1000)
    verts_spec = text_param(params, "verts")
    shapes, source = report_meshes(text_param(params, "names"))
    if verts_spec and len(shapes) > 1:
        raise BridgeError(
            f"--verts reads one mesh; {len(shapes)} were given.",
            hint="Name one mesh: bmaya skin MESH --verts 0:20.",
        )
    told = [mesh_report(shape, budget, limit, verts_spec) for shape in shapes[:MESHES_SHOWN]]
    result = {
        "source": source,
        "max": budget,
        "meshes": [entry for entry, _ in told],
        "shown": len(told),
        "total": len(shapes),
    }
    steps = [step for _, step in told if step]
    if steps:
        result["next"] = "; ".join(steps)
    return result


def skinned_mesh(name: str) -> tuple[str, str]:
    shape = single_mesh(name)
    clusters = clusters_of(shape)
    if not clusters:
        raise BridgeError(
            f"'{name}' has no skin.",
            hint=f"Bind it to its skeleton: bmaya skin {name} --bind ROOT, or give it the "
            f"weights of the body under it: bmaya skin {name} --copy-from BODY.",
        )
    if len(clusters) > 1:
        raise BridgeError(
            f"'{name}' has {len(clusters)} skin clusters: {', '.join(clusters)}.",
            hint="Game engines take one skin per mesh. Keep one and delete the others with "
            "`bmaya exec`.",
        )
    return shape, clusters[0]


def save_skin_weights(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    path = text_param(params, "path")
    if not path:
        raise BridgeError("No file to save to.", hint=f"bmaya skin {name} --save weights.json")
    shape, cluster = skinned_mesh(name)
    skin = read_skin(cluster, shape)
    data = {
        "mesh": display_name(transform_of(shape)),
        "skin": cluster,
        "verts": len(skin.rows),
        "joints": skin.names,
        "max_influences": cmds.getAttr(cluster + ".maxInfluences"),
        "weights": [skinweights.rounded_row(row) for row in skin.rows],
    }
    with written(path) as handle:
        json.dump(data, handle, separators=(",", ":"))
    found = skinweights.survey(skin.rows, skin.names, BUDGET)
    return {
        "path": path,
        "size": os.path.getsize(path),
        "mesh": data["mesh"],
        "skin": cluster,
        "verts": len(skin.rows),
        "joints": len(skin.names),
        "most_per_vertex": found.most,
    }


def reflected(point: om.MPoint, mirror: Mirror | None) -> om.MPoint:
    if mirror is None:
        return point
    out = om.MPoint(point)
    out[mirror.axis] = 2.0 * mirror.at - point[mirror.axis]
    return out


def bind_points(cluster: str, shape: str) -> list[om.MPoint]:
    """World points of the mesh as it was bound, whatever pose the skeleton is in now."""
    fn = skin_fn(cluster)
    path = dag_path(shape)
    geometry = fn.inputShapeAtIndex(fn.indexForOutputShape(path.node()))
    world = path.inclusiveMatrix()
    return [point * world for point in om.MFnMesh(geometry).getPoints()]


def box_of(points: list[om.MPoint]) -> om.MBoundingBox:
    box = om.MBoundingBox()
    for point in points:
        box.expand(point)
    return box


class Sampler:
    """Weights anywhere on a skinned mesh's bind-pose surface, blended across a triangle."""

    def __init__(self, cluster: str, shape: str) -> None:
        fn = skin_fn(cluster)
        path = dag_path(shape)
        geometry = fn.inputShapeAtIndex(fn.indexForOutputShape(path.node()))
        self.mesh = om.MFnMesh(geometry)
        self.rows = read_skin(cluster, shape).rows
        world = path.inclusiveMatrix()
        self.local = path.inclusiveMatrixInverse()
        self.intersector = om.MMeshIntersector()
        self.intersector.create(geometry, world)
        self.box = box_of([point * world for point in self.mesh.getPoints()])
        size = max(self.box.width, self.box.height, self.box.depth)
        self.radius = max(1e-6, SEARCH_SHARE * size)
        self.far = 0

    def weights_at(self, point: om.MPoint) -> Row:
        hit = self.intersector.getClosestPoint(point, self.radius)
        if hit is None:
            # The bounded search now and then misses a point that lies on the surface.
            hit = self.intersector.getClosestPoint(point, 1e30)
            gap = (om.MPoint(hit.point) - point * self.local).length()
            if gap > self.radius:
                self.far += 1
        first, second, third = self.mesh.getPolygonTriangleVertices(hit.face, hit.triangle)
        along, across = hit.barycentricCoords
        return skinweights.blend(
            [
                (self.rows[first], along),
                (self.rows[second], across),
                (self.rows[third], 1.0 - along - across),
            ]
        )


def as_array(points: list[om.MPoint]) -> np.ndarray:
    return np.array([[point.x, point.y, point.z] for point in points])


def joint_paths(names: list[str], cluster: str) -> list[str]:
    """Full paths of the influences the weights name: the cluster's own, else joints by name."""
    own = {}
    if cluster:
        for path in skin_fn(cluster).influenceObjects():
            own[path.partialPathName()] = path.fullPathName()
    missing = []
    found = []
    for name in names:
        if name in own:
            found.append(own[name])
            continue
        matches = cmds.ls(name, long=True, type="joint") or []
        if len(matches) == 1:
            found.append(matches[0])
        elif not matches:
            missing.append(name)
        else:
            raise BridgeError(
                f"Joint '{name}' matches {len(matches)} joints.",
                hint="Name it with a parent or namespace in the weights, or map it with "
                f"--rename {name}=PATH: " + ", ".join(matches[:3]),
            )
    if missing:
        shown = ", ".join(missing[:NAMES_SHOWN])
        more = f" and {len(missing) - NAMES_SHOWN} more" if len(missing) > NAMES_SHOWN else ""
        raise BridgeError(
            f"{len(missing)} joints in the weights are not in the scene: {shown}{more}.",
            hint='Map the names with --rename: "{}_r" adds a suffix, "rig:{}" a namespace, '
            "arm=forearm_r one name. `bmaya scene --type joint` lists the joints.",
        )
    return found


def read_file(path: str) -> object:
    if not path or not os.path.isfile(path):
        raise BridgeError(
            f"No weights file at {path}.",
            hint="`bmaya skin MESH --save FILE` writes one; any JSON list of "
            '{"joint": weight} objects per vertex works.',
        )
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except ValueError as exc:
        raise BridgeError(f"{path} is not valid JSON: {exc}.", hint=skinweights.FILE_HINT) from None


def needed_names(rows: list[Row], touched: list[int]) -> list[str]:
    names: dict[str, None] = {}
    for vertex in touched:
        names.update(dict.fromkeys(rows[vertex]))
    return list(names)


def edit_skin(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    load = text_param(params, "load")
    copy_from = text_param(params, "copy_from")
    mirror = parse_mirror(text_param(params, "mirror"))
    plane_at = mirror.at if mirror is not None else 0.0
    if mirror is not None:
        mirror = mirror._replace(at=mirror.at * cm_per_unit())
    rename = skinweights.renamer(text_param(params, "rename"))
    prune = number_text(params, "prune")
    normalize = bool_param(params, "normalize")
    most = int_param(params, "max", 0, 1, MOST_BUDGET) or None
    if load and copy_from:
        raise BridgeError(
            "--load and --copy-from do not go together.",
            hint="Take the weights from a file or from another mesh, one of them.",
        )
    if load and mirror:
        raise BridgeError(
            "--mirror does not go with --load.",
            hint="Load the file first, then mirror in a second call: "
            f"bmaya skin {name or 'MESH'} --mirror +x.",
        )
    if not (load or copy_from or mirror or prune is not None or normalize or most):
        raise BridgeError(
            "Nothing to change.",
            hint=f"bmaya skin {name or 'MESH'} reports the skin; to change it pass --load, "
            "--copy-from, --mirror, --prune, --normalize or --max.",
        )
    if prune is not None and not 0 < prune < 1:
        raise BridgeError(
            f"--prune {rnd(prune)} is not between 0 and 1.",
            hint="It is the smallest weight to keep, like --prune 0.01.",
        )

    shape = single_mesh(name)
    clusters = clusters_of(shape)
    if len(clusters) > 1:
        skinned_mesh(name)
    if not clusters and not (load or copy_from):
        skinned_mesh(name)
    cluster = clusters[0] if clusters else ""
    verts = vertex_count(shape)
    before = read_skin(cluster, shape).rows if cluster else [{} for _ in range(verts)]
    kept = _keep.read(cluster, shape) if cluster else None
    hand = None
    after = list(before)
    touched: list[int] = list(range(verts))
    result: dict[str, Any] = {"name": display_name(transform_of(shape))}

    if load:
        picked = skinweights.read_rows(read_file(load), verts)
        for vertex, row in picked.items():
            after[vertex] = skinweights.renamed_row(row, rename)
        touched = sorted(picked)
        result["source"] = {"file": load, "verts": len(picked)}
    elif copy_from:
        source_shape, source_cluster = skinned_mesh(copy_from)
        if source_shape == shape:
            raise BridgeError(
                "A mesh cannot copy weights from itself.",
                hint=f"To mirror one mesh's weights: bmaya skin {name} --mirror +x.",
            )
        if cluster:
            points = bind_points(cluster, shape)
        else:
            moved = bind_pose(source_cluster)
            if moved:
                raise BridgeError(
                    f"The skeleton of '{copy_from}' is not at its bind pose "
                    f"({len(moved)} joints moved: {', '.join(moved[:5])}), so '{name}' would "
                    "be bound in a different pose.",
                    hint=f"Put the skeleton back at its bind pose first: bmaya bones {copy_from} "
                    "--bind, or go to a frame where it stands in it.",
                )
            # Copies: the points of a dropped MPointArray dangle.
            current = om.MFnMesh(dag_path(shape)).getPoints(om.MSpace.kWorld)
            points = [om.MPoint(point) for point in current]
        queries = [reflected(point, mirror) for point in points]
        dressed = None
        if bool_param(params, "same_surface"):
            sampler = Sampler(source_cluster, source_shape)
            taken = [sampler.weights_at(point) for point in queries]
        else:
            spots = as_array(queries)
            body = as_array(bind_points(source_cluster, source_shape))
            if not _dress.overlaps(spots, body, SEARCH_SHARE):
                raise _dress.not_over(name, mirror is not None)
            source = (source_shape, source_cluster)
            hard = text_param(params, "hard")
            taken, dressed = _dress.copied_weights(
                shape, spots, mirror is not None, source, body, hard, most
            )
        after = []
        for row in taken:
            row = skinweights.renamed_row(row, rename)
            after.append(skinweights.renamed_row(row, skinweights.other_side) if mirror else row)
        if dressed:
            result.update(_dress.told(dressed, as_array(points), after))
        result["source"] = {"mesh": display_name(transform_of(source_shape))}
    elif mirror:
        if not mirror.sign:
            raise BridgeError(
                "Say which half the weights come from.",
                hint=f"bmaya skin {name} --mirror +x copies the +x half onto the -x half; "
                "-x the other way.",
            )
        points = bind_points(cluster, shape)
        box = box_of(points)
        size = max(box.width, box.height, box.depth)
        tolerance = max(1e-9, PLANE_SHARE * size)
        touched = [
            vertex
            for vertex, point in enumerate(points)
            if mirror.sign * (point[mirror.axis] - mirror.at) < -tolerance
        ]
        if not touched:
            raise BridgeError(
                f"No vertices on the {'-' if mirror.sign > 0 else '+'}{AXES[mirror.axis]} side "
                f"of the plane {AXES[mirror.axis]}={rnd(plane_at)}.",
                hint="The plane goes through 0 by default; --mirror +x=12.5 moves it.",
            )
        sampler = Sampler(cluster, shape)
        asked = [reflected(points[vertex], mirror) for vertex in touched]
        hand = _keep.mirrored_hand(kept, np.array([*points, *asked])[:, :3], touched)
        for vertex, spot in zip(touched, asked, strict=True):
            row = sampler.weights_at(spot)
            after[vertex] = skinweights.renamed_row(row, skinweights.other_side)
        result["source"] = {"half": ("+" if mirror.sign > 0 else "-") + AXES[mirror.axis]}
        if sampler.far:
            result["far"] = sampler.far
    if mirror:
        used = needed_names(after, touched)
        unpaired = [joint for joint in used if skinweights.other_side(joint) == joint]
        result["mirror"] = {
            "axis": AXES[mirror.axis],
            "at": rnd(plane_at),
            "paired": len(used) - len(unpaired),
            "unpaired": listing(unpaired, NAMES_SHOWN),
        }

    wanted = needed_names(after, touched)
    paths = joint_paths(wanted, cluster)
    selection = cmds.ls(selection=True, long=True) or []
    if not cluster:
        if not wanted:
            raise BridgeError(
                "The weights name no joints.",
                hint="Every vertex needs at least one weight. To make weights from the "
                f"skeleton: bmaya skin {name} --bind ROOT.",
            )
        cluster = new_cluster(paths, transform_of(shape), most or BUDGET)
        result["bound"] = cluster
    else:
        have = {cmds.ls(joint, long=True)[0] for joint in influence_names(cluster)}
        extra = [path for path in paths if path not in have]
        if extra:
            cmds.skinCluster(cluster, edit=True, addInfluence=extra, weight=0.0, lockWeights=False)
            result["added"] = listing([short_name(path) for path in extra], NAMES_SHOWN)
    select_only([node for node in selection if cmds.objExists(node)])

    finished = skinweights.finish(before, after, touched, prune, most)
    write_undoable(cluster, shape, before, finished.rows)
    step = Step.of("edit_skin", params)
    given = bool(load or copy_from or mirror)
    by_hand = _keep.edited(kept, cluster, shape, finished.rows, touched, given, step, hand)
    names = influence_names(cluster)
    found = skinweights.survey(finished.rows, names, most or BUDGET)
    result["skin"] = cluster
    result["changed"] = finished.changed
    for key, count in (
        ("pruned", finished.pruned),
        ("capped", finished.capped),
        ("normalized", finished.normalized),
    ):
        if count:
            result[key] = count
    result["after"] = {"influences": len(names), "most_per_vertex": found.most}
    if by_hand:
        result["by_hand"] = by_hand
    result["issues"] = skin_issues(cluster, shape, found, most or BUDGET)
    top = found.influences[0]["name"] if found.influences else "JOINT"
    result["next"] = (
        f"`bmaya views {name} --style weights --joint {top}` shows the weights, "
        "`bmaya undo` takes this edit back"
    )
    if copy_from and mirror is None:
        result["next"] += (
            f"; for clothes `bmaya skin {name} --bend --over {copy_from}` names where the body "
            "comes through them in the extreme poses"
        )
        if _shapenodes.shapes_to_carry(source_shape, shape):
            result["next"] += (
                f", `bmaya transfer {copy_from} {name} --follow` gives them its shapes"
            )
    return result


def mesh_points(node: om.MObject | om.MDagPath) -> list[om.MPoint]:
    # Copies: the points of a dropped MPointArray dangle.
    return [om.MPoint(point) for point in om.MFnMesh(node).getPoints()]


def skin_input_points(cluster: str, shape: str) -> list[om.MPoint]:
    """The points the skin cluster receives, after any deformer in front of it."""
    fn = skin_fn(cluster)
    index = fn.indexForOutputShape(dag_path(shape).node())
    plug = om.MFnDependencyNode(fn.object()).findPlug("input", False)
    data = plug.elementByLogicalIndex(index).child(0).asMObject()
    return mesh_points(data)


def bind_shape_node(cluster: str, shape: str) -> str:
    fn = skin_fn(cluster)
    geometry = fn.inputShapeAtIndex(fn.indexForOutputShape(dag_path(shape).node()))
    if not geometry.hasFn(om.MFn.kMesh) or not geometry.hasFn(om.MFn.kDagNode):
        raise BridgeError(
            f"The skin '{cluster}' does not start from a mesh shape.",
            hint="Rebind it in Maya, or bind a fresh copy with bmaya skin COPY --copy-from MESH.",
        )
    node = om.MFnDagNode(geometry).fullPathName()
    if cmds.listConnections(node + ".inMesh", source=True, destination=False):
        raise BridgeError(
            f"'{display_name(node)}', the shape the skin starts from, has construction history.",
            hint="Delete the history under the skin first: bmaya exec "
            f"\"cmds.bakePartialHistory('{display_name(transform_of(shape))}', "
            'prePostDeformers=True)".',
        )
    return node


def set_points(node: str, points: list[om.MPoint]) -> None:
    om.MFnMesh(dag_path(node)).setPoints(om.MPointArray(points))


def rebind_one(shape: str, cluster: str, origin: str, keep_shape: bool) -> dict[str, Any]:
    fn = skin_fn(cluster)
    influences = list(fn.influenceObjects())
    moved = bind_pose(cluster)
    shown = mesh_points(dag_path(shape))
    before = mesh_points(dag_path(origin))
    after = before
    if not keep_shape:
        entering = skin_input_points(cluster, shape)
        after = [before[index] + (shown[index] - entering[index]) for index in range(len(before))]
    for path in influences:
        index = fn.indexForInfluenceObject(path)
        inverse = path.inclusiveMatrix().inverse()
        cmds.setAttr(f"{cluster}.bindPreMatrix[{index}]", list(inverse), type="matrix")
    cmds.setAttr(cluster + ".geomMatrix", list(dag_path(shape).inclusiveMatrix()), type="matrix")
    if not keep_shape:
        run_undoable(
            undoable.Step(
                do=lambda: set_points(origin, after), undo=lambda: set_points(origin, before)
            )
        )
    pose = new_bind_pose(cluster, [path.fullPathName() for path in influences])
    now = mesh_points(dag_path(shape))
    jump = max([(now[index] - shown[index]).length() for index in range(len(now))] + [0.0])
    entry: dict[str, Any] = {
        "name": display_name(transform_of(shape)),
        "skin": cluster,
        "joints": len(influences),
        "moved": listing(moved, NAMES_SHOWN),
        "bind_pose": pose,
        "mesh_moved": rnd(jump / cm_per_unit()),
    }
    return entry


def rebind_skin(params: dict[str, Any]) -> dict[str, Any]:
    names = [name.strip() for name in text_param(params, "names").split(",") if name.strip()]
    if not names:
        raise BridgeError("Name the skinned meshes to rebind.", hint="bmaya skin hand_r --rebind")
    keep_shape = bool_param(params, "keep_shape")
    checked = []
    for name in names:
        shape, cluster = skinned_mesh(name)
        checked.append((shape, cluster, bind_shape_node(cluster, shape)))
    meshes = [rebind_one(*entry, keep_shape) for entry in checked]
    return {
        "meshes": meshes,
        "shape": "bind" if keep_shape else "shown",
        "next": "the skeleton's current pose is its bind pose now; `bmaya bones ROOT` shows it, "
        "`bmaya undo` takes the rebind back",
    }
