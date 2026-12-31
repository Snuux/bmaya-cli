from __future__ import annotations

import os
import re
from typing import Any

from maya import cmds, mel

from bmaya_bridge import clients, colorspace, dialogs, lifecycle
from bmaya_bridge.errors import BridgeError, stop_dialog
from bmaya_bridge.handlers import _drivers, _gltf, _material, _offscreen, status
from bmaya_bridge.handlers._common import (
    anim_curves,
    bool_param,
    display_name,
    display_type,
    frame,
    int_param,
    is_default_camera,
    key_times,
    listing,
    resolve,
    rnd,
    rnd_list,
    shapes_of,
    text_param,
    time_info,
)
from bmaya_bridge.handlers._timeline import bookmark_clips
from bmaya_bridge.ownership import LaunchedWindow

SELECTION_LIMIT = 20
CHILDREN_LIMIT = 20
SET_NODES_LIMIT = 5
SET_KINDS = {"f": "faces", "vtx": "vertices", "e": "edges"}
HISTORY_LIMIT = 15
ANIM_LIMIT = 40
MAX_UNDO_STEPS = 50
MAX_UI_ENTRIES = 200
HISTORY_NOISE = {"groupId", "groupParts", "tweak"}
ASSIGNED_LIMIT = 20
CHANGE_KINDS = ("added", "deleted", "renamed", "changed")

FILE_TYPES = {
    ".ma": "mayaAscii",
    ".mb": "mayaBinary",
    ".fbx": "FBX",
    ".obj": "OBJ",
}

PLUGINS = {
    ".fbx": "fbxmaya",
    ".obj": "objExport",
}

NAMESPACE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def scene_path() -> str:
    return cmds.file(query=True, sceneName=True) or ""


def scene_state() -> dict[str, Any]:
    return {
        "scene": scene_path() or "untitled",
        "modified": bool(cmds.file(query=True, modified=True)),
    }


def node_entry(node: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": display_name(node), "type": display_type(node)}
    if cmds.objectType(node, isAType="transform"):
        children = cmds.listRelatives(node, children=True, type="transform") or []
        if children:
            entry["children"] = len(children)
    return entry


def root_of(path: str) -> str:
    return "|" + path.lstrip("|").split("|", 1)[0]


def known_node_types() -> set[str]:
    names = cmds.allNodeTypes(includeAbstract=True) or []
    return {name.replace(" (abstract)", "") for name in names}


def find_nodes(query: str, node_type: str) -> list[str]:
    roots = cmds.ls(assemblies=True, long=True) or []
    camera_roots = {root for root in roots if is_default_camera(root)}
    if not query and not node_type:
        return [root for root in roots if root not in camera_roots]

    if node_type and node_type not in known_node_types():
        raise BridgeError(
            f"Unknown node type '{node_type}'.",
            hint="Use a Maya node type such as mesh, joint, camera, transform or skinCluster.",
        )
    kwargs: dict[str, Any] = {"long": True, "type": node_type or "transform"}
    if query:
        pattern = query if any(c in query for c in "*?") else f"*{query}*"
        nodes = cmds.ls(pattern, recursive=True, **kwargs) or []
    else:
        nodes = cmds.ls(**kwargs) or []
    return [node for node in nodes if root_of(node) not in camera_roots]


def assigned_to(shader: str) -> tuple[list[str], bool]:
    """The transforms a material is on, and whether it is on some of their faces only."""
    engines = cmds.listConnections(shader + ".outColor", source=False, type="shadingEngine")
    names = []
    faces = False
    for engine in dict.fromkeys(engines or []):
        for member in cmds.sets(engine, query=True) or []:
            node, _, component = member.partition(".")
            faces = faces or bool(component)
            if cmds.objectType(node, isAType="shape"):
                node = cmds.listRelatives(node, parent=True, fullPath=True)[0]
            names.append(display_name(node))
    return list(dict.fromkeys(names)), faces


def material_entry(shader: str, meshes: list[str], faces: bool, space: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": shader, "type": cmds.nodeType(shader)}
    plug = _material.color_plug(shader)
    node = _material.texture_node(plug) if plug else ""
    entry["color"] = None
    entry["texture"] = None
    if node:
        path = _material.texture_path(node)
        entry["texture"] = {"path": path, "found": bool(_offscreen.texture_files(node))}
    elif plug:
        stored = cmds.getAttr(plug)[0]
        screen = None
        if space == colorspace.RAW or space in colorspace.TO_LINEAR_SRGB:
            screen = colorspace.hex_color(colorspace.to_screen(stored, space))
        entry["color"] = {"screen": screen, "stored": rnd_list(stored)}
    entry["assigned"] = listing(meshes, ASSIGNED_LIMIT)
    if faces:
        entry["faces"] = True
    return entry


def scene_materials(query: str, limit: int) -> dict[str, Any]:
    space = _material.rendering_space()
    pattern = query if any(c in query for c in "*?") else f"*{query}*"
    if query:
        shaders = cmds.ls(pattern, materials=True, recursive=True)
    else:
        shaders = cmds.ls(materials=True)
    defaults = set(cmds.ls(defaultNodes=True) or [])
    found = []
    for shader in shaders or []:
        meshes, faces = assigned_to(shader)
        if meshes or shader not in defaults:
            found.append((shader, meshes, faces))
    items = [material_entry(*row, space) for row in found[:limit]]
    return {
        "space": space,
        "materials": {"items": items, "shown": len(items), "total": len(found)},
        "unused": sum(1 for _, meshes, _ in found if not meshes),
    }


def get_scene_info(params: dict[str, Any]) -> dict[str, Any]:
    query = text_param(params, "query")
    node_type = text_param(params, "node_type")
    limit = int_param(params, "limit", 50, 1, 500)
    if bool_param(params, "materials"):
        return scene_materials(query, limit)

    nodes = find_nodes(query, node_type)
    selection = cmds.ls(selection=True) or []

    result: dict[str, Any] = {
        "file": scene_path() or "untitled",
        "modified": bool(cmds.file(query=True, modified=True)),
        "unit": cmds.currentUnit(query=True, linear=True),
        "up": cmds.upAxis(query=True, axis=True),
    }
    result.update(time_info())
    result["selection"] = listing(selection, SELECTION_LIMIT)
    result["nodes"] = [node_entry(node) for node in nodes[:limit]]
    result["shown"] = min(len(nodes), limit)
    result["total"] = len(nodes)
    sets = [] if node_type else user_sets(query)
    if sets:
        result["sets"] = listing([set_entry(name) for name in sets[:limit]], limit)
        result["sets"]["total"] = len(sets)
    return result


def user_sets(query: str) -> list[str]:
    """The object sets somebody made: not Maya's default ones, not the shading groups, not
    the sets of deformers or of an isolated view."""
    pattern = query if any(c in query for c in "*?") else f"*{query}*"
    if query:
        found = cmds.ls(pattern, exactType="objectSet", recursive=True)
    else:
        found = cmds.ls(exactType="objectSet")
    defaults = set(cmds.ls(defaultNodes=True) or [])
    return sorted(
        name
        for name in found or []
        if name not in defaults
        and not name.endswith("ViewSelectedSet")
        and not cmds.listConnections(name + ".usedBy")
    )


def set_entry(name: str) -> dict[str, Any]:
    """How many members a set has, of what, and on which nodes."""
    count = 0
    kinds: set[str] = set()
    nodes: dict[str, None] = {}
    for member in cmds.sets(name, query=True) or []:
        node, _, component = member.partition(".")
        nodes[node] = None
        kinds.add(SET_KINDS.get(component.partition("[")[0], "components" if component else ""))
        size = 1
        for first, last in re.findall(r"\[(\d+)(?::(\d+))?\]", component):
            size *= int(last or first) - int(first) + 1
        count += size
    entry: dict[str, Any] = {"name": name, "count": count}
    if kinds:
        entry["of"] = (kinds.pop() or "objects") if len(kinds) == 1 else "mixed"
        entry["on"] = listing(list(nodes), SET_NODES_LIMIT)
    return entry


def transform_info(path: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "t": rnd_list(cmds.xform(path, query=True, worldSpace=True, translation=True)),
        "r": rnd_list(cmds.xform(path, query=True, worldSpace=True, rotation=True)),
        "s": rnd_list(cmds.xform(path, query=True, worldSpace=True, scale=True)),
    }
    try:
        bbox = cmds.exactWorldBoundingBox(path)
    except RuntimeError:
        bbox = []
    if bbox and bbox[0] <= bbox[3]:
        info["bbox"] = rnd_list(bbox)
        info["size"] = rnd_list(bbox[axis + 3] - bbox[axis] for axis in range(3))
    info["pivot"] = rnd_list(cmds.xform(path, query=True, worldSpace=True, rotatePivot=True))
    info["visible"] = bool(cmds.getAttr(path + ".visibility"))

    parents = cmds.listRelatives(path, parent=True, fullPath=True) or []
    if parents:
        info["parent"] = display_name(parents[0])
    children = cmds.listRelatives(path, children=True, type="transform", fullPath=True) or []
    if children:
        names = [display_name(child) for child in children]
        info["children"] = listing(names, CHILDREN_LIMIT)
    return info


def material_names(shape: str) -> list[str]:
    engines = cmds.listConnections(shape, type="shadingEngine") or []
    materials = []
    for engine in dict.fromkeys(engines):
        shaders = cmds.listConnections(engine + ".surfaceShader") or [engine]
        for shader in shaders:
            if shader not in materials:
                materials.append(shader)
    return materials


def mesh_info(shape: str) -> dict[str, Any]:
    counts = cmds.polyEvaluate(shape, vertex=True, edge=True, face=True, triangle=True)
    info: dict[str, Any] = {
        "shape": display_name(shape),
        "verts": counts["vertex"],
        "edges": counts["edge"],
        "faces": counts["face"],
        "tris": counts["triangle"],
        "uv_sets": cmds.polyUVSet(shape, query=True, allUVSets=True) or [],
    }
    color_sets = cmds.polyColorSet(shape, query=True, allColorSets=True) or []
    if color_sets:
        info["color_sets"] = color_sets
    info["materials"] = material_names(shape)

    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    types = [cmds.nodeType(node) for node in history]
    types = [t for t in types if t not in HISTORY_NOISE]
    if types:
        info["history"] = listing(types, HISTORY_LIMIT)
    skins = cmds.ls(history, type="skinCluster") or []
    if skins:
        influences = cmds.skinCluster(skins[0], query=True, influence=True) or []
        info["skin"] = {"name": skins[0], "influences": len(influences)}
    return info


def joint_info(path: str) -> dict[str, Any]:
    descendants = cmds.listRelatives(path, allDescendents=True, type="joint") or []
    return {
        "orient": rnd_list(cmds.getAttr(path + ".jointOrient")[0]),
        "radius": rnd(cmds.getAttr(path + ".radius")),
        "child_joints": len(descendants),
    }


def anim_info(node: str) -> dict[str, Any] | None:
    entries = []
    for attr, curve in anim_curves(node):
        times = key_times(curve)
        entry: dict[str, Any] = {"attr": attr, "keys": len(times)}
        if times:
            entry["range"] = [frame(min(times)), frame(max(times))]
        entries.append(entry)
    if not entries:
        return None
    return listing(entries, ANIM_LIMIT)


def get_object_info(params: dict[str, Any]) -> dict[str, Any]:
    path = resolve(text_param(params, "name"))
    node_type = cmds.nodeType(path)
    info: dict[str, Any] = {"name": path, "type": node_type}

    transform = ""
    shapes: list[str] = []
    if cmds.objectType(path, isAType="transform"):
        transform = path
        shapes = shapes_of(path)
        if shapes:
            info["shape_type"] = cmds.nodeType(shapes[0])
    elif cmds.objectType(path, isAType="shape"):
        shapes = [path]
        parents = cmds.listRelatives(path, parent=True, fullPath=True) or []
        transform = parents[0] if parents else ""

    if transform:
        info.update(transform_info(transform))
    meshes = [shape for shape in shapes if cmds.nodeType(shape) == "mesh"]
    if meshes:
        info["mesh"] = mesh_info(meshes[0])
    if node_type == "joint":
        info["joint"] = joint_info(path)

    anim = anim_info(transform or path)
    if anim:
        info["anim"] = anim
    drivers = _drivers.driven_attributes(transform or path)
    if drivers:
        info["drivers"] = drivers
    if meshes:
        stack = _drivers.deformers(meshes[0])
        if stack:
            info["deformers"] = stack
    return info


def require_path(path: str, action: str) -> str:
    if not path:
        raise BridgeError(
            f"'{action}' needs a file path.",
            hint=f"For example: bmaya file {action} C:/projects/char.ma.",
        )
    return os.path.abspath(os.path.expanduser(path)).replace("\\", "/")


def require_existing(path: str, action: str) -> str:
    path = require_path(path, action)
    if not os.path.isfile(path):
        raise BridgeError(
            f"File not found: {path}",
            hint="Check the path. It must be an absolute path to an existing file.",
        )
    return path


def refuse_unsaved(
    action: str, force: bool, discard: bool, callers_window: bool = False
) -> dict[str, Any]:
    """Refuses to drop unsaved changes, else returns what the reply adds about them. In a
    Maya without a window, where nobody edits in the UI, a scene only flagged modified goes;
    with a window it is refused, since `file status` does not compare every kind of edit.
    `callers_window`: the caller started this Maya with its window and nobody else used it."""
    if force or not cmds.file(query=True, modified=True):
        return {}
    batch = cmds.about(batch=True)
    if batch and status.unchanged():
        return {
            "note": "the scene was flagged modified, but nothing `bmaya file status` compares "
            "had changed, so it was not refused"
        }
    others = clients.other_scene_clients()
    if discard:
        if not batch and not callers_window:
            raise BridgeError(
                f"This Maya has a window and its scene is the user's, so '{action}' with "
                "--discard was refused.",
                hint="Save with `bmaya file save`, or ask the user.",
            )
        if others:
            raise BridgeError(
                f"Client '{others[0]}' ran a command in this Maya since the scene was opened, "
                f"made new or saved, so '{action}' with --discard was refused: the unsaved "
                "changes may be theirs.",
                hint="`bmaya file status` lists them. Save with `bmaya file save`, or ask "
                "the user.",
            )
        return {"discarded": status.unsaved_summary()}
    if (batch or callers_window) and not others:
        hint = "Save with `bmaya file save`, or drop them with --discard."
    else:
        hint = (
            "Save first with `bmaya file save`, or ask the user: --force discards them and "
            "needs their word."
        )
    raise BridgeError(
        f"The current scene has unsaved changes ({unsaved_text()}), so '{action}' was refused.",
        hint="`bmaya file status` lists them. " + hint,
    )


def unsaved_text() -> str:
    lost = status.unsaved_summary()
    if "compared" in lost:
        return "there is no snapshot to tell which"
    counts = [f"{lost[what]} {what}" for what in CHANGE_KINDS if lost[what]]
    if "settings" in lost:
        counts.append("scene settings")
    if not counts:
        return "of a kind `bmaya file status` does not compare"
    names = ", ".join(lost["names"])
    return f"{', '.join(counts)}: {names}" if names else counts[0]


def file_type(path: str, allowed: tuple[str, ...]) -> str:
    extension = os.path.splitext(path)[1].lower()
    if extension not in allowed:
        raise BridgeError(
            f"Unsupported file extension '{extension or '(none)'}'.",
            hint="Use one of: " + ", ".join(allowed) + ".",
        )
    plugin = PLUGINS.get(extension)
    if plugin and not cmds.pluginInfo(plugin, query=True, loaded=True):
        cmds.loadPlugin(plugin, quiet=True)
    return FILE_TYPES[extension]


def free_namespace(name: str) -> str:
    """`name`, or `name1`, `name2`... when the scene has it already, as Maya numbers them."""
    if not name:
        return ""
    if not NAMESPACE.fullmatch(name):
        raise BridgeError(
            f"'{name}' cannot be a namespace.",
            hint="Use letters, digits and _, not starting with a digit: --namespace src.",
        )
    taken = name
    number = 0
    while cmds.namespace(exists=":" + taken):
        number += 1
        taken = f"{name}{number}"
    return taken


def import_file(path: str, kind: str, namespace: str) -> None:
    if not namespace:
        cmds.file(path, i=True, type=kind, ignoreVersion=True)
        return
    if kind != "FBX":
        cmds.file(path, i=True, type=kind, ignoreVersion=True, namespace=namespace)
        return
    # The FBX importer ignores -namespace and makes its nodes in the current namespace; in
    # its default merge mode it would also take over nodes of the same name.
    previous = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    mode = mel.eval("FBXImportMode -q")
    cmds.namespace(add=namespace, parent=":")
    cmds.namespace(set=":" + namespace)
    mel.eval("FBXImportMode -v add")
    try:
        cmds.file(path, i=True, type=kind, ignoreVersion=True)
    finally:
        mel.eval(f"FBXImportMode -v {mode}")
        cmds.namespace(set=previous)


def refuse_shared(action: str, force: bool) -> None:
    others = clients.other_recent_clients()
    if force or not others:
        return
    label, age = others[0]
    raise BridgeError(
        f"Client '{label}' used this Maya {int(age)} seconds ago, so '{action}' was refused: "
        "it would take away the scene they work in.",
        hint="Work in the current scene, or repeat with --force only if the user asked for it.",
    )


def scene_file(params: dict[str, Any]) -> dict[str, Any]:
    action = text_param(params, "action").lower()
    path = text_param(params, "path")
    force = bool_param(params, "force")
    discard = bool_param(params, "discard")

    if action == "new":
        refuse_shared(action, force)
        extra = refuse_unsaved(action, force, discard)
        cmds.file(new=True, force=True)
        return {**scene_state(), **extra}

    if action == "open":
        path = require_existing(path, action)
        file_type(path, (".ma", ".mb"))
        refuse_shared(action, force)
        extra = refuse_unsaved(action, force, discard)
        cmds.file(path, open=True, force=True, ignoreVersion=True)
        return {**scene_state(), **extra}

    if action == "save":
        if path:
            path = require_path(path, action)
            kind = file_type(path, (".ma", ".mb"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            cmds.file(rename=path)
            cmds.file(save=True, type=kind, force=True)
            return scene_state()
        current = scene_path()
        if not current:
            raise BridgeError(
                "The scene is untitled, so there is nowhere to save it.",
                hint="Pass a path ending in .ma or .mb to save it as a new file.",
            )
        kind = file_type(current, (".ma", ".mb"))
        cmds.file(save=True, type=kind, force=True)
        return scene_state()

    if action == "import":
        path = require_existing(path, action)
        kind = file_type(path, (".ma", ".mb", ".fbx", ".obj"))
        namespace = free_namespace(text_param(params, "namespace"))
        before = set(cmds.ls(assemblies=True, long=True) or [])
        import_file(path, kind, namespace)
        after = cmds.ls(assemblies=True, long=True) or []
        added = [display_name(node) for node in after if node not in before]
        result = scene_state()
        result["imported"] = listing(added, 50)
        if namespace:
            result["namespace"] = namespace
        result["note"] = (
            "Maya cannot undo an import, and it forgets the steps before it. To go back, delete "
            "what is in `imported`, or open the scene again"
        )
        return result

    raise BridgeError(
        f"Unknown file action '{action}'.",
        hint="Use one of: new, open, save, import.",
    )


GLTF_SUFFIXES = (".glb", ".gltf")
# Every option is given, or the library falls back to the Maya user's saved preferences.
# The file's node transforms are kept as they are: no drop to the floor, no freeze.
GLTF_IMPORT_OPTIONS: dict[str, Any] = {
    "target": "auto",
    "scale": "auto",
    "useNamespace": False,
    "skipMaterials": False,
    "skipSkinning": False,
    "importAnimation": True,
    "centerPivot": False,
    "centerOnOrigin": False,
    "dropToFloor": False,
    "bakeTransforms": False,
    "convertSpecGloss": True,
    "materialPrefix": "",
    "emissionLuminance": "1000.0",
    "animationBookmarks": True,
}


def import_gltf(params: dict[str, Any]) -> dict[str, Any]:
    path = require_existing(text_param(params, "path"), "import")
    if os.path.splitext(path)[1].lower() not in GLTF_SUFFIXES:
        raise BridgeError(
            f"import_gltf reads .glb and .gltf, not {os.path.basename(path)}.",
            hint="bmaya file import reads .ma, .mb, .fbx and .obj itself.",
        )
    gltf = _gltf.library()
    from maya_glb_io import _gltf as library_gltf
    from maya_glb_io import importer

    parsed = library_gltf.load(path)
    meshopt = _gltf.meshopt_needed(parsed.doc, parsed.bin is not None)
    if meshopt:
        raise BridgeError(
            f"{os.path.basename(path)} is compressed with {meshopt}, which bmaya cannot import.",
            hint="Get the file without meshopt compression: export it again, or run gltfpack "
            "on the source without -c or -cc. Then `bmaya file import` it.",
        )
    if importer.uses_draco(path) and not importer.draco_ready():
        raise BridgeError(
            f"{os.path.basename(path)} is compressed with Draco, and the Draco decoder is not "
            "installed in this Maya.",
            hint="Run `bmaya install --draco`, then import again.",
        )
    before = set(cmds.ls(assemblies=True, long=True) or [])
    marks = {entry["bookmark"] for entry in bookmark_clips()}
    importer.import_file(path, options=dict(GLTF_IMPORT_OPTIONS))
    after = cmds.ls(assemblies=True, long=True) or []
    added = [display_name(node) for node in after if node not in before]
    result = scene_state()
    result["imported"] = listing(added, 50)
    clips = [
        {"name": entry["name"], "range": entry["range"]}
        for entry in bookmark_clips()
        if entry["bookmark"] not in marks
    ]
    if clips:
        result["clips"] = listing(clips, 50)
    result["library"] = {"name": _gltf.NAME, "version": gltf.__version__}
    return result


def refuse_window(window: LaunchedWindow) -> None:
    """No option gets past these: such a Maya may be the user's by now."""
    if not window.started_by(clients.acting_client(), clients.acting_agent()):
        raise BridgeError(
            f"This Maya has a window and client '{window.client}' started it, so no other "
            "client stops it.",
            hint="Leave it alone, or ask the user to close it.",
        )
    if window.by_hand:
        raise BridgeError(
            f"In the window of this Maya {window.by_hand} by hand, so it is the user's now and "
            "is not stopped from the command line.",
            hint="Leave it open and tell the user it is there; they close it.",
        )
    dialog = dialogs.blocking_dialog()
    if dialog:
        raise stop_dialog(dialog)


def stop(params: dict[str, Any]) -> dict[str, Any]:
    force = bool_param(params, "force")
    if not lifecycle.can_exit():
        raise BridgeError(
            "This Maya has a window and was not started by `bmaya start --gui`, so it belongs "
            "to the user and is not stopped from the command line.",
            hint="Ask the user to close it.",
        )
    window = lifecycle.launched_window()
    if window is not None:
        refuse_window(window)
    refuse_shared("stop", force)
    extra = refuse_unsaved("stop", force, bool_param(params, "discard"), window is not None)
    state = scene_state()
    lifecycle.request_exit()
    return {"stopped": True, **state, **extra}


def undo_owner(blocker: str, entry: str) -> str:
    if blocker != clients.MAYA_UI:
        return f"was made by client '{blocker}'"
    batch = cmds.about(batch=True)
    maker = "was not made by a bmaya command" if batch else "was made in the Maya UI"
    if entry:
        return f"('{entry}') {maker}"
    return maker


def undo_one() -> bool:
    try:
        cmds.undo()
    except RuntimeError:
        return False
    return True


def undo(params: dict[str, Any]) -> dict[str, Any]:
    steps = int_param(params, "steps", 1, 1, MAX_UNDO_STEPS)
    if not cmds.undoInfo(query=True, state=True):
        raise BridgeError(
            "Undo is turned off in this Maya session.",
            hint="Turn it on: bmaya exec 'cmds.undoInfo(state=True)'.",
        )
    force = bool_param(params, "force")
    caller = clients.acting_client()
    undone = 0
    ui_entries = 0
    forced = 0
    blocker = ""
    entry = ""
    while undone < steps and ui_entries < MAX_UI_ENTRIES:
        if cmds.undoInfo(query=True, undoQueueEmpty=True):
            break
        entry = cmds.undoInfo(query=True, undoName=True) or ""
        blocker = clients.undo_blocker(entry, caller)
        incidental = clients.is_incidental(entry, caller)
        if incidental or (force and blocker == clients.MAYA_UI):
            blocker = ""
            if not undo_one():
                break
            ui_entries += 1
            forced += 0 if incidental else 1
            continue
        if blocker or not undo_one():
            break
        undone += 1
    if not undone:
        # Nothing of the caller's was reverted, so the UI entries stepped over go back too.
        for _ in range(ui_entries):
            cmds.redo()
        forced = 0
    if blocker and not undone:
        if blocker == clients.MAYA_UI and cmds.about(batch=True):
            hint = (
                "This Maya has no window, so a callback or a script made it. "
                "`bmaya undo --force` undoes it together with your step."
            )
        elif blocker == clients.MAYA_UI:
            hint = (
                "Ask the user first. `bmaya undo --force` undoes changes made in the Maya UI "
                "on top of your step together with it."
            )
        else:
            hint = "Undoing it would revert their work. Ask the user how to proceed."
        raise BridgeError(
            f"Nothing was undone: the latest change in this Maya {undo_owner(blocker, entry)}, "
            "and undo only reverts your own steps.",
            hint=hint,
        )
    result: dict[str, Any] = {"undone": undone}
    if forced:
        result["ui_entries_undone"] = forced
    if blocker:
        result["blocked_by"] = blocker
    elif undone < steps:
        result["queue_empty"] = True
    top = cmds.undoInfo(query=True, undoName=True)
    if top:
        result["top"] = top
    return result
