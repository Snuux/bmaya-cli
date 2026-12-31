from __future__ import annotations

import importlib
import json
import shutil
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of

FOLDER = Path(__file__).parent

cmds: Any = None
om: Any = None
mel: Any = None
COMMANDS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
NO_UNDO_CHUNK: frozenset[str] = frozenset()
BridgeError: type[Exception] = Exception
TEXTURE_RED = (200, 60, 40)


def build_scene() -> None:
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=1, maxTime=24, animationStartTime=1, animationEndTime=24)

    crate = cmds.polyCube(name="crate")[0]
    cmds.move(2, 0, 0, crate)
    props = cmds.group(crate, name="props")
    cmds.polySphere(name="pSphere1")
    shot_cam = cmds.camera()[0]
    cmds.rename(shot_cam, "shotCam")

    for parent in ("left", "right"):
        group = cmds.group(empty=True, name=parent)
        cmds.parent(cmds.polyCube(name="dup")[0], group)
    cmds.parent("left", props)

    cmds.select(clear=True)
    root = cmds.joint(name="root", position=(0, 0, 0))
    cmds.joint(name="spine", position=(0, 2, 0))
    cmds.joint(name="head", position=(0, 4, 0))
    cmds.setKeyframe(root, attribute="rotateZ", time=1, value=0)
    cmds.setKeyframe(root, attribute="rotateZ", time=24, value=45)
    cmds.setKeyframe("spine", attribute="rotateX", time=5, value=10)
    cmds.setKeyframe("spine", attribute="rotateX", time=20, value=-10)
    cmds.setInfinity("spine", attribute="rotateX", postInfinite="cycle")

    body = cmds.polyCylinder(name="body", height=4, subdivisionsHeight=4)[0]
    cmds.move(0, 2, 0, body)
    cmds.makeIdentity(body, apply=True, translate=True)
    cmds.delete(body, constructionHistory=True)
    cmds.skinCluster(["root", "spine", "head"], body, toSelectedBones=True, name="bodySkin")

    smile = cmds.duplicate(body, name="body_smile")[0]
    cmds.move(0, 0.5, 0, smile + ".vtx[0:5]", relative=True)
    cmds.blendShape(smile, body, name="faceShapes", frontOfChain=True)
    cmds.delete(smile)

    clean = cmds.polyCube(name="clean_box")[0]
    cmds.delete(clean, constructionHistory=True)
    material = cmds.shadingNode("lambert", asShader=True, name="box_mat")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="box_matSG")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cmds.sets(clean, edit=True, forceElement=engine)

    build_broken_mesh()
    build_clips()
    cmds.select(clear=True)


def build_clips() -> None:
    for plugin in ("gameFbxExporter", "timeSliderBookmark"):
        cmds.loadPlugin(plugin, quiet=True)
    exporter = cmds.createNode("gameFbxExporter", name="clips_exporter")
    for index, name, start, end in ((0, "spin", 1, 24), (2, "wave", 12, 18), (3, "", 0, 5)):
        plug = f"{exporter}.animClips[{index}]"
        cmds.setAttr(plug + ".animClipName", name, type="string")
        cmds.setAttr(plug + ".animClipStart", start)
        cmds.setAttr(plug + ".animClipEnd", end)
    cmds.setAttr(exporter + ".animClips[2].exportAnimClip", False)
    for name, start, end in (("spin", 1, 24), ("wave", 12, 20), ("nod", 4, 2)):
        mark = cmds.createNode("timeSliderBookmark", name=f"mark_{name}")
        cmds.setAttr(mark + ".name", name, type="string")
        cmds.setAttr(mark + ".timeRangeStart", start)
        cmds.setAttr(mark + ".timeRangeStop", end)


def build_broken_mesh() -> None:
    points = [
        (0, 0, 0),
        (1, 0, 0),
        (1.5, 0, 1),
        (0.5, 0, 1.5),
        (-0.5, 0, 1),
        (0, 1, 0),
        (1, -1, 0),
        (2, 0, 0),
        (3, 0, 0),
    ]
    counts = [5, 3, 3, 3]
    connects = [0, 1, 2, 3, 4, 0, 1, 5, 1, 0, 6, 1, 7, 8]
    transform = cmds.createNode("transform", name="pCube7")
    selection = om.MSelectionList()
    selection.add(transform)
    om.MFnMesh().create(
        [om.MPoint(*p) for p in points],
        counts,
        connects,
        parent=selection.getDependNode(0),
    )
    cmds.move(0, 0, 5, transform)


def check_get_scene_info() -> str:
    info = assert_read_only("get_scene_info")
    names = [node["name"] for node in info["nodes"]]
    assert "props" in names and "pSphere1" in names, names
    assert "persp" not in names and "shotCam" in names, names
    assert info["total"] == len(names) == info["shown"], info
    assert info["unit"] == "cm" and info["up"] == "y" and info["fps"] == 24, info
    assert info["playback"] == [1, 24], info
    props = next(node for node in info["nodes"] if node["name"] == "props")
    assert props["type"] == "group" and props["children"] == 2, props

    joints = call("get_scene_info", node_type="joint")
    assert joints["total"] == 3, joints
    found = call("get_scene_info", query="crat")
    assert [n["name"] for n in found["nodes"]] == ["crate"], found
    limited = call("get_scene_info", query="dup*", limit=1)
    assert limited["shown"] == 1 and limited["total"] > 1, limited
    for abstract in ("light", "constraint", "shape"):
        call("get_scene_info", node_type=abstract)
    expect_error("get_scene_info", "node type", node_type="notAType")
    return f"{info['total']} top nodes, joints={joints['total']}, query/limit ok"


def check_get_object_info() -> str:
    crate = assert_read_only("get_object_info", name="crate")
    assert crate["name"] == "|props|crate", crate
    assert crate["t"] == [2, 0, 0] and crate["parent"] == "props", crate
    mesh = crate["mesh"]
    assert mesh["verts"] == 8 and mesh["tris"] == 12 and len(mesh["materials"]) == 1, mesh
    assert "polyCube" in mesh["history"]["items"], mesh

    body = call("get_object_info", name="body")
    assert body["mesh"]["skin"] == {"name": "bodySkin", "influences": 3}, body

    root = call("get_object_info", name="root")
    assert root["joint"]["child_joints"] == 2, root
    assert root["anim"]["items"][0] == {"attr": "rotateZ", "keys": 2, "range": [1, 24]}, root

    expect_error("get_object_info", "|", name="dup")
    expect_error("get_object_info", "bmaya scene", name="nothing_here")
    expect_error("get_object_info", "bmaya scene", name="")
    return "transform, mesh, skin, joint, anim, ambiguous and missing names ok"


def check_execute_maya_code() -> str:
    result = call(
        "execute_maya_code",
        code="print('hello')\nresult = {'v': om.MVector(1, 2, 3), 'n': cmds.ls('crate')}",
    )
    assert result["stdout"] == "hello\n", result
    assert result["result"] == {"v": [1.0, 2.0, 3.0], "n": ["crate"]}, result
    assert result["truncated"] is False, result
    pasted = call("execute_maya_code", code="result = [np.float64(1.5), math.pi]")
    assert pasted["result"] == [1.5, 3.141592653589793], pasted

    big = call("execute_maya_code", code="print('x' * 20000)\nresult = list(range(5000))")
    assert big["truncated"] is True and len(big["stdout"]) < 8200, len(big["stdout"])
    assert isinstance(big["result"], str) and len(big["result"]) < 8200, len(big["result"])

    try:
        call("execute_maya_code", code="a = 1\nraise ValueError('boom')")
    except ValueError:
        frames = traceback.extract_tb(sys.exc_info()[2])
        assert frames[-1].filename == "<agent>" and frames[-1].lineno == 2, frames[-1]
    else:
        raise AssertionError("exception from user code was swallowed")

    expect_error("execute_maya_code", "code", code="  ")
    expect_error("execute_maya_code", "reloadTextures", code="cmds.ogs(reset=True)")
    return "stdout, result conversion, truncation, traceback line, ogs reset refusal ok"


def check_get_viewport_screenshot() -> str:
    cmds.file(modified=False)
    materials = sorted(cmds.ls(materials=True))
    single = assert_read_only("get_viewport_screenshot", max_size=400)
    assert single["offscreen"] is True and single["frames"] == [1], single
    assert (single["width"], single["height"]) == (400, 225), single
    assert Path(single["path"]).stat().st_size > 1000, single
    assert not cmds.file(query=True, modified=True), "the screenshot marked the scene modified"
    assert sorted(cmds.ls(materials=True)) == materials, "a stand-in material was left behind"
    assert not cmds.getAttr("defaultRenderGlobals.imageFilePrefix"), "render prefix not restored"

    made = cmds.camera(name="shot_side")[0]
    holders = [cmds.group(empty=True, name=f"shot_{side}") for side in ("ga", "gb")]
    twins = [cmds.parent(cmds.camera()[0], holder)[0] for holder in holders]
    try:
        expect_error("get_viewport_screenshot", "--camera shot_side1", camera="shot_side")
        twins = [cmds.rename(twin, "shot_twin1") for twin in twins]
        expect_error("get_viewport_screenshot", "bmaya scene", camera="shot_twin")
    finally:
        cmds.delete(made, *holders)
        cmds.file(modified=False)

    sheet = assert_read_only("get_viewport_screenshot", frames="1,12,24", camera="top")
    assert sheet["frames"] == [1, 12, 24] and sheet["camera"]["name"] == "top", sheet
    assert sheet["camera"]["width"] > 0 and sheet["unit"] == "cm" and sheet["up"] == "y", sheet
    assert Path(sheet["path"]).is_file(), sheet
    leftovers = [p.name for p in Path(sheet["path"]).parent.glob("offscreen-*")]
    assert not leftovers, leftovers
    assert cmds.currentTime(query=True) == 1.0, "the screenshot moved the current time"
    ranged = assert_read_only("get_viewport_screenshot", frames="1:24", max_size=300)
    assert len(ranged["frames"]) == 12 and ranged["requested"] == 24, ranged
    assert ranged["frames"][0] == 1 and ranged["frames"][-1] == 24, ranged
    zero = assert_read_only("get_viewport_screenshot", frames="0:2", max_size=300)
    assert zero["frames"] == [0, 1, 2], zero
    expect_error("get_viewport_screenshot", "0:30:2", frames="0-30")
    arcs = assert_read_only("get_viewport_screenshot", frames="1:24", trail="head", max_size=300)
    assert arcs["trail"]["nodes"] == ["head"] and arcs["trail"]["range"] == [1, 24], arcs
    assert arcs["trail"]["keys"] == [1, 5, 20, 24], arcs["trail"]
    expect_error("get_viewport_screenshot", "at most 4", trail="a,b,c,d,e")
    nod = assert_read_only("get_viewport_screenshot", clip="nod", max_size=300)
    assert nod["frames"] == [2, 3, 4] and nod["clip"] == "nod", nod
    expect_error("get_viewport_screenshot", "spin [1:24]", clip="missing")
    expect_error("get_viewport_screenshot", "--frames 12:18", clip="wave")
    expect_error("get_viewport_screenshot", "not both", clip="nod", frames="1")
    expect_error("get_viewport_screenshot", "camera", camera="crate")
    expect_error("get_viewport_screenshot", "aspect", aspect="wide")
    expect_error("get_viewport_screenshot", "light", light="moody")
    return f"offscreen frame {single['width']}x{single['height']} and contact sheet ok"


def check_render_frames() -> str:
    from bmaya_bridge.handlers import _sequence

    folder = WORK_DIR / "frames"
    cmds.currentTime(3)
    cmds.file(modified=False)
    first = assert_read_only(
        "render_frames", frames="1:5", count=3, folder=str(folder), max_size=200
    )
    assert (first["rendered"], first["total"], first["last_frame"]) == (3, 5, 3), first
    assert first["range"] == [1, 5] and first["step"] == 1 and first["fps"] == 24, first
    assert first["ms_per_frame"] >= 0 and first["width"] == 200, first
    rest = call("render_frames", frames="1:5", offset=3, count=3, folder=str(folder), max_size=200)
    assert (rest["rendered"], rest["last_frame"]) == (2, 5), rest
    names = sorted(path.name for path in folder.glob("frame_*.png"))
    assert names == [f"frame_{index:05d}.png" for index in range(5)], names
    assert cmds.currentTime(query=True) == 3, "render_frames moved the current time"
    assert not cmds.file(query=True, modified=True), "render_frames marked the scene modified"

    saved = _sequence.CHUNK_SECONDS
    _sequence.CHUNK_SECONDS = 0.0
    try:
        hurried = call("render_frames", frames="1:5", count=5, folder=str(WORK_DIR / "rush"))
    finally:
        _sequence.CHUNK_SECONDS = saved
    assert hurried["rendered"] == 1, hurried

    nod = call("render_frames", clip="nod", folder=str(WORK_DIR / "nod"), max_size=200)
    assert (nod["total"], nod["clip"], nod["range"]) == (3, "nod", [2, 4]), nod
    expect_error("render_frames", "past the last", frames="1:5", offset=9, folder=str(folder))
    expect_error("render_frames", "absolute folder", frames="1:5", folder="relative")
    return "chunks by offset, frame numbering, deadline, clip ok"


def make_texture(size: int, name: str) -> str:
    from PySide6 import QtGui

    image = QtGui.QImage(size, size, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(*TEXTURE_RED))
    path = (WORK_DIR / name).as_posix()
    assert image.save(path), path
    return path


def center_color(path: str) -> tuple[int, int, int]:
    from PySide6 import QtGui

    image = QtGui.QImage(path)
    return image.pixelColor(image.width() // 2, image.height() // 2).getRgb()[:3]


def close_to(color: tuple[int, int, int], expected: tuple[int, int, int], spread: int) -> bool:
    return all(abs(a - b) <= spread for a, b in zip(color, expected, strict=True))


def check_screenshot_looks() -> str:
    from bmaya_bridge.handlers import _offscreen

    cmds.file(new=True, force=True)
    card = cmds.polyPlane(name="look_card", width=10, height=10, axis=(0, 0, 1))[0]
    cmds.move(0, 0, -500, card)
    camera = cmds.camera(orthographic=True, orthographicWidth=4)[0]
    camera = cmds.rename(camera, "look_cam")
    cmds.move(0, 0, -480, camera)
    material = cmds.shadingNode("lambert", asShader=True, name="look_mat")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="look_matSG")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cmds.sets(card, edit=True, forceElement=engine)
    texture = cmds.shadingNode("file", asTexture=True, name="look_tex")
    cmds.connectAttr(texture + ".outColor", material + ".color")
    cmds.setAttr(texture + ".fileTextureName", make_texture(8192, "big.png"), type="string")
    cmds.setAttr("defaultResolution.width", 1024)
    cmds.setAttr("defaultResolution.height", 1024)
    cmds.file(modified=False)
    try:
        nodes = sorted(cmds.ls())
        lighting = cmds.getAttr("hardwareRenderingGlobals.lightingMode")
        clamp = cmds.getAttr("hardwareRenderingGlobals.enableTextureMaxRes")
        prefs = cmds.colorManagementPrefs
        output = (
            prefs(query=True, outputTransformEnabled=True, outputTarget="renderer"),
            prefs(query=True, outputTransformName=True, outputTarget="renderer"),
        )

        square = assert_read_only("get_viewport_screenshot", camera="look_cam", max_size=300)
        assert (square["width"], square["height"]) == (300, 300), square
        wide = assert_read_only(
            "get_viewport_screenshot", camera="look_cam", max_size=320, aspect="16:9"
        )
        assert (wide["width"], wide["height"]) == (320, 180), wide
        full_hd = assert_read_only(
            "get_viewport_screenshot", camera="look_cam", max_size=1920, aspect="16:9"
        )
        assert (full_hd["width"], full_hd["height"]) == (1920, 1080), full_hd
        assert any(center_color(full_hd["path"])), "the 1920x1080 picture is black"

        enable = "hardwareRenderingGlobals.multiSampleEnable"
        count = "hardwareRenderingGlobals.multiSampleCount"
        sorting = "hardwareRenderingGlobals.transparencyAlgorithm"
        names = cmds.attributeQuery(
            "transparencyAlgorithm", node="hardwareRenderingGlobals", listEnum=True
        )
        assert names[0].split(":")[3] == "Depth Peeling", names
        cmds.setAttr(enable, False)
        cmds.setAttr(count, 2)
        cmds.setAttr(sorting, 1)
        with _offscreen.picture_settings({}):
            assert cmds.getAttr(enable) is True and cmds.getAttr(count) == 4
            assert cmds.getAttr(sorting) == 3
        assert cmds.getAttr(enable) is False and cmds.getAttr(count) == 2
        assert cmds.getAttr(sorting) == 1
        held = {"state": {"set": [f"{count}=2"]}}
        with _offscreen.picture_settings(held, [(sorting, 1)]):
            assert cmds.getAttr(enable) is True and cmds.getAttr(count) == 2
            assert cmds.getAttr(sorting) == 1
        assert cmds.getAttr(enable) is False

        unlit = assert_read_only("get_viewport_screenshot", camera="look_cam", light="unlit")
        assert unlit["light"] == "unlit", unlit
        color = center_color(unlit["path"])
        assert close_to(color, TEXTURE_RED, 6), f"unlit 8192 texture drawn as {color}"
        assert unlit["view"] == _offscreen.view_for("unlit") != "none", unlit
        managed = prefs(query=True, cmEnabled=True)
        prefs(edit=True, cmEnabled=False)
        try:
            raw = call("get_viewport_screenshot", camera="look_cam", light="unlit")
        finally:
            prefs(edit=True, cmEnabled=managed)
        assert raw["view"] == "none", raw

        expect_error("get_viewport_screenshot", "no lights", camera="look_cam", light="scene")
        sun = cmds.directionalLight()
        cmds.file(modified=False)
        try:
            for light in ("soft", "scene", ""):
                shot = assert_read_only("get_viewport_screenshot", camera="look_cam", light=light)
                color = center_color(shot["path"])
                assert color[0] > 2 * color[1], f"{light or 'default'} light lost texture: {color}"
        finally:
            cmds.delete(cmds.listRelatives(sun, parent=True))
            cmds.file(modified=False)

        assert sorted(cmds.ls()) == nodes, "the screenshot left nodes behind"
        assert not cmds.file(query=True, modified=True), "the screenshot marked the scene modified"
        assert cmds.getAttr("hardwareRenderingGlobals.lightingMode") == lighting
        assert cmds.getAttr("hardwareRenderingGlobals.enableTextureMaxRes") == clamp
        assert output == (
            prefs(query=True, outputTransformEnabled=True, outputTarget="renderer"),
            prefs(query=True, outputTransformName=True, outputTarget="renderer"),
        ), "renderer output transform not restored"
    finally:
        cmds.delete(card, camera, material, engine, texture)
        cmds.setAttr("defaultResolution.width", 960)
        cmds.setAttr("defaultResolution.height", 540)
    return "render aspect, --aspect, unlit colors of an 8192 texture, soft and scene light ok"


def half_cards(name: str, near_first: bool) -> str:
    """Two crossing half-transparent cards in one mesh: red in front, blue behind."""

    def card(part: str, x: float, z: float, u: float) -> str:
        node = cmds.polyPlane(name=part, width=4, height=4, sx=1, sy=1, axis=(0, 0, 1))[0]
        cmds.move(x, 0, z, node)
        cmds.polyEditUV(node + ".map[*]", scaleU=0.45, pivotU=0, pivotV=0)
        cmds.polyEditUV(node + ".map[*]", u=u + 0.02, v=0)
        return node

    near = card(name + "_near", 0, 1, 0.0)
    far = card(name + "_far", 1.5, -1, 0.5)
    parts = (near, far) if near_first else (far, near)
    return cmds.polyUnite(*parts, constructionHistory=False, name=name)[0]


def check_depth_peeling() -> str:
    from PySide6 import QtGui

    cmds.file(new=True, force=True)
    image = QtGui.QImage(256, 256, QtGui.QImage.Format_ARGB32)
    image.fill(QtGui.QColor(0, 0, 255, 128))
    painter = QtGui.QPainter(image)
    painter.fillRect(0, 0, 128, 256, QtGui.QColor(255, 0, 0, 128))
    painter.end()
    path = (WORK_DIR / "halves.png").as_posix()
    assert image.save(path), path
    texture = cmds.shadingNode("file", asTexture=True, name="peel_tex")
    cmds.setAttr(texture + ".fileTextureName", path, type="string")
    material = cmds.shadingNode("lambert", asShader=True, name="peel_mat")
    cmds.connectAttr(texture + ".outColor", material + ".color")
    cmds.connectAttr(texture + ".outTransparency", material + ".transparency")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="peel_matSG")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cards = half_cards("peel_cards", near_first=True)
    cmds.sets(cards, edit=True, forceElement=engine)
    cmds.file(modified=False)
    place = {"at": [0.75, 0, 12], "to": [0.75, 0, 0], "fov": 40}
    sorting = "hardwareRenderingGlobals.transparencyAlgorithm=1"
    peeled = center_color(assert_read_only("get_viewport_screenshot", camera=place)["path"])
    sorted_ = center_color(
        call("get_viewport_screenshot", camera=place, state={"set": [sorting]})["path"]
    )
    # Red in front of blue: the overlap stays red under depth peeling, turns blue when sorted.
    assert peeled[0] > peeled[2], f"depth peeling drew the overlap {peeled}"
    assert sorted_[2] > sorted_[0], f"object sorting drew the overlap {sorted_}; check is stale"
    return f"overlap of one mesh: peeled {peeled}, object sorting {sorted_}"


def red_cube(name: str, size: float, at: tuple[float, float, float]) -> str:
    cube = cmds.polyCube(name=name, width=size, height=size, depth=size)[0]
    cmds.move(*at, cube)
    material = cmds.shadingNode("lambert", asShader=True, name=name + "_mat")
    cmds.setAttr(material + ".color", 1, 0, 0, type="double3")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "_SG")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cmds.sets(cube, edit=True, forceElement=engine)
    return cube


def red_at(path: str, x: float, y: float) -> bool:
    from PySide6 import QtGui

    image = QtGui.QImage(path)
    red, green, _, _ = image.pixelColor(int(image.width() * x), int(image.height() * y)).getRgb()
    return red > 100 and red > 2 * green


def check_placed_camera() -> str:
    cmds.file(new=True, force=True)
    kept = red_cube("place_far", 2, (0, 0, -3))
    red_cube("place_other", 2, (3, 0, 0))
    twin = cmds.instance(kept, name="place_twin")[0]
    cmds.move(-3, 0, 0, twin)
    cmds.file(modified=False)
    nodes = sorted(cmds.ls())

    plan = {"at": [0, 100, 0], "to": [0, 0, 0], "width": 10}
    top = assert_read_only("get_viewport_screenshot", camera=plan, aspect="1:1", light="unlit")
    assert red_at(top["path"], 0.5, 0.2) and not red_at(top["path"], 0.5, 0.8), "-Z is not up"
    assert red_at(top["path"], 0.8, 0.5) and red_at(top["path"], 0.2, 0.5), top
    alone = assert_read_only(
        "get_viewport_screenshot", camera=plan, aspect="1:1", light="unlit", only="place_far"
    )
    assert alone["only"] == {"hidden": 1}, alone
    assert not red_at(alone["path"], 0.8, 0.5), "--only left another cube in the picture"
    assert red_at(alone["path"], 0.2, 0.5), "--only hid an instance of a kept shape"
    assert cmds.getAttr("place_otherShape.visibility"), "--only did not show it again"
    looked = top["camera"]
    assert looked["position"] == [0, 100, 0] and looked["target"] == [0, 0, 0], looked
    assert looked["width"] == 10 and looked["rotation"] == [-90, 0, 0], looked
    side = {"at": [0, 0, 30], "to": [0, 0, -3], "fov": 20}
    near = assert_read_only("get_viewport_screenshot", camera=side, aspect="16:9", light="unlit")
    assert red_at(near["path"], 0.5, 0.5) and not red_at(near["path"], 0.1, 0.5), "fov 20 missed"
    seen = near["camera"]
    assert abs(seen["fov"] - 20) < 1e-3 and seen["near"] > 0 and seen["far"] > 33, seen
    again = {"at": seen["position"], "to": seen["target"], **seen}
    replay = assert_read_only("get_viewport_screenshot", camera=again, aspect="16:9")
    assert {**replay["camera"], "name": ""} == {**seen, "name": ""}, (replay["camera"], seen)
    assert sorted(cmds.ls()) == nodes, "the placed camera was left behind"
    assert not cmds.file(query=True, modified=True), "the placed camera marked the scene modified"

    cmds.file(new=True, force=True)
    cmds.currentUnit(linear="m")
    red_cube("place_metres", 1000, (0, 0, 0))
    # Past a new camera's far plane of 10000.
    far = {"at": [0, 0, 30000], "to": [0, 0, 0], "fov": 10}
    metres = assert_read_only("get_viewport_screenshot", camera=far, aspect="1:1", light="unlit")
    assert red_at(metres["path"], 0.5, 0.5), "a cube 30 km away was clipped"
    cmds.file(new=True, force=True)
    return "plan view with -Z up, fov, a metres scene 30 km away, nothing left behind ok"


def day_values(up: str, scene_light: bool) -> tuple[int, int, int]:
    """Lit ground, cast shadow and the tower's face away from the sun under --light day.

    The scene is built Y-up inside a group that a Z-up scene turns upright, so the values
    must not depend on the up axis.
    """
    from bmaya_bridge.handlers import _sampling
    from bmaya_bridge.projection import project

    cmds.file(new=True, force=True)
    cmds.upAxis(axis=up, rotateView=True)
    world = cmds.group(empty=True, name="day_world")
    ground = cmds.polyPlane(name="day_ground", width=30, height=30)[0]
    tower = cmds.polyCube(name="day_tower", width=2, height=6, depth=2)[0]
    cmds.move(0, 3, 0, tower)
    cmds.rotate(0, 45, 0, tower)
    material = cmds.shadingNode("lambert", asShader=True, name="day_grey")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="day_greySG")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cmds.sets([ground, tower], edit=True, forceElement=engine)
    camera = cmds.camera(name="day_cam")[0]
    cmds.move(0, 20, 20, camera)
    cmds.viewLookAt(camera, position=(0, 0, 0))
    placed = [ground, tower, camera]
    if scene_light:
        sun = cmds.directionalLight(intensity=1.0)
        placed.append(cmds.listRelatives(sun, parent=True)[0])
        cmds.rotate(-90, 0, 0, placed[-1])
    cmds.parent(placed, world)
    if up == "z":
        cmds.rotate(90, 0, 0, world)
    camera = "day_world|" + camera
    cmds.file(modified=False)
    nodes = sorted(cmds.ls())

    shot = assert_read_only(
        "get_viewport_screenshot", camera=camera, light="day", max_size=600, aspect="1:1"
    )
    assert shot["light"] == "day", shot
    assert sorted(cmds.ls()) == nodes, "the day light left nodes behind"
    assert not cmds.file(query=True, modified=True), "the day light marked the scene modified"
    if scene_light:
        assert cmds.getAttr(sun + ".visibility"), "the scene's light stayed hidden"
    size = shot["width"], shot["height"]
    view = _sampling.camera_view(camera, *size)

    def value_at(x: float, y: float, z: float) -> int:
        point = (x, -z, y) if up == "z" else (x, y, z)
        column, row = project(point, view, *size)
        return pixel(shot["path"], int(column), int(row))[0]

    # The sun comes from the camera's left and front; the tower's shadow falls right, back.
    return value_at(-4.0, 0.0, 3.0), value_at(3.5, 0.0, -2.0), value_at(0.7, 3.0, 0.7)


def check_day_light() -> str:
    try:
        lit, shadow, away = day_values("y", scene_light=False)
        assert lit > shadow + 40, f"no cast shadow: lit ground {lit}, shadow {shadow}"
        assert abs(away - shadow) > 15, f"face away from the sun {away} reads as shadow {shadow}"
        for up, scene_light in (("y", True), ("z", False), ("z", True)):
            values = day_values(up, scene_light)
            spread = max(abs(a - b) for a, b in zip(values, (lit, shadow, away), strict=True))
            assert spread <= 3, f"{up}-up, scene light {scene_light}: {values}"
        return f"lit ground {lit}, cast shadow {shadow}, away face {away}; Y and Z up, scene light"
    finally:
        cmds.file(new=True, force=True)
        cmds.upAxis(axis="y", rotateView=True)


def check_bm_material() -> str:
    cmds.file(new=True, force=True)
    card = cmds.polyPlane(name="mat_card", width=10, height=10, axis=(0, 0, 1))[0]
    camera = cmds.rename(cmds.camera(orthographic=True, orthographicWidth=4)[0], "mat_cam")
    cmds.move(0, 0, 20, camera)
    prefs = cmds.colorManagementPrefs
    space = prefs(query=True, renderingSpaceName=True)
    assert space == "ACEScg", space
    seen = []
    try:
        for rendering in ("ACEScg", "scene-linear Rec.709-sRGB"):
            prefs(edit=True, renderingSpaceName=rendering)
            for color, pixel in (("#808080", (128, 128, 128)), ("#c82828", (200, 40, 40))):
                name = f"mat_{len(seen)}"
                made = bm_run(f"result = bm.material('{name}', '{color}')")
                assert made == name and cmds.objExists(name + "SG"), made
                cmds.sets(card, edit=True, forceElement=name + "SG")
                shot = call("get_viewport_screenshot", camera=camera, light="unlit", max_size=200)
                seen.append(center_color(shot["path"]))
                assert close_to(seen[-1], pixel, 3), f"{color} in {rendering} shot as {seen[-1]}"
    finally:
        prefs(edit=True, renderingSpaceName=space)

    assert bm_run("result = bm.material('mat_1', (0.787, 0.157, 0.157))") == "mat_1"
    expect_error(
        "execute_maya_code",
        "colour #c82828, not colour #c82830",
        code=("bm.material('mat_1', '#c82830')"),
    )
    expect_error("execute_maya_code", "not a lambert", code="bm.material('mat_card', '#ffffff')")
    expect_error("execute_maya_code", "one of the two", code="bm.material('mat_9')")
    expect_error("execute_maya_code", "Bad colour", code="bm.material('mat_9', (200, 40, 40))")
    texture = make_texture(64, "material.png")
    code = f"result = bm.material('mat_tex', texture='{texture}')"
    assert bm_run(code) == bm_run(code) == "mat_tex"
    expect_error("execute_maya_code", "texture", code="bm.material('mat_tex', '#c83c28')")
    cmds.sets(card, edit=True, forceElement="mat_texSG")
    shot = call("get_viewport_screenshot", camera=camera, light="unlit", max_size=200)
    assert close_to(center_color(shot["path"]), TEXTURE_RED, 6), center_color(shot["path"])
    cmds.file(new=True, force=True)
    return f"unlit pixels {seen} in ACEScg and linear Rec.709, same look reused, texture ok"


def check_scene_materials() -> str:
    cmds.file(new=True, force=True)
    whole = cmds.polyCube(name="mat_whole")[0]
    parts = cmds.polyCube(name="mat_parts")[0]
    bm_run("bm.material('red', '#c82828')\nbm.material('spare', '#808080')")
    cmds.sets(whole, edit=True, forceElement="redSG")
    green = bm_run("result = bm.material('green', (0, 1, 0))")
    cmds.sets(parts + ".f[0:1]", edit=True, forceElement=green + "SG")
    missing = cmds.shadingNode("file", asTexture=True)
    cmds.setAttr(missing + ".fileTextureName", "C:/nowhere/wood.png", type="string")
    wood = cmds.shadingNode("phong", asShader=True, name="wood")
    cmds.connectAttr(missing + ".outColor", wood + ".color")
    try:
        report = assert_read_only("get_scene_info", materials=True)
        assert report["space"] == "ACEScg", report
        rows = {row["name"]: row for row in report["materials"]["items"]}
        assert sorted(rows) == ["green", "openPBR_shader1", "red", "spare", "wood"], sorted(rows)
        assert report["materials"]["total"] == 5 and report["unused"] == 2, report
        red = rows["red"]
        assert red["type"] == "lambert" and red["color"]["screen"] == "#c82828", red
        assert red["color"]["stored"] == [0.3623, 0.0603, 0.0327], red
        assert red["assigned"] == {"items": ["mat_whole"], "shown": 1, "total": 1}, red
        assert "faces" not in red and red["texture"] is None, red
        assert rows["green"]["faces"] and rows["openPBR_shader1"]["faces"], rows
        assert rows["openPBR_shader1"]["assigned"]["items"] == ["mat_parts"], rows
        assert rows["wood"]["color"] is None, rows["wood"]
        assert rows["wood"]["texture"] == {"path": "C:/nowhere/wood.png", "found": False}
        assert rows["spare"]["assigned"]["total"] == 0, rows["spare"]
        limited = call("get_scene_info", materials=True, query="re", limit=1)
        assert limited["materials"]["shown"] == 1 and limited["materials"]["total"] == 3, limited
    finally:
        cmds.file(new=True, force=True)
    return f"{report['materials']['total']} materials, {report['unused']} unused, faces, textures"


def check_audit_mesh() -> str:
    cmds.select("crate", replace=True)
    by_selection = assert_read_only("audit_mesh")
    assert by_selection["source"] == "selection" and by_selection["total"] == 1, by_selection

    report = call("audit_mesh", names="pCube7, clean_box")
    broken, clean = report["meshes"]
    issues = " | ".join(broken["issues"])
    for expected in (
        "1 n-gons",
        "non-manifold edges",
        "zero-area faces",
        "no UVs",
        "no material",
        "unfrozen transform",
        "default name 'pCube7'",
    ):
        assert expected in issues, f"{expected!r} missing from {issues}"
    assert clean["issues"] == [], clean
    assert report["totals"]["with_issues"] == 1, report

    cmds.select(clear=True)
    whole = assert_read_only("audit_mesh")
    assert whole["source"] == "scene" and whole["total"] >= 6, whole
    cmds.select("persp", replace=True)
    no_mesh_picked = assert_read_only("audit_mesh")
    assert no_mesh_picked["source"] == "scene" and no_mesh_picked["total"] == whole["total"]
    cmds.select(clear=True)
    expect_error("audit_mesh", "bmaya scene", names="missing_mesh")
    numbers = check_audit_numbers()
    shapes = check_audit_shapes()
    return (
        f"broken mesh flagged ({len(broken['issues'])} issues), clean mesh clean; {numbers}; "
        f"{shapes}"
    )


def mirrored_box(name: str) -> str:
    box = cmds.polyCube(name=name, constructionHistory=False)[0]
    cmds.setAttr(box + ".scaleX", -1)
    cmds.makeIdentity(box, apply=True, scale=True)
    return box


def check_audit_shapes() -> str:
    made = []
    try:
        stray = cmds.polyCube(name="audit_stray", constructionHistory=False)[0]
        made.append(stray)
        for index in range(2):
            old = cmds.polySphere(constructionHistory=False)[0]
            shape = cmds.parent(
                cmds.listRelatives(old, shapes=True)[0], stray, shape=True, relative=True
            )
            cmds.setAttr(shape[0] + ".intermediateObject", True)
            cmds.rename(shape[0], f"audit_old{index}")
            cmds.delete(old)
        cmds.polyColorSet(stray, create=True, colorSet="dirt")
        entry = assert_read_only("audit_mesh", names=stray)["meshes"][0]
        assert (
            "2 unused intermediate shapes, left from earlier versions: audit_old0, audit_old1"
            in entry["issues"]
        ), entry
        assert entry["color_sets"] == ["dirt"], entry

        flipped = mirrored_box("audit_flagged")
        made.append(flipped)
        issues = call("audit_mesh", names=flipped)["meshes"][0]["issues"]
        assert any("opposite flag over inside-out faces" in issue for issue in issues), issues
        assert "normals point inward" not in issues, issues

        shared = cmds.polyCube(name="audit_shared", constructionHistory=False)[0]
        copy = cmds.instance(shared, name="audit_shared_copy")[0]
        made += [shared, copy]
        issues = call("audit_mesh", names=shared)["meshes"][0]["issues"]
        assert "audit_sharedShape is instanced under 2 transforms" in issues, issues

        faced = cmds.polyCube(name="audit_faced", constructionHistory=False)[0]
        made.append(faced)
        cmds.sets(faced + ".f[0:2]", edit=True, forceElement="box_matSG")
        issues = call("audit_mesh", names=faced)["meshes"][0]["issues"]
        assert not any(issue.startswith("construction history") for issue in issues), issues

        from bmaya_bridge.handlers._shapes import preflight

        blocking, rest = preflight(["|audit_flagged", "|audit_stray"])
        assert len(blocking) == 1 and blocking[0].startswith("audit_flagged: "), blocking
        assert len(rest) == 1 and rest[0].startswith("audit_stray: 2 unused"), rest

        frozen = cmds.polyCube(name="audit_frozen", constructionHistory=False)[0]
        made.append(frozen)
        cmds.polyNormalPerVertex(frozen + ".vtx[*]", freezeNormal=True)
        assert call("audit_mesh", names=frozen)["meshes"][0]["locked_normals"] == 24
        _, rest = preflight([frozen])
        assert rest[0].startswith("audit_frozen: 24 locked normals: "), rest
        cmds.polyNormalPerVertex(frozen, unFreezeNormal=True)
        assert preflight([frozen]) == ([], []), "the hint's call did not unlock the normals"
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return "stray, opposite and instanced shapes flagged, locked normals before export"


def check_audit_numbers() -> str:
    report = call("audit_mesh", names="clean_box")
    clean = report["meshes"][0]
    assert clean["faces"] == {"tris": 0, "quads": 6, "ngons": 0}, clean
    assert clean["size"] == [1, 1, 1], clean

    crate = call("get_object_info", name="crate")
    assert crate["size"] == [1, 1, 1] and crate["pivot"] == [2, 0, 0], crate

    made = []
    try:
        inward = cmds.polyCube(name="audit_inward", constructionHistory=False)[0]
        made.append(inward)
        cmds.polyNormal(inward, normalMode=0, userNormalMode=0, constructionHistory=False)
        issues = call("audit_mesh", names=inward)["meshes"][0]["issues"]
        assert "normals point inward" in issues, issues

        turned = cmds.polyCube(name="audit_turned", constructionHistory=False)[0]
        made.append(turned)
        cmds.polyNormal(turned + ".f[0]", normalMode=0, userNormalMode=0, constructionHistory=False)
        issues = call("audit_mesh", names=turned)["meshes"][0]["issues"]
        assert "1 faces with flipped winding" in issues, issues
        assert "normals point inward" not in issues, issues

        pair = [cmds.polyCube(constructionHistory=False)[0] for _ in range(2)]
        stacked = cmds.polyUnite(pair, constructionHistory=False, name="audit_stacked")[0]
        made.append(stacked)
        entry = assert_read_only("audit_mesh", names=stacked)["meshes"][0]
        assert any("UVs overlap" in issue for issue in entry["issues"]), entry

        mirrored = cmds.polyCube(name="audit_mirrored", constructionHistory=False)[0]
        made.append(mirrored)
        even = assert_read_only("audit_mesh", names=mirrored, symmetry="x")["meshes"][0]
        assert even["symmetry"] == {"axis": "x", "at": 0, "matched": 8, "unmatched": 0}, even
        cmds.move(0, 0.3, 0, mirrored + ".vtx[0]", relative=True)
        uneven = call("audit_mesh", names=mirrored, symmetry="x")["meshes"][0]
        assert uneven["symmetry"]["unmatched"] == 2, uneven
        assert len(uneven["symmetry"]["sample"]) == 2, uneven
        assert "2 verts without a mirror twin across x" in uneven["issues"], uneven
        expect_error("audit_mesh", "--symmetry", names=mirrored, symmetry="w")
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return "face kinds, size, pivot, inward and flipped normals, UV overlap, symmetry ok"


def pixel(path: str, x: int, y: int) -> tuple[int, int, int]:
    from PySide6 import QtGui

    return QtGui.QImage(path).pixelColor(x, y).getRgb()[:3]


def check_get_model_views() -> str:
    from bmaya_bridge import softrender
    from bmaya_bridge.handlers._common import hex_color

    outer = cmds.polyCube(name="views_outer", width=2, height=2, depth=2)[0]
    inner = cmds.polyCube(name="views_inner", width=0.5, height=0.5, depth=0.5)[0]
    dense = cmds.polySphere(name="views_dense", subdivisionsX=200, subdivisionsY=200)[0]
    cmds.select(clear=True)
    cmds.file(modified=False)
    names = f"{outer},{inner}"
    try:
        nodes = sorted(cmds.ls())
        sheet = assert_read_only("get_model_views", names=names, max_size=800)
        assert sheet["width"] == 800 and 800 < sheet["height"] < 860, sheet
        assert pixel(sheet["path"], 790, 4) == softrender.BACKGROUND, "the legend covers the tiles"
        swatches = {pixel(sheet["path"], 20, sheet["height"] - up) for up in range(1, 40)}
        assert softrender.part_color(0) in swatches, f"no legend under the tiles: {swatches}"
        assert sheet["views"] == ["front", "right", "top", "persp"], sheet
        assert sheet["size"] == [2, 2, 2] and sheet["wire"] is True, sheet
        assert sheet["parts"][0] == {"name": outer, "color": hex_color(softrender.part_color(0))}, (
            sheet
        )
        assert sheet["shown"] == 2 and sheet["total"] == 2, sheet
        red, _, blue = pixel(sheet["path"], 170, 230)
        assert blue > red + 60, f"the front tile does not show the outer part's color: {red} {blue}"

        shape = assert_read_only(
            "get_model_views", names=names, style="silhouette", views="front", max_size=400
        )
        assert pixel(shape["path"], 200, 200) == (20, 20, 20), shape
        assert "parts" not in shape and shape["wire"] is False, shape

        cut = assert_read_only("get_model_views", names=names, section="x", max_size=900)
        assert cut["views"][-1] == "section x=0" and cut["section"] == {"axis": "x", "at": 0}, cut
        assert cut["width"] == 900 and 600 < cut["height"] < 660, cut
        red, _, blue = pixel(cut["path"], 450, 450)
        assert red > blue, f"the cut does not show the inner part: {red} {blue}"

        whole = assert_read_only("get_model_views", names=names, views="all", style="xray")
        assert len(whole["views"]) == 8 and whole["style"] == "xray", whole

        heavy = assert_read_only("get_model_views", names=dense, max_size=800)
        assert heavy["wire"] is False and "edges left out" in heavy["note"], heavy

        shaded = assert_read_only(
            "get_model_views", names=names, style="shaded", light="soft", views="front,persp"
        )
        assert shaded["offscreen"] is True and shaded["light"] == "soft", shaded
        assert (shaded["width"], shaded["height"]) == (1600, 800), shaded
        assert max(pixel(shaded["path"], 400, 400)) > 100, "the shaded tile is empty"
        check_shaded_hides_the_rest(inner)

        tower = cmds.polyCube(name="views_tower")[0]
        cmds.scale(1, 1, 4, tower)
        cmds.upAxis(axis="z")
        try:
            turned = call(
                "get_model_views", names=tower, views="front,top", section="y", max_size=900
            )
            assert turned["up"] == "z" and turned["views"][-1] == "section y=0", turned
            background = softrender.BACKGROUND
            assert pixel(turned["path"], 150, 45) != background, "front does not look along Y"
            assert pixel(turned["path"], 45, 150) == background, "front shows the tower lying"
            assert pixel(turned["path"], 345, 150) != background, "top does not look down Z"
            assert pixel(turned["path"], 750, 45) != background, "the section lost the tower"
            assert pixel(turned["path"], 645, 150) == background, "the section is not upright"
        finally:
            cmds.upAxis(axis="y")
            cmds.delete(tower)
            cmds.select(clear=True)
            cmds.file(modified=False)

        assert sorted(cmds.ls()) == nodes, "views left nodes behind"
        assert not cmds.file(query=True, modified=True), "views marked the scene modified"

        check_material_views(outer, inner)
        check_weight_views()
        check_compare_views(outer)
        check_views_without_geometry(outer)

        expect_error("get_model_views", "--views", names=names, views="front,under")
        expect_error("get_model_views", "--style", names=names, style="cartoon")
        expect_error("get_model_views", "--section", names=names, section="w")
        expect_error("get_model_views", "inside that span", names=names, section="x=5")
        expect_error("get_model_views", "--style shaded", names=names, light="soft")
        expect_error("get_model_views", "bmaya scene", names="missing_mesh")

        cmds.currentUnit(linear="m")
        try:
            big = cmds.polyCube(name="views_metres", width=2, height=2, depth=2)[0]
            metric = call("get_model_views", names=big, views="front", section="x=0.5")
            assert metric["size"] == [2, 2, 2] and metric["section"]["at"] == 0.5, metric
            blue = color_count(metric["path"], softrender.part_color(0), 60)
            assert blue > 0.05 * metric["width"] ** 2, blue
            Path(metric["path"]).unlink()
            cmds.delete(big)
        finally:
            cmds.currentUnit(linear="cm")
    finally:
        cmds.delete(outer, inner, dense)
    return "parts, silhouette, section, xray, dense mesh without edges, shaded, metres ok"


def check_material_views(outer: str, inner: str) -> None:
    for name, color in (("views_red", (1, 0, 0)), ("views_green", (0, 1, 0))):
        shader = cmds.shadingNode("lambert", asShader=True, name=name)
        cmds.setAttr(shader + ".color", *color, type="double3")
        cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
        cmds.connectAttr(shader + ".outColor", name + "SG.surfaceShader")
    cmds.sets(outer + ".f[0:2]", edit=True, forceElement="views_redSG")
    cmds.sets(outer + ".f[3:5]", edit=True, forceElement="views_greenSG")
    cmds.sets(inner, edit=True, forceElement="views_greenSG")
    try:
        sheet = assert_read_only(
            "get_model_views", names=f"{outer},{inner}", style="materials", max_size=800
        )
        names = [part["name"] for part in sheet["parts"]]
        assert names == ["views_green", "views_red"], sheet
        assert [part["meshes"] for part in sheet["parts"]] == [2, 1], sheet
        assert sheet["shown"] == 2 and sheet["total"] == 2 and sheet["meshes"] == 2, sheet
        assert sheet["parts"][0]["color"] != sheet["parts"][1]["color"], sheet
    finally:
        cmds.sets(outer, inner, edit=True, forceElement="initialShadingGroup")
        cmds.delete("views_red", "views_green", "views_redSG", "views_greenSG")


def triangles_of(*meshes: str) -> int:
    return sum(cmds.polyEvaluate(mesh, triangle=True) for mesh in meshes)


def check_named_alone() -> None:
    """The names a refusal offers are taken, for two shapes under one transform and one nested."""
    outer = cmds.polyCube(name="alone_outer")[0]
    second = cmds.polyCube(name="alone_second")[0]
    shape = cmds.listRelatives(second, shapes=True)[0]
    cmds.parent(shape, outer, shape=True, relative=True)
    cmds.delete(second)
    inner = cmds.parent(cmds.polyCube(name="alone_inner")[0], outer)[0]
    try:
        hint = expect_error("diff_mesh", "alone_inner", name=outer).hint
        offered = hint.removeprefix("Name one of them: ").rstrip(".").split(", ")
        assert len(set(offered)) == 3 and inner in offered, hint
        for name in offered:
            assert call("diff_mesh", name=name, mark=True)["marked"], name
    finally:
        cmds.delete(outer)


def check_compare_views(outer: str) -> None:
    from bmaya_bridge.handlers import views_compare

    wide = cmds.duplicate(outer, name="views_wide")[0]
    cmds.scale(1.5, 1, 1, wide)
    cmds.move(5, 0, 0, wide)
    try:
        both = assert_read_only(
            "get_model_views",
            names=outer,
            compare=wide,
            style="silhouette",
            views="front,right",
            max_size=900,
        )
        assert both["width"] == 900 and 450 < both["height"] < 660, both
        found = both["compare"]
        assert found["first"] == outer and found["second"] == wide, found
        assert found["moved"] == [-5, 0, 0], found
        assert abs(found["differ"]["front"] - 1 / 3) < 0.03, found
        assert found["differ"]["right"] < 0.02, found
        orange = color_count(both["path"], views_compare.ONLY_SECOND, 40)
        assert orange > 0.01 * 900 * 600, "no orange"

        call("diff_mesh", name=outer, mark=True)
        cmds.move(0, 1, 0, outer + ".vtx[2:3]", relative=True)
        edit = assert_read_only(
            "get_model_views", names=outer, compare="mark", views="front", max_size=600
        )
        assert edit["compare"]["second"] == f"{outer} (mark)", edit
        assert "moved" not in edit["compare"], edit
        assert edit["compare"]["differ"]["front"] > 0.1, edit
        cmds.move(0, -1, 0, outer + ".vtx[2:3]", relative=True)

        ell = [(2, 0, 0), (2, 1, 0), (1, 1, 0), (1, 2, 0), (0, 2, 0), (0, 0, 0)]
        concave = cmds.polyCreateFacet(point=ell, name="views_ell", constructionHistory=False)[0]
        call("diff_mesh", name=concave, mark=True)
        same = assert_read_only(
            "get_model_views", names=concave, compare="mark", views="front", style="silhouette"
        )
        assert same["compare"]["differ"]["front"] == 0, same["compare"]
        cmds.delete(concave)
        tall = assert_read_only(
            "get_model_views", names=outer, compare=wide, views="all", max_size=800
        )
        # Two views to a line of tiles that are not smaller than 300 px.
        assert tall["width"] == 1800 and tall["height"] < 1300, tall

        saved = views_compare.MAX_WORK
        try:
            views_compare.MAX_WORK = 3 * 2 * triangles_of(outer, wide)
            expect_error("get_model_views", "--views front,right.", names=outer, compare=wide)
            views_compare.MAX_WORK = 1
            hint = expect_error(
                "get_model_views", "--style shaded", names=outer, compare=wide, views="front"
            ).hint
            assert "fewer" not in hint and wide in hint, hint
        finally:
            views_compare.MAX_WORK = saved
        expect_error("get_model_views", "no mark", names=wide, compare="mark")
        expect_error(
            "get_model_views",
            "--compare draws parts, xray",
            names=outer,
            compare=wide,
            style="shaded",
        )
        expect_error("get_model_views", "one mesh", names=f"{outer},{wide}", compare="mark")
    finally:
        cmds.delete(wide)


def check_shaded_hides_the_rest(inner: str) -> None:
    """A plane behind `inner` fills the corners of its front tile only while it shows."""
    back = cmds.polyPlane(name="views_back", width=20, height=20, axis=(0, 0, 1))[0]
    cmds.move(0, 0, -5, back)
    shape = cmds.listRelatives(back, shapes=True)[0]
    cmds.select(clear=True)
    cmds.file(modified=False)
    try:
        rows = assert_read_only(
            "get_model_views",
            names=inner,
            style="shaded",
            views="front",
            light="soft",
            max_size=800,
            rows=["", f"{shape}.visibility=on"],
        )
        assert rows["hidden"] >= 3, rows
        hidden = pixel(rows["path"], 385, 200)
        shown = pixel(rows["path"], 385, 600)
        assert max(abs(a - b) for a, b in zip(hidden, shown, strict=True)) > 30, (hidden, shown)
        assert cmds.getAttr(shape + ".visibility"), "the plane stayed hidden"
        assert cmds.getAttr("views_outerShape.visibility"), "the outer cube stayed hidden"
        assert not cmds.file(query=True, modified=True), "shaded marked the scene modified"
    finally:
        cmds.delete(back)
        cmds.file(modified=False)


def check_views_without_geometry(outer: str) -> None:
    hollow = cmds.polyCube(name="views_hollow", constructionHistory=False)[0]
    bone = cmds.joint(name="views_bone")
    cmds.select(clear=True)
    cmds.skinCluster(bone, hollow, toSelectedBones=True)
    try:
        origs = [
            shape
            for shape in cmds.listRelatives(hollow, shapes=True, fullPath=True)
            if cmds.getAttr(shape + ".intermediateObject")
        ]
        cmds.delete(origs)
        kept = assert_read_only("get_model_views", names=f"{outer},{hollow}", views="front")
        assert "no geometry: views_hollow" in kept["note"], kept
        expect_error("get_model_views", "no geometry", names=hollow)
        expect_error("diff_mesh", "no geometry", name=hollow)
    finally:
        cmds.delete(hollow, bone)


def check_weight_views() -> str:
    weights = assert_read_only(
        "get_model_views",
        names="body",
        style="weights",
        joint="head",
        views="front",
        no_wire=True,
        max_size=400,
    )
    assert weights["joint"] == "head" and "parts" not in weights, weights
    top = pixel(weights["path"], 200, 55)
    bottom = pixel(weights["path"], 200, 340)
    assert top[1] > bottom[1] + 50, f"the top is not warmer than the bottom: {top} {bottom}"
    assert bottom[2] > bottom[0] + 30, f"the bottom shows head weights: {bottom}"

    mixed = assert_read_only(
        "get_model_views", names="body,clean_box", style="influence", max_size=400
    )
    names = [item["name"] for item in mixed["influences"]["items"]]
    assert sorted(names) == ["head", "root", "spine"], mixed
    assert mixed["influences"]["total"] == 3, mixed

    expect_error("get_model_views", "--joint spine", names="body", style="weights")
    expect_error("get_model_views", "not an influence", names="body", style="weights", joint="x")
    expect_error("get_model_views", "--style weights", names="body", joint="head")
    expect_error("get_model_views", "None of these", names="clean_box", style="influence")
    return "weights and influence ok"


def check_diff_mesh() -> str:
    from bmaya_bridge import skinweights

    box = cmds.polyCube(name="diff_box", constructionHistory=False)[0]
    cmds.select(clear=True)
    try:
        expect_error("diff_mesh", "--mark", name=box)
        marked = assert_read_only("diff_mesh", name=box, mark=True)
        assert marked["marked"]["verts"] == 8 and marked["marked"]["volume"] == 1, marked
        same = assert_read_only("diff_mesh", name=box)
        assert same["topology_changed"] is False and same["moved"] == 0, same

        cmds.move(0, 1, 0, box + ".vtx[2]", relative=True)
        moved = call("diff_mesh", name=box)
        assert moved["against"] == "mark" and moved["moved"] == 1, moved
        assert moved["max_move"] == 1 and moved["after"]["size"] == [1, 2, 1], moved
        assert moved["moved_box"][1] == moved["moved_box"][4] == 1.5, moved
        assert moved["uv_changed"] is False and "uv" not in moved, moved
        drawn = assert_read_only("diff_mesh", name=box, image=True, views="front", max_size=400)
        assert drawn["width"] == 400 and 400 < drawn["height"] < 480 and drawn["moved"] == 1, drawn
        assert color_count(drawn["path"], skinweights.heat(1.0), 40) > 100, "no red at the move"
        assert color_count(drawn["path"], skinweights.heat(0.0), 40) > 1000, "no still blue"
        Path(drawn["path"]).unlink()

        call("diff_mesh", name=box, mark=True)
        cmds.polyEditUV(box + ".map[3]", uValue=0.1)
        relaid = call("diff_mesh", name=box)
        assert relaid["moved"] == 0 and relaid["uv_changed"] is True, relaid
        assert relaid["uv"]["moved"] >= 1 and relaid["uv"]["max_move"] == 0.1, relaid
        cmds.polyAutoProjection(box + ".f[*]", constructionHistory=False)
        projected = call("diff_mesh", name=box)
        assert projected["uv"]["moved"] > 10, projected

        cmds.currentUnit(linear="m")
        try:
            call("diff_mesh", name=box, mark=True)
            cmds.move(0, 0.01, 0, box + ".vtx[2]", relative=True)
            metric = call("diff_mesh", name=box)
            assert metric["max_move"] == 0.01 and metric["after"]["size"][0] == 0.01, metric
        finally:
            cmds.currentUnit(linear="cm")

        copy = cmds.duplicate(box, name="diff_copy")[0]
        cmds.polySmooth(box, constructionHistory=False)
        changed = call("diff_mesh", name=box, against=copy)
        assert changed["topology_changed"] is True and changed["against"] == copy, changed
        assert changed["before"]["verts"] == 8 and changed["after"]["verts"] == 26, changed
        unpaired = call("diff_mesh", name=box, against=copy, image=True)
        assert unpaired["path"] and "--compare diff_copy" in unpaired["next"], unpaired
        assert unpaired["surface"]["to_other"]["max"] > 0, unpaired
        cmds.delete(copy)

        expect_error("diff_mesh", "one mesh at a time", name="props")
        check_named_alone()
        expect_error("diff_mesh", "--against", name=box, mark=True, against=box)
    finally:
        cmds.delete(box)
    return "mark, moved vertices and their box, UV changes, metres, topology change, --against ok"


def tris_of(node: str) -> int:
    return cmds.polyEvaluate(node, triangle=True)


def check_reduce_mesh() -> str:
    ball = cmds.polySphere(name="reduce_ball", constructionHistory=False)[0]
    cmds.select("crate", replace=True)
    try:
        cmds.flushUndo()
        lean = call("reduce_mesh", name=ball, tris=200)
        assert lean["before"]["tris"] == 760 and lean["after"]["tris"] <= 210, lean
        assert tris_of(ball) == lean["after"]["tris"], lean
        assert "bmaya undo" in lean["next"], lean
        assert cmds.ls(selection=True) == ["crate"], "reduce changed the selection"
        cmds.undo()
        assert tris_of(ball) == 760, "one undo did not take the reduce back"

        half = call("reduce_mesh", name=ball, percent=50, keep_quads=True)
        assert 340 <= half["after"]["tris"] <= 420 and half["percent"] == 50, half
        after = call("diff_mesh", name=ball)
        assert after["before"]["tris"] == 760 and after["topology_changed"] is True, after

        expect_error("reduce_mesh", "--tris", name=ball)
        expect_error("reduce_mesh", "one of them", name=ball, tris=100, percent=50)
        expect_error("reduce_mesh", "between 0 and 100", name=ball, percent=150)
        expect_error("reduce_mesh", "already has", name=ball, tris=5000)
    finally:
        cmds.delete(ball)
        cmds.select(clear=True)
    return "triangle budget, percent, own mark, one undo step ok"


def check_remesh_mesh() -> str:
    import time

    ball = cmds.polySphere(name="remesh_ball", constructionHistory=False)[0]
    dense = cmds.polySphere(
        name="remesh_dense", subdivisionsX=140, subdivisionsY=140, constructionHistory=False
    )[0]
    cmds.select(clear=True)
    try:
        cmds.flushUndo()
        even = call("remesh_mesh", name=ball, to="tris", edge=0.3)
        assert even["after"]["faces"]["quads"] == 0 and even["after"]["tris"] > 50, even
        assert even["edge"] == 0.3 and even["before"]["tris"] == 760, even
        cmds.undo()
        assert tris_of(ball) == 760, "one undo did not take the remesh back"

        finer = call("remesh_mesh", name=ball, to="tris", edge=0.15)
        ratio = finer["after"]["tris"] / even["after"]["tris"]
        assert 3 < ratio < 5, f"half the edge should give about 4x the triangles, got {ratio}"
        cmds.undo()

        by_default = call("remesh_mesh", name=ball)
        assert by_default["to"] == "tris", by_default
        assert 500 < by_default["after"]["tris"] < 1200, by_default
        expect_error("remesh_mesh", "the most is", name=ball, edge=0.0005)

        quads = call("remesh_mesh", name=ball, to="quads", faces=200)
        kinds = quads["after"]["faces"]
        assert kinds["quads"] > 100 and kinds["quads"] > 5 * kinds["tris"], quads

        started = time.perf_counter()
        call("remesh_mesh", name=dense, to="quads", faces=1000)
        spent = time.perf_counter() - started

        expect_error("remesh_mesh", "--to", name=ball, to="hexes")
        expect_error("remesh_mesh", "--faces", name=ball, to="quads", edge=0.3)
        expect_error("remesh_mesh", "--edge", name=ball, to="tris", faces=300)
    finally:
        cmds.delete(ball, dense)
    return f"even triangles, quads, undo ok; retopology of 39k triangles took {spent:.1f}s"


def check_cleanup_mesh() -> str:
    box = cmds.polyCube(name="cleanup_box", constructionHistory=False)[0]
    cmds.polySplitVertex(box + ".vtx[0]", constructionHistory=False)
    cmds.polyNormal(box, normalMode=0, userNormalMode=0, constructionHistory=False)
    cmds.select(clear=True)
    try:
        before = call("audit_mesh", names=box)["meshes"][0]
        assert before["verts"] == 10 and before["open_edges"], before
        uvs = cmds.polyEvaluate(box, uvcoord=True)
        cmds.flushUndo()
        fixed = call("cleanup_mesh", name=box)
        assert fixed["before"]["verts"] == 10 and fixed["after"]["verts"] == 8, fixed
        assert fixed["normals_reversed"] is True, fixed
        left = " | ".join(fixed["issues"])
        assert "inward" not in left and "flipped" not in left, fixed
        assert fixed["after"]["volume"] == 1, fixed
        assert cmds.polyEvaluate(box, uvcoord=True) == uvs, "cleanup merged UVs across seams"
        cmds.undo()
        assert cmds.polyEvaluate(box, vertex=True) == 10, "one undo did not take the cleanup back"
        expect_error("cleanup_mesh", "bmaya scene", name="missing_mesh")
    finally:
        cmds.delete(box)
    flagged = mirrored_box("cleanup_flagged")
    try:
        fixed = call("cleanup_mesh", name=flagged)
        assert fixed["opposite_cleared"] is True and fixed["normals_reversed"] is True, fixed
        assert not cmds.getAttr(flagged + "Shape.opposite"), "cleanup left the opposite flag"
        assert fixed["after"]["volume"] == 1, fixed
        assert not any("opposite" in issue or "inward" in issue for issue in fixed["issues"]), fixed
    finally:
        cmds.delete(flagged)
    return "split vertices merged, normals turned outward, opposite flag cleared, one undo step ok"


def corner_mesh(name: str, hard: bool) -> str:
    """A floor and a wall of one mesh, 200 wide, meeting along x = -100."""
    floor = cmds.polyPlane(width=200, height=200, subdivisionsX=4, subdivisionsY=4)[0]
    wall = cmds.polyPlane(width=200, height=200, subdivisionsX=4, subdivisionsY=4)[0]
    cmds.rotate(0, 0, -90, wall)
    cmds.move(-100, 100, 0, wall)
    mesh = cmds.polyUnite(floor, wall, name=name, constructionHistory=False)[0]
    cmds.polyMergeVertex(mesh, distance=0.01, constructionHistory=False)
    cmds.polySoftEdge(mesh, angle=0 if hard else 180, constructionHistory=False)
    return mesh


def corner_colors(mesh: str, color_set: str = "ao") -> dict[tuple[int, int], float]:
    fn = om.MFnMesh(om.MSelectionList().add(mesh).getDagPath(0))
    colors = fn.getFaceVertexColors(color_set)
    counts, verts = fn.getVertices()
    found = {}
    corner = 0
    for face, count in enumerate(counts):
        for vertex in verts[corner : corner + count]:
            found[(face, vertex)] = colors[corner].r
            corner += 1
    return found


def check_bake_occlusion() -> str:
    hard = corner_mesh("ao_hard", hard=True)
    soft = corner_mesh("ao_soft", hard=False)
    made = [hard, soft]
    try:
        cmds.flushUndo()
        baked = call("bake_occlusion", names=hard, by=hard)
        assert baked["reach"] == 100 and baked["rays"] == 16 and baked["total"] == 1, baked
        assert baked["issues"] == [] and 0 < baked["min"] < baked["max"] <= 1, baked
        assert cmds.polyColorSet(hard, query=True, currentColorSet=True) == ["ao"]
        fn = om.MFnMesh(om.MSelectionList().add(hard).getDagPath(0))
        points = fn.getPoints(om.MSpace.kWorld)
        floor_on_wall = [
            value
            for (face, vertex), value in corner_colors(hard).items()
            if fn.getPolygonNormal(face).y > 0.9
            and abs(points[vertex].x + 100) < 0.01
            and abs(points[vertex].z) < 99
        ]
        assert floor_on_wall and all(0.35 < v < 0.65 for v in floor_on_wall), floor_on_wall
        cmds.undo()
        assert not cmds.polyColorSet(hard, query=True, allColorSets=True), "undo kept the set"

        smooth = call("bake_occlusion", names=soft, by=soft, reach=500)
        assert smooth["meshes"][0]["samples"] == cmds.polyEvaluate(soft, vertex=True), smooth
        wide = call("bake_occlusion", names=soft, by=soft, reach=20, rays=4)
        assert "gradients" in wide["issues"][0] and wide["reach"] == 20, wide

        box = cmds.polyCube(name="ao_painted", constructionHistory=False)[0]
        made.append(box)
        cmds.polyColorSet(box, create=True, colorSet="ao", representation="RGB")
        cmds.polyColorPerVertex(box, rgb=(0.25, 0.25, 0.25), colorDisplayOption=True)
        cmds.polyColorSet(box, create=True, colorSet="paint", representation="RGB")
        cmds.polyColorSet(box, currentColorSet=True, colorSet="paint")
        cmds.flushUndo()
        call("bake_occlusion", names=box, by=f"{box},{hard}", limit=1)
        assert set(corner_colors(box).values()) != {0.25}, "the bake did not write"
        cmds.undo()
        assert set(corner_colors(box).values()) == {0.25}, corner_colors(box)
        assert cmds.polyColorSet(box, query=True, currentColorSet=True) == ["paint"]

        crate = cmds.polyCube(name="ao_history", height=4, subdivisionsY=4)[0]
        cmds.polyBevel(crate + ".e[0]")
        cmds.select(clear=True)
        low = cmds.joint(name="ao_low", position=(0, -2, 0))
        cmds.joint(name="ao_high", position=(0, 2, 0))
        skinned = cmds.polyCube(name="ao_skinned", height=4, subdivisionsY=4)[0]
        cmds.skinCluster(low, skinned)
        made += [crate, low, skinned]
        call("bake_occlusion", names=f"{crate},{skinned}", by=hard)
        baked_colors = {name: corner_colors(name) for name in (crate, skinned)}
        assert len(set(baked_colors[crate].values())) > 1, baked_colors
        cmds.currentTime(7)
        cmds.setAttr(low + ".rotateZ", 20)
        path = WORK_DIR / "ao_kept.ma"
        cmds.select(crate, low, skinned, replace=True)
        cmds.file(str(path), exportSelected=True, type="mayaAscii", force=True)
        cmds.file(str(path), i=True, namespace="ao_kept")
        for name in (crate, skinned):
            for mesh in (name, "ao_kept:" + name):
                assert corner_colors(mesh) == baked_colors[name], f"{mesh} lost its colors"
        expect_error("bake_occlusion", "--reach", names=hard, reach=-1)
    finally:
        cmds.currentTime(1)
        cmds.delete([node for node in made if cmds.objExists(node)])
        if cmds.namespace(exists="ao_kept"):
            cmds.namespace(removeNamespace="ao_kept", deleteNamespaceContent=True)
    return "half dark where floor meets a hard wall, one sample per smooth vertex, undo ok"


def check_get_animation_info() -> str:
    overview = assert_read_only("get_animation_info")
    assert overview["curves"] == 2 and overview["key_range"] == [1, 24], overview
    assert overview["skeletons"]["items"] == [{"name": "root", "joints": 3}], overview
    skin = overview["skins"]["items"][0]
    assert skin["influences"] == 3 and skin["mesh"] == "body", skin
    assert overview["blend_shapes"]["items"][0]["targets"] == 1, overview
    clips = overview["clips"]["items"]
    spin = {"name": "spin", "range": [1, 24], "exporter": "clips_exporter", "bookmark": "mark_spin"}
    assert spin in clips, clips
    wave = {"name": "wave", "range": [12, 18], "exporter": "clips_exporter", "export": False}
    assert wave in clips, clips
    assert {"name": "nod", "range": [2, 4], "bookmark": "mark_nod"} in clips, clips
    assert overview["clips"]["total"] == 4, clips

    root = call("get_animation_info", name="root")
    curve = root["curves"]["items"][0]
    assert curve["attr"] == "rotateZ" and curve["keys"] == 2 and curve["range"] == [1, 24], curve
    assert curve["tangents"], curve
    assert root["hierarchy"]["joints"] == 3 and root["hierarchy"]["animated_joints"] == 2, root
    assert root["hierarchy"]["skins"] == ["bodySkin"], root
    spine = call("get_animation_info", name="spine")["curves"]["items"][0]
    assert spine["infinity"] == ["constant", "cycle"], spine
    return "overview, clips, curves, skeleton, skin, blend shape ok"


def check_get_clips() -> str:
    exporter = "clips_exporter"
    model = assert_read_only("get_clips")
    issues = model["issues"]
    assert "spin: its row is in clips_exporter, which exports a model, not clips" in issues, issues
    assert not any(issue.startswith("nod: a bookmark") for issue in issues), issues
    assert any("has no row at index 1" in issue for issue in issues), issues
    assert any("row with no name at index 3" in issue for issue in issues), issues
    assert model["exporters"] == [] and model["fps"] == 24, model

    cmds.setAttr(exporter + ".exportTypeIndex", 2)
    try:
        report = assert_read_only("get_clips")
        clips = {entry["name"]: entry for entry in report["clips"]["items"]}
        assert clips["spin"] == {
            "name": "spin",
            "range": [1, 24],
            "length": 23,
            "exporter": exporter,
            "index": 0,
            "bookmark": "mark_spin",
            "keys": clips["spin"]["keys"],
        }, clips["spin"]
        assert clips["spin"]["keys"] > 0 and clips["wave"]["export"] is False, clips
        assert "exporter" not in clips["nod"] and clips["nod"]["range"] == [2, 4], clips["nod"]
        issues = report["issues"]
        assert "wave: the bookmark spans 12:20, the Game Exporter row 12:18" in issues, issues
        assert "nod: a bookmark with no Game Exporter row, so it is not exported" in issues, issues
        assert "spin and wave overlap at 12:18" in issues, issues
        assert report["exporters"] == [exporter], report

        wave = assert_read_only("get_clips", name="wave")
        assert wave["clips"]["total"] == 1, wave
        assert all("wave" in issue for issue in wave["issues"]), wave
        expect_error("get_clips", "Clips: ", name="nope")
    finally:
        cmds.setAttr(exporter + ".exportTypeIndex", 1)
    return "rows and bookmarks merged, model exporter, row holes, mismatch, orphan, export off"


def row_names(exporter: str) -> list[str]:
    indices = cmds.getAttr(exporter + ".animClips", multiIndices=True) or []
    return [cmds.getAttr(f"{exporter}.animClips[{index}].animClipName") or "" for index in indices]


def check_edit_clip() -> str:
    exporter = "clips_exporter"
    cmds.setAttr(exporter + ".exportTypeIndex", 2)
    cmds.setKeyframe("root", attribute="rotateY", time=60, value=10)
    cmds.setKeyframe("root", attribute="rotateY", time=95, value=12)
    made = []
    try:
        added = call("edit_clip", name="jump", add="30")
        assert added["range"] == [50, 80] and added["index"] == 4, added
        assert added["exporter"] == exporter and added["bookmark"] == "bookmark_jump", added
        assert added["animation"] == [1, 80], added
        assert cmds.getAttr("bookmark_jump.name") == "jump", "the bookmark has no clip name"
        listed = call("get_clips", name="jump")["clips"]["items"][0]
        assert listed["keys"] >= 1 and listed["bookmark"] == "bookmark_jump", listed

        moved = call("edit_clip", name="jump", set="50:90")
        assert moved["was"] == [50, 80] and moved["range"] == [50, 90], moved
        assert (moved["rows"], moved["bookmarks"]) == (1, 1), moved
        longer = call("edit_clip", name="wave", set="40")
        assert longer["range"] == [12, 52], longer
        assert cmds.getAttr("mark_wave.timeRangeStop") == 52, "the bookmark kept its old end"

        removed = call("edit_clip", name="jump", remove=True, keys=True)
        assert removed["keys_removed"] >= 2 and removed["rows"] == 1, removed
        assert not cmds.objExists("bookmark_jump"), "the bookmark is still there"
        assert not cmds.keyframe("root", attribute="rotateY", query=True, time=(95, 95)), (
            "the key the loop keeps past the clip's end stayed"
        )
        cmds.undo()
        assert cmds.objExists("bookmark_jump"), "undo did not bring the bookmark back"
        assert cmds.getAttr(f"{exporter}.animClips[4].animClipName") == "jump", "row not back"
        assert cmds.keyframe("root", attribute="rotateY", query=True, time=(60, 60)), "keys lost"

        call("edit_clip", name="hop", add="100:110")
        middle = call("edit_clip", name="jump", remove=True)
        assert any("keys in 50:90 stay" in issue for issue in middle["issues"]), middle
        assert row_names(exporter) == ["spin", "wave", "", "hop"], row_names(exporter)
        assert cmds.getAttr(f"{exporter}.animClips[4].animClipStart") == 100, "hop did not move"
        cmds.undo()
        assert row_names(exporter) == ["spin", "wave", "", "jump", "hop"], row_names(exporter)

        given = call("edit_clip", name="nod", add="10")
        assert given["exporter"] == exporter and given["bookmark"] == "mark_nod", given
        assert given["range"] == [2, 12], given
        cmds.undo()

        call("edit_clip", name="first", add="400:430")
        call("edit_clip", name="second", add="430:460")
        for at in (415, 430, 445):
            cmds.setKeyframe("root", attribute="rotateY", time=at, value=at)
        shared = call("edit_clip", name="first", remove=True, keys=True)
        assert shared["keys_removed"] == 1, shared
        assert cmds.keyframe("root", attribute="rotateY", query=True, time=(430, 430)), (
            "removing the first clip took the second clip's first key"
        )
        cmds.lockNode("bookmark_second", lock=True)
        expect_error("edit_clip", "locked", name="second", set="430:470")
        expect_error("edit_clip", "locked", name="second", remove=True)
        cmds.lockNode("bookmark_second", lock=False)

        expect_error("edit_clip", "--set", name="jump", add="0:10")
        expect_error("edit_clip", "Clips: ", name="nope", remove=True)
        expect_error("edit_clip", "one of", name="jump", add="0:10", remove=True)
        expect_error("edit_clip", "--add 0:90", name="hop2", add="10:5")
        expect_error("edit_clip", "--remove", name="jump", set="0:9", keys=True)
        expect_error("edit_clip", "--gap", name="hop2", add="10", gap="-5")

        second = cmds.createNode("gameFbxExporter", name="clips_second")
        made.append(second)
        cmds.setAttr(second + ".exportTypeIndex", 2)
        expect_error("edit_clip", "--node", name="hop2", add="200:210")
        picked = call("edit_clip", name="hop2", add="200:210", node=second)
        assert picked["exporter"] == second and picked["index"] == 0, picked
        cmds.setAttr(second + ".exportTypeIndex", 1)
        expect_error("edit_clip", "exports a model", name="hop3", add="220:230", node=second)
        cmds.setAttr(exporter + ".exportTypeIndex", 1)
        alone = call("edit_clip", name="skip", add="300:310")
        assert "exporter" not in alone and "only a bookmark" in alone["note"], alone
        expect_error("edit_clip", "Game Exporter, Animation Clips", name="skip", add="10")
    finally:
        cmds.setAttr(exporter + ".exportTypeIndex", 1)
        names = ("jump", "hop", "hop2", "skip", "first", "second")
        for node in [f"bookmark_{name}" for name in names] + made:
            if cmds.objExists(node):
                cmds.lockNode(node, lock=False)
                cmds.delete(node)
        for index in (4, 5, 6, 7, 8):
            cmds.removeMultiInstance(f"{exporter}.animClips[{index}]", b=True)
        cmds.setAttr("mark_wave.timeRangeStop", 20)
        cmds.setAttr(f"{exporter}.animClips[2].animClipEnd", 18)
        cmds.cutKey("root", attribute="rotateY", clear=True)
        cmds.playbackOptions(animationStartTime=1, animationEndTime=24)
    return "add after the last clip, set, remove with padding keys, rows move down, undo, errors"


def check_plot_animation() -> str:
    from PySide6 import QtGui

    plotted = cmds.spaceLocator(name="plotted")[0]
    for at, x in ((1, 0), (6, 4), (12, 1)):
        cmds.setKeyframe(plotted, attribute="translateX", time=at, value=x)
    cmds.setKeyframe(plotted, attribute="rotateY", time=1, value=0)
    cmds.setKeyframe(plotted, attribute="rotateY", time=12, value=350)
    cmds.setKeyframe(plotted, attribute="visibility", time=1, value=1)
    for at, y in ((1, 60), (6, 60.2), (12, 60)):
        cmds.setKeyframe(plotted, attribute="translateY", time=at, value=y)
    try:
        result = assert_read_only("plot_animation", name="plotted", max_size=800)
        assert result["range"] == [1, 12] and result["width"] == 800, result
        curves = {entry["attr"]: entry for entry in result["curves"]["items"]}
        assert curves["translateX"]["keys"] == 3 and curves["translateX"]["max"] == 4, curves
        assert curves["rotateY"]["euler_jumps"] == [12], curves
        assert "visibility" in curves, curves
        from bmaya_bridge.handlers import plot

        split = plot.panels(
            [plot.sample(attr, curve, 1, 12) for attr, curve in plot.node_curves("|plotted", [])]
        )
        translate = [[c.attr for c in band] for group, band in split if group == "translate"]
        assert translate == [["translateX"], ["translateY"]], translate
        image = QtGui.QImage(result["path"])
        assert (image.width(), image.height()) == (800, result["height"]), result
        colors = {image.pixel(x, y) for x in range(0, 800, 7) for y in range(0, image.height(), 7)}
        assert len(colors) > 10, "the plot looks empty"

        only = call("plot_animation", name="plotted", attrs="tx", frames="0:20")
        assert [entry["attr"] for entry in only["curves"]["items"]] == ["translateX"], only
        assert only["range"] == [0, 20], only
        expect_error("plot_animation", "no keys on", name="plotted", attrs="sz")
        expect_error("plot_animation", "no keys to plot", name="crate")
    finally:
        cmds.delete(plotted)
    return "panels, key dots, Euler jump ticks, attribute filter, range ok"


def check_export_fbx() -> str:
    from bmaya_cli.modelfile import read

    target = WORK_DIR / "new folder" / "hero.fbx"
    cmds.select("crate", replace=True)
    result = call("export_fbx", path=str(target), preset="unreal", animation=True)
    assert target.is_file() and result["size"] == target.stat().st_size > 0, result
    assert result["options"]["triangulate"] is True and result["options"]["bake"] == [1, 24]
    assert mel.eval("FBXExportTriangulate -q") == 1, "unreal triangulate not applied"
    assert mel.eval("FBXExportSmoothingGroups -q") == 1, "unreal smoothing groups not applied"
    assert mel.eval("FBXExportBakeComplexEnd -q") == 24, "bake end not applied"
    assert cmds.ls(selection=True) == ["crate"], cmds.ls(selection=True)

    cmds.setAttr("crateShape.displaySmoothMesh", 2)
    try:
        only = call("export_fbx", path=str(WORK_DIR / "crate.fbx"), selection_only=True)
    finally:
        cmds.setAttr("crateShape.displaySmoothMesh", 0)
    assert only["preset"] == "unity" and only["nodes"]["items"] == ["crate"], only
    written = read(WORK_DIR / "crate.fbx").meshes[0].verts
    assert written == 8, f"{written} verts: Smooth Mesh Preview went into the file"
    assert mel.eval("FBXExportTriangulate -q") == 0, "unity triangulate not applied"
    assert mel.eval("FBXExportCameras -q") == 0, "cameras not turned off"

    cmds.select(clear=True)
    held = {"set": ["crate.tx=7"]}
    named = call("export_fbx", path=str(WORK_DIR / "named.fbx"), names="crate", state=held)
    assert named["nodes"]["items"] == ["crate"] and named["state"], named
    assert [mesh.name for mesh in read(WORK_DIR / "named.fbx").meshes] == ["crate"]
    assert cmds.getAttr("crate.tx") != 7 and not cmds.ls(selection=True), "state or selection"
    expect_error("export_fbx", "No object named", path=str(target), names="no_such_node")
    cmds.select("crate", replace=True)

    from_zero = call("export_fbx", path=str(target), animation=True, start="0", end="5")
    assert from_zero["options"]["bake"] == [0, 5], from_zero["options"]
    old_cli = call("export_fbx", path=str(target), animation=True, start=0, end=0)
    assert old_cli["options"]["bake"] == [1, 24], old_cli["options"]
    clip = call("export_fbx", path=str(target), clip="nod")
    assert clip["options"]["bake"] == [2, 4] and clip["options"]["clip"] == "nod", clip
    assert clip["options"]["animation"] is True, clip["options"]
    expect_error("export_fbx", "not both", path=str(target), clip="nod", start="1")
    read_back = check_export_read_back(target, clip)
    refused = check_export_refusals(target)

    cmds.select(clear=True)
    expect_error("export_fbx", "nothing is selected", path=str(target), selection_only=True)
    expect_error("export_fbx", ".fbx", path=str(WORK_DIR / "x.obj"))
    expect_error("export_fbx", "unity", path=str(target), preset="cryengine")
    return (
        f"unreal+anim {result['size']} bytes, selection-only and errors ok; {read_back}; {refused}"
    )


def check_export_read_back(target: Path, clip: dict[str, Any]) -> str:
    from bmaya_cli.modelfile import compare, read

    contents = read(target)
    assert [take.name for take in contents.takes] == ["nod"], contents.takes
    assert compare(contents, clip["expected"]) == [], compare(contents, clip["expected"])
    assert set(clip["expected"]["joints"]) == {"root", "spine", "head"}, clip["expected"]
    assert "body" in clip["expected"]["meshes"] and "crate" in clip["expected"]["meshes"]
    named = call("export_fbx", path=str(WORK_DIR / "spin_all.fbx"), animation=True)
    assert [t.name for t in read(WORK_DIR / "spin_all.fbx").takes] == ["spin_all"], named
    return "file read back matches, one take named after the clip or the file"


def check_export_refusals(target: Path) -> str:
    from bmaya_bridge.handlers import export as exporting

    holder = cmds.group(empty=True, name="export_ghost")
    cmds.createNode("mesh", name="export_ghostShape", parent=holder)
    flagged = mirrored_box("export_flagged")
    try:
        expect_error("export_fbx", "export_ghostShape has no faces", path=str(target))
        ghost = call("audit_mesh", names=holder)["meshes"][0]
        assert ghost["issues"] == ["export_ghostShape has no faces"], ghost
        forced = call("export_fbx", path=str(target), ignore_checks=True)
        assert any("has no faces" in issue for issue in forced["issues"]), forced["issues"]
        cmds.delete(holder)
        expect_error("export_fbx", "opposite flag over inside-out faces", path=str(target))
        call("cleanup_mesh", name=flagged)
        call("export_fbx", path=str(target))
    finally:
        cmds.delete([node for node in (holder, flagged) if cmds.objExists(node)])

    real = exporting.mel
    calls = []

    class Flaky:
        @staticmethod
        def eval(command: str) -> object:
            if command.startswith("FBXExport -f"):
                calls.append(command)
                if len(calls) == 1:
                    raise RuntimeError("UI callback failed")
                if mode == "silent":
                    return None
            return real.eval(command)

    try:
        exporting.mel = Flaky
        mode = "retry"
        retried = call("export_fbx", path=str(target))
        assert retried["retried"] is True and len(calls) == 2, (retried, calls)
        calls.clear()
        mode = "silent"
        expect_error("export_fbx", "left", path=str(target))
    finally:
        exporting.mel = real
    return "empty and inside-out meshes refused, retry once, unchanged file caught"


def game_exporter_scene() -> tuple[str, str, str]:
    from bmaya_bridge.handlers.game_export import load_game_exporter

    load_game_exporter()
    texture = make_texture(8, "skin.png")
    material = cmds.shadingNode("lambert", asShader=True, name="game_mat")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="game_matSG")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    file_node = cmds.shadingNode("file", asTexture=True, name="game_file")
    cmds.setAttr(file_node + ".fileTextureName", texture, type="string")
    cmds.setAttr(file_node + ".colorSpace", "Raw", type="string")
    cmds.connectAttr(file_node + ".outColor", material + ".color")
    cmds.sets("body", edit=True, forceElement=engine)
    cmds.sets("root", "body", name="game_model_set")
    joints = cmds.ls("root", dagObjects=True, type="joint")
    cmds.sets(joints, name="game_clip_set")
    model = cmds.createNode("gameFbxExporter", name="game_model")
    cmds.setAttr(model + ".exportTypeIndex", 1)
    cmds.setAttr(model + ".exportSetIndex", 3)
    cmds.setAttr(model + ".selectionSetName", "game_model_set", type="string")
    cmds.setAttr(model + ".exportPath", (WORK_DIR / "game").as_posix(), type="string")
    cmds.setAttr(model + ".exportFilename", "body", type="string")
    cmds.setAttr(model + ".includeChildren", True)
    clips = cmds.createNode("gameFbxExporter", name="game_clips")
    cmds.setAttr(clips + ".exportTypeIndex", 2)
    cmds.setAttr(clips + ".exportSetIndex", 3)
    cmds.setAttr(clips + ".fileSplitType", 2)
    cmds.setAttr(clips + ".selectionSetName", "game_clip_set", type="string")
    cmds.setAttr(clips + ".exportPath", (WORK_DIR / "game" / "anim").as_posix(), type="string")
    cmds.setAttr(clips + ".exportFilename", "hero_", type="string")
    for index, name, start, end, on in (
        (0, "spin", 1, 24, True),
        (1, "nod", 2, 4, True),
        (2, "off", 1, 5, False),
    ):
        plug = f"{clips}.animClips[{index}]"
        cmds.setAttr(plug + ".animClipName", name, type="string")
        cmds.setAttr(plug + ".animClipStart", start)
        cmds.setAttr(plug + ".animClipEnd", end)
        cmds.setAttr(plug + ".exportAnimClip", on)
    return model, clips, file_node


def check_plan_game_export() -> str:
    made = game_exporter_scene()
    try:
        cmds.file(modified=False)
        plan = assert_read_only("plan_game_export")
        jobs = {job["path"].rsplit("/", 1)[-1]: job for job in plan["jobs"]}
        assert set(jobs) == {"body.fbx", "hero_spin.fbx", "hero_nod.fbx"}, sorted(jobs)
        assert {"node": "clips_exporter", "reason": "it has no export path"} in plan["skipped"], (
            plan
        )
        model = jobs["body.fbx"]
        assert model["kind"] == "model" and model["textures"][0]["node"] == "game_file", model
        assert model["expected"]["meshes"] == ["body"], model["expected"]
        assert jobs["hero_nod.fbx"]["frames"] == [2, 4], jobs["hero_nod.fbx"]
        one = call("plan_game_export", node="game_clips", clip="nod")
        assert [job["clip"] for job in one["jobs"]] == ["nod"], one
        expect_error("plan_game_export", "game_clips", node="missing_node")
        expect_error("plan_game_export", "no clip named 'walk'", node="game_clips", clip="walk")
        assert not cmds.file(query=True, modified=True), "planning marked the scene modified"
        cmds.setAttr("game_clips.fileSplitType", 1)
        together = call("plan_game_export", node="game_clips")
        assert [job["kind"] for job in together["jobs"]] == ["clips"], together
        assert together["jobs"][0]["path"].endswith("/hero_.fbx"), together["jobs"][0]
        cmds.setAttr("game_clips.exportFilename", "", type="string")
        apart = call("plan_game_export", node="game_clips")
        assert [job["clip"] for job in apart["jobs"]] == ["spin", "nod"], apart
        assert "each clip went to its own file" in apart["issues"][0], apart["issues"]
        mark = cmds.createNode("timeSliderBookmark", name="mark_jump")
        cmds.setAttr(mark + ".name", "jump", type="string")
        cmds.setAttr(mark + ".timeRangeStart", 30)
        cmds.setAttr(mark + ".timeRangeStop", 40)
        marked = call("plan_game_export")
        (jump,) = [item for item in marked["skipped"] if item.get("clip") == "jump"]
        assert "bmaya clip jump --add START:END" in jump["reason"], jump
        assert not any("clip" in item for item in apart["skipped"]), apart["skipped"]
        filtered = call("plan_game_export", node="game_clips")
        assert not any("clip" in item for item in filtered["skipped"]), filtered["skipped"]
    finally:
        cmds.delete(
            [
                node
                for node in (*made[:2], "game_model_set", "game_clip_set", "mark_jump")
                if cmds.objExists(node)
            ]
        )
    return "model and clip jobs, skipped nodes and bookmarks, clip filter, errors ok"


def check_export_game_file() -> str:
    from bmaya_cli.modelfile import compare, read

    model, clips, file_node = game_exporter_scene()
    try:
        cmds.setAttr("bodyShape.displaySmoothMesh", 2)
        cmds.select("crate", replace=True)
        cmds.file(modified=False)
        plan = call("plan_game_export")
        copied = (WORK_DIR / "game" / "skin_copy.png").as_posix()
        for job in plan["jobs"]:
            moves = {file_node: copied} if job["kind"] == "model" else {}
            params = {k: job.get(k, "") for k in ("node", "kind", "clip", "path")}
            reply = assert_read_only("export_game_file", textures=moves, **params)
            contents = read(job["path"])
            assert compare(contents, job["expected"]) == [], (
                job["path"],
                compare(contents, job["expected"]),
            )
            if job["kind"] == "clip":
                assert [t.name for t in contents.takes] == [job["clip"]], contents.takes
            else:
                assert contents.meshes[0].influences == 3, contents.meshes
                verts = cmds.polyEvaluate("body", vertex=True)
                assert contents.meshes[0].verts == verts, (contents.meshes, verts)
                assert contents.textures[0].path.endswith("skin_copy.png"), contents.textures
            assert reply["size"] == Path(job["path"]).stat().st_size, reply
        assert cmds.getAttr(file_node + ".colorSpace") == "Raw", "color space not put back"
        assert cmds.getAttr(file_node + ".fileTextureName").endswith("skin.png"), (
            "path not put back"
        )
        assert cmds.ls(selection=True) == ["crate"], cmds.ls(selection=True)
        assert not cmds.file(query=True, modified=True), "export marked the scene modified"
        cmds.setAttr(model + ".includeChildren", False)
        (job,) = call("plan_game_export", node=model)["jobs"]
        assert set(job["expected"]["joints"]) == {"root", "spine", "head"}, job["expected"]
        call("export_game_file", **{k: job[k] for k in ("node", "kind", "path")})
        lost = compare(read(job["path"]), job["expected"])
        assert lost == ["2 of 3 scene joints are not in the file: spine, head"], lost
        cmds.setAttr(clips + ".exportFilename", "other_", type="string")
        expect_error(
            "export_game_file",
            "changed since",
            node=clips,
            kind="clip",
            clip="nod",
            path=plan["jobs"][-1]["path"],
        )
    finally:
        cmds.setAttr("bodyShape.displaySmoothMesh", 0)
        cmds.select(clear=True)
        cmds.delete(
            [
                node
                for node in (model, clips, "game_model_set", "game_clip_set")
                if cmds.objExists(node)
            ]
        )
    return (
        f"{len(plan['jobs'])} files written as planned, one take each, texture copy and settings "
        "put back, joints left out without children caught"
    )


def check_fbx_frame_rate() -> str:
    from bmaya_cli.modelfile import read, read_back

    found = []
    for unit, rate in (("film", 24.0), ("ntsc", 30.0)):
        cmds.file(new=True, force=True)
        cmds.currentUnit(time=unit)
        cube = cmds.polyCube(name="paced")[0]
        cmds.setKeyframe(cube, attribute="translateY", time=0, value=0)
        cmds.setKeyframe(cube, attribute="translateY", time=16, value=5)
        path = WORK_DIR / f"paced_{unit}.fbx"
        params = {"path": str(path), "animation": True, "start": "0", "end": "16"}
        reply = call("export_fbx", **params)
        back = read_back(str(path), reply["expected"])
        if unit == "ntsc":
            assert back.stale_rate, "the plugin did not keep the earlier rate; the check is moot"
            reply = call("export_fbx", reload_fbx=True, **params)
            assert reply["reloaded"] is True, reply
            back = read_back(str(path), reply["expected"])
        assert not back.stale_rate and back.issues == [], back
        (take,) = read(path).takes
        assert abs(1.0 / take.key_step - rate) < 0.01, (unit, 1.0 / take.key_step)
        found.append(f"{unit} {rate:g}")
    return "stale bake rate found in the file and fixed by a reload: " + ", ".join(found)


def build_walker() -> None:
    cmds.file(new=True, force=True)
    cmds.loadPlugin("timeSliderBookmark", quiet=True)
    walker = cmds.group(empty=True, name="walker")
    for name, x in (("foot_l", 10), ("foot_r", -10)):
        cmds.parent(cmds.spaceLocator(name=name)[0], walker)
        cmds.setAttr(name + ".translateX", x)
    cmds.parent(cmds.spaceLocator(name="hand")[0], walker)
    cmds.setAttr("hand.translateY", 100)

    for at, x in ((0, 0), (11, 11), (12, 21), (24, 33)):
        cmds.setKeyframe("hand", attribute="translateX", time=at, value=x)
    cmds.setKeyframe("hand", attribute="rotateY", time=0, value=0)
    cmds.setKeyframe("hand", attribute="rotateY", time=24, value=350)
    cmds.keyTangent("hand", edit=True, inTangentType="linear", outTangentType="linear")

    for at, x in ((0, -10), (5, -10), (10, -5), (24, -5)):
        cmds.setKeyframe("foot_r", attribute="translateX", time=at, value=x)
    cmds.keyTangent("foot_r", edit=True, inTangentType="linear", outTangentType="linear")
    cmds.setKeyframe("foot_r", attribute="translateZ", time=12.5, value=0)
    cmds.setKeyframe("foot_r", attribute="translateZ", time=40, value=0)
    for at, y in ((0, 0), (19, 0), (20, -2), (21, 0), (30, 0)):
        cmds.setKeyframe("foot_l", attribute="translateY", time=at, value=y)
    cmds.keyTangent("foot_l", edit=True, inTangentType="linear", outTangentType="linear")

    mark = cmds.createNode("timeSliderBookmark", name="mark_walk")
    cmds.setAttr(mark + ".name", "walk", type="string")
    cmds.setAttr(mark + ".timeRangeStop", 24)
    cmds.playbackOptions(minTime=0, maxTime=24, animationStartTime=0, animationEndTime=24)
    cmds.currentTime(7)
    cmds.select(clear=True)


def check_get_motion() -> str:
    build_walker()
    expect_error("plan_game_export", "bookmarks only (walk)")
    cmds.file(modified=False)
    report = assert_read_only(
        "get_motion", names="hand,foot_*", clip="walk", loop=True, contacts="foot_l,foot_r"
    )
    assert cmds.currentTime(query=True) == 7, "motion moved the current time"
    assert not cmds.file(query=True, modified=True), "motion marked the scene modified"
    assert report["range"] == [0, 24] and report["clip"] == "walk" and report["step"] == 1
    assert report["size"] == 100 and report["limits"]["pop"] == 3, report["limits"]
    issues = report["issues"]["items"]
    by_type: dict[str, list[dict[str, Any]]] = {}
    for issue in issues:
        by_type.setdefault(issue["type"], []).append(issue)
    expected = {
        "pop",
        "loop_pose",
        "foot_slide",
        "below_ground",
        "euler_jump",
        "clip_edge",
        "subframe_keys",
    }
    assert expected <= set(by_type), sorted(by_type)
    assert "stray_keys" not in by_type, "keys after the checked clip were reported"
    pop = by_type["pop"][0]
    assert (pop["node"], pop["frames"], pop["move"]) == ("hand", [11, 12], 10), pop
    slide = by_type["foot_slide"][0]
    assert slide["node"] == "foot_r" and slide["frames"] == [5, 10], slide
    assert by_type["below_ground"][0]["depth"] == 2, by_type["below_ground"]
    assert by_type["clip_edge"][0] == {
        "type": "clip_edge",
        "node": "foot_l",
        "edge": "end",
        "frame": 24,
        "attrs": 1,
    }, by_type["clip_edge"]
    assert by_type["euler_jump"][0]["delta"] == 350, by_type["euler_jump"]
    assert report["contacts"]["foot_l"]["lowest"] == -2, report["contacts"]
    assert report["loop"]["root"] == "walker", report["loop"]
    assert report["nodes"]["source"] == "names" and report["nodes"]["total"] == 3

    wider = call("get_motion", names="foot_*", frames="0:40")
    strays = [issue for issue in wider["issues"]["items"] if issue["type"] == "stray_keys"]
    assert {issue["first"] for issue in strays} == {30, 40}, wider["issues"]
    assert wider.get("clips_checked") is None and "loop" not in wider, wider

    world = call("get_motion", names="hand", frames="0:24", values=True)["values"]
    assert world["frames"] == "0:24" and world["nodes"]["hand"]["x"][12] == 21, world
    assert world["nodes"]["hand"]["y"][0] == 100, world
    attrs = call("get_motion", names="hand", frames="0:24:2", attrs="tx,rotate")["values"]
    hand = attrs["nodes"]["hand"]
    assert attrs["frames"] == "0:24:2", attrs
    assert sorted(hand) == ["rotateX", "rotateY", "rotateZ", "translateX"], hand
    assert hand["translateX"][6] == 21 and hand["rotateY"][-1] == 350, hand
    expect_error("get_motion", "keyable attributes", names="hand", attrs="ik")

    cmds.select("hand")
    picked = call("get_motion", frames="0:24:4")
    assert picked["nodes"]["source"] == "selection" and picked["step"] == 4, picked
    assert "note" in picked and "pop" not in picked["issues"]["counts"], picked
    cmds.select(clear=True)
    grouped = call("get_motion", names="walker", frames="0:24")
    assert grouped["nodes"]["total"] == 3, grouped["nodes"]
    cmds.select(clear=True)
    cmds.joint(name="chain_root", position=(0, 0, 0))
    cmds.joint(name="chain_mid", position=(0, 5, 0))
    cmds.joint(name="chain_tip", position=(0, 10, 0))
    cmds.select(clear=True)
    skeleton = call("get_motion", names="chain_root", frames="0:24")
    assert skeleton["nodes"]["total"] == 3, skeleton["nodes"]
    whole = call("get_motion")
    assert whole["nodes"]["source"] == "scene" and whole["range"] == [0, 24], whole["nodes"]
    expect_error("get_motion", "bmaya scene", names="nobody")
    expect_error("get_motion", "--clip", names="hand", frames="3")
    return f"{len(issues)} issues of {len(by_type)} kinds found, state kept"


def build_arm_rig() -> None:
    cmds.file(new=True, force=True)
    cmds.select(clear=True)
    shoulder = cmds.joint(name="shoulder", position=(0, 0, 0))
    cmds.joint(name="elbow", position=(10, 0, -1))
    wrist = cmds.joint(name="wrist", position=(20, 0, 0))
    handle = cmds.ikHandle(startJoint=shoulder, endEffector=wrist, name="arm_ik")[0]
    controls = cmds.group(empty=True, name="rig_ctrls")
    hand = cmds.circle(name="hand_ctrl")[0]
    pole = cmds.circle(name="elbow_pole")[0]
    fk = cmds.circle(name="fk_ctrl")[0]
    cmds.parent(hand, pole, fk, controls)
    cmds.move(20, 0, 0, hand)
    cmds.move(10, 0, -10, pole)
    cmds.pointConstraint(hand, handle)
    cmds.poleVectorConstraint(pole, handle)
    cmds.orientConstraint(fk, wrist)
    cmds.setAttr(fk + ".rotateOrder", 1)
    for axis in "XYZ":
        cmds.setAttr(f"{hand}.scale{axis}", lock=True, keyable=False)
    cmds.transformLimits(hand, rotationX=(-80, 80), enableRotationX=(True, True))
    cmds.addAttr(hand, longName="ik", attributeType="double", min=0, max=1, dv=1, keyable=True)
    flip = cmds.createNode("reverse", name="ik_to_fk")
    cmds.connectAttr(hand + ".ik", handle + ".ikBlend")
    cmds.connectAttr(hand + ".ik", flip + ".inputX")
    cmds.connectAttr(flip + ".outputX", fk + ".visibility")
    cmds.setKeyframe(hand, attribute="translateY", time=0, value=0)
    cmds.setKeyframe(hand, attribute="translateY", time=10, value=4)
    cmds.setKeyframe(shoulder, attribute="rotateY", time=0)
    cmds.currentTime(10)
    cmds.character(hand, name="arm_set")
    cmds.select(clear=True)


def check_get_rig_info() -> str:
    build_arm_rig()
    rig = assert_read_only("get_rig_info", root="rig_ctrls")
    assert rig["root"] == "rig_ctrls" and rig["kind"] == "controls", rig
    controls = {entry["name"]: entry for entry in rig["controls"]["items"]}
    assert sorted(controls) == ["elbow_pole", "fk_ctrl", "hand_ctrl"], sorted(controls)
    hand = controls["hand_ctrl"]
    assert "translate" in hand["keyable"] and "ik" in hand["keyable"], hand
    assert "scale" not in hand["keyable"], hand
    assert hand["values"]["translate"] == [20, 4, 0], hand
    assert hand["limits"]["rotateX"] == [-80, 80] and hand["limits"]["ik"] == [0, 1], hand
    assert hand["keys"] == 2 and hand["range"] == [0, 10], hand
    assert controls["fk_ctrl"]["ro"] == "yzx", controls["fk_ctrl"]

    ik = rig["ik"]["items"][0]
    assert (ik["name"], ik["solver"], ik["blend"]) == ("arm_ik", "ikRPsolver", 1), ik
    assert ik["pole"] == "elbow_pole" and ik["driven_by"] == ["hand_ctrl"], ik
    constraints = rig["constraints"]["items"]
    assert {"type": "orientConstraint", "node": "wrist", "targets": ["fk_ctrl"]} in constraints
    switch = rig["switches"]["items"][0]
    assert switch["attr"] == "hand_ctrl.ik" and switch["range"] == [0, 1], switch
    assert "arm_ik.ikBlend" in switch["drives"], switch
    assert "fk_ctrl.visibility" in switch["drives"], switch
    assert rig["character_sets"]["items"][0]["name"] == "arm_set", rig["character_sets"]

    whole = call("get_rig_info")
    joints = {entry["name"]: entry for entry in whole["controls"]["items"]}
    assert joints["shoulder"]["ik"] == "arm_ik", joints["shoulder"]
    assert "rotate" in joints["shoulder"]["driven"], joints["shoulder"]

    cmds.file(new=True, force=True)
    cmds.select(clear=True)
    cmds.joint(name="hips", position=(0, 90, 0))
    cmds.joint(name="knee", position=(0, 50, 0))
    bones = call("get_rig_info")
    assert bones["kind"] == "joints" and bones["controls"]["total"] == 2, bones
    expect_error("get_rig_info", "bmaya scene", root="nobody")
    return "controls, driven and locked attrs, limits, IK, constraints, switches, joints"


def gltf_missing() -> str:
    """Why maya-glb-io cannot be used here, or "" when it can."""
    from bmaya_bridge.handlers import _gltf

    try:
        _gltf.library()
    except BridgeError as exc:
        return exc.message
    return ""


def check_export_gltf() -> str:
    from bmaya_cli.modelfile import compare, read

    folder = WORK_DIR / "gltf"
    target = folder / "hero.glb"
    geometry = check_export_geometry()
    missing = gltf_missing()
    if missing:
        expect_error("export_gltf", "bmaya install --gltf", path=str(target))
        return f"skipped, {missing}; {geometry}"
    cmds.select("crate", replace=True)
    time = cmds.currentTime(query=True)
    result = assert_read_only("export_gltf", path=str(target), clips=True)
    assert target.is_file() and result["size"] == target.stat().st_size > 0, result
    assert cmds.currentTime(query=True) == time, "the export left the time moved"
    names = result["options"]["animations"]
    assert names == ["spin", "nod", "wave"], names
    contents = read(target)
    assert [take.name for take in contents.takes] == names, contents.takes
    assert compare(contents, result["expected"]) == [], compare(contents, result["expected"])
    spine = next(joint for joint in contents.joints if joint.name == "spine")
    assert max(abs(a - b) for a, b in zip(spine.at, (0.0, 0.02, 0.0), strict=True)) < 1e-4, spine
    assert contents.unit == "m" and contents.up == "y", (contents.unit, contents.up)

    nod = call("export_gltf", path=str(folder / "nod.gltf"), clip="nod")
    assert nod["options"]["animations"] == ["nod"], nod["options"]
    assert (folder / "nod.bin").is_file(), sorted(p.name for p in folder.iterdir())
    nod_take = read(folder / "nod.gltf").takes[0]
    assert [round(s * 24, 3) for s in nod_take.seconds] == [2, 4], nod_take
    static = call("export_gltf", path=str(folder / "static.glb"), selection_only=True)
    assert static["options"]["animations"] == [] and not read(folder / "static.glb").takes
    named = call("export_gltf", path=str(folder / "named.glb"), names="crate")
    assert named["nodes"]["items"] == ["crate"], named

    expect_error("export_gltf", ".glb or .gltf", path=str(WORK_DIR / "hero.fbx"))
    expect_error("export_gltf", "cannot go with", path=str(target), clips=True, clip="nod")
    cmds.select(clear=True)
    return (
        f"3 clips in one file, {result['size']} bytes, bind pose in metres, .gltf, static; "
        f"{geometry}"
    )


def geometry_cases() -> list[str]:
    cube = cmds.polyCube(name="geo_cube", constructionHistory=False)[0]
    for faces, name in (("f[0:2]", "geo_red"), ("f[3:5]", "geo_blue")):
        shader = cmds.shadingNode("lambert", asShader=True, name=name)
        engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
        cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
        cmds.sets(f"{cube}.{faces}", edit=True, forceElement=engine)
    bevel = cmds.polyCube(name="geo_bevel", constructionHistory=False)[0]
    cmds.polyBevel3(bevel, fraction=0.2, segments=2, constructionHistory=False)
    cmds.polySoftEdge(bevel, angle=40, constructionHistory=False)
    colored = cmds.polyCube(name="geo_colored", constructionHistory=False)[0]
    cmds.polyColorPerVertex(colored, rgb=(0.2, 0.4, 0.6), colorDisplayOption=True)
    pair = cmds.polyCube(name="geo_pair", constructionHistory=False)[0]
    card = cmds.polyPlane(subdivisionsX=1, subdivisionsY=1, constructionHistory=False)[0]
    cmds.parent(cmds.listRelatives(card, shapes=True)[0], pair, shape=True, relative=True)
    cmds.delete(card)
    copy = cmds.instance(bevel, name="geo_bevel_copy")[0]
    return [cube, bevel, colored, pair, copy]


def check_export_geometry() -> str:
    from bmaya_cli.modelfile import compare, read, read_back

    made = geometry_cases()
    try:
        cmds.select(made, replace=True)
        for preset in ("unity", "unreal"):
            path = WORK_DIR / f"geometry_{preset}.fbx"
            reply = call("export_fbx", path=str(path), preset=preset, selection_only=True)
            geometry = reply["expected"]["geometry"]
            assert geometry["geo_cube"] == {"tris": 12, "materials": 2, "flat": 12}, geometry
            assert geometry["geo_bevel"]["flat"] == 32, geometry
            assert geometry["geo_colored"]["color_sets"], geometry
            assert "geo_pair" not in geometry, geometry
            lost = [issue.split(":")[0] for issue in reply["issues"]]
            assert lost == ["geo_bevel", "geo_pair", "geo_bevel_copy"], reply["issues"]
            issues = compare(read(path), reply["expected"])
            assert issues == [], (preset, issues)
        wrong = {**reply["expected"], "geometry": {"geo_cube": {**geometry["geo_cube"]}}}
        wrong["geometry"]["geo_cube"].update(tris=6, color_sets=["ao"])
        assert compare(read(path), wrong) == [
            "mesh 'geo_cube': the file has 12 triangles, the scene 6",
            "mesh 'geo_cube': the scene has vertex colours (ao), the file none",
        ]
        if gltf_missing():
            return "FBX holds what the scene has, both presets; glTF skipped"
        path = WORK_DIR / "gltf" / "geometry.glb"
        reply = call("export_gltf", path=str(path), selection_only=True)
        geometry = reply["expected"]["geometry"]
        assert sorted(geometry) == sorted(made), reply["expected"]
        assert geometry["geo_pair"] == {"tris": 14, "materials": 1, "flat": 14}, geometry
        issues = reply["issues"] + read_back(str(path), reply["expected"]).issues
        assert issues == [], issues
    finally:
        cmds.select(clear=True)
        cmds.delete(made)
    return "FBX and glTF hold what the scene has; FBX loses a second shape"


def check_import_gltf() -> str:
    source = WORK_DIR / "gltf" / "import_me.glb"
    missing = gltf_missing()
    if missing:
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"")
        expect_error("import_gltf", "bmaya install --gltf", path=str(source))
        return f"skipped, {missing}"
    cmds.select("body", replace=True)
    call("export_gltf", path=str(source), selection_only=True, animation=True)
    cmds.select(clear=True)
    before = cmds.ls(assemblies=True, long=True)
    joints = set(cmds.ls(type="joint", long=True))
    shapes = len(cmds.ls(type="blendShape"))
    result = call("import_gltf", path=str(source))
    assert len(cmds.ls(type="blendShape")) == shapes + 1, "the morph targets did not come in"
    assert result["clips"]["items"] == [{"name": "import_me", "range": [1, 24]}], result
    added = result["imported"]["items"]
    assert added and result["modified"] is True, result
    new_joints = set(cmds.ls(type="joint", long=True)) - joints
    assert len(new_joints) == 3, new_joints
    skins = set()
    for joint in new_joints:
        skins.update(cmds.listConnections(joint, type="skinCluster") or [])
    assert len(skins) == 1, skins
    cmds.undo()
    assert cmds.ls(assemblies=True, long=True) == before, "undo left imported nodes"
    assert not cmds.ls("bookmark_import_me*"), "undo left the bookmark"
    expect_error("import_gltf", "File not found", path=str(WORK_DIR / "nothing.glb"))
    expect_error("import_gltf", ".glb and .gltf", path=str(Path(__file__)))
    names = check_gltf_names()
    return f"{len(added)} roots, skin, morphs, a bookmark, one undo step takes it all back; {names}"


def check_gltf_names() -> str:
    from bmaya_bridge.handlers import _gltf

    from bmaya_cli.modelfile import compare, read

    missing = gltf_missing()
    if missing:
        return f"skipped, {missing}"
    folder = WORK_DIR / "gltf"
    cmds.undoInfo(openChunk=True)
    try:
        lid = cmds.polyCube(name="lid_part")[0]
        for attr, value in (("gltfName", "Lid Part.001"), ("gltfNameOf", "lid_part")):
            cmds.addAttr(lid, longName=attr, dataType="string")
            cmds.setAttr(f"{lid}.{attr}", value, type="string")
        assert _gltf.written_name(lid) == "Lid Part.001"
        cmds.select(lid, replace=True)
        kept = call("export_gltf", path=str(folder / "lid.glb"), selection_only=True)
        assert kept["expected"]["meshes"] == ["Lid Part.001"], kept["expected"]
        contents = read(folder / "lid.glb")
        assert [mesh.name for mesh in contents.meshes] == ["Lid Part.001"], contents.meshes
        assert compare(contents, kept["expected"]) == [], compare(contents, kept["expected"])

        renamed = cmds.rename(lid, "lid_renamed")
        assert _gltf.written_name(renamed) == "lid_renamed"
        cmds.select(renamed, replace=True)
        plain = call("export_gltf", path=str(folder / "lid2.glb"), selection_only=True)
        assert plain["expected"]["meshes"] == ["lid_renamed"], plain["expected"]
        assert [mesh.name for mesh in read(folder / "lid2.glb").meshes] == ["lid_renamed"]

        from maya_glb_io import importer

        if importer.draco_ready():
            draco = "the decoder is installed"
        else:
            source = folder / "draco.gltf"
            source.write_text(
                json.dumps(
                    {
                        "asset": {"version": "2.0"},
                        "meshes": [
                            {
                                "primitives": [
                                    {
                                        "attributes": {},
                                        "extensions": {
                                            "KHR_draco_mesh_compression": {
                                                "bufferView": 0,
                                                "attributes": {},
                                            }
                                        },
                                    }
                                ]
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            expect_error("import_gltf", "bmaya install --draco", path=str(source))
            draco = "a Draco file is refused with the install hint"
    finally:
        cmds.undoInfo(closeChunk=True)
        cmds.undo()
        cmds.select(clear=True)
    assert not cmds.objExists("lid_part") and not cmds.objExists("lid_renamed")
    return f"a kept glTF name is written and expected, a renamed node is not; {draco}"


def check_scene_file() -> str:
    saved = call("scene_file", action="save", path=str(WORK_DIR / "scenes" / "check.ma"))
    assert saved["scene"].endswith("scenes/check.ma") and saved["modified"] is False, saved

    cmds.polyCube(name="unsaved_change")
    expect_error("scene_file", "--discard", action="new")
    expect_error("scene_file", "--discard", action="open", path=saved["scene"])
    reopened = call("scene_file", action="open", path=saved["scene"], force=True)
    assert not cmds.objExists("unsaved_change") and reopened["modified"] is False, reopened

    fresh = call("scene_file", action="new")
    assert fresh["scene"] == "untitled", fresh
    expect_error("scene_file", "path", action="save")

    imported = call("scene_file", action="import", path=str(WORK_DIR / "crate.fbx"))
    assert imported["imported"]["total"] >= 1, imported
    imported_ma = call("scene_file", action="import", path=saved["scene"])
    assert imported_ma["imported"]["total"] == 8, imported_ma
    assert "cannot undo an import" in imported_ma["note"], imported_ma
    assert cmds.undoInfo(query=True, undoQueueEmpty=True), "an import can be undone after all"
    fbx = str(WORK_DIR / "crate.fbx")
    for wanted in ("src", "src1"):
        spaced = call("scene_file", action="import", path=fbx, namespace="src")
        assert spaced["namespace"] == wanted, spaced
        roots = spaced["imported"]["items"]
        assert roots and all(root.startswith(wanted + ":") for root in roots), spaced
    assert cmds.namespaceInfo(currentNamespace=True, absoluteName=True) == ":"
    assert mel.eval("FBXImportMode -q") == "merge"
    ma_spaced = call("scene_file", action="import", path=saved["scene"], namespace="kit")
    assert ma_spaced["namespace"] == "kit" and ma_spaced["imported"]["total"] == 8
    expect_error("scene_file", "namespace", action="import", path=fbx, namespace="9 x")

    check_flag_only(saved["scene"])
    expect_error("scene_file", "not found", action="open", path=str(WORK_DIR / "missing.ma"))
    expect_error("scene_file", "new, open", action="rename")
    return "save as, unsaved guard, force open, new, fbx and ma import, namespaces ok"


def check_flag_only(scene: str) -> None:
    """A scene only flagged modified is replaced with a note; one with an edit is not."""
    from bmaya_bridge.handlers import status

    call("scene_file", action="new", force=True)
    status.take_baseline("check")
    cmds.file(modified=True)
    opened = call("scene_file", action="open", path=scene)
    assert "nothing `bmaya file status` compares" in opened["note"], opened
    status.take_baseline("check")
    cmds.file(modified=True)
    assert "note" in call("scene_file", action="new"), "new refused a flagged scene"
    status.take_baseline("check")
    cmds.polyCube(name="real_change")
    refused = expect_error("scene_file", "file status", action="new")
    assert "unsaved changes" in refused.message, refused
    status.BASELINE.clear()
    cmds.file(modified=True)
    expect_error("scene_file", "--discard", action="new")
    call("scene_file", action="new", force=True)
    cmds.polyCube(name="dense_stand_in")
    usual = status.SAMPLED_OVER
    status.SAMPLED_OVER = 4
    try:
        status.take_baseline("check")
        cmds.file(modified=True)
        expect_error("scene_file", "--discard", action="new")
    finally:
        status.SAMPLED_OVER = usual
    call("scene_file", action="new", force=True)


def check_undo() -> str:
    cmds.file(new=True, force=True)
    cmds.flushUndo()
    call("execute_maya_code", code="cmds.polyCube(name='first')")
    call("execute_maya_code", code="cmds.polyCube(name='second')")
    call("get_scene_info")
    result = call("undo")
    assert result["undone"] == 1, result
    assert cmds.objExists("first") and not cmds.objExists("second"), result

    drained = call("undo", steps=10)
    assert drained["undone"] == 1 and drained.get("queue_empty") is True, drained
    assert not cmds.objExists("first"), drained
    return "single step, early stop on empty queue ok"


def check_bridge_dispatch() -> str:
    from bmaya_bridge.journal import Journal
    from bmaya_bridge.server import BridgeServer

    journal = Journal(WORK_DIR / "logs", crash_log=False)
    bridge = BridgeServer(journal, schedule=lambda callback: callback())

    def send(command: str, **params: object) -> dict[str, Any]:
        request = {"id": 1, "client": "check", "command": command, "params": params}
        return bridge.handle(request)

    try:
        cmds.file(new=True, force=True)
        cmds.flushUndo()
        for name in ("first", "second"):
            reply = send("execute_maya_code", code=f"cmds.polyCube(name='{name}')")
            assert reply["ok"], reply
        undone = send("undo", steps=1)
        assert undone["ok"] and undone["result"]["undone"] == 1, undone
        assert cmds.objExists("first") and not cmds.objExists("second"), undone
        assert cmds.undoInfo(query=True, redoName=True), "undo left nothing to redo"

        failed = send("execute_maya_code", code="print('before')\nraise ValueError('boom')")
        error = failed["error"]
        assert error["type"] == "ValueError" and error["stdout"] == "before\n", failed
        assert "line 2" in error["hint"], failed
    finally:
        journal.close()
    return f"undo removed only 'second', next undo: {undone['result'].get('next')}"


def check_shared_maya() -> str:
    from bmaya_bridge.journal import Journal
    from bmaya_bridge.server import BridgeServer

    journal = Journal(WORK_DIR / "logs-shared", crash_log=False)
    bridge = BridgeServer(journal, schedule=lambda callback: callback())

    def send(client: str, command: str, **params: object) -> dict[str, Any]:
        request = {"id": 1, "client": client, "command": command, "params": params}
        return bridge.handle(request)

    def make(client: str, name: str) -> None:
        reply = send(client, "execute_maya_code", code=f"cmds.polyCube(name='{name}')")
        assert reply["ok"], reply

    try:
        cmds.file(new=True, force=True)
        cmds.flushUndo()
        make("claude-1", "mine_a")
        make("claude-1", "mine_b")
        make("codex-2", "theirs")

        mel.eval("select -r mine_a")
        blocked = send("claude-1", "undo", steps=3)
        assert cmds.ls(selection=True) == ["mine_a"], "a refused undo lost the selection"
        assert not blocked["ok"] and "codex-2" in blocked["error"]["message"], blocked
        assert cmds.objExists("theirs"), "undo reverted another client's step"

        partial = send("codex-2", "undo", steps=3)
        assert partial["ok"], partial
        assert partial["result"]["undone"] == 1, partial
        assert partial["result"]["blocked_by"] == "claude-1", partial
        assert partial["result"]["top"] and "next" not in partial["result"], partial
        assert "queue_empty" not in partial["result"], partial
        assert cmds.objExists("mine_b") and not cmds.objExists("theirs"), partial

        cmds.polySphere(name="by_hand")
        manual = send("claude-1", "undo")
        assert not manual["ok"] and "bmaya command" in manual["error"]["message"], manual
        assert cmds.objExists("by_hand"), "undo reverted a change made in the UI"
        forced = send("claude-1", "undo", force=True)
        assert forced["ok"] and forced["result"]["undone"] == 1, forced
        assert forced["result"]["ui_entries_undone"] == 1, forced
        assert not cmds.objExists("by_hand") and not cmds.objExists("mine_b"), forced
        make("claude-1", "mine_b")
        make("codex-2", "theirs")
        never = send("claude-1", "undo", force=True)
        assert not never["ok"] and "codex-2" in never["error"]["message"], never
        assert send("codex-2", "undo")["ok"]

        mel.eval("select -r mine_a")
        mel.eval("select -cl")
        cmds.undoInfo(openChunk=True, chunkName="checkPostImportCallback;")
        cmds.polyCube(name="by_callback")
        cmds.undoInfo(closeChunk=True)
        own = send("claude-1", "undo", steps=5)
        assert own["ok"] and own["result"]["undone"] == 2, own
        assert own["result"].get("queue_empty") is True, own
        assert "ui_entries_undone" not in own["result"], own
        assert not cmds.objExists("mine_a") and not cmds.objExists("by_callback"), own

        cmds.file(modified=False)
        refused = send("claude-1", "scene_file", action="new")
        assert not refused["ok"] and "codex-2" in refused["error"]["message"], refused
        assert "force" in refused["error"]["hint"], refused
        scene = str(WORK_DIR / "scenes" / "check.ma")
        refused_open = send("claude-1", "scene_file", action="open", path=scene)
        assert not refused_open["ok"] and "codex-2" in refused_open["error"]["message"]
        forced = send("claude-1", "scene_file", action="new", force=True)
        assert forced["ok"], forced

        alone = BridgeServer(journal, schedule=lambda callback: callback())
        request = {"id": 1, "client": "claude-1", "command": "scene_file"}
        assert alone.handle({**request, "params": {"action": "new"}})["ok"]
    finally:
        journal.close()
    return "undo stops at other clients and UI edits, scene_file guards a shared Maya"


def check_stop() -> str:
    from bmaya_bridge import lifecycle
    from bmaya_bridge.journal import Journal
    from bmaya_bridge.server import BridgeServer

    journal = Journal(WORK_DIR / "logs-stop", crash_log=False)
    bridge = BridgeServer(journal, schedule=lambda callback: callback())
    asked: list[bool] = []

    def send(client: str, command: str, **params: object) -> dict[str, Any]:
        request = {"id": 1, "client": client, "command": command, "params": params}
        return bridge.handle(request)

    try:
        cmds.file(new=True, force=True)
        with_window = send("claude-1", "stop")
        assert not with_window["ok"] and "window" in with_window["error"]["message"], with_window

        lifecycle.set_exit(lambda: asked.append(True))
        made = send("claude-1", "execute_maya_code", code="cmds.polyCube(name='unsaved')")
        assert made["ok"], made
        unsaved = send("claude-1", "stop")
        assert not unsaved["ok"] and "unsaved" in unsaved["error"]["message"], unsaved
        assert "bmaya file save" in unsaved["error"]["hint"], unsaved

        cmds.file(modified=False)
        stopped = send("claude-1", "stop")
        assert stopped["ok"] and stopped["result"]["stopped"] is True, stopped
        assert stopped["result"]["scene"] == "untitled", stopped
        assert asked == [True]

        shared = send("codex-2", "stop")
        assert not shared["ok"] and "claude-1" in shared["error"]["message"], shared
        assert asked == [True], "a refused stop still ended Maya"
        cmds.polyCube(name="unsaved_again")
        assert send("codex-2", "stop", force=True)["ok"]
        assert asked == [True, True]
    finally:
        lifecycle.set_exit(None)
        journal.close()
    return "stop refuses a Maya with a window, unsaved work and a shared Maya"


def build_reach() -> tuple[str, str]:
    cmds.file(new=True, force=True)
    cmds.select(clear=True)
    start = cmds.joint(name="reach_start", position=(0, 0, 0))
    cmds.joint(name="reach_mid", position=(0, 10, 2))
    end = cmds.joint(name="reach_end", position=(0, 20, 0))
    handle = cmds.ikHandle(startJoint=start, endEffector=end, solver="ikRPsolver")[0]
    ctrl = cmds.circle(name="reach_ctrl")[0]
    cmds.move(0, 20, 0, ctrl)
    cmds.pointConstraint(ctrl, handle)
    cmds.setKeyframe(ctrl, attribute="translateY", time=1, value=20)
    cmds.setKeyframe(ctrl, attribute="translateY", time=24, value=12)
    rising = cmds.spaceLocator(name="rising")[0]
    cmds.expression(string=f"{rising}.translateY = frame * 0.5")
    return end, rising


def check_sampling() -> str:
    import time

    from bmaya_bridge.handlers import _common, _sampling
    from bmaya_bridge.handlers._common import scene_kept

    end, rising = build_reach()
    cmds.currentTime(5)
    cmds.select("reach_ctrl")
    cmds.file(modified=False)
    with scene_kept():
        poses = _sampling.sample_poses([end, rising], [1, 12, 24], _sampling.deadline_after())
    tip = [round(pose.position[1], 3) for pose in poses[0]]
    assert tip[0] == 20 and tip[2] == 12, f"IK end did not follow the control: {tip}"
    heights = [round(pose.position[1], 3) for pose in poses[1]]
    assert heights == [0.5, 6, 12], f"expression not evaluated per frame: {heights}"
    assert cmds.currentTime(query=True) == 5, "sampling moved the current time"
    assert cmds.ls(selection=True) == ["reach_ctrl"], "sampling changed the selection"
    assert not cmds.file(query=True, modified=True), "sampling marked the scene modified"
    try:
        _sampling.sample_poses([rising], [1, 2], time.perf_counter() - 1)
    except BridgeError as exc:
        assert "Sampling stopped at frame 1" in exc.message and exc.hint, exc.message
    else:
        raise AssertionError("an expired deadline did not stop sampling")
    assert _common.unit_per_cm() == 1.0 and _sampling.up_index() == 1
    return "IK end, expression, restored time and selection, deadline ok"


def bright_pixels(path: str) -> np.ndarray:
    return pixels_of(path).mean(axis=2) > 200


def bright_centroid(path: str) -> tuple[float, float]:
    ys, xs = np.nonzero(bright_pixels(path))
    assert len(xs), f"no bright pixels in {path}"
    return float(xs.mean()) + 0.5, float(ys.mean()) + 0.5


def bright_count(path: str) -> int:
    return int(bright_pixels(path).sum())


def build_marker(point: tuple[float, float, float]) -> str:
    cmds.file(new=True, force=True)
    ball = cmds.polySphere(name="marker", radius=0.15)[0]
    cmds.move(*point, ball)
    shader = cmds.shadingNode("surfaceShader", asShader=True)
    cmds.setAttr(shader + ".outColor", 1, 1, 1, type="double3")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
    cmds.sets(ball, edit=True, forceElement=engine)
    camera = cmds.camera(focalLength=35, name="aim_cam")[0]
    cmds.move(9, 5, 14, camera)
    cmds.viewLookAt(camera, position=(0, 0, 0))
    return camera


def check_projection() -> str:
    from bmaya_bridge.handlers import _sampling
    from bmaya_bridge.projection import project

    point = (3.0, 2.0, -1.0)
    camera = build_marker(point)
    shape = cmds.listRelatives(camera, shapes=True)[0]
    ortho = cmds.camera(orthographic=True, orthographicWidth=12, name="flat_cam")[0]
    cmds.move(0, 0, 20, ortho)
    cases = [
        (camera, 1, "16:9", 1.0),
        (camera, 0, "1:1", 1.3),
        (camera, 3, "9:16", 1.0),
        (ortho, 1, "16:9", 1.0),
    ]
    worst = 0.0
    for cam, fit, aspect, overscan in cases:
        cam_shape = cmds.listRelatives(cam, shapes=True)[0]
        cmds.setAttr(cam_shape + ".filmFit", fit)
        cmds.setAttr(cam_shape + ".overscan", overscan)
        shot = call(
            "get_viewport_screenshot", camera=cam, aspect=aspect, light="unlit", max_size=400
        )
        seen = bright_centroid(shot["path"])
        view = _sampling.camera_view(cam, shot["width"], shot["height"])
        pixel = project(point, view, shot["width"], shot["height"])
        assert pixel is not None, (cam, fit, aspect)
        miss = max(abs(seen[0] - pixel[0]), abs(seen[1] - pixel[1]))
        assert miss < 1.5, f"{cam} fit {fit} {aspect}: drawn at {seen}, projected at {pixel}"
        worst = max(worst, miss)
    cmds.setAttr(shape + ".overscan", 1.0)
    cmds.setAttr(shape + ".filmFit", 1)

    mover = cmds.spaceLocator(name="mover")[0]
    cmds.setKeyframe(mover, attribute="translateX", time=1, value=-2)
    cmds.setKeyframe(mover, attribute="translateX", time=10, value=2)
    cmds.playbackOptions(minTime=1, maxTime=10)
    shot = call("get_viewport_screenshot", camera=camera, frames="5", trail="mover", light="unlit")
    assert shot["trail"]["keys"] == [1, 10] and shot["trail"]["outside"] == 0, shot["trail"]
    view = _sampling.camera_view(camera, shot["width"], shot["height"])
    start = project((-2.0, 0.0, 0.0), view, shot["width"], shot["height"])
    from PySide6 import QtGui

    color = QtGui.QImage(shot["path"]).pixelColor(int(start[0]), int(start[1])).getRgb()[:3]
    assert close_to(color, (255, 190, 0), 40), f"no key dot at {start}: {color}"
    far = cmds.camera(focalLength=35, name="far_cam")[0]
    cmds.move(90, 50, 140, far)
    cmds.viewLookAt(far, position=(0, 0, 0))
    before = cmds.xform(far, query=True, worldSpace=True, matrix=True)
    nodes = sorted(cmds.ls())
    distant = call("get_viewport_screenshot", camera=far, light="unlit", max_size=400)
    framed = call("get_viewport_screenshot", camera=far, fit="marker", light="unlit", max_size=400)
    assert framed["fitted"] == ["marker"] and framed["camera"]["name"] == far, framed
    assert framed["camera"]["position"] != distant["camera"]["position"], "not the fitted copy"
    small = bright_count(distant["path"])
    big = bright_count(framed["path"])
    assert big > 20 * max(small, 1), f"--fit did not frame the marker: {small} -> {big} pixels"
    seen = bright_centroid(framed["path"])
    assert abs(seen[0] - 200) < 40 and abs(seen[1] - 112) < 40, f"marker not centred: {seen}"
    assert cmds.xform(far, query=True, worldSpace=True, matrix=True) == before, "camera moved"
    assert sorted(cmds.ls()) == nodes, "the fit camera was left behind"

    from bmaya_bridge.handlers import framing

    near = {}
    for name, edge in (("wide", 10000.0), ("tiny", 0.01)):
        cube = cmds.polyCube(width=edge, height=edge, depth=edge, name=f"fit_{name}")[0]
        target = framing.FitTarget(cmds.ls(cube, long=True), [])
        with framing.fitted_camera(far, target, [1.0], (400, 225)) as copy:
            near[name] = cmds.getAttr(cmds.listRelatives(copy, shapes=True)[0] + ".nearClipPlane")
        cmds.delete(cube)
    assert near["wide"] > 100 and near["tiny"] < 0.02, f"fit near planes {near}"

    cmds.setKeyframe("marker", attribute="translateX", time=1, value=-20)
    cmds.setKeyframe("marker", attribute="translateX", time=10, value=20)
    through_persp = call("get_viewport_screenshot", camera="persp", fit="marker", max_size=300)
    assert through_persp["fitted"] == ["marker"], through_persp
    moving = call(
        "get_viewport_screenshot", camera=far, frames="1:10", fit="marker", trail="marker"
    )
    assert moving["trail"]["outside"] == 0, moving["trail"]
    return f"sphere lands within {worst:.2f} px of its projection; trail and --fit in place"


def skin_rows(mesh: str) -> list[dict[str, float]]:
    from bmaya_bridge.handlers import _skin

    shape = cmds.listRelatives(mesh, shapes=True, noIntermediate=True, fullPath=True)[0]
    return _skin.read_skin(_skin.clusters_of(shape)[0], shape).rows


def worst_gap(rows: list[dict[str, float]], other: list[dict[str, float]]) -> float:
    assert len(rows) == len(other), (len(rows), len(other))
    worst = 0.0
    for index, one in enumerate(rows):
        two = other[index]
        for name in set(one) | set(two):
            worst = max(worst, abs(one.get(name, 0.0) - two.get(name, 0.0)))
    return worst


def arm_mesh(name: str, x: float) -> str:
    mesh = cmds.polyCylinder(
        name=name, height=8, radius=1, subdivisionsAxis=12, subdivisionsHeight=12
    )[0]
    cmds.rotate(0, 0, 90, mesh)
    cmds.move(x, 0, 0, mesh)
    cmds.makeIdentity(mesh, apply=True, translate=True, rotate=True)
    cmds.xform(mesh, pivots=(0, 0, 0), worldSpace=True)
    cmds.delete(mesh, constructionHistory=True)
    return mesh


def arm_rig() -> list[str]:
    """A right arm skinned to skin_root and up_r, lo_r, end_r, with the left joints mirrored."""
    cmds.select(clear=True)
    root = cmds.joint(name="skin_root", position=(0, 0, 0))
    cmds.joint(name="up_r", position=(2, 0, 0))
    cmds.joint(name="lo_r", position=(6, 0, 0))
    cmds.joint(name="end_r", position=(10, 0, 0))
    cmds.mirrorJoint("up_r", mirrorYZ=True, mirrorBehavior=True, searchReplace=("_r", "_l"))
    arm = arm_mesh("arm_r", 6)
    cmds.skinCluster(
        [root, "up_r", "lo_r", "end_r"], arm, toSelectedBones=True, maximumInfluences=3
    )
    plain = cmds.polyCube(name="skin_plain", constructionHistory=False)[0]
    return [root, arm, plain]


def check_get_skin_info() -> str:
    made = arm_rig()
    try:
        report = assert_read_only("get_skin_info", names="arm_r")
        entry = report["meshes"][0]
        assert entry["skin"].startswith("skinCluster"), entry
        assert entry["verts"] == 156 and entry["influences"]["total"] == 4, entry
        short = call("get_skin_info", names="arm_r", limit=1)["meshes"][0]["influences"]
        weighted = 4 - entry.get("unused", {"total": 0})["total"]
        assert short["shown"] == 1 and short["with_weight"] == weighted, short
        assert entry["most_per_vertex"] <= 3 and entry["issues"] == [], entry
        assert entry["bind_pose"] == {"at": True, "moved": {"items": [], "shown": 0, "total": 0}}
        assert entry["method"] == "linear" and entry["normalize"] == "interactive", entry

        tight = call("get_skin_info", names="arm_r", max=1)["meshes"][0]
        assert "verts with more than 1 influences" in tight["issues"][0], tight
        assert tight["sample"]["over"], tight

        rows = call("get_skin_info", names="arm_r", verts="0:2,150")["meshes"][0]["rows"]
        assert [row["vertex"] for row in rows["items"]] == [0, 1, 2, 150], rows
        assert abs(sum(rows["items"][0]["weights"].values()) - 1) < 1e-3, rows

        cluster = entry["skin"]
        cmds.setAttr(cluster + ".normalizeWeights", 0)
        cmds.setAttr(f"{cluster}.weightList[0].weights[0]", 5.0)
        for index in cmds.getAttr(f"{cluster}.weightList[1].weights", multiIndices=True):
            cmds.removeMultiInstance(f"{cluster}.weightList[1].weights[{index}]")
        cmds.setAttr(cluster + ".skinningMethod", 1)
        cmds.setAttr("lo_r.rotateZ", 30)
        broken = call("get_skin_info", names="arm_r")["meshes"][0]
        issues = " | ".join(broken["issues"])
        for expected in (
            "1 verts whose weights do not add up to 1",
            "1 unweighted verts",
            "dual quaternion skinning",
        ):
            assert expected in issues, f"{expected!r} missing from {issues}"
        assert broken["bind_pose"]["at"] is False, broken
        assert broken["bind_pose"]["moved"]["items"] == ["lo_r", "end_r"], broken
        assert broken["sample"]["unweighted"] == [1], broken

        from bmaya_bridge.handlers._shapes import preflight

        audited = call("audit_mesh", names="arm_r")["meshes"][0]
        assert audited["skin"]["name"] == cluster, audited
        assert "1 unweighted verts" in audited["issues"], audited["issues"]
        blocking, issues = preflight(["arm_r"])
        assert not blocking and "arm_r: 1 unweighted verts" in issues, issues

        cmds.select("arm_r", replace=True)
        assert call("get_skin_info")["source"] == "selection"
        cmds.select(clear=True)
        assert call("get_skin_info")["source"] == "scene"
        expect_error("get_skin_info", "one mesh", names="arm_r,skin_plain", verts="0")
        expect_error("get_skin_info", "not in the mesh", names="arm_r", verts="9999")
    finally:
        cmds.delete(made)
    return "influences, budget, rows by vertex, broken weights, dq, moved joints ok"


def check_save_skin_weights() -> str:
    made = arm_rig()
    target = WORK_DIR / "weights" / "arm.json"
    try:
        saved = assert_read_only("save_skin_weights", name="arm_r", path=str(target))
        assert saved["verts"] == 156 and saved["joints"] == 4, saved
        data = json.loads(target.read_text(encoding="utf-8"))
        assert data["mesh"] == "arm_r" and len(data["weights"]) == 156, sorted(data)
        assert worst_gap(data["weights"], skin_rows("arm_r")) < 1e-6
        expect_error("save_skin_weights", "no skin", name="skin_plain", path=str(target))
        with open(target, encoding="utf-8"):
            expect_error("save_skin_weights", "another program", name="arm_r", path=str(target))
        assert not Path(str(target) + ".partial").exists()
    finally:
        cmds.delete(made)
    return f"{saved['size']} bytes, rows match the cluster to 1e-6"


def check_edit_skin() -> str:
    made = arm_rig()
    saved = WORK_DIR / "arm_saved.json"
    try:
        call("save_skin_weights", name="arm_r", path=str(saved))
        original = skin_rows("arm_r")
        lines = [check_edit_load(saved, original, made)]
        lines.append(check_edit_copy(made))
        lines.append(check_edit_mirror(made))
        lines.append(check_edit_trim())
        lines.append(check_edit_refusals(saved))
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return "; ".join(lines)


def check_edit_load(saved: Path, original: list[dict[str, float]], made: list[str]) -> str:
    cluster = cmds.ls(cmds.listHistory("arm_r"), type="skinCluster")[0]
    cmds.skinPercent(cluster, "arm_r", transformValue=[("skin_root", 1.0)])
    cmds.flushUndo()
    loaded = call("edit_skin", name="arm_r", load=str(saved))
    assert loaded["source"]["verts"] == 156 and loaded["changed"] > 100, loaded
    assert worst_gap(skin_rows("arm_r"), original) < 1e-5
    cmds.undo()
    assert all(row == {"skin_root": 1.0} for row in skin_rows("arm_r")), "undo missed"
    cmds.redo()
    assert worst_gap(skin_rows("arm_r"), original) < 1e-5

    fresh = arm_mesh("arm_fresh", 6)
    made.append(fresh)
    cmds.flushUndo()
    cmds.select("skin_plain", replace=True)
    bound = call("edit_skin", name=fresh, load=str(saved), max=3)
    assert bound["bound"] == "arm_fresh_skin", bound
    assert cmds.ls(selection=True, long=True) == ["|skin_plain"], "the bind changed the selection"
    assert worst_gap(skin_rows(fresh), original) < 1e-5
    assert cmds.getAttr("arm_fresh_skin.maxInfluences") == 3
    cmds.undo()
    assert not cmds.objExists("arm_fresh_skin"), "undo left the new skin"
    cmds.redo()
    assert cmds.objExists("arm_fresh_skin"), "redo lost the skin"

    partial = WORK_DIR / "partial.json"
    partial.write_text(json.dumps({"weights": {"3": {"up": 1}}}), encoding="utf-8")
    one = call("edit_skin", name=fresh, load=str(partial), rename="{}_r")
    assert one["changed"] == 1 and skin_rows(fresh)[3] == {"up_r": 1.0}, one

    extra = WORK_DIR / "extra.json"
    extra.write_text(json.dumps({"weights": {"4": {"up_l": 1}}}), encoding="utf-8")
    added = call("edit_skin", name=fresh, load=str(extra))
    assert added["added"]["items"] == ["up_l"], added
    cmds.undo()
    assert "up_l" not in cmds.skinCluster("arm_fresh_skin", query=True, influence=True)
    return "load, undo/redo, bind from a file, partial load with rename, added joint ok"


def check_edit_copy(made: list[str]) -> str:
    ours = arm_mesh("arm_remesh", 6)
    theirs = arm_mesh("arm_theirs", 6)
    made.extend([ours, theirs])
    for mesh in (ours, theirs):
        cmds.polyRemesh(
            mesh,
            maxEdgeLength=0.4,
            useRelativeValues=False,
            worldSpace=True,
            constructionHistory=False,
        )
    copied = call("edit_skin", name=ours, copy_from="arm_r")
    assert copied["bound"] == "arm_remesh_skin" and copied["source"]["mesh"] == "arm_r", copied
    assert "far" not in copied, copied
    joints = cmds.skinCluster("arm_r", query=True, influence=True)
    reference = cmds.skinCluster(joints, theirs, toSelectedBones=True, maximumInfluences=4)[0]
    source = cmds.ls(cmds.listHistory("arm_r"), type="skinCluster")[0]
    cmds.copySkinWeights(
        sourceSkin=source,
        destinationSkin=reference,
        noMirror=True,
        surfaceAssociation="closestPoint",
        influenceAssociation=["name"],
        normalize=True,
    )
    gap = worst_gap(skin_rows(ours), skin_rows(theirs))
    assert gap < 1e-4, f"copied weights differ from copySkinWeights by {gap}"

    cmds.setAttr("lo_r.rotateZ", 40)
    again = call("edit_skin", name=ours, copy_from="arm_r")
    assert again["changed"] == 0, again
    unbound = arm_mesh("arm_posed", 6)
    made.append(unbound)
    expect_error("edit_skin", "bmaya bones arm_r --bind", name=unbound, copy_from="arm_r")
    cmds.setAttr("lo_r.rotateZ", 0)
    return f"copy onto a remesh matches copySkinWeights within {gap:.1e}, posed source ok"


def check_edit_mirror(made: list[str]) -> str:
    left = arm_mesh("arm_l", 6)
    cmds.setAttr(left + ".scaleX", -1)
    cmds.makeIdentity(left, apply=True, scale=True)
    cmds.setAttr(left + ".opposite", False)
    cmds.polyNormal(left, normalMode=0, userNormalMode=0, constructionHistory=False)
    made.append(left)
    mirrored = call("edit_skin", name=left, copy_from="arm_r", mirror="x")
    assert mirrored["mirror"]["paired"] == 3, mirrored
    assert mirrored["mirror"]["unpaired"]["items"] == ["skin_root"], mirrored
    expected = [
        {name[:-2] + "_l" if name.endswith("_r") else name: weight for name, weight in row.items()}
        for row in skin_rows("arm_r")
    ]
    gap = worst_gap(skin_rows(left), expected)
    assert gap < 1e-5, f"mirrored weights are off by {gap}"

    body = cmds.polyCylinder(
        name="skin_body", height=20, radius=1, subdivisionsAxis=12, subdivisionsHeight=20
    )[0]
    cmds.rotate(0, 0, 90, body)
    cmds.makeIdentity(body, apply=True, rotate=True)
    cmds.delete(body, constructionHistory=True)
    made.append(body)
    joints = ["skin_root", "up_r", "lo_r", "end_r", "up_l", "lo_l", "end_l"]
    cluster = cmds.skinCluster(joints, body, toSelectedBones=True, maximumInfluences=3)[0]
    cmds.skinPercent(cluster, body, transformValue=[("skin_root", 1.0)])
    points = cmds.xform(body + ".vtx[*]", query=True, worldSpace=True, translation=True)
    xs = [points[index] for index in range(0, len(points), 3)]
    for vertex, x in enumerate(xs):
        if x > 4:
            cmds.skinPercent(cluster, f"{body}.vtx[{vertex}]", transformValue=[("lo_r", 1.0)])
    expect_error("edit_skin", "which half", name=body, mirror="x")
    half = call("edit_skin", name=body, mirror="+x")
    assert half["source"] == {"half": "+x"}, half
    rows = skin_rows(body)
    on_left = [vertex for vertex, row in enumerate(rows) if row.get("lo_l", 0) > 0.99]
    assert on_left == [vertex for vertex, x in enumerate(xs) if x < -4], on_left
    assert all(rows[vertex] == {"skin_root": 1.0} for vertex, x in enumerate(xs) if abs(x) < 1e-6)
    return f"mirror onto a flipped copy within {gap:.1e}, half of one mesh ok"


def check_edit_trim() -> str:
    cluster = cmds.ls(cmds.listHistory("arm_r"), type="skinCluster")[0]
    cmds.setAttr(cluster + ".maintainMaxInfluences", False)
    cmds.skinPercent(
        cluster,
        "arm_r.vtx[0]",
        transformValue=[("skin_root", 0.4), ("up_r", 0.3), ("lo_r", 0.25), ("end_r", 0.05)],
    )
    trimmed = call("edit_skin", name="arm_r", prune="0.1", max=2)
    assert trimmed["pruned"] >= 1 and trimmed["capped"] >= 1, trimmed
    first = skin_rows("arm_r")[0]
    assert sorted(first) == ["skin_root", "up_r"], first
    assert abs(first["skin_root"] - 0.4 / 0.7) < 1e-6, first
    assert trimmed["after"]["most_per_vertex"] <= 2, trimmed
    same = call("edit_skin", name="arm_r", normalize=True)
    assert same["changed"] == 0, same

    handle = cmds.spaceLocator(name="skin_handle")[0]
    try:
        cmds.skinCluster(cluster, edit=True, addInfluence=handle, weight=0.0)
        kept = call("edit_skin", name="arm_r", prune="0.01")
        assert "influence 'skin_handle' is not a joint" in kept["issues"], kept
    finally:
        cmds.skinCluster(cluster, edit=True, removeInfluence=handle)
        cmds.delete(handle)
    return f"prune and --max 2 cut {trimmed['capped']} verts"


def check_edit_refusals(saved: Path) -> str:
    expect_error("edit_skin", "Nothing to change", name="arm_r")
    expect_error("edit_skin", "do not go together", name="arm_r", load=str(saved), copy_from="b")
    expect_error("edit_skin", "--rename", name="arm_r", load=str(saved), rename="{}_x")
    expect_error("edit_skin", "--copy-from", name="skin_plain", load=str(saved))
    expect_error("edit_skin", "no skin", name="skin_plain", copy_from="skin_plain")
    expect_error("edit_skin", "no skin", name="skin_plain", prune="0.1")
    expect_error("edit_skin", "itself", name="arm_r", copy_from="arm_r")
    expect_error("edit_skin", "No weights file", name="arm_r", load=str(saved) + ".missing")
    expect_error("edit_skin", "between 0 and 1", name="arm_r", prune="2")
    expect_error("edit_skin", "Bad mirror", name="arm_r", mirror="w")
    far = arm_mesh("arm_far", 60)
    try:
        expect_error("edit_skin", "overlap", name=far, copy_from="arm_r")
    finally:
        cmds.delete(far)
    return "refusals ok"


def side_rig(prefix: str, parent_at: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> list[str]:
    """A right arm skinned to {prefix}_root and {prefix}_up_r, _lo_r, _end_r, no left side."""
    cmds.select(clear=True)
    root = cmds.joint(name=f"{prefix}_root", position=parent_at)
    cmds.joint(name=f"{prefix}_up_r", position=(parent_at[0] + 2, 0, 0))
    cmds.joint(name=f"{prefix}_lo_r", position=(parent_at[0] + 6, 0, 0.5))
    cmds.joint(name=f"{prefix}_end_r", position=(parent_at[0] + 10, 0, 0))
    cmds.joint(
        f"{prefix}_up_r", edit=True, orientJoint="xyz", secondaryAxisOrient="yup", children=True
    )
    arm = arm_mesh(f"{prefix}_arm_r", parent_at[0] + 6)
    joints = [root, f"{prefix}_up_r", f"{prefix}_lo_r", f"{prefix}_end_r"]
    cmds.skinCluster(joints, arm, toSelectedBones=True, maximumInfluences=3)
    return [root, arm]


def world_at(node: str) -> list[float]:
    return cmds.xform(node, query=True, worldSpace=True, translation=True)


def shape_points(mesh: str) -> list[Any]:
    shape = cmds.listRelatives(mesh, shapes=True, noIntermediate=True, fullPath=True)[0]
    path = om.MSelectionList().add(shape).getDagPath(0)
    return [om.MPoint(point) for point in om.MFnMesh(path).getPoints(om.MSpace.kWorld)]


def check_get_bones() -> str:
    made = arm_rig()
    try:
        report = assert_read_only("get_bones", names="skin_root")
        assert report["from"] == "bind" and report["roots"]["items"] == ["skin_root"], report
        joints = {entry["name"]: entry for entry in report["joints"]["items"]}
        assert sorted(joints) == sorted(
            ["skin_root", "up_r", "lo_r", "end_r", "up_l", "lo_l", "end_l"]
        ), sorted(joints)
        assert joints["up_r"]["twin"] == "up_l" and joints["lo_r"]["length"] == 4, joints
        assert joints["up_r"]["aim"] == "+x", joints["up_r"]
        assert joints["lo_r"]["verts"] > 0 and joints["lo_l"]["verts"] == 0, joints
        pairs = report["pairs"]
        assert pairs["paired"] == 3 and pairs["mirror"]["kinds"] == {"behavior": 3}, pairs
        assert pairs["mirror"]["off"]["total"] == 0 and report["issues"] == [], report
        assert report["unweighted"]["items"] == ["up_l", "lo_l", "end_l"], report["unweighted"]

        axes = call("get_bones", names="up_r", axes=True)["joints"]["items"][0]
        assert len(axes["axes"]) == 3, axes
        cmds.setAttr("lo_r.rotateZ", 30)
        posed = call("get_bones", names="arm_r")
        assert posed["from"] == "bind" and len(posed["joints"]["items"]) == 4, posed
        assert posed["skins"]["items"][0]["at_bind"] is False, posed["skins"]
        assert {e["name"]: e for e in posed["joints"]["items"]}["lo_r"]["rotate"] == [0, 0, 30]
        cmds.setAttr("lo_r.rotateZ", 0)

        cmds.move(0, 0.5, 0, "lo_l", relative=True)
        shifted = call("get_bones", names="skin_root")
        assert any("twins stand off" in issue for issue in shifted["issues"]), shifted["issues"]
        cmds.move(0, -0.5, 0, "lo_l", relative=True)

        names = {"skin_root": "skin_root", "up_r": "up", "lo_r": "lo", "end_r": "end"}
        reference = []
        for name, short in names.items():
            parent = (cmds.listRelatives(name, parent=True) or [""])[0]
            at = [value / 100.0 for value in world_at(name)]
            reference.append({"name": short, "parent": names.get(parent, ""), "at": at})
        against = {"path": "ref.glb", "unit_scale": 100.0, "joints": reference}
        same = call(
            "get_bones", names="skin_root", against=against, rename="{}_r,skin_root=skin_root"
        )
        assert same["against"]["matched"] == 4 and same["against"]["extra"]["total"] == 3, same
        assert same["against"]["moved"]["total"] == 0, same["against"]
        reference[2]["at"] = [value + 0.01 for value in reference[2]["at"]]
        off = call("get_bones", names="up_r", against=against, rename="{}_r")
        assert off["against"]["moved"]["items"][0]["name"] == "lo_r", off["against"]

        cmds.select(clear=True)
        twin = cmds.joint(name="clash_top")
        cmds.joint(name="lo_r", position=(0, 9, 0))
        cmds.parent(twin, "skin_root")
        clashing = call("get_bones", names="skin_root")
        assert any("used twice" in issue for issue in clashing["issues"]), clashing["issues"]
        expect_error("get_bones", "twice", names="skin_root", against=against)
        cmds.delete(twin)
        expect_error("get_bones", "No joints", names="skin_plain")

        group = cmds.group("skin_root", "arm_r", name="skin_group")
        grouped = call("get_bones", names=group)
        assert grouped["joints"]["total"] == 7, grouped["joints"]["total"]
        cmds.ungroup(group)

        cmds.currentUnit(linear="m")
        try:
            metres = call("get_bones", names="up_r")
            lo = {e["name"]: e for e in metres["joints"]["items"]}["lo_r"]
            assert metres["unit"] == "m" and lo["at"] == [0.06, 0, 0] and lo["length"] == 0.04, lo
            in_metres = {**against, "unit_scale": 100.0}
            matched = call("get_bones", names="up_r", against=in_metres, rename="{}_r")
            assert matched["against"]["moved"]["items"][0]["name"] == "lo_r", matched["against"]
            assert matched["against"]["moved"]["total"] == 1, matched["against"]
        finally:
            cmds.currentUnit(linear="cm")
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return "bind positions, pairs, mirror kinds, unweighted, file compare with units, clashes ok"


def check_set_pose() -> str:
    made = arm_rig()
    try:
        cmds.setAttr("lo_r.rotateZ", 30)
        cmds.setAttr("skin_root.translateY", 2)
        cmds.setKeyframe("lo_r", attribute="rotateY", time=1, value=15)
        cmds.currentTime(1)
        cmds.flushUndo()
        posed = call("set_pose", names="skin_root")
        assert posed["at_bind"] is True, posed
        assert sorted(posed["posed"]["items"]) == ["lo_r", "skin_root"], posed
        assert posed["keyed"]["items"] == ["lo_r"], posed
        assert abs(cmds.getAttr("lo_r.rotateZ")) < 1e-6, cmds.getAttr("lo_r.rotateZ")
        cmds.undo()
        assert abs(cmds.getAttr("lo_r.rotateZ") - 30) < 1e-6, "undo did not bring the pose back"
        cmds.redo()

        cmds.currentUnit(linear="m")
        try:
            cmds.setAttr("lo_r.rotateZ", 20)
            cmds.setAttr("skin_root.translateY", 0.03)
            metric = call("set_pose", names="skin_root")
            assert metric["at_bind"] is True, metric
        finally:
            cmds.currentUnit(linear="cm")
        cmds.setAttr("lo_r.rotateZ", 20)
        cmds.setAttr("lo_r.scaleX", lock=True)
        locked = call("set_pose", names="skin_root")
        assert locked["skipped"]["items"][0] == {"name": "lo_r", "why": "scaleX is locked"}
        cmds.setAttr("lo_r.scaleX", lock=False)
        handle = cmds.ikHandle(startJoint="up_r", endEffector="end_r", name="pose_ik")[0]
        cmds.move(1, 3, 0, handle, relative=True)
        held = call("set_pose", names="skin_root")
        why = {entry["name"]: entry["why"] for entry in held["skipped"]["items"]}
        assert "IK handle" in why.get("up_r", ""), held
        assert held["at_bind"] is False, held
        cmds.delete(handle)
        expect_error("set_pose", "bind pose", names="up_l")
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return "bind pose back, keyed joints named, IK chains skipped, undo ok"


def check_rebind_skin() -> str:
    made = arm_rig()
    try:
        cmds.setAttr("lo_r.rotateZ", 40)
        shown = shape_points("arm_r")
        cmds.flushUndo()
        rebound = call("rebind_skin", names="arm_r")
        entry = rebound["meshes"][0]
        assert entry["mesh_moved"] < 1e-4 and entry["moved"]["items"] == ["lo_r", "end_r"], entry
        gap = max(p.distanceTo(q) for p, q in zip(shape_points("arm_r"), shown, strict=True))
        assert gap < 1e-4, gap
        cluster = entry["skin"]
        assert call("get_skin_info", names="arm_r")["meshes"][0]["bind_pose"]["at"] is True
        cmds.setAttr("lo_r.rotateZ", 0)
        unposed = max(p.distanceTo(q) for p, q in zip(shape_points("arm_r"), shown, strict=True))
        assert unposed > 1.0, "the mesh did not follow the joints after the rebind"
        cmds.setAttr("lo_r.rotateZ", 40)
        cmds.flushUndo()
        call("rebind_skin", names="arm_r")
        cmds.undo()
        assert call("get_skin_info", names="arm_r")["meshes"][0]["bind_pose"]["at"] is True
        cmds.setAttr("lo_r.rotateZ", 0)

        cmds.setAttr("lo_r.rotateZ", 25)
        kept = call("rebind_skin", names="arm_r", keep_shape=True)
        assert kept["shape"] == "bind" and kept["meshes"][0]["mesh_moved"] > 1.0, kept
        poses = cmds.listConnections(cluster + ".bindPose") or []
        assert poses == [kept["meshes"][0]["bind_pose"]] == [cluster + "_bindPose"], poses
        cmds.setAttr("lo_r.rotateZ", 15)
        before = cmds.getAttr(cluster + ".bindPreMatrix[2]")
        expect_error("rebind_skin", "no skin", names="arm_r,skin_plain")
        assert cmds.getAttr(cluster + ".bindPreMatrix[2]") == before, "arm_r was rebound anyway"
        expect_error("rebind_skin", "no skin", names="skin_plain")
        expect_error("rebind_skin", "Name", names="")
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])

    cmds.select(clear=True)
    root = cmds.joint(name="rb_root", position=(0, 0, 0))
    cmds.joint(name="rb_mid", position=(0, 2, 0))
    body = cmds.polyCylinder(name="rb_body", height=4, subdivisionsHeight=4)[0]
    cmds.move(0, 2, 0, body)
    cmds.makeIdentity(body, apply=True, translate=True)
    cmds.delete(body, constructionHistory=True)
    cmds.skinCluster([root, "rb_mid"], body, toSelectedBones=True)
    smile = cmds.duplicate(body, name="rb_smile")[0]
    cmds.move(0, 0.5, 0, smile + ".vtx[0:5]", relative=True)
    shapes = cmds.blendShape(smile, body, name="rb_shapes", frontOfChain=True)[0]
    cmds.delete(smile)
    try:
        cmds.setAttr(shapes + ".w[0]", 1.0)
        cmds.setAttr("rb_mid.rotateZ", 20)
        shown = shape_points(body)
        call("rebind_skin", names=body)
        chained = max(p.distanceTo(q) for p, q in zip(shape_points(body), shown, strict=True))
        assert chained < 1e-4, f"rebind behind a blendShape moved the mesh by {chained}"
    finally:
        cmds.delete(body, root)
    return f"posed rebind kept the mesh within {gap:.1e}, keep-shape, blendShape chain ok"


def joint_axes(joint: str) -> list[list[float]]:
    matrix = cmds.xform(joint, query=True, worldSpace=True, matrix=True)
    rows = [matrix[0:3], matrix[4:7], matrix[8:11]]
    return [[value / max(1e-12, sum(v * v for v in row) ** 0.5) for value in row] for row in rows]


def check_orient_keep() -> None:
    made = side_rig("ok")
    try:
        cmds.setAttr("ok_lo_r.rotateZ", 25)
        cmds.setAttr("ok_up_r.rotateX", -15)
        shown = shape_points("ok_arm_r")
        axes = {joint: joint_axes(joint) for joint in ("ok_up_r", "ok_lo_r")}
        kept = call("orient_joints", names="ok_root", orient="keep")
        assert kept["orient"] == "keep" and kept["mesh_moved"] < 1e-4, kept
        for joint, before in axes.items():
            assert cmds.getAttr(joint + ".rotate")[0] == (0.0, 0.0, 0.0), joint
            now = joint_axes(joint)
            assert max(abs(now[r][c] - before[r][c]) for r in range(3) for c in range(3)) < 1e-6
        moved = max(
            abs(a - b)
            for old, new in zip(shown, shape_points("ok_arm_r"), strict=True)
            for a, b in zip(old, new, strict=True)
        )
        assert moved < 1e-4, moved
    finally:
        cmds.delete(made)


def check_orient_joints() -> str:
    check_orient_keep()
    made = side_rig("or")
    try:
        cmds.setAttr("or_lo_r.rotateZ", 25)
        shown = shape_points("or_arm_r")
        places = {joint: world_at(joint) for joint in ("or_up_r", "or_lo_r", "or_end_r")}
        cmds.flushUndo()
        world = call("orient_joints", names="or_root", orient="world")
        assert world["mesh_moved"] < 1e-4, world
        for joint, at in places.items():
            assert max(abs(a - b) for a, b in zip(world_at(joint), at, strict=True)) < 1e-4, joint
            axes = joint_axes(joint)
            assert max(abs(axes[r][c] - (r == c)) for r in range(3) for c in range(3)) < 1e-6, axes
            assert cmds.getAttr(joint + ".rotate")[0] == (0.0, 0.0, 0.0), joint
        gap = max(p.distanceTo(q) for p, q in zip(shape_points("or_arm_r"), shown, strict=True))
        assert gap < 1e-4, gap
        cmds.undo()
        assert abs(cmds.getAttr("or_lo_r.rotateZ") - 25) < 1e-6, "undo did not put rotate back"

        aimed = call("orient_joints", names="or_up_r", orient="-zy")
        bones = {e["name"]: e for e in call("get_bones", names="or_up_r")["joints"]["items"]}
        assert bones["or_up_r"]["aim"] == "-z" and bones["or_lo_r"]["aim"] == "-z", bones
        lo = joint_axes("or_lo_r")
        assert lo[1][1] > 0.9, f"+y should stay up: {lo}"
        end = joint_axes("or_end_r")
        assert max(abs(a - b) for a, b in zip(end[2], lo[2], strict=True)) < 1e-6, (end, lo)
        assert aimed["mesh_moved"] < 1e-4, aimed
        moved = max(p.distanceTo(q) for p, q in zip(shape_points("or_arm_r"), shown, strict=True))
        assert moved < 1e-4, moved

        holder = cmds.group(empty=True, name="or_gap", parent="or_up_r")
        cmds.parent("or_lo_r", holder)
        cmds.select(clear=True)
        twist = cmds.joint(name="or_twist_r", position=(6.0, 0.0, 0.5))
        cmds.parent(twist, "or_lo_r")
        cmds.reorder(twist, front=True)
        tip_holder = cmds.group(empty=True, name="or_tip_gap", parent="or_end_r")
        cmds.select(clear=True)
        tip = cmds.joint(name="or_tip_r", position=(9.0, 0.0, 0.0))
        cmds.parent(tip, tip_holder)
        places = {joint: world_at(joint) for joint in ("or_lo_r", "or_end_r", "or_twist_r")}
        kept = call("orient_joints", names="or_arm_r", orient="xy")
        tip_axes = joint_axes("or_tip_r")
        end_axes = joint_axes("or_end_r")
        tip_off = max(abs(tip_axes[r][c] - end_axes[r][c]) for r in range(3) for c in range(3))
        assert tip_off < 1e-6, ("a leaf under a transform follows its joint", tip_axes, end_axes)
        for joint, at in places.items():
            gap_off = max(abs(a - b) for a, b in zip(world_at(joint), at, strict=True))
            assert gap_off < 1e-4, (joint, at, world_at(joint))
        assert kept["mesh_moved"] < 1e-4, kept
        assert {"name": "or_lo_r", "at": "or_end_r"} in kept["aimed"]["items"], kept

        cmds.currentUnit(linear="m")
        try:
            metric = world_at("or_end_r")
            call("orient_joints", names="or_root", orient="world")
            assert max(abs(a - b) for a, b in zip(world_at("or_end_r"), metric, strict=True)) < 1e-6
        finally:
            cmds.currentUnit(linear="cm")

        cmds.setAttr("or_end_r.rotateX", lock=True)
        expect_error("orient_joints", "locked", names="or_root", orient="world")
        cmds.setAttr("or_end_r.rotateX", lock=False)
        cmds.setKeyframe("or_lo_r", attribute="rotateX", time=1, value=5)
        expect_error("orient_joints", "keys", names="or_root", orient="world")
        expect_error("orient_joints", "Bad --orient", names="or_root", orient="xx")
        expect_error("orient_joints", "Bad --up", names="or_root", orient="xy", up="w")
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return f"world axes and -z down the bone, mesh kept within {gap:.1e}, keys refused, undo ok"


def finger_mesh(name: str, heights: list[float], x: float) -> str:
    """A capped quad tube along +y with an edge loop at each height, a little thinner up top."""
    import math

    sides = 8
    points = []
    for height in heights:
        size = 1.0 - 0.05 * height
        for side in range(sides):
            angle = 2.0 * math.pi * side / sides
            points.append(om.MPoint(x + size * math.cos(angle), height, size * math.sin(angle)))
    counts = []
    connects = []
    for ring in range(len(heights) - 1):
        for side in range(sides):
            a = ring * sides + side
            b = ring * sides + (side + 1) % sides
            counts.append(4)
            connects.extend([a, b, b + sides, a + sides])
    bottom = len(points)
    points.append(om.MPoint(x, heights[0] - 1.0, 0.0))
    top = len(points)
    points.append(om.MPoint(x, heights[-1] + 1.0, 0.0))
    last = (len(heights) - 1) * sides
    for side in range(sides):
        following = (side + 1) % sides
        counts.extend([3, 3])
        connects.extend([following, side, bottom, last + side, last + following, top])
    transform = cmds.createNode("transform", name=name)
    parent = om.MSelectionList().add(transform).getDependNode(0)
    om.MFnMesh().create(points, counts, connects, parent=parent)
    cmds.sets(transform, edit=True, forceElement="initialShadingGroup")
    return transform


def color_count(path: str, color: tuple[int, int, int], spread: int = 25) -> int:
    return int((np.abs(pixels_of(path) - np.array(color)) <= spread).all(axis=2).sum())


def check_get_topology() -> str:
    from bmaya_bridge.handlers import topology

    heights = [0.0, 0.25, 0.5, 1.1, 1.35, 1.6, 2.1]
    first = finger_mesh("topo_a", heights, 0.0)
    try:
        found = assert_read_only("get_topology", name=first)
        assert found["loops"]["total"] == 7 and found["tubes"]["total"] == 1, found
        assert found["valence"] == {"4": 56, "8": 2} and found["shells"] == 1, found
        tube = found["tubes"]["items"][0]
        assert [len(run) for run in tube["runs"]] == [3, 3, 1], tube
        assert [joint["at"][1] for joint in tube["joints"]] == [0.25, 1.35], tube
        assert tube["axis"][1] > 0.99 and found["joints"] == 2, tube
        assert "ids" not in found["loops"]["items"][0]
        ids = call("get_topology", name=first, ids=True)["loops"]["items"][0]["ids"]
        assert len(ids) == 8, ids
        loose = call("get_topology", name=first, gap=3.5)["tubes"]["items"][0]
        assert [len(run) for run in loose["runs"]] == [7], loose
        expect_error("get_topology", "below 1", name=first, gap=0.5)
        cmds.currentUnit(linear="m")
        try:
            metric = call("get_topology", name=first)["tubes"]["items"][0]
            assert [joint["at"][1] for joint in metric["joints"]] == [0.0025, 0.0135], metric
        finally:
            cmds.currentUnit(linear="cm")

        picture = assert_read_only("get_topology", name=first, image=True, views="front")
        assert picture["views"] == ["front"] and picture["width"] > 0, picture
        image = Path(picture["path"])
        assert image.is_file(), picture
        orange = color_count(str(image), topology.TUBE_COLORS[0])
        close = call("get_topology", name=first, image=True, views="front", tubes="0")
        Path(close["path"]).unlink()
        expect_error("get_topology", "no tube 4", name=first, image=True, tubes="4")
        assert orange > 50, f"the tube's loops are not drawn: {orange} orange pixels"
        image.unlink()

        cube = cmds.polyCube(name="topo_tris", constructionHistory=False)[0]
        cmds.polyTriangulate(cube, constructionHistory=False)
        none = call("get_topology", name=cube)
        assert none["loops"]["total"] == 0 and "four edges" in none["note"], none
        cmds.delete(cube)
    finally:
        cmds.delete(first)
    return "loops, tubes, runs, joint places, ids, --gap, picture, triangles noted"


def painted_texture(name: str, boxes: list[tuple[float, float, float, float]]) -> str:
    """A black image with white boxes given in UV (u0, v0, u1, v1), like paint on islands."""
    from PySide6 import QtCore, QtGui

    size = 256
    image = QtGui.QImage(size, size, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(0, 0, 0))
    painter = QtGui.QPainter(image)
    for u0, v0, u1, v1 in boxes:
        rect = QtCore.QRectF(u0 * size, (1 - v1) * size, (u1 - u0) * size, (v1 - v0) * size)
        painter.fillRect(rect, QtGui.QColor(230, 230, 230))
    painter.end()
    path = (WORK_DIR / name).as_posix()
    assert image.save(path), path
    return path


def two_shell_mesh() -> str:
    """Two 2x2 planes in one mesh, their UVs packed into u 0.1-0.4 and 0.6-0.9."""
    left = cmds.polyPlane(name="uv_a", width=2, height=2, subdivisionsX=1, subdivisionsY=1)[0]
    right = cmds.polyPlane(name="uv_b", width=2, height=2, subdivisionsX=1, subdivisionsY=1)[0]
    cmds.move(3, 0, 0, right)
    cmds.polyEditUV(left + ".map[*]", scaleU=0.3, scaleV=0.3, pivotU=0, pivotV=0)
    cmds.polyEditUV(left + ".map[*]", uValue=0.1, vValue=0.1)
    cmds.polyEditUV(right + ".map[*]", scaleU=0.3, scaleV=0.3, pivotU=0, pivotV=0)
    cmds.polyEditUV(right + ".map[*]", uValue=0.6, vValue=0.1)
    mesh = cmds.polyUnite(left, right, name="uv_pair", constructionHistory=False)[0]
    return mesh


def uv_material(mesh: str, color: str, normal: str) -> list[str]:
    shader = cmds.shadingNode("lambert", asShader=True, name="uv_mat")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="uv_matSG")
    cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
    paint = cmds.shadingNode("file", asTexture=True, name="uv_paint")
    cmds.setAttr(paint + ".fileTextureName", color, type="string")
    cmds.connectAttr(paint + ".outColor", shader + ".color")
    bumps = cmds.shadingNode("file", asTexture=True, name="uv_bumps")
    cmds.setAttr(bumps + ".fileTextureName", normal, type="string")
    bump = cmds.shadingNode("bump2d", asUtility=True, name="uv_bump")
    cmds.connectAttr(bumps + ".outAlpha", bump + ".bumpValue")
    cmds.connectAttr(bump + ".outNormal", shader + ".normalCamera")
    cmds.sets(mesh, edit=True, forceElement=engine)
    return [shader, engine, paint, bumps, bump]


def check_check_lods() -> str:
    from bmaya_bridge import lodcheck
    from bmaya_bridge.handlers import _silhouette

    def sphere(name: str, radius: float, sides: int) -> str:
        made = cmds.polySphere(
            name=name, radius=radius, subdivisionsAxis=sides, subdivisionsHeight=sides
        )
        return made[0]

    source = sphere("lod_src", 10.0, 40)
    coarse = sphere("lod_src_lod1", 10.0, 20)
    shrunk = sphere("lod_src_lod2", 9.0, 40)
    apart = sphere("lod_src_lod3", 10.0, 20)
    frozen = sphere("lod_src_lod4", 10.0, 20)
    same = sphere("lod_same", 10.0, 40)
    lone = cmds.polyCube(name="lod_lone")[0]
    cmds.move(15, 0, 0, apart)
    cmds.move(0, 0, 15, frozen)
    cmds.makeIdentity(frozen, apply=True, translate=True)
    body = sphere("spiky_body", 10.0, 40)
    spike = cmds.polyCylinder(name="spiky_spike", radius=0.2, height=4, axis=(1, 0, 0))[0]
    cmds.move(10, 0, 0, spike)
    spiky = cmds.group(body, spike, name="spiky")
    round_ = sphere("spiky_round", 10.0, 40)
    chain = cmds.group(sphere("lod_grp_LOD0", 10.0, 40), sphere("lod_grp_LOD1", 10.0, 20))
    chain = cmds.rename(chain, "lod_grp")
    made = [source, coarse, shrunk, apart, frozen, same, lone, spiky, round_, chain]
    try:
        found = assert_read_only("check_lods", name=source)
        names = [level["name"] for level in found["levels"]]
        assert names == [f"lod_src_lod{number}" for number in (1, 2, 3, 4)], names
        assert found["views"] == list(lodcheck.VIEWS) and found["reference"] == 1024, found
        first, second, third, fourth = found["levels"]
        # 1024 px span the source's 20 units: the 20-sided ring cuts 0.12 units in, 6 px.
        assert 4 <= max(first["shift"].values()) <= 9, first
        assert first["switch_px"] == 1024 // max(first["shift"].values()), first
        assert first["share"] < 0.3 and first["lost"] < 0.02, first
        # Shrunk by a unit all round: 51 px, measured on blocks of 4.
        assert all(44 <= shift <= 60 for shift in second["shift"].values()), second
        assert 0.15 < second["lost"] < 0.23 and second["added"] == 0, second
        assert 0.9 < second["surface"]["p95"] <= 1.01, second
        for moved in (third, fourth):
            for view, shift in moved["shift"].items():
                assert abs(shift - first["shift"][view]) <= 1, (view, moved, first)
        note = found["note"]
        assert "lod_src_lod3 stands apart: compared by its root's place" in note, note
        assert "lod_src_lod4 stands apart: compared by its box center" in note, note
        assert any(text.startswith("lod_src_lod2") for text in found["issues"]), found["issues"]
        image = Path(found["path"])
        assert image.is_file() and found["width"] > 0, found
        red = color_count(str(image), _silhouette.COLORS[_silhouette.LOST])
        image.unlink()
        assert red > 1000, f"the lost ring of lod_src_lod2 is not drawn: {red} red pixels"

        copy = call("check_lods", name=source, levels=same, views="front,top")
        Path(copy["path"]).unlink()
        level = copy["levels"][0]
        assert level["name"] == "lod_same" and level["shift"] == {"front": 0, "top": 0}, copy
        assert level["switch_px"] == 1024 and level["lost"] == level["added"] == 0, level

        # The spike sticks out 2 units past the sphere; the source spans 22 units: 93 px.
        spiked = call("check_lods", name=spiky, levels=round_)
        Path(spiked["path"]).unlink()
        level = spiked["levels"][0]
        assert 80 <= max(level["shift"].values()) <= 104, level
        assert level["shift"]["right"] <= 2 and level["lost"] < 0.01, level
        assert level["added"] < 0.001 and "note" not in spiked, spiked

        grouped = call("check_lods", name=chain, views="front")
        Path(grouped["path"]).unlink()
        assert grouped["source"]["name"] == "lod_grp_LOD0", grouped
        assert [level["name"] for level in grouped["levels"]] == ["lod_grp_LOD1"], grouped
        assert "lod_grp holds its levels" in grouped["note"], grouped

        expect_error("check_lods", "No LODs of lod_lone", name=lone)
        expect_error("check_lods", "not between", name=source, limit=50)
        expect_error("check_lods", "same outlines", name=source, views="back")
        expect_error("check_lods", "is the source", name=source, levels=f"{coarse},{source}")
        expect_error("check_lods", "one inside the other", name=spiky, levels=spike)
    finally:
        cmds.delete(made)
    return (
        "levels by name, faceting 6 px, shrink 51 px, copy 0 px, spike 93 px, placed apart, "
        "chain group, picture, errors"
    )


def two_material_ball(name: str) -> list[str]:
    """A sphere of 3120 triangles, its lower half red."""
    ball = cmds.polySphere(
        name=name,
        radius=10,
        subdivisionsAxis=40,
        subdivisionsHeight=40,
        constructionHistory=False,
    )[0]
    shader = cmds.shadingNode("lambert", asShader=True, name=f"{name}_red")
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=f"{name}_redSG")
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    cmds.sets(f"{ball}.f[0:759]", forceElement=group)
    return [ball, shader, group]


def butterfly(name: str) -> str:
    """Two cones whose tips are welded into one non-manifold vertex."""
    upper = cmds.polyCone(
        radius=3, height=6, subdivisionsAxis=24, subdivisionsHeight=6, constructionHistory=False
    )[0]
    cmds.rotate(180, 0, 0, upper)
    cmds.move(0, 3, 0, upper)
    lower = cmds.polyCone(
        radius=3, height=6, subdivisionsAxis=24, subdivisionsHeight=6, constructionHistory=False
    )[0]
    cmds.move(0, -3, 0, lower)
    joined = cmds.polyUnite(upper, lower, name=name, constructionHistory=False)[0]
    cmds.polyMergeVertex(joined, distance=0.001, constructionHistory=False)
    assert cmds.polyInfo(joined, nonManifoldVertices=True), "the cone tips did not weld"
    return joined


def check_make_lods() -> str:
    from bmaya_bridge.handlers import lod

    made = two_material_ball("lodmk_ball")
    ball = made[0]
    made.append(butterfly("lodmk_bow"))
    made.append(
        cmds.group(
            cmds.polyCube(name="lodmk_a")[0], cmds.polyCube(name="lodmk_b")[0], name="lodmk_pair"
        )
    )
    made.append(cmds.group(cmds.polyCube(name="lodmk_hold")[0], name="lodmk_hold_LOD1"))
    keeps = {label for label, _ in lod.KEEPS}
    try:
        lines = [check_make_by_share(ball, keeps)]
        lines.append(check_make_by_screen(ball))
        lines.append(check_make_names(ball))

        bowtie = call("make_lods", name="lodmk_bow", percent="50")
        Path(bowtie["path"]).unlink()
        assert "1 non-manifold vertices of lodmk_bow are split" in bowtie["note"], bowtie
        assert cmds.polyInfo("lodmk_bow", nonManifoldVertices=True), "the source was split"
        assert bowtie["levels"][0]["tris"] < tris_of("lodmk_bow"), bowtie

        expect_error("make_lods", "levels are made of one mesh", name="lodmk_pair")
        expect_error("make_lods", "holds the source", name="lodmk_hold")
        expect_error("make_lods", "not a list", name=ball, percent="half")
        expect_error("make_lods", "do not go together", name=ball, percent="50", tris="100")
        lines.append(check_make_skinned())
    finally:
        levels = cmds.ls("lodmk_*_LOD*", "arm_r_LOD*", type="transform")
        cmds.delete([node for node in made + levels if cmds.objExists(node)])
    return "; ".join(lines) + "; non-manifold tip split, refusals"


def check_make_by_share(ball: str, keeps: set[str]) -> str:
    before = set(cmds.ls())
    cmds.select("lodmk_hold", replace=True)
    cmds.flushUndo()
    halves = call("make_lods", name=ball)
    Path(halves["path"]).unlink()
    names = [row["name"] for row in halves["levels"]]
    assert names == ["lodmk_ball_LOD1", "lodmk_ball_LOD2", "lodmk_ball_LOD3"], names
    assert [row["asked"] for row in halves["levels"]] == ["50%", "25%", "12.5%"], halves
    for row, share in zip(halves["levels"], (0.5, 0.25, 0.125), strict=True):
        assert abs(row["tris"] / 3120 - share) < 0.04, row
        assert row["materials"] == 2 and row["kept"] in keeps and "audit" not in row, row
        assert cmds.listRelatives(row["name"], parent=True) is None, row["name"]
    assert "bmaya undo" in halves["next"] and "replaced" not in halves, halves
    assert cmds.ls(selection=True) == ["lodmk_hold"], "make_lods changed the selection"
    cmds.undo()
    left = sorted(set(cmds.ls()) - before)
    assert not left, f"one undo left {left}"

    again = call("make_lods", name=ball)
    Path(again["path"]).unlink()
    expect_error("make_lods", "already exist", name=ball)
    expect_error("make_lods", "No level of lodmk_ball", name=ball, tris="5000", replace=True)
    assert cmds.objExists("lodmk_ball_LOD1"), "a refused --replace took the old level"
    swapped = call("make_lods", name=ball, tris="1000,400", replace=True)
    Path(swapped["path"]).unlink()
    assert swapped["replaced"] == ["lodmk_ball_LOD1", "lodmk_ball_LOD2"], swapped
    assert cmds.objExists("lodmk_ball_LOD3"), "--replace took a level it was not asked for"
    counts = [row["tris"] for row in swapped["levels"]]
    assert abs(counts[0] - 1000) <= 100 and abs(counts[1] - 400) <= 60, counts
    assert [row["asked"] for row in swapped["levels"]] == ["1000 tris", "400 tris"], swapped
    cmds.delete(cmds.ls("lodmk_ball_LOD*", type="transform"))
    cmds.select(clear=True)
    return f"halves {[row['tris'] for row in halves['levels']]}, one undo, --replace"


def check_make_by_screen(ball: str) -> str:
    expect_error("make_lods", "finer than the check measures", name=ball, screens="0.5")
    screens = call("make_lods", name=ball, screens="0.2,0.05")
    Path(screens["path"]).unlink()
    rows = screens["levels"]
    assert [row["asked"] for row in rows] == ["screen 0.2", "screen 0.05"], screens
    for row, screen in zip(rows, (0.2, 0.05), strict=True):
        assert row["screen"] >= screen - 0.002, row
    assert rows[0]["tris"] < 0.9 * 3120 and rows[1]["tris"] < rows[0]["tris"], rows
    cmds.delete(cmds.ls("lodmk_ball_LOD*", type="transform"))
    return f"screens 0.2, 0.05: {[row['tris'] for row in rows]} triangles"


def check_make_names(ball: str) -> str:
    far = cmds.group(cmds.polyCube(name="lodmk_ball_LOD1")[0], name="lodmk_far")
    try:
        apart = call("make_lods", name=ball, percent="50")
        Path(apart["path"]).unlink()
        assert "replaced" not in apart, apart
        assert cmds.objExists("|lodmk_far|lodmk_ball_LOD1"), "a node elsewhere was taken"
        assert cmds.objExists("|lodmk_ball_LOD1"), "the level did not get its name"
        cmds.delete("|lodmk_ball_LOD1")
    finally:
        cmds.delete(far)
    material = cmds.shadingNode("lambert", asShader=True, name="lodmk_ball_LOD2")
    try:
        expect_error("make_lods", "a level cannot take it", name=ball, replace=True)
        assert cmds.objExists(material), "--replace deleted a material"
    finally:
        cmds.delete(material)
    return "a name in another hierarchy left alone, one on a material refused"


def check_make_skinned() -> str:
    made = arm_rig()
    try:
        cmds.rotate(0, 0, 30, "lo_r")
        expect_error("make_lods", "not at its bind pose", name="arm_r")
        cmds.rotate(0, 0, 0, "lo_r")
        before = set(cmds.ls())
        cmds.flushUndo()
        call("make_lods", name="arm_r", percent="50,25")
        cmds.undo()
        left = sorted(set(cmds.ls()) - before)
        assert not left, f"one undo left {left}"

        skinned = call("make_lods", name="arm_r", percent="50,25", bones="2,1")
        Path(skinned["path"]).unlink()
        first, second = (row["name"] for row in skinned["levels"])
        for level, most in ((first, 2), (second, 1)):
            rows = skin_rows(level)
            assert max(len(row) for row in rows) == most, (level, rows[:4])
            assert all(abs(sum(row.values()) - 1.0) < 1e-4 for row in rows), level
        straight = cmds.exactWorldBoundingBox(first)
        cmds.rotate(0, 0, 40, "lo_r")
        posed = call("check_lods", name="arm_r", levels=first)
        Path(posed["path"]).unlink()
        raised = cmds.exactWorldBoundingBox(first)[4] - straight[4]
        cmds.rotate(0, 0, 0, "lo_r")
        bent = max(posed["levels"][0]["shift"].values())
        # Unbent, the forearm would stand about 260 px off the source's.
        assert raised > 2 and bent < 40, f"the level does not bend with the arm: {bent} px"
    finally:
        cmds.delete([node for node in made if cmds.objExists(node)])
    return f"skinned: weights at most 2 and 1 joints, bent with the arm {bent} px off"


def check_get_uv() -> str:
    mesh = two_shell_mesh()
    fits = painted_texture("uv_fits.png", [(0.1, 0.1, 0.4, 0.4), (0.6, 0.1, 0.9, 0.4)])
    stale = painted_texture("uv_stale.png", [(0.25, 0.45, 0.55, 0.75), (0.65, 0.5, 0.95, 0.8)])
    made = uv_material(mesh, fits, stale)
    try:
        report = assert_read_only("get_uv", name=mesh, size=256)
        assert report["shells"]["total"] == 2 and report["set"] == "map1", report
        assert abs(report["coverage"] - 0.18) < 0.01 and report["overlap"] == 0, report
        assert report["padding"]["between"] is None, report["padding"]
        assert report["padding"]["edge"] is None and report["padding"]["checked_up_to"] == 16
        assert abs(report["shells"]["items"][0]["density"] - 0.15 * 256) < 1.0, report["shells"]
        assert report["flipped"] == 0 and len(report["hash"]) == 8, report
        slots = {entry["node"]: entry["slot"] for entry in report["textures"]["items"]}
        assert slots == {"uv_paint": "color", "uv_bumps": "normal"}, slots
        assert any("uv_bumps is read as" in issue for issue in report["issues"]), report["issues"]
        fitted = report["fit"]["items"]
        verdicts = {Path(entry["path"]).name: entry["verdict"] for entry in fitted}
        assert verdicts["uv_fits.png"] == "fits", report["fit"]

        stale_fit = call("get_uv", name=mesh, size=256, textures=[stale])["fit"]["items"][0]
        assert stale_fit["verdict"] == "does not fit", stale_fit
        many = call(
            "get_uv", name=mesh, size=256, textures=[stale, fits, "a.png", "b.png", "c.png"]
        )
        assert many["fit"]["shown"] == 4 and many["fit"]["total"] == 5, many["fit"]
        assert any("left out: c.png" in issue for issue in many["issues"]), many["issues"]

        twin = cmds.duplicate(mesh, name="uv_twin")[0]
        same = call("get_uv", name=mesh, against_mesh=twin)["against"]
        assert same["same"] is True, same
        cmds.polyEditUV(twin + ".map[0]", uValue=0.05)
        moved = call("get_uv", name=mesh, against_mesh=twin)["against"]
        assert moved["same"] is False and moved["moved_corners"] >= 1, moved
        cmds.polyEditUV(twin + ".map[0]", uValue=-0.05)
        cmds.polyTriangulate(twin, constructionHistory=False)
        split = call("get_uv", name=mesh, against_mesh=twin)["against"]
        assert split["same"] is None and split["unmatched_uvs"] == [0, 0], split
        assert split["sets"] == ["map1", "map1"], split
        cmds.delete(twin)

        cmds.polyEditUV(mesh + ".map[4:7]", uValue=-0.195)
        close = call("get_uv", name=mesh, size=256)
        assert abs(close["padding"]["between"] - 0.005 * 256) < 0.5, close["padding"]
        assert any("texels apart" in issue for issue in close["issues"]), close["issues"]
        cmds.polyEditUV(mesh + ".map[4:7]", uValue=0.195)
        cmds.polyEditUV(mesh + ".map[4:7]", uValue=-0.4)
        folded = call("get_uv", name=mesh, size=256)
        assert folded["overlap"] > 0.05 and any("overlap" in i for i in folded["issues"]), folded
        cmds.polyEditUV(mesh + ".map[4:7]", uValue=0.4)

        picture = assert_read_only("get_uv", name=mesh, image=True, textures=[stale])
        assert picture["width"] > 0 and Path(picture["path"]).is_file(), picture
        Path(picture["path"]).unlink()

        expect_error("get_uv", "No UV set", name=mesh, uv_set="nope")
    finally:
        cmds.delete([node for node in [mesh, *made] if cmds.objExists(node)])
    return "shells, coverage, padding, density, slots, fit and misfit, compare, overlap, picture"


def check_bake_uv() -> str:
    mesh = two_shell_mesh()
    try:
        folder = WORK_DIR / "baked"
        baked = assert_read_only(
            "bake_uv", name=mesh, maps="position,normal", size=64, folder=str(folder)
        )
        assert abs(baked["covered"] - 0.18) < 0.02 and len(baked["files"]) == 3, baked
        low, high = baked["bounds"]
        assert low[0] < -0.9 and high[0] > 3.9 and abs(low[1]) < 1e-6, baked["bounds"]
        data = Path(baked["files"][0]).read_bytes()
        assert data[:6] == b"\x93NUMPY" and "(64, 64, 3, )" in data[:128].decode("latin1"), data[
            :80
        ]
        normal = Path(baked["files"][1]).read_bytes()
        assert len(normal) == len(data), (len(normal), len(data))
        expect_error("bake_uv", "Unknown map", name=mesh, maps="depth", folder=str(folder))
    finally:
        cmds.delete(mesh)
    return f"position and normal maps, {baked['covered']} of the texels covered, bounds ok"


def check_status_cases() -> None:
    from bmaya_bridge.handlers import status

    made = []
    try:
        driver = cmds.spaceLocator(name="st_driver")[0]
        driven = cmds.spaceLocator(name="st_driven")[0]
        cmds.setDrivenKeyframe(driven + ".tx", currentDriver=driver + ".ty", value=0)
        cmds.setDrivenKeyframe(driven + ".tx", currentDriver=driver + ".ty", driverValue=1, value=2)
        cmds.select(clear=True)
        bone = cmds.joint(name="st_spline", position=(0, 0, 0))
        cmds.joint(name="st_spline_end", position=(0, 4, 0))
        spline = cmds.curve(
            name="st_spline_curve", point=[(0, 0, 0), (0, 2, 0), (0, 4, 0)], degree=2
        )
        cmds.skinCluster(bone, "st_spline_end", spline)
        group = cmds.group(empty=True, name="st_grp")
        kid = cmds.polyCube(name="st_kid", constructionHistory=False)[0]
        cmds.parent(kid, group)
        cmds.setKeyframe(kid, attribute="translateX", time=1, value=0)
        cmds.setKeyframe(kid, attribute="translateX", time=10, value=3)
        control = cmds.circle(name="st_ctrl", constructionHistory=False)[0]
        shaders = []
        for color in ("red", "blue"):
            shader = cmds.shadingNode("lambert", asShader=True, name=f"st_{color}")
            engine = cmds.sets(
                renderable=True, noSurfaceShader=True, empty=True, name=f"st_{color}SG"
            )
            cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
            shaders += [shader, engine]
        cmds.sets(kid + ".f[0:2]", edit=True, forceElement="st_redSG")
        cmds.sets(kid + ".f[3:5]", edit=True, forceElement="st_blueSG")
        made += [driver, driven, bone, spline, group, control, *shaders]
        status.take_baseline("cases")
        assert status.BASELINE[0].why == "cases", (
            "the baseline failed on driven keys or a skinned curve"
        )
        assert call("scene_status")["same"] is True, "a fresh baseline differs"

        cmds.rename(group, "st_grp2")
        cmds.rename("st_redSG", "st_redSG2")
        cmds.keyTangent(kid, attribute="translateX", inTangentType="linear", outTangentType="step")
        cmds.move(0, 3, 0, control + ".cv[0:3]", relative=True)
        cmds.sets("st_grp2|st_kid.f[0]", edit=True, forceElement="st_blueSG")
        cmds.polyUVSet("st_grp2|st_kid", create=True, uvSet="lightmap")
        cmds.setAttr("st_blue.color", 0, 0, 1, type="double3")
        copy = cmds.duplicate(control, name="st_ctrl_copy")[0]
        made += [copy]
        found = call("scene_status")
        changed = {
            entry["name"].rsplit("|", 1)[-1]: entry["what"] for entry in found["changed"]["items"]
        }
        renamed = found["renamed"]["items"]
        assert {"from": "st_grp", "to": "st_grp2"} in renamed, renamed
        assert not any(entry["from"].startswith("st_ctrl") for entry in renamed), renamed
        assert "st_kid" not in changed, changed
        assert changed["st_kid_translateX"] == ["tangents"], changed
        assert changed["st_ctrlShape"] == ["points"], changed
        kid_what = changed["st_kidShape"]
        assert "materials" in kid_what and "uv_sets" in kid_what, kid_what
        assert changed["st_blue"] == ["settings"], changed
        assert "st_ctrl_copy" in {entry["name"] for entry in found["added"]["items"]}, found

        source = WORK_DIR / "st_ref.ma"
        prop = cmds.polyCube(name="st_prop", constructionHistory=False)[0]
        cmds.select(prop)
        cmds.file(str(source), exportSelected=True, type="mayaAscii", force=True)
        cmds.delete(prop)
        for space in ("sta", "stb"):
            cmds.file(str(source), reference=True, namespace=space)
        status.take_baseline("cases")
        cmds.setAttr("sta:st_prop.translateX", 7)
        twice = call("scene_status")
        moved = {entry["name"] for entry in twice["changed"]["items"]}
        assert "sta:st_prop" in moved and "stb:st_prop" not in moved, twice["changed"]
        for space in ("sta", "stb"):
            cmds.file(str(source), removeReference=True, referenceNode=f"{space}RN")
    finally:
        for node in made + ["st_redSG2", "st_red", "st_blue", "st_blueSG"]:
            if cmds.objExists(node):
                cmds.delete(node)
        cmds.select(clear=True)


def check_scene_status() -> str:
    from bmaya_bridge.handlers import status

    box = cmds.polyCube(name="st_box", constructionHistory=False)[0]
    gone = cmds.polyCube(name="st_gone", constructionHistory=False)[0]
    paint = cmds.shadingNode("file", asTexture=True, name="st_paint")
    cmds.setAttr(paint + ".fileTextureName", "old.png", type="string")
    cmds.setKeyframe("st_gone", attribute="translateY", time=1, value=0)
    cmds.setKeyframe("st_gone", attribute="translateY", time=10, value=5)
    cmds.currentTime(1)
    status.take_baseline("check")
    try:
        clean = assert_read_only("scene_status")
        assert clean["same"] is True and clean["baseline"]["why"] == "check", clean
        assert clean["changed"]["total"] == 0, clean["changed"]
        cmds.currentTime(10)
        later = assert_read_only("scene_status")
        assert later["same"] is True, later
        assert cmds.currentTime(query=True) == 10, "status moved the time slider"
        cmds.currentTime(1)

        cmds.move(0, 0.5, 0, box + ".vtx[3]", relative=True)
        cmds.rename(box, "st_box2")
        cmds.setAttr(paint + ".fileTextureName", "new.png", type="string")
        cmds.delete(gone)
        cmds.polySphere(name="st_new", constructionHistory=False)
        cmds.setKeyframe("st_box2", attribute="translateY", time=1, value=2)
        cmds.currentUnit(time="ntsc", updateAnimation=False)
        found = call("scene_status")
        assert found["same"] is False, found
        assert {"from": "st_box", "to": "st_box2"} in found["renamed"]["items"], found["renamed"]
        changed = {entry["name"]: entry["what"] for entry in found["changed"]["items"]}
        shape_change = [what for name, what in changed.items() if name == "st_box2Shape"]
        assert shape_change and "points" in shape_change[0], changed
        assert changed["st_paint"] == ["path"], changed
        assert "translate" in changed["st_box2"], changed
        assert {"name": "st_gone", "type": "transform"} in found["deleted"]["items"], found
        added = {entry["name"] for entry in found["added"]["items"]}
        assert "st_new" in added and "st_box2_translateY" in added, added
        assert found["settings"] == ["time"], found.get("settings")

        cmds.currentUnit(time="film", updateAnimation=False)
        status.take_baseline("check")
        value = cmds.getAttr("st_box2.translateX")
        cmds.setAttr("st_box2.translateX", value)
        cmds.file(modified=True)
        flagged = call("scene_status")
        assert flagged["same"] is True and "modified flag is set" in flagged["note"], flagged

        check_status_cases()
        status.BASELINE.clear()
        missing = call("scene_status")
        assert missing["baseline"] is None and "no baseline" in missing["note"], missing
    finally:
        for node in ("st_box2", "st_box", "st_gone", "st_new", "st_paint"):
            if cmds.objExists(node):
                cmds.delete(node)
        cmds.currentUnit(time="film", updateAnimation=False)
    return "moved points, rename, texture path, delete, add, keys, settings, flag without change"


def check_mirror_node() -> str:
    made = side_rig("mr")
    try:
        cmds.setAttr("mr_lo_r.rotateZ", 35)
        cmds.setKeyframe("mr_lo_r", attribute="rotateZ", time=1, value=35)
        cmds.currentTime(1)
        source_rows = skin_rows("mr_arm_r")
        cmds.flushUndo()
        result = call("mirror_node", name="mr_arm_r")
        assert result["made"] == "mr_arm_l" and result["axis"] == "x", result
        assert sorted(result["joints"]["made"]["items"]) == ["mr_end_l", "mr_lo_l", "mr_up_l"], (
            result
        )
        assert result["weights"]["paired"] == 3, result["weights"]
        assert result["weights"]["unpaired"]["items"] == ["mr_root"], result["weights"]
        assert result["issues"] == [], result["issues"]
        assert abs(cmds.getAttr("mr_lo_r.rotateZ") - 35) < 1e-6, "the source pose was not put back"
        kinds = call("get_bones", names="mr_root")["pairs"]["mirror"]["kinds"]
        assert kinds == {"behavior": 3}, kinds
        assert cmds.getAttr(cmds.listRelatives("mr_arm_l", shapes=True)[0] + ".opposite") is False
        cmds.undo()
        assert not cmds.objExists("mr_arm_l") and not cmds.objExists("mr_up_l"), "undo left parts"
        cmds.redo()

        cmds.setAttr("mr_lo_r.rotateZ", 0)
        for joint in ("mr_up", "mr_lo", "mr_end"):
            right = world_at(joint + "_r")
            left = world_at(joint + "_l")
            image = [-right[0], right[1], right[2]]
            assert max(abs(a - b) for a, b in zip(left, image, strict=True)) < 1e-4, joint
        right = shape_points("mr_arm_r")
        left = shape_points("mr_arm_l")
        worst = max(
            abs(p.x + q.x) + abs(p.y - q.y) + abs(p.z - q.z)
            for p, q in zip(right, left, strict=True)
        )
        assert worst < 1e-4, f"vertex i of the copy is not the mirror of vertex i: {worst}"
        expected = [
            {name[:-2] + "_l" if name.endswith("_r") else name: w for name, w in row.items()}
            for row in source_rows
        ]
        gap = worst_gap(skin_rows("mr_arm_l"), expected)
        assert gap < 1e-6, f"mirrored weights are off by {gap}"
        audit = call("audit_mesh", names="mr_arm_l")["meshes"][0]
        assert not any("inside out" in issue or "inward" in issue for issue in audit["issues"]), (
            audit
        )

        expect_error("mirror_node", "already exists", name="mr_arm_r")
        unsided = cmds.polyCube(name="mr_box", constructionHistory=False)[0]
        expect_error("mirror_node", "no side", name=unsided)
        cmds.delete(unsided)
        cmds.select("mr_root", replace=True)
        second = arm_mesh("mr_arm2_r", 6)
        cmds.skinCluster(
            ["mr_root", "mr_up_r", "mr_lo_r", "mr_end_r"], second, toSelectedBones=True
        )
        again = call("mirror_node", name=second)
        assert again["joints"]["existed"] == 3 and again["joints"]["made"]["total"] == 0, again
        assert cmds.ls(selection=True, long=True) == ["|mr_root"], "the selection was not put back"
        cmds.delete(second, "mr_arm2_l")

        cmds.delete("mr_arm_l", "mr_up_l")
        cmds.select(clear=True)
        palm = cmds.joint(name="mr_palm", position=(8, 0, 0))
        cmds.parent(palm, "mr_lo_r")
        expect_error("mirror_node", "no side", name="mr_up_r")
        cmds.delete(palm)
        cmds.createNode("transform", name="mr_end_l")
        expect_error("mirror_node", "taken", name="mr_up_r")
        cmds.delete("mr_end_l")
        joint_only = call("mirror_node", name="mr_up_r")
        assert sorted(joint_only["joints"]["made"]["items"]) == ["mr_end_l", "mr_lo_l", "mr_up_l"]
        cmds.delete("mr_up_l")
    finally:
        cmds.delete([node for node in made + ["mr_arm_l"] if cmds.objExists(node)])

    sheared = side_rig("ms")
    try:
        holder = cmds.group(empty=True, name="ms_gap", parent="ms_up_r")
        cmds.parent("ms_lo_r", holder)
        report = call("get_bones", names="ms_root")
        assert report["between"]["items"] == ["ms_gap"], report.get("between")
        assert any("plain transforms sit between" in issue for issue in report["issues"])
        lo = {entry["name"]: entry for entry in report["joints"]["items"]}["ms_lo_r"]
        assert lo["parent"] == "ms_up_r" and lo["length"] > 3.9, lo
        result = call("mirror_node", name="ms_arm_r")
        assert sorted(result["joints"]["made"]["items"]) == ["ms_end_l", "ms_lo_l", "ms_up_l"]
        kinds = call("get_bones", names="ms_root")["pairs"]["mirror"]["kinds"]
        assert kinds == {"behavior": 3}, kinds
    finally:
        cmds.delete([node for node in sheared + ["ms_arm_l"] if cmds.objExists(node)])

    off = side_rig("mo", parent_at=(5.0, 0.0, 0.0))
    try:
        call("mirror_node", name="mo_arm_r")
        up_r = world_at("mo_up_r")
        up_l = world_at("mo_up_l")
        assert abs(up_l[0] + up_r[0]) < 1e-4, (up_r, up_l)
        plain = cmds.polyCube(name="crate_r", constructionHistory=False)[0]
        cmds.move(3, 0, 0, plain)
        cut = call("mirror_node", name="crate_r", axis="x=1")
        box = cmds.exactWorldBoundingBox("crate_l")
        assert abs(box[0] + 1.5) < 1e-4 and abs(box[3] + 0.5) < 1e-4, box
        assert "joints" not in cut, cut
        cmds.delete("crate_l")
        cmds.currentUnit(linear="m")
        try:
            call("mirror_node", name="crate_r", axis="x=0.01")
            box = cmds.exactWorldBoundingBox("crate_l")
            assert abs(box[0] + 0.015) < 1e-6 and abs(box[3] + 0.005) < 1e-6, box
        finally:
            cmds.currentUnit(linear="cm")
        cmds.delete("crate_r", "crate_l")
        cmds.delete("mo_up_l", "mo_arm_l")
        cmds.currentUnit(linear="m")
        try:
            call("mirror_node", name="mo_arm_r")
            up_r = world_at("mo_up_r")
            up_l = world_at("mo_up_l")
            assert abs(up_l[0] + up_r[0]) < 1e-6, (up_r, up_l)
        finally:
            cmds.currentUnit(linear="cm")
    finally:
        cmds.delete([node for node in off + ["mo_arm_l"] if cmds.objExists(node)])
    return f"mesh, joints, weights within {gap:.1e}, posed source, plane off the parent, undo ok"


def check_held_state() -> str:
    from bmaya_cli.commands import STATEFUL

    holding = {name for name, handler in COMMANDS.items() if getattr(handler, "holds_state", 0)}
    assert holding == STATEFUL, holding ^ STATEFUL
    made = arm_rig()
    cmds.setKeyframe("lo_r", attribute="rotateY", time=1, value=0)
    cmds.setKeyframe("lo_r", attribute="rotateY", time=24, value=40)
    cmds.addAttr("skin_plain", longName="mode", attributeType="enum", enumName="low:high=5")
    cmds.currentTime(1)
    cmds.file(modified=False)
    try:
        call("diff_mesh", name="arm_r", mark=True)
        bent = assert_read_only("diff_mesh", name="arm_r", state={"set": ["lo_r.rz=90"]})
        assert bent["moved"] > 50 and bent["max_move"] > 2, bent
        assert bent["state"] == {"set": {"lo_r.rz": [0, 90]}}, bent["state"]
        assert cmds.getAttr("lo_r.rotateZ") == 0, "the pose was not put back"
        assert call("diff_mesh", name="arm_r")["moved"] == 0, "the mesh stayed bent"
        assert not cmds.file(query=True, modified=True), "the scene was marked modified"

        later = call("get_object_info", name="lo_r", state={"at": "24"})
        assert later["state"] == {"at": 24}, later
        assert cmds.currentTime(query=True) == 1, "the time was not put back"

        keyed = {"set": ["lo_r.ry=-30", "lo_r.r=0,0,10"]}
        held = call("get_viewport_screenshot", frames="1,24", max_size=200, state=keyed)
        assert held["state"]["set"]["lo_r.r"] == [[0, -30, 0], [0, 0, 10]], held["state"]
        assert cmds.listConnections("lo_r.rotateY", source=True), "the key curve was left off"
        cmds.currentTime(24)
        assert abs(cmds.getAttr("lo_r.rotateY") - 40) < 1e-6, "keys do not drive the joint"
        cmds.currentTime(1)

        named = call("get_object_info", name="skin_plain", state={"set": ["skin_plain.mode=high"]})
        assert named["state"]["set"]["skin_plain.mode"] == [0, 5], named
        assert cmds.getAttr("skin_plain.mode") == 0

        pair = [cmds.polyCube(name=f"pat_{side}")[0] for side in "ab"]
        hidden = call("get_object_info", name="lo_r", state={"set": ["pat_?.visibility=off"]})
        rows = hidden["state"]["set"]
        assert rows == {"pat_?.visibility": {"matched": 2, "now": False}}, rows
        assert all(cmds.getAttr(cube + ".visibility") for cube in pair), "pattern not put back"
        expect_error("get_object_info", "pat_x*", name="lo_r", state={"set": ["pat_x*.v=0"]})
        star = call("get_object_info", name="lo_r", state={"set": ["pat_*.visibility=off"]})
        assert star["state"]["set"]["pat_*.visibility"]["matched"] == 2, star["state"]
        shapes = call("get_object_info", name="lo_r", state={"set": ["pat_*Shape.v=off"]})
        assert shapes["state"]["set"]["pat_*Shape.v"]["matched"] == 2, shapes["state"]
        cmds.delete(pair)

        lamp = cmds.directionalLight()
        cmds.setAttr(lamp + ".useRayTraceShadows", True)
        shadows = {"set": [f"{lamp}.useDepthMapShadows=on"]}
        call("get_object_info", name="lo_r", state=shadows)
        assert cmds.getAttr(lamp + ".useRayTraceShadows") is True, "a side effect was left"
        assert cmds.getAttr(lamp + ".useDepthMapShadows") is False
        cmds.delete(cmds.listRelatives(lamp, parent=True))

        cmds.setAttr("skin_plain.tx", lock=True)
        expect_error("get_object_info", "locked", name="lo_r", state={"set": ["skin_plain.tx=1"]})
        cmds.connectAttr("skin_plain.ty", "up_r.tz")
        expect_error("get_object_info", "driven by", name="lo_r", state={"set": ["up_r.tz=1"]})
        expect_error("get_object_info", "no attribute", name="lo_r", state={"set": ["lo_r.nope=1"]})
        sun = cmds.rename(cmds.listRelatives(cmds.directionalLight(), parent=True)[0], "hold_sun")
        expect_error(
            "get_object_info",
            "hold_sunShape.useDepthMapShadows",
            name="lo_r",
            state={"set": ["hold_sun.useDepthMapShadows=on"]},
        )
        cmds.delete(sun)
        expect_error("get_object_info", "Bad --with", name="lo_r", state={"set": ["lo_r=1"]})
        expect_error("get_object_info", "takes a number", name="lo_r", state={"set": ["lo_r.rx=a"]})
        expect_error("get_viewport_screenshot", "--at", frames="1,2", state={"at": "5"})
        assert cmds.getAttr("lo_r.rotateX") == 0
        return f"bent {bent['moved']} verts, keyed channel held over 2 frames"
    finally:
        cmds.delete(made)
        cmds.currentTime(1)


def check_views_rows() -> str:
    made = arm_rig()
    cmds.setKeyframe("lo_r", attribute="rotateY", time=1, value=0)
    cmds.setKeyframe("lo_r", attribute="rotateY", time=24, value=60)
    cmds.currentTime(1)
    try:
        rows = ["", "lo_r.rz=90", "lo_r.rz=90 up_r.ry=-40"]
        sheet = assert_read_only(
            "get_model_views", names="arm_r", views="front,top", rows=rows, max_size=600
        )
        # The arm is flat, so the rows are cut to it; the legend adds a strip.
        assert sheet["width"] == 400 and 300 < sheet["height"] < 600, sheet
        assert [row["label"] for row in sheet["rows"]] == ["as is", *rows[1:]], sheet["rows"]
        assert sheet["rows"][2]["set"] == {"lo_r.rz": [0, 90], "up_r.ry": [0, -40]}, sheet
        bare = call("get_model_views", names="arm_r", views="front", rows=rows, style="silhouette")
        height, rest = divmod(bare["height"], 3)
        assert rest == 0 and height < bare["width"], f"rows are not cut alike: {bare}"
        label = 40
        tiles = pixels_of(bare["path"]).reshape(3, height, bare["width"], 3)[:, label:]
        assert (tiles[0] != tiles[1]).any(), "the held state changed nothing in the picture"
        assert cmds.getAttr("lo_r.rotateZ") == 0 and cmds.getAttr("up_r.rotateY") == 0

        single = call("get_model_views", names="arm_r", views="front", max_size=400)
        assert "rows" not in single and "note" not in single, single
        twin = cmds.duplicate("arm_r", name="arm_twin")[0]
        both = call("get_model_views", names=f"arm_r,{twin}", views="front", max_size=400)
        assert "--compare arm_twin" in both["note"], both
        cmds.delete(twin)
        fitted = call("get_model_views", names="arm_r", views="front", fit="lo_r", max_size=400)
        assert fitted["size"][0] < single["size"][0] * 0.8, (fitted["size"], single["size"])
        assert fitted["fitted"] == "lo_r", fitted

        frames = call("get_model_views", names="arm_r", views="front", frames="1:24", max_size=800)
        assert len(frames["rows"]) == 8 and frames["rows"][-1] == {"label": "frame 24", "at": 24}
        assert cmds.currentTime(query=True) == 1
        expect_error("get_model_views", "--row", names="arm_r", rows=["lo_r.rz=1"], frames="1")
        expect_error("get_model_views", "rows", names="arm_r", rows=[""] * 9)
        return f"3 states x 2 views, a row per frame, fit {fitted['size']}"
    finally:
        cmds.delete(made)


def bm_run(code: str) -> Any:  # noqa: ANN401
    return call("execute_maya_code", code=code).get("result")


def check_bm_helpers() -> str:
    made = arm_rig()
    try:
        skinning = bm_run(
            "import numpy as np\n"
            "cmds.setAttr('lo_r.rz', 70)\n"
            "cmds.setAttr('up_r.ry', -25)\n"
            "s = bm.skin('arm_r')\n"
            "shown = bm.points('arm_r')\n"
            "posed = s.pose(s.bind)\n"
            "back = s.unpose(shown)\n"
            "result = [float(abs(posed - shown).max()), float(abs(back - s.bind).max()),\n"
            "          s.weights.shape[1], float(abs(s.weights.sum(1) - 1).max())]\n"
        )
        assert skinning[0] < 1e-6 and skinning[1] < 1e-6, skinning
        assert skinning[2] == 4 and skinning[3] < 1e-6, skinning
        cmds.setAttr("lo_r.rz", 0)
        cmds.setAttr("up_r.ry", 0)

        turned = bm_run(
            "import numpy as np\n"
            "bm.turn('lo_r', 'y', 90)\n"
            "end = bm.matrix('end_r')[3, :3]\n"
            "bm.turn('lo_r', 'y', -90)\n"
            "bm.aim('lo_r', 'y')\n"
            "up = bm.bone('lo_r')\n"
            "bm.aim('lo_r', 'x')\n"
            "bm.twist('up_r', 30)\n"
            "result = [end.round(4).tolist(), up.round(6).tolist(),\n"
            "          bm.bone('up_r').round(6).tolist()]"
        )
        assert turned[0] == [6, 0, -4], turned
        assert turned[1] == [0, 1, 0] and turned[2] == [1, 0, 0], turned
        cmds.setAttr("up_r.rotate", 0, 0, 0)
        cmds.setAttr("lo_r.rotate", 0, 0, 0)

        cmds.flushUndo()
        call(
            "execute_maya_code",
            code="bm.set_points('arm_r', bm.points('arm_r', bind=True) * 2, bind=True)",
        )
        wide = bm_run("result = float(bm.points('arm_r')[:, 0].max())")
        assert abs(wide - 20) < 1e-6, wide
        cmds.undo()
        assert abs(bm_run("result = float(bm.points('arm_r')[:, 0].max())") - 10) < 1e-6
        expect_error(
            "execute_maya_code", "deformed", code="bm.set_points('arm_r', bm.points('arm_r'))"
        )

        shape = bm_run(
            "twins, gaps = bm.mirror('skin_plain', 'x')\n"
            "near, faces = bm.closest('skin_plain', [[0, 0, 5], [0.2, 0, 0]])\n"
            "result = [int(gaps.max() < 1e-6), sorted(set(twins.tolist())) == list(range(8)),\n"
            "          near.round(4).tolist(), len(bm.edges('skin_plain')),\n"
            "          len(bm.triangles('skin_plain')),\n"
            "          sorted(bm.neighbors('skin_plain')[0].tolist())]"
        )
        assert shape[0] == 1 and shape[1] is True, shape
        assert shape[2][0] == [0, 0, 0.5] and shape[3] == 12 and shape[4] == 12, shape
        assert len(shape[5]) == 3, shape

        cmds.currentUnit(linear="m")
        try:
            metres = bm_run("result = float(bm.points('arm_r')[:, 0].max())")
            assert abs(metres - 0.1) < 1e-9, metres
        finally:
            cmds.currentUnit(linear="cm")
        return "skinning matches Maya to 1e-6, turns, undoable points, mirror, closest, metres"
    finally:
        cmds.delete(made)


def check_transfer_shapes() -> str:
    body = cmds.polySphere(name="tr_body", subdivisionsX=24, subdivisionsY=16)[0]
    puff = cmds.duplicate(body, name="puff")[0]
    cmds.select(f"{puff}.vtx[*]")
    tops = [
        f"{puff}.vtx[{index}]"
        for index in range(cmds.polyEvaluate(puff, vertex=True))
        if cmds.pointPosition(f"{puff}.vtx[{index}]")[1] > 0.5
    ]
    cmds.move(0, 0.3, 0, tops, relative=True)
    cmds.blendShape(puff, body, name="tr_body_bs", frontOfChain=True)
    cmds.delete(puff)
    cmds.select(clear=True)
    root = cmds.joint(name="tr_root")
    cmds.skinCluster(root, body)
    cloth = cmds.polySphere(name="tr_cloth", radius=1.05, subdivisionsX=13, subdivisionsY=9)[0]
    cmds.select(clear=True)
    cloth_root = cmds.joint(name="tr_cloth_root")
    cmds.skinCluster(cloth_root, cloth)
    cmds.move(0, 0, 3, root, cloth_root)
    try:
        cmds.flushUndo()
        done = call("transfer_shapes", name=body, to=cloth, follow=True)
        assert done["made"] == "tr_cloth_blendShape" and done["source"] == "tr_body_bs", done
        entry = done["targets"]["items"][0]
        assert entry["target"] == "puff" and 0 < entry["verts"] < 117, entry
        assert abs(entry["max_move"] - 0.3) < 0.02 and "far" not in done, done
        cmds.undo()
        assert not cmds.objExists("tr_cloth_blendShape"), "undo left the new blend shape"
        cmds.redo()
        assert cmds.getAttr("tr_cloth_blendShape.puff") == 0

        top = cmds.pointPosition("tr_cloth.vtx[105]")
        cmds.setAttr("tr_body_bs.puff", 1)
        assert cmds.getAttr("tr_cloth_blendShape.puff") == 1
        moved = cmds.pointPosition("tr_cloth.vtx[105]")
        assert abs(moved[1] - top[1] - 0.3) < 0.02 and abs(moved[2] - 3) < 1e-3, (top, moved)
        cmds.setAttr("tr_body_bs.puff", 0)

        cmds.select(cloth, cloth_root)
        written = str(WORK_DIR / "cloth.fbx")
        exported = call("export_fbx", path=written, selection_only=True)
        assert any("puff by tr_body_bs.puff" in line for line in exported["issues"]), exported
        before = set(cmds.ls(type="blendShape"))
        mel.eval("FBXImportMode -v add")
        cmds.file(written, i=True, type="FBX", namespace="back")
        loaded = [node for node in cmds.ls(type="blendShape") if node not in before]
        assert loaded and "puff" in (cmds.aliasAttr(loaded[0], query=True) or []), loaded
        mesh = cmds.ls("back:tr_cloth", long=True)[0]
        rest = cmds.pointPosition(f"{mesh}.vtx[105]")
        cmds.setAttr(f"{loaded[0]}.puff", 1)
        lifted = cmds.pointPosition(f"{mesh}.vtx[105]")
        assert abs(lifted[1] - rest[1] - 0.3) < 0.02, (rest, lifted)
        cmds.delete(cmds.ls("back:*"))
        cmds.namespace(removeNamespace="back")

        again = call("transfer_shapes", name=body, to=cloth)
        assert again["targets"]["total"] == 0 and "puff" in again["skipped"][0], again
        expect_error("transfer_shapes", "no target", name=body, to=cloth, targets="nope")
        plain = cmds.polyCube(name="tr_plain")[0]
        expect_error("transfer_shapes", "no blend shape", name=plain, to=body)
        cmds.delete(plain)
        return f"{entry['verts']} verts took the target, follows the source weight, undo clean"
    finally:
        cmds.delete(body, cloth, root, cloth_root)


def check_drivers() -> str:
    made = arm_rig()
    loc = cmds.spaceLocator(name="drv_loc")[0]
    box = cmds.polyCube(name="drv_box")[0]
    try:
        cmds.parentConstraint(loc, box)
        cmds.setDrivenKeyframe(
            "lo_r.rotateY", currentDriver=loc + ".translateY", driverValue=0, value=0
        )
        cmds.setDrivenKeyframe(
            "lo_r.rotateY", currentDriver=loc + ".translateY", driverValue=1, value=90
        )
        target = cmds.duplicate("arm_r", name="arm_bend")[0]
        shapes = cmds.blendShape(target, "arm_r", frontOfChain=True, name="arm_bs")
        scale = cmds.createNode("multDoubleLinear", name="drv_scale")
        cmds.connectAttr("lo_r.rotateZ", scale + ".input1")
        cmds.setAttr(scale + ".input2", 0.01)
        cmds.connectAttr(scale + ".output", f"{shapes[0]}.arm_bend")

        boxed = assert_read_only("get_object_info", name=box)["drivers"]["items"]
        assert boxed[0]["kind"] == "constraint" and boxed[0]["targets"] == ["drv_loc"], boxed
        assert {"translateX", "rotateZ"} <= set(boxed[0]["attrs"]), boxed

        keyed = call("get_object_info", name="lo_r")["drivers"]["items"]
        assert keyed == [
            {
                "attrs": ["rotateY"],
                "kind": "driven key",
                "curve": "lo_r_rotateY",
                "by": ["drv_loc.translateY"],
            }
        ], keyed

        arm = call("get_object_info", name="arm_r")
        stack = arm["deformers"]["items"]
        assert [entry["type"] for entry in stack] == ["blendShape", "skinCluster"], stack
        assert stack[1]["method"] == "linear" and stack[1]["influences"] == 4, stack
        weight = stack[0]["targets"]["items"][0]
        assert weight["target"] == "arm_bend" and weight["driven"]["kind"] == "network", weight
        assert weight["driven"]["from"] == ["lo_r.rotateZ"], weight
        expect_error(
            "get_object_info", "bmaya object", name="arm_r", state={"set": ["arm_bs.arm_bend=1"]}
        )

        cmds.select("arm_r", "skin_root")
        target = str(WORK_DIR / "drivers.fbx")
        still = call("export_fbx", path=target, selection_only=True)["issues"]
        lost = [line for line in still if "driven in Maya" in line]
        assert len(lost) == 1, still
        assert "arm_bend by a node network reading lo_r.rotateZ" in lost[0], lost
        joints = [line for line in still if "joints are set by Maya nodes" in line]
        assert joints and "lo_r by a driven key on drv_loc.translateY" in joints[0], still
        moving = call("export_fbx", path=target, selection_only=True, animation=True)["issues"]
        assert not any("joints are set" in line for line in moving), moving
        return "constraint, driven key, a node network, deformer order, export losses"
    finally:
        cmds.delete(made + [loc, box, "arm_bend"])


def check_zones() -> str:
    made = arm_rig()
    try:
        lower = bm_run("result = bm.zone('arm_r', 'lo_r').tolist()")
        wider = bm_run("result = len(bm.zone('arm_r', 'lo_r=0.1'))")
        assert 0 < len(lower) < wider < 156, (len(lower), wider)
        ball = bm_run("result = len(bm.zone('arm_r', 'near:lo_r:1.5'))")
        both = bm_run("result = len(bm.zone('arm_r', 'vtx:0:3+near:lo_r:1.5'))")
        assert 0 < ball < both <= ball + 4, (ball, both)

        call("diff_mesh", name="arm_r", mark=True)
        cmds.move(0, 0.5, 0, f"arm_r.vtx[{lower[0]}]", relative=True)
        stayed = call("diff_mesh", name="arm_r", zone="lo_r")["zone"]
        assert stayed["moved"] == 1 and stayed["outside"]["moved"] == 0, stayed
        away = min(set(range(156)) - set(lower))
        cmds.move(0, 0.5, 0, f"arm_r.vtx[{away}]", relative=True)
        leaked = call("diff_mesh", name="arm_r", zone="lo_r")["zone"]
        assert leaked["outside"]["moved"] == 1 and leaked["outside"]["max_move"] == 0.5, leaked

        framed = call("get_model_views", names="arm_r", views="front", fit="vtx:0:3", max_size=400)
        assert framed["fitted"] == "vtx:0:3", framed
        expect_error("diff_mesh", "no vertex", name="arm_r", zone="up_l")
        expect_error("diff_mesh", "not a joint", name="arm_r", zone="skin_plain")
        expect_error("diff_mesh", "past the last", name="arm_r", zone="vtx:500")
        expect_error(
            "get_model_views", "holds no vertex", names="arm_r", fit="near:skin_plain:0.01"
        )
        return f"joint {len(lower)} verts, a ball, ids, moves outside the zone caught"
    finally:
        cmds.delete(made)


EXTRA_CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("zones", check_zones),
    ("drivers", check_drivers),
    ("bm helpers", check_bm_helpers),
    ("held state", check_held_state),
    ("views rows", check_views_rows),
    ("projection", check_projection),
    ("sampling", check_sampling),
    ("bridge dispatch", check_bridge_dispatch),
    ("shared maya", check_shared_maya),
    ("screenshot looks", check_screenshot_looks),
    ("depth peeling", check_depth_peeling),
    ("placed camera", check_placed_camera),
    ("day light", check_day_light),
    ("bm material", check_bm_material),
    ("scene materials", check_scene_materials),
    ("fbx frame rate", check_fbx_frame_rate),
]

CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("get_scene_info", check_get_scene_info),
    ("get_object_info", check_get_object_info),
    ("execute_maya_code", check_execute_maya_code),
    ("get_viewport_screenshot", check_get_viewport_screenshot),
    ("render_frames", check_render_frames),
    ("audit_mesh", check_audit_mesh),
    ("get_model_views", check_get_model_views),
    ("diff_mesh", check_diff_mesh),
    ("reduce_mesh", check_reduce_mesh),
    ("remesh_mesh", check_remesh_mesh),
    ("cleanup_mesh", check_cleanup_mesh),
    ("bake_occlusion", check_bake_occlusion),
    ("get_animation_info", check_get_animation_info),
    ("get_clips", check_get_clips),
    ("edit_clip", check_edit_clip),
    ("plot_animation", check_plot_animation),
    ("export_fbx", check_export_fbx),
    ("plan_game_export", check_plan_game_export),
    ("export_game_file", check_export_game_file),
    ("export_gltf", check_export_gltf),
    ("import_gltf", check_import_gltf),
    ("scene_file", check_scene_file),
    ("scene_status", check_scene_status),
    ("get_motion", check_get_motion),
    ("get_rig_info", check_get_rig_info),
    ("get_skin_info", check_get_skin_info),
    ("save_skin_weights", check_save_skin_weights),
    ("edit_skin", check_edit_skin),
    ("rebind_skin", check_rebind_skin),
    ("get_bones", check_get_bones),
    ("set_pose", check_set_pose),
    ("orient_joints", check_orient_joints),
    ("mirror_node", check_mirror_node),
    ("transfer_shapes", check_transfer_shapes),
    ("get_topology", check_get_topology),
    ("check_lods", check_check_lods),
    ("make_lods", check_make_lods),
    ("get_uv", check_get_uv),
    ("bake_uv", check_bake_uv),
    ("undo", check_undo),
    ("stop", check_stop),
]


def main() -> int:
    import maya.standalone

    maya.standalone.initialize(name="python")
    try:
        return run_checks()
    finally:
        maya.standalone.uninitialize()


def run_checks() -> int:
    global cmds, om, mel, COMMANDS, NO_UNDO_CHUNK, BridgeError

    import maya.api.OpenMaya as openmaya
    from bmaya_bridge.errors import BridgeError as bridge_error
    from bmaya_bridge.handlers import COMMANDS as commands
    from bmaya_bridge.handlers import NO_UNDO_CHUNK as no_undo_chunk
    from maya import cmds as maya_cmds
    from maya import mel as maya_mel

    cmds = maya_cmds
    mel = maya_mel
    om = openmaya
    COMMANDS = commands
    NO_UNDO_CHUNK = no_undo_chunk
    BridgeError = bridge_error

    # The files beside this one take `cmds` at import, so they load once Maya is up.
    areas = [importlib.import_module(path.stem) for path in sorted(FOLDER.glob("checks_*.py"))]
    checks = [*CHECKS, *EXTRA_CHECKS, *(check for area in areas for check in area.CHECKS)]
    unchecked = set(COMMANDS) - {name for name, _ in checks}
    assert not unchecked, f"commands without a check: {sorted(unchecked)}"

    wanted = sys.argv[1:]
    if wanted:
        checks = [(name, check) for name, check in checks if any(w in name for w in wanted)]
    failures = 0
    lines = []
    try:
        build_scene()
        for name, check in checks:
            try:
                lines.append(f"PASS {name}: {check()}")
            except Exception as exc:
                failures += 1
                detail = traceback.format_exc(limit=-2).strip().splitlines()
                lines.append(f"FAIL {name}: {type(exc).__name__}: {exc}")
                lines.extend("    " + line for line in detail)
    finally:
        shutil.rmtree(WORK_DIR, ignore_errors=True)

    print()
    print("\n".join(lines))
    print(f"{len(checks) - failures}/{len(checks)} checks passed")
    sys.stdout.flush()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
