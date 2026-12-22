"""glTF export and import: saved library options and files bmaya cannot read."""

from __future__ import annotations

import json
import re
import struct
import zlib
from collections.abc import Callable
from pathlib import Path

import numpy as np
from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds

from bmaya_cli.gltfcontents import Buffers, load, node_matrix
from bmaya_cli.matrix import column_major
from bmaya_cli.modelfile import compare, read

NORMAL_STYLE_VAR = "glbIO_exp_normalMapStyle"


def library_missing() -> str:
    from bmaya_bridge.errors import BridgeError
    from bmaya_bridge.handlers import _gltf

    try:
        _gltf.library()
    except BridgeError as exc:
        return f"skipped: {exc.message}"
    return ""


def write_png(path: Path, color: tuple[int, int, int]) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    rows = (b"\x00" + bytes(color) * 4) * 4
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def normal_image(path: Path) -> bytes:
    """The bytes of the first material's normal map embedded in a GLB."""
    data = path.read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20 : 20 + size])
    binary = data[20 + size + 8 :]
    texture = doc["textures"][doc["materials"][0]["normalTexture"]["index"]]
    view = doc["bufferViews"][doc["images"][texture["source"]]["bufferView"]]
    start = view.get("byteOffset", 0)
    return binary[start : start + view["byteLength"]]


def normal_mapped_cube(source: Path) -> str:
    cube = cmds.polyCube(name="bumped")[0]
    shader = cmds.shadingNode("openPBRSurface", asShader=True, name="bumped_mat")
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(f"{shader}.outColor", f"{group}.surfaceShader")
    cmds.sets(cube, edit=True, forceElement=group)
    texture = cmds.shadingNode("file", asTexture=True)
    cmds.setAttr(f"{texture}.fileTextureName", source.as_posix(), type="string")
    bump = cmds.shadingNode("bump2d", asUtility=True)
    cmds.setAttr(f"{bump}.bumpInterp", 1)
    cmds.connectAttr(f"{texture}.outAlpha", f"{bump}.bumpValue")
    cmds.connectAttr(f"{bump}.outNormal", f"{shader}.normalCamera")
    return cube


def file_points(path: Path, at: float | None = None) -> dict[str, np.ndarray]:
    """World points in cm of each mesh node of a GLB, moved by the file's own morph targets
    and joints: as its nodes stand, or as the animation has them at `at` seconds."""
    doc, binary = load(path.read_bytes())
    buffers = Buffers(doc, path.parent, binary)
    nodes = [dict(node) for node in doc["nodes"]]
    if at is not None and "animations" in doc:
        animation = doc["animations"][0]
        for channel in animation["channels"]:
            sampler = animation["samplers"][channel["sampler"]]
            times = [row[0] for row in buffers.read(sampler["input"])]
            values = buffers.read(sampler["output"])
            key = int(np.argmin([abs(time - at) for time in times]))
            assert abs(times[key] - at) < 1e-4, (at, times)
            node, what = channel["target"]["node"], channel["target"]["path"]
            if what == "weights":
                count = len(values) // len(times)
                nodes[node][what] = [row[0] for row in values[key * count : (key + 1) * count]]
            else:
                nodes[node][what] = values[key]
    parent = {kid: i for i, node in enumerate(nodes) for kid in node.get("children", [])}

    def world(index: int) -> np.ndarray:
        local = np.array(node_matrix(nodes[index]))
        return world(parent[index]) @ local if index in parent else local

    out = {}
    for index, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        mesh = doc["meshes"][node["mesh"]]
        weights = node.get("weights", mesh.get("weights", []))
        joints = []
        if "skin" in node:
            skin = doc["skins"][node["skin"]]
            inverse = buffers.read(skin["inverseBindMatrices"])
            joints = [
                world(joint) @ np.array(column_major(values))
                for joint, values in zip(skin["joints"], inverse, strict=True)
            ]
        points = []
        for primitive in mesh["primitives"]:
            attributes = primitive["attributes"]
            local = np.array(buffers.read(attributes["POSITION"]))
            for weight, target in zip(weights, primitive.get("targets", []), strict=True):
                local = local + weight * np.array(buffers.read(target["POSITION"]))
            local = np.c_[local, np.ones(len(local))]
            if not joints:
                points.extend(local @ world(index).T)
                continue
            rows = zip(
                local,
                buffers.read(attributes["JOINTS_0"]),
                buffers.read(attributes["WEIGHTS_0"]),
                strict=True,
            )
            for point, indices, shares in rows:
                blend = sum(
                    share * joints[int(joint)] for joint, share in zip(indices, shares, strict=True)
                )
                points.append(blend @ point)
        out[node["name"]] = np.array(points)[:, :3] * 100
    return out


def maya_points(mesh: str) -> np.ndarray:
    flat = cmds.xform(f"{mesh}.vtx[*]", query=True, worldSpace=True, translation=True)
    return np.array(flat).reshape(-1, 3)


def gap(a: np.ndarray, b: np.ndarray) -> float:
    """The farthest a point of one set is from the other set."""
    distance = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return float(max(distance.min(axis=1).max(), distance.min(axis=0).max()))


def check_gltf_saved_options() -> str:
    missing = library_missing()
    if missing:
        return missing
    from maya_glb_io import _prefs, exporter

    cmds.file(new=True, force=True)
    folder = WORK_DIR / "gltf_options"
    folder.mkdir(exist_ok=True)
    source = folder / "normal.png"
    write_png(source, (128, 200, 255))
    cube = normal_mapped_cube(source)

    given: list[str] = []
    export_nodes = exporter.export_nodes

    def recording(nodes: list[str], path: str, options: dict[str, object]) -> object:
        given.extend(options)
        return export_nodes(nodes, path, options=options)

    had = cmds.optionVar(exists=NORMAL_STYLE_VAR)
    saved = cmds.optionVar(query=NORMAL_STYLE_VAR) if had else ""
    try:
        cmds.optionVar(remove=NORMAL_STYLE_VAR)
        call("export_gltf", path=str(folder / "plain.glb"), names=cube)
        cmds.optionVar(stringValue=(NORMAL_STYLE_VAR, "directx"))
        assert _prefs.get_export("normalMapStyle") == "directx"
        exporter.export_nodes = recording
        result = call("export_gltf", path=str(folder / "saved.glb"), names=cube)
    finally:
        exporter.export_nodes = export_nodes
        cmds.optionVar(remove=NORMAL_STYLE_VAR)
        if had:
            cmds.optionVar(stringValue=(NORMAL_STYLE_VAR, saved))

    assert result["options"]["normal_maps"] == "opengl", result["options"]
    assert normal_image(folder / "saved.glb") == source.read_bytes(), "the normal map changed"
    assert (folder / "saved.glb").read_bytes() == (folder / "plain.glb").read_bytes()
    left = sorted(set(_prefs.EXPORT_DEFAULTS) - set(given))
    assert not left, f"export options left to the user's preferences: {left}"
    from bmaya_bridge.handlers.scene import GLTF_IMPORT_OPTIONS

    left = sorted(set(_prefs.DEFAULTS) - set(GLTF_IMPORT_OPTIONS))
    assert not left, f"import options left to the user's preferences: {left}"
    cmds.file(new=True, force=True)
    return "a saved DirectX style leaves the normal map as it is; every option is passed"


def check_gltf_meshopt() -> str:
    missing = library_missing()
    if missing:
        return missing
    cmds.file(new=True, force=True)
    for name in ("EXT_meshopt_compression", "KHR_meshopt_compression"):
        doc = {
            "asset": {"version": "2.0"},
            "extensionsUsed": [name],
            "extensionsRequired": [name],
            "buffers": [{"byteLength": 4}],
        }
        path = WORK_DIR / "packed.gltf"
        path.write_text(json.dumps(doc))
        expect_error("import_gltf", name, path=str(path))
    assert not cmds.ls(type="mesh"), "a refused import left a mesh"
    return "a meshopt file is refused by the extension's name"


def skinned_tube(name: str, x: float) -> str:
    """A tube at `x`, frozen, on three joints that bend it between frames 1 and 10, with a
    blend shape before the skin."""
    cmds.polyCylinder(name=name, height=4, radius=0.5, subdivisionsY=4)
    cmds.duplicate(name, name=f"{name}_wide")
    cmds.scale(2, 1, 2, f"{name}_wide.vtx[20:39]", pivot=(0, 0, 0))
    cmds.blendShape(f"{name}_wide", name, name=f"{name}_shapes")
    cmds.delete(f"{name}_wide")
    cmds.move(x, 0, 0, name)
    cmds.makeIdentity(name, apply=True, translate=True)
    cmds.select(clear=True)
    joints = [cmds.joint(name=f"{name}_j{i}", position=(x, y, 0)) for i, y in enumerate((-2, 0, 2))]
    cmds.skinCluster(*joints, name, toSelectedBones=True, name=f"{name}_skin")
    cmds.setKeyframe(f"{joints[1]}.rotateZ", time=1, value=0)
    cmds.setKeyframe(f"{joints[1]}.rotateZ", time=10, value=90)
    return name


def assert_follows(path: Path, meshes: list[str], at: float | None, frame: int) -> None:
    cmds.currentTime(frame)
    found = file_points(path, at)
    for mesh in meshes:
        off = gap(found[mesh], maya_points(mesh))
        assert off < 0.01, f"{path.name} at frame {frame}: '{mesh}' is {off:.3f} cm off"
    cmds.currentTime(10)


def check_gltf_bent_skin() -> str:
    missing = library_missing()
    if missing:
        return missing
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=1, maxTime=10)
    meshes = [skinned_tube("body", 0), skinned_tube("arm", 5)]
    cmds.setKeyframe("body_shapes.weight[0]", time=1, value=0)
    cmds.setKeyframe("body_shapes.weight[0]", time=10, value=0.7)
    cmds.setAttr("arm_shapes.weight[0]", 0.4)
    cmds.setKeyframe("body_skin.envelope", time=1, value=1)
    cmds.currentTime(10)
    cmds.select("arm")
    folder = WORK_DIR / "gltf_pose"
    folder.mkdir(exist_ok=True)
    plugs = [f"{mesh}_{kind}.envelope" for mesh in meshes for kind in ("skin", "shapes")]
    fps = 24.0

    def state() -> list[object]:
        return [
            [cmds.getAttr(plug) for plug in plugs],
            [cmds.listConnections(plug, plugs=True) for plug in plugs],
            cmds.currentTime(query=True),
            cmds.file(query=True, modified=True),
        ]

    for animation in (False, True):
        path = folder / f"bent_{int(animation)}.glb"
        cmds.file(modified=False)
        before = state()
        result = assert_read_only(
            "export_gltf", path=str(path), names=",".join(meshes), animation=animation
        )
        assert state() == before, f"the scene changed: {before} to {state()}"
        assert result["issues"] == [], result["issues"]
        assert compare(read(path), result["expected"]) == []
        assert_follows(path, meshes, None, 10)
        if animation:
            assert_follows(path, meshes, 1 / fps, 1)
            assert_follows(path, meshes, 10 / fps, 10)
    cmds.file(new=True, force=True)
    return "bent skins and blend shapes in a GLB follow Maya, static and animated"


def check_gltf_held_envelope() -> str:
    missing = library_missing()
    if missing:
        return missing
    cmds.file(new=True, force=True)
    skinned_tube("body", 0)
    cmds.setAttr("body_skin.envelope", lock=True)
    cmds.setAttr("body_shapes.envelope", lock=True)
    path = str(WORK_DIR / "held.glb")

    def issues() -> list[str]:
        return call("export_gltf", path=path, names="body")["issues"]

    cmds.currentTime(10)
    found = issues()
    assert len(found) == 1, found
    assert "body_skin.envelope" in found[0] and "bmaya pose body_j0 --bind" in found[0], found
    call("set_pose", names="body_j0", bind=True)
    assert issues() == [], "a mesh at its bind pose was reported"
    cmds.currentTime(1)
    cmds.setAttr("body_shapes.weight[0]", 0.7)
    found = issues()
    assert len(found) == 1 and "weights of body_shapes to 0" in found[0], found
    cmds.setAttr("body_shapes.weight[0]", 0)
    cmds.setAttr("body_skin.envelope", lock=False)
    driver = cmds.spaceLocator(name="dial")[0]
    cmds.setAttr(f"{driver}.scaleX", 1)
    cmds.connectAttr(f"{driver}.scaleX", "body_skin.envelope")
    cmds.currentTime(10)
    found = issues()
    assert len(found) == 1 and "body_skin.envelope" in found[0], found
    assert cmds.listConnections("body_skin.envelope", plugs=True) == ["dial.scaleX"]
    cmds.file(new=True, force=True)
    return "a locked or driven envelope is named when the mesh is bent, not at the bind pose"


def offset_case(case: str) -> str:
    """A bent tube whose skin was bound, or left, off the origin in the way `case` says."""
    cmds.file(new=True, force=True)
    cmds.currentUnit(linear="m" if case == "metres" else "cm")
    cmds.playbackOptions(minTime=1, maxTime=10)
    cmds.polyCylinder(name="body", height=4, radius=0.5, subdivisionsY=4)
    cmds.duplicate("body", name="wide")
    cmds.scale(2, 1, 2, "wide.vtx[20:39]", pivot=(0, 0, 0))
    cmds.blendShape("wide", "body", name="shapes")
    cmds.delete("wide")
    at = 3 if case in ("off", "metres", "frozen", "moved_back", "turned") else 0
    cmds.move(at, 0, 0, "body")
    if case == "turned":
        cmds.rotate(0, 0, 40, "body")
    if case == "frozen":
        cmds.makeIdentity("body", apply=True, translate=True)
    cmds.select(clear=True)
    for i, y in enumerate((-2, 0, 2)):
        cmds.joint(name=f"j{i}", position=(at, y, 0))
    if case == "rig_moved":
        cmds.group("body", "j0", name="rig")
        cmds.move(3, 0, 0, "rig")
    cmds.skinCluster("j0", "j1", "j2", "body", toSelectedBones=True, name="skin")
    cmds.setKeyframe("j1.rotateZ", time=1, value=0)
    cmds.setKeyframe("j1.rotateZ", time=10, value=90)
    if case == "group_moved":
        cmds.group("body", name="geo")
        cmds.move(3, 0, 0, "geo")
    if case == "moved_back":
        cmds.setAttr("body.translateX", lock=False)
        cmds.setAttr("body.translateX", 0)
    cmds.currentTime(10)
    return "body"


def offset_export(state: dict[str, object] | None = None) -> tuple[list[str], float]:
    """The issues of an export at frame 10, and how far the file is from Maya there."""
    path = WORK_DIR / "offset.glb"
    params = {"path": str(path), "names": "body", "animation": True}
    if state:
        params["state"] = state
    issues = call("export_gltf", **params)["issues"]
    cmds.currentTime(10)
    unit = 100 if cmds.currentUnit(query=True, linear=True) == "m" else 1
    if state:
        cmds.setAttr("geo.translateX", 0)
    off = gap(file_points(path, 10 / 24)["body"] / unit, maya_points("body"))
    return issues, off


def run_remedy(issue: str) -> None:
    """Runs the commands the issue gives, word for word."""
    weights = str(WORK_DIR / "w.json")
    for command in re.findall(r"`bmaya ([^`]+)`", issue):
        verb, rest = command.split(" ", 1)
        if verb == "pose":
            call("set_pose", names=rest.split()[0], bind=True)
        elif verb == "exec":
            call("execute_maya_code", code=rest.strip('"'))
        elif rest.endswith("--save w.json"):
            call("save_skin_weights", name=rest.split()[0], path=weights)
        else:
            call("edit_skin", name=rest.split()[0], load=weights)


def check_gltf_offset_skin() -> str:
    missing = library_missing()
    if missing:
        return missing
    for case in ("plain", "frozen"):
        offset_case(case)
        issues, off = offset_export()
        assert issues == [] and off < 0.01, f"{case}: {off:.3f} off, {issues}"

    for case, distance in (("off", "it 3 cm"), ("metres", "it 3 m "), ("moved_back", "once the")):
        offset_case(case)
        issues, off = offset_export()
        assert len(issues) == 1 and distance in issues[0], f"{case}: {issues}"
        assert off > 0.5, f"{case} warns, but the file is only {off:.3f} off"

    for case in ("off", "rig_moved"):
        offset_case(case)
        cmds.currentTime(1)
        shown = maya_points("body")
        cmds.currentTime(10)
        bent = maya_points("body")
        run_remedy(offset_export()[0][0])
        issues, off = offset_export()
        assert issues == [] and off < 0.01, f"{case} after the remedy: {off:.3f} off, {issues}"
        assert gap(maya_points("body"), bent) < 0.01, f"{case}: the remedy changed the bend"
        cmds.currentTime(1)
        assert gap(maya_points("body"), shown) < 0.01, f"{case}: the remedy moved the mesh"

    offset_case("turned")
    issues, off = offset_export()
    assert off > 0.5 and "export FBX instead" in issues[0], (off, issues)

    offset_case("group_moved")
    issues, off = offset_export()
    assert off > 0.5 and "--with geo.translate=0,0,0" in issues[0], (off, issues)
    issues, off = offset_export({"set": ["geo.translate=0,0,0"]})
    assert issues == [] and off < 0.01, f"with the group held: {off:.3f} off, {issues}"
    cmds.file(new=True, force=True)
    cmds.currentUnit(linear="cm")
    return "a skin off the origin is named with a remedy that works; frozen ones are not"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("gltf saved options", check_gltf_saved_options),
    ("gltf meshopt", check_gltf_meshopt),
    ("gltf bent skin", check_gltf_bent_skin),
    ("gltf held envelope", check_gltf_held_envelope),
    ("gltf offset skin", check_gltf_offset_skin),
]
