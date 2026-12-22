from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Iterator
from typing import Any

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds, mel

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _drivers, _gltf, _state
from bmaya_bridge.handlers._common import (
    bool_param,
    dag_path,
    display_name,
    fps,
    frame,
    leaf,
    listing,
    number_text,
    resolve,
    rnd,
    scene_kept,
    select_only,
    shapes_of,
    text_param,
)
from bmaya_bridge.handlers._shapes import mesh_transforms, preflight
from bmaya_bridge.handlers._timeline import clips, find_clip

NODE_LIMIT = 30
EXPECTED_LIMIT = 500
FLAT_GAP = 1e-3
MOVED_GAP_CM = 1e-3
SAME_MATRIX = 1e-5
REFUSALS_SHOWN = 3

# Units are not converted: FBXExportConvertUnitString has no effect in Maya 2027, and the
# engines read UnitScaleFactor, which follows the scene's linear unit.
# Only Unreal gets triangulation; Unity and Godot triangulate on import.
PRESETS: dict[str, dict[str, Any]] = {
    "unity": {
        "up_axis": "y",
        "triangulate": False,
        "smoothing_groups": False,
        "tangents": True,
        "version": "FBX202000",
    },
    "unreal": {
        "up_axis": "y",
        "triangulate": True,
        "smoothing_groups": True,
        "tangents": True,
        "version": "FBX202000",
    },
    "godot": {
        "up_axis": "y",
        "triangulate": False,
        "smoothing_groups": False,
        "tangents": True,
        "version": "FBX202000",
    },
}

COMMON_OPTIONS = {
    "skins": True,
    "blend_shapes": True,
    "cameras": False,
    "lights": False,
    "embed_media": False,
    "hard_edges": False,
    "constraints": False,
    "ascii": False,
}

# Off writes a mesh with Smooth Mesh Preview on subdivided; on writes the cage.
SMOOTH_MESH_CAGE = "FBXExportSmoothMesh -v true"


def mel_bool(value: bool) -> str:
    return "true" if value else "false"


def reload_fbx_plugin() -> bool:
    """The plugin can keep baking at the frame rate of an earlier export until it is reloaded.

    Reloading puts the exporter's settings back to its defaults, so it is done only when the
    command line found keys baked at the wrong rate in the written file."""
    if not cmds.pluginInfo("fbxmaya", query=True, loaded=True):
        return False
    try:
        cmds.unloadPlugin("fbxmaya")
    except RuntimeError:
        return False
    ensure_fbx_plugin()
    return True


def ensure_fbx_plugin() -> None:
    if cmds.pluginInfo("fbxmaya", query=True, loaded=True):
        return
    try:
        cmds.loadPlugin("fbxmaya", quiet=True)
    except RuntimeError as exc:
        raise BridgeError(
            "The fbxmaya plugin could not be loaded.",
            hint="Enable fbxmaya in Windows > Settings/Preferences > Plug-in Manager.",
        ) from exc


def target_path(raw: str, suffixes: tuple[str, ...] = (".fbx",)) -> str:
    ending = " or ".join(suffixes)
    example = f"C:/game/Assets/hero{suffixes[0]}"
    if not raw:
        raise BridgeError(
            "No export path given.",
            hint=f"Pass an absolute path ending in {ending}, for example {example}.",
        )
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise BridgeError(
            f"Export path must be absolute: {raw}",
            hint=f"Pass a full path ending in {ending}, for example {example}.",
        )
    if os.path.splitext(path)[1].lower() not in suffixes:
        raise BridgeError(
            f"Export path must end in {ending}: {raw}",
            hint=f"Change the file extension to {ending}.",
        )
    return os.path.abspath(path).replace("\\", "/")


def bake_range(params: dict[str, Any]) -> tuple[float, float]:
    start = number_text(params, "start")
    end = number_text(params, "end")
    clip = text_param(params, "clip")
    if clip:
        if start is not None or end is not None:
            raise BridgeError(
                "Pass --clip or --start/--end, not both.",
                hint="--clip NAME bakes the frames of that clip.",
            )
        first, last = find_clip(clip)["range"]
        return float(first), float(last)
    if start is None:
        start = cmds.playbackOptions(query=True, minTime=True)
    if end is None:
        end = cmds.playbackOptions(query=True, maxTime=True)
    if end < start:
        raise BridgeError(
            f"Bake range end {end} is before start {start}.",
            hint="Pass --start <= --end, or neither to use the playback range.",
        )
    return start, end


def apply_options(options: dict[str, Any]) -> None:
    commands = [
        "FBXResetExport",
        f"FBXExportUpAxis {options['up_axis']}",
        f"FBXExportTriangulate -v {mel_bool(options['triangulate'])}",
        f"FBXExportSmoothingGroups -v {mel_bool(options['smoothing_groups'])}",
        f"FBXExportHardEdges -v {mel_bool(options['hard_edges'])}",
        f"FBXExportTangents -v {mel_bool(options['tangents'])}",
        SMOOTH_MESH_CAGE,
        f"FBXExportSkins -v {mel_bool(options['skins'])}",
        f"FBXExportShapes -v {mel_bool(options['blend_shapes'])}",
        f"FBXExportCameras -v {mel_bool(options['cameras'])}",
        f"FBXExportLights -v {mel_bool(options['lights'])}",
        f"FBXExportEmbeddedTextures -v {mel_bool(options['embed_media'])}",
        f"FBXExportConstraints -v {mel_bool(options['constraints'])}",
        "FBXExportInputConnections -v true",
        "FBXExportUseSceneName -v false",
        f"FBXExportInAscii -v {mel_bool(options['ascii'])}",
        f"FBXExportFileVersion -v {options['version']}",
        "FBXProperty Export|IncludeGrp|Animation -v " + mel_bool(options["animation"]),
        f"FBXExportBakeComplexAnimation -v {mel_bool(options['animation'])}",
    ]
    commands.append("FBXExportSplitAnimationIntoTakes -clear")
    if options["animation"]:
        start, end = options["bake"]
        # Without its own take the file's take spans the playback range, not the baked frames.
        commands += [
            f"FBXExportBakeComplexStart -v {start}",
            f"FBXExportBakeComplexEnd -v {end}",
            "FBXExportBakeComplexStep -v 1",
            "FBXExportBakeResampleAnimation -v true",
            "FBXExportApplyConstantKeyReducer -v false",
            "FBXExportDeleteOriginalTakeOnSplitAnimation -v true",
            f'FBXExportSplitAnimationIntoTakes -v "{options["take"]}" {start} {end}',
        ]
    for command in commands:
        mel.eval(command)


def file_stamp(path: str) -> tuple[int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def run_fbx_export(path: str, selection_only: bool) -> bool:
    """Writes the file; True when a first attempt failed and a second one was needed."""
    before = file_stamp(path)
    command = f'FBXExport -f "{path}"' + (" -s" if selection_only else "")
    retried = False
    try:
        mel.eval(command)
    except RuntimeError:
        # Without a window the first export after a texture change can fail in a UI
        # callback; the second one goes through.
        if not cmds.about(batch=True):
            raise
        retried = True
        mel.eval(command)
    after = file_stamp(path)
    if after is None:
        raise BridgeError(
            f"FBX export did not write {path}.",
            hint="Check the Script Editor for FBX errors and that the folder is writable.",
        )
    if after == before:
        raise BridgeError(
            f"FBX export left {path} as it was.",
            hint="The file may be read-only or open in another program. Close it and export again.",
        )
    return retried


def skin_joints(transforms: list[str]) -> list[str]:
    """The joints the skins of these meshes need, wherever they are in the scene."""
    out = []
    for transform in transforms:
        for skin in cmds.ls(cmds.listHistory(transform) or [], type="skinCluster"):
            for joint in cmds.skinCluster(skin, query=True, influence=True) or []:
                if joint not in out:
                    out.append(joint)
    return out


def geometry_of(transform: str, gltf: bool = False) -> dict[str, Any] | None:
    """What the file should hold of a transform's visible meshes: triangles, materials,
    triangles whose corners share one normal (the way `bmaya inspect` counts them), and
    colour sets. None with several visible shapes in an FBX: it keeps one, and the shape
    checks report that."""
    shapes = cmds.listRelatives(
        transform, shapes=True, type="mesh", fullPath=True, noIntermediate=True
    )
    if not shapes or (len(shapes) > 1 and not gltf):
        return None
    tris = 0
    flat = 0
    engines: set[str] = set()
    colors: list[str] = []
    for shape in shapes:
        path = dag_path(shape)
        try:
            mesh = om.MFnMesh(path)
        except ValueError:
            return None
        objects, shaders = mesh.getConnectedShaders(path.instanceNumber())
        engines.update(om.MFnDependencyNode(objects[i]).name() for i in set(shaders) if i >= 0)
        sizes = np.array(mesh.getVertices()[0], dtype=np.int64)
        triangles = np.maximum(sizes - 2, 0)
        tris += int(triangles.sum())
        if len(sizes):
            table = np.array([(n.x, n.y, n.z) for n in mesh.getNormals()])
            corners = table[np.array(mesh.getNormalIds()[1], dtype=np.int64)]
            starts = np.cumsum(sizes) - sizes
            first = np.repeat(corners[starts], sizes, axis=0)
            same = np.all(np.abs(corners - first) <= FLAT_GAP, axis=1)
            flat += int(triangles[np.logical_and.reduceat(same, starts)].sum())
        colors += [name for name in mesh.getColorSetNames() if name not in colors]
    entry: dict[str, Any] = {"tris": tris, "materials": len(engines), "flat": flat}
    if colors:
        entry["color_sets"] = colors
    return entry


def expectation(
    nodes: list[str],
    options: dict[str, Any],
    children: bool = True,
    name: Callable[[str], str] = leaf,
    gltf: bool = False,
) -> dict[str, Any]:
    """What the written file should hold; the command line reads the file and compares.
    `name` is the name a node has in the file."""
    transforms = mesh_transforms(nodes)
    if not children:
        transforms = [transform for transform in transforms if transform in nodes]
    joints: list[str] = []
    found = []
    for node in nodes:
        if cmds.nodeType(node) == "joint":
            found.append(node)
        if children:
            below = cmds.listRelatives(node, allDescendents=True, type="joint", fullPath=True)
            found += reversed(below or [])
    for joint in found + skin_joints(transforms):
        written = name(joint)
        if written not in joints:
            joints.append(written)
    meshes = [name(transform) for transform in transforms]
    geometry = {}
    for transform, written in zip(transforms[:EXPECTED_LIMIT], meshes, strict=False):
        entry = geometry_of(transform, gltf)
        if entry is not None and meshes.count(written) == 1:
            geometry[written] = entry
    takes = []
    if options["animation"]:
        takes.append({"name": options["take"], "frames": options["bake"]})
    return {
        "meshes": meshes[:EXPECTED_LIMIT],
        "geometry": geometry,
        "joints": joints[:EXPECTED_LIMIT],
        "takes": takes,
        "fps": rnd(fps(), 3),
        "up": options["up_axis"],
    }


def check_shapes(
    nodes: list[str], ignore: bool, animation: bool = False, gltf: bool = False
) -> list[str]:
    blocking, issues = preflight(nodes, gltf)
    meshes = mesh_transforms(nodes)
    joints = skin_joints(meshes)
    for node in nodes:
        below = cmds.listRelatives(node, allDescendents=True, type="joint", fullPath=True) or []
        joints += [joint for joint in below if joint not in joints]
    issues += _drivers.export_losses(meshes, joints, animation)
    if blocking and not ignore:
        shown = "; ".join(blocking[:REFUSALS_SHOWN])
        more = len(blocking) - REFUSALS_SHOWN
        if more > 0:
            shown += f"; and {more} more"
        raise BridgeError(
            f"Export refused: {shown}.",
            hint="`bmaya cleanup NAME` turns inside-out faces out and clears the opposite flag; "
            "delete meshes with no faces. `bmaya audit NAME` lists every problem. "
            "--ignore-checks writes the file anyway.",
        )
    return blocking + issues


def export_roots(selection_only: bool, names: str = "") -> list[str]:
    if names:
        return [resolve(name.strip()) for name in names.split(",") if name.strip()]
    if selection_only:
        nodes = cmds.ls(selection=True, long=True, objectsOnly=True) or []
        if not nodes:
            raise BridgeError(
                "selection_only is set but nothing is selected.",
                hint="Select the objects to export first, or drop --selection.",
            )
        return nodes
    roots = cmds.ls(assemblies=True, long=True) or []
    nodes = [root for root in roots if not cmds.listRelatives(root, shapes=True, type="camera")]
    if not nodes:
        raise BridgeError("The scene is empty, so there is nothing to export.")
    return nodes


def export_fbx(params: dict[str, Any]) -> dict[str, Any]:
    preset = text_param(params, "preset").lower() or "unity"
    if preset not in PRESETS:
        raise BridgeError(
            f"Unknown FBX preset '{preset}'.",
            hint="Use --preset with one of: " + ", ".join(PRESETS) + ". The default is unity.",
        )
    path = target_path(text_param(params, "path"))
    selection_only = bool_param(params, "selection_only")
    clip = text_param(params, "clip")
    animation = bool_param(params, "animation") or bool(clip)

    selection = cmds.ls(selection=True, long=True) or []
    names = text_param(params, "names")
    nodes = export_roots(selection_only, names)

    options: dict[str, Any] = dict(PRESETS[preset])
    options.update(COMMON_OPTIONS)
    options["units"] = cmds.currentUnit(query=True, linear=True)
    options["animation"] = animation
    if animation:
        start, end = bake_range(params)
        options["bake"] = [frame(start), frame(end)]
        options["take"] = clip or os.path.splitext(os.path.basename(path))[0]
        if clip:
            options["clip"] = clip

    issues = check_shapes(nodes, bool_param(params, "ignore_checks"), animation)
    expected = expectation(nodes, options)
    ensure_fbx_plugin()
    reloaded = bool_param(params, "reload_fbx") and reload_fbx_plugin()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        apply_options(options)
        if names:
            cmds.select(nodes, replace=True, noExpand=True)
        retried = run_fbx_export(path, selection_only or bool(names))
    finally:
        mel.eval("FBXExportSplitAnimationIntoTakes -clear")
        select_only(selection)

    exported = [display_name(node) for node in nodes]
    result: dict[str, Any] = {
        "path": path,
        "size": os.path.getsize(path),
        "preset": preset,
        "options": options,
        "nodes": listing(exported, NODE_LIMIT),
        "issues": issues,
        "expected": expected,
    }
    if retried:
        result["retried"] = True
    if reloaded:
        result["reloaded"] = True
    return result


GLTF_SUFFIXES = (".glb", ".gltf")
TEXTURES_NAMED = 5
# With the per-call keys, every option the library would otherwise read from the choices the
# Maya user saved in its option window.
GLTF_EXPORT_OPTIONS: dict[str, Any] = {
    "scope": "selection",
    "yUp": False,
    "convertUnits": True,
    "applyTransforms": False,
    "exportSkin": True,
    "exportMorphTargets": True,
    "reduceKeys": True,
    "normalMapStyle": "opengl",
}


def gltf_animations(params: dict[str, Any], path: str) -> list[tuple[str, float, float]]:
    """(name, first frame, last frame) of each animation the file gets."""
    if bool_param(params, "clips"):
        if text_param(params, "clip") or bool_param(params, "animation"):
            raise BridgeError(
                "--clips writes every clip; it cannot go with --clip or --animation.",
                hint="Drop one of them.",
            )
        found = [entry for entry in clips() if entry.get("export", True)]
        found.sort(key=lambda entry: entry["range"][0])
        if not found:
            raise BridgeError(
                "--clips found no clips in the scene.",
                hint="The scene has no Game Exporter clips or time slider bookmarks. "
                "`bmaya clip NAME --add A:B` makes one; --animation exports the playback range.",
            )
        names = [entry["name"] for entry in found]
        twice = sorted({name for name in names if names.count(name) > 1})
        if twice:
            raise BridgeError(
                "Clip names are used twice with different ranges: " + ", ".join(twice) + ".",
                hint="An engine finds animations by name. `bmaya clip` lists the clips; "
                "rename or remove one of each pair.",
            )
        return [(entry["name"], *map(float, entry["range"])) for entry in found]
    clip = text_param(params, "clip")
    if not (bool_param(params, "animation") or clip):
        return []
    start, end = bake_range(params)
    return [(clip or os.path.splitext(os.path.basename(path))[0], start, end)]


def written_meshes(nodes: list[str]) -> list[str]:
    """The mesh transforms a glTF of these nodes holds: theirs, and those the library adds
    with the whole hierarchy of a joint outside them."""
    roots = list(nodes)
    while True:
        meshes = mesh_transforms(roots)
        joints = cmds.ls(skin_joints(meshes), long=True) or []
        tops = dict.fromkeys("|" + joint.split("|")[1] for joint in joints)
        added = [top for top in tops if top not in roots]
        if not added:
            return meshes
        roots += added


def written_deformers(shape: str) -> list[str]:
    """The skinCluster and blendShape the library writes as a skin and morph targets: the
    first of each in the history, the blendShape only when it stores target offsets."""
    history = cmds.listHistory(shape) or []
    found = (cmds.ls(history, type="skinCluster") or [])[:1]
    for blend in (cmds.ls(history, type="blendShape") or [])[:1]:
        groups = cmds.getAttr(f"{blend}.weight", multiIndices=True) or []
        item = "inputTarget[0].inputTargetGroup[{}].inputTargetItem[6000].inputPointsTarget"
        if any(cmds.getAttr(f"{blend}.{item.format(group)}") for group in groups):
            found.append(blend)
    return found


def geometry_points(plug: str) -> np.ndarray:
    selection = om.MSelectionList()
    selection.add(plug)
    return np.array(om.MFnMesh(selection.getPlug(0).asMObject()).getPoints())


def moves_points(deformer: str, shape: str) -> bool:
    shapes = cmds.ls(cmds.deformer(deformer, query=True, geometry=True), long=True)
    if shape not in shapes:
        return False
    index = cmds.deformer(deformer, query=True, geometryIndices=True)[shapes.index(shape)]
    before = geometry_points(f"{deformer}.input[{index}].inputGeometry")
    after = geometry_points(f"{deformer}.outputGeometry[{index}]")
    return not np.allclose(before, after, rtol=0.0, atol=MOVED_GAP_CM)


def unheld_issue(mesh: str, deformer: str) -> str:
    if cmds.nodeType(deformer) == "skinCluster":
        joint = (cmds.skinCluster(deformer, query=True, influence=True) or ["ROOT"])[0]
        remedy = f"`bmaya pose {joint} --bind`"
    else:
        remedy = f"set the weights of {deformer} to 0"
    return (
        f"mesh '{display_name(mesh)}': {deformer}.envelope is locked or driven, so the file "
        f"holds the points as deformed now and a game deforms them again. To fix: {remedy}, "
        "then export again"
    )


@contextlib.contextmanager
def undeformed(nodes: list[str]) -> Iterator[list[str]]:
    """A game applies a glTF's skin and morph targets to its points, and the library takes
    the points as deformed: inside the `with`, the deformers it writes have envelope 0.
    Yields issues for those that could not be held."""
    held: dict[str, float] = {}
    issues = []
    for transform in written_meshes(nodes):
        for shape in shapes_of(transform, "mesh"):
            for deformer in written_deformers(shape):
                plug = f"{deformer}.envelope"
                try:
                    _state.check(plug)
                except BridgeError:
                    if moves_points(deformer, shape):
                        issues.append(unheld_issue(transform, deformer))
                    continue
                held[plug] = cmds.getAttr(plug)
    try:
        # A keyed envelope takes this too: its curve speaks again only when the time
        # changes, and the library has read all the points by then.
        for plug in held:
            cmds.setAttr(plug, 0.0)
        yield issues
    finally:
        for plug, value in held.items():
            cmds.setAttr(plug, value)


def shown_name(node: str) -> str:
    """A node name as one word of a command line."""
    name = display_name(node)
    return f'"{name}"' if "|" in name else name


def moved_nodes(transform: str) -> list[str]:
    """The transform and the groups above it that are not at zero."""
    parts = transform.split("|")
    chain = ["|".join(parts[: end + 1]) for end in range(1, len(parts))]
    return [
        node
        for node in chain
        if not om.MMatrix(cmds.xform(node, query=True, matrix=True)).isEquivalent(
            om.MMatrix(), SAME_MATRIX
        )
    ]


def reset_items(node: str) -> list[str]:
    items = []
    for attr, rest in (("translate", 0.0), ("rotate", 0.0), ("scale", 1.0)):
        if any(abs(value - rest) > SAME_MATRIX for value in cmds.getAttr(f"{node}.{attr}")[0]):
            items.append(f"--with {shown_name(node)}.{attr}=" + ",".join([f"{rest:g}"] * 3))
    return items


def rebind_remedy(transform: str, skin: str, bound: om.MMatrix) -> str:
    """The commands that bind the mesh again with its transform frozen, or "" when freezing
    would not keep what it has."""
    history = cmds.listHistory(transform) or []
    turned = not all(
        abs(bound.getElement(row, column) - (row == column)) <= SAME_MATRIX
        for row in range(3)
        for column in range(3)
    )
    if (
        "|" in display_name(transform)
        or cmds.referenceQuery(transform, isNodeReferenced=True)
        or len(cmds.ls(history, type="skinCluster") or []) > 1
        # Freezing a turn or a scale does not turn the stored blend shape offsets.
        or (turned and cmds.ls(history, type="blendShape"))
    ):
        return ""
    name = display_name(transform)
    joints = cmds.ls(cmds.skinCluster(skin, query=True, influence=True), long=True)
    root = min(joints, key=lambda joint: joint.count("|"))
    code = f"cmds.skinCluster('{skin}', e=True, unbind=True); "
    if cmds.listRelatives(transform, parent=True):
        code += f"cmds.parent('{name}', world=True); "
    code += f"cmds.makeIdentity('{name}', apply=True, t=True, r=True, s=True)"
    return (
        f"`bmaya pose {shown_name(root)} --bind`, `bmaya skin {name} --save w.json`, "
        f'`bmaya exec "{code}"`, `bmaya skin {name} --load w.json`'
    )


def offset_issue(transform: str, shape: str, skin: str) -> str:
    """The library ignores a skin's bind matrix and the mesh's own place, so the file has
    the points as they are in object space: right only when both are identity."""
    bound = om.MMatrix(cmds.getAttr(f"{skin}.geomMatrix"))
    world = dag_path(shape).inclusiveMatrix()
    identity = om.MMatrix()
    if bound.isEquivalent(identity, SAME_MATRIX) and world.isEquivalent(identity, SAME_MATRIX):
        return ""

    points = np.array(om.MFnMesh(dag_path(shape)).getPoints())
    matrix = np.array(list(world)).reshape(4, 4)
    off_cm = float(np.linalg.norm((points @ matrix - points)[:, :3], axis=1).max())
    off = om.MDistance(off_cm, om.MDistance.kCentimeters).asUnits(om.MDistance.uiUnit())
    unit = cmds.currentUnit(query=True, linear=True)
    where = (
        f"the file has it {rnd(off)} {unit} from where Maya shows it"
        if off_cm > MOVED_GAP_CM
        else "the file bends it wrong once the joints move"
    )

    moved = moved_nodes(transform)
    if bound.isEquivalent(world, SAME_MATRIX):
        remedy = rebind_remedy(transform, skin, bound)
        fix = f"bind it again frozen: {remedy}; or export FBX" if remedy else "export FBX instead"
    elif bound.isEquivalent(identity, SAME_MATRIX):
        resets = " ".join(item for node in moved for item in reset_items(node))
        fix = f"export with it back where it was bound: `bmaya export FILE.glb {resets}`"
    else:
        fix = "move it back to where it was bound, then export again"
    return (
        f"mesh '{display_name(transform)}' is skinned and was not at zero when bound, or was "
        f"moved since: glTF export drops that, so {where}. To fix, {fix}"
    )


def offset_issues(nodes: list[str]) -> list[str]:
    issues = []
    for transform in written_meshes(nodes):
        for shape in shapes_of(transform, "mesh"):
            history = cmds.listHistory(shape) or []
            for skin in (cmds.ls(history, type="skinCluster") or [])[:1]:
                issue = offset_issue(transform, shape, skin)
                if issue:
                    issues.append(issue)
    return issues


def gltf_name(node: str) -> str:
    """A node's name in a glTF file, the way the command line compares names."""
    return leaf(_gltf.written_name(node))


def export_gltf(params: dict[str, Any]) -> dict[str, Any]:
    gltf = _gltf.library()
    from maya_glb_io import exporter

    path = target_path(text_param(params, "path"), GLTF_SUFFIXES)
    binary = path.lower().endswith(".glb")
    selection_only = bool_param(params, "selection_only")
    animations = gltf_animations(params, path)
    nodes = export_roots(selection_only, text_param(params, "names"))
    issues = check_shapes(nodes, bool_param(params, "ignore_checks"), bool(animations), gltf=True)
    if cmds.upAxis(query=True, axis=True) == "z":
        issues.append(
            "the scene is Z-up and glTF is Y-up: the file is not turned, so it lies on its back "
            "in an engine"
        )

    options: dict[str, Any] = {
        "up_axis": "y",
        "animation": bool(animations),
        "take": animations[0][0] if animations else "",
        "bake": [frame(animations[0][1]), frame(animations[0][2])] if animations else [],
    }
    library_options: dict[str, Any] = {
        **GLTF_EXPORT_OPTIONS,
        "format": "glb" if binary else "gltf",
        "embedTextures": binary,
        "copyTextures": not binary,
        "exportAnimation": bool(animations),
        "clips": [{"name": name, "start": first, "end": last} for name, first, last in animations],
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    before = file_stamp(path)
    with scene_kept(), undeformed(nodes) as unheld:
        # Measured here: hard and soft edges are read from the shape the library writes.
        expected = expectation(nodes, options, name=gltf_name, gltf=True)
        offsets = offset_issues(nodes)
        written = exporter.export_nodes(nodes, path, options=library_options)
    issues += unheld + offsets
    expected["takes"] = [
        {"name": name, "frames": [frame(first), frame(last)]} for name, first, last in animations
    ]
    after = file_stamp(path)
    if after is None or after == before:
        raise BridgeError(
            f"glTF export did not write {path}.",
            hint="Check the Script Editor for [glb_io] errors, and that the file is not open "
            "in another program.",
        )
    lost = [os.path.basename(texture) for texture in written.get("missing_textures", [])]
    if lost:
        issues.append(
            f"{len(lost)} texture files are not on disk, so the file has no such maps: "
            + ", ".join(lost[:TEXTURES_NAMED])
        )
    return {
        "path": path,
        "size": os.path.getsize(path),
        "library": {"name": _gltf.NAME, "version": gltf.__version__},
        "options": {
            "format": library_options["format"],
            "textures": "embedded" if binary else "copied next to the file",
            "unit": "m",
            "normal_maps": library_options["normalMapStyle"],
            "animations": [name for name, _, _ in animations],
        },
        "nodes": listing([display_name(node) for node in nodes], NODE_LIMIT),
        "issues": issues,
        "expected": expected,
    }
