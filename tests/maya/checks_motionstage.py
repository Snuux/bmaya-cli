"""The character in the middle of the sheet of `bmaya motion`: a made-up one, drawn and read back
as pixels.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple
from unittest import mock

import numpy as np
from bmaya_bridge import motionlayout
from bmaya_bridge.handlers import _board, _motionstage
from bmaya_bridge.handlers._images import INK
from bmaya_bridge.handlers._qt import qt_gui
from checks_motion import build_skeleton, key_walk
from checks_motionsheet import part
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of
from maya import cmds

SKIN = (0.02, 0.6, 0.05)
WALL = (0.05, 0.05, 0.9)
WALK = {"names": "hips", "loop": True, "contacts": "foot_l,foot_r"}


class Shown(NamedTuple):
    reply: dict[str, Any]
    pixels: np.ndarray
    stage: _motionstage.Stage | None


def paint(mesh: str, color: tuple[float, float, float]) -> None:
    shader = cmds.shadingNode("lambert", asShader=True)
    cmds.setAttr(shader + ".color", *color)
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
    cmds.sets(mesh, edit=True, forceElement=engine)


def add_body() -> None:
    """A box from every joint to the next one, skinned as one mesh."""
    boxes = []
    for joint in cmds.ls(type="joint"):
        for child in cmds.listRelatives(joint, children=True, type="joint") or []:
            ends = [
                np.array(cmds.xform(node, query=True, worldSpace=True, translation=True))
                for node in (joint, child)
            ]
            along = ends[1] - ends[0]
            box = cmds.polyCube(
                axis=along.tolist(), height=float(np.linalg.norm(along)), width=9, depth=9
            )[0]
            cmds.xform(box, translation=((ends[0] + ends[1]) / 2.0).tolist())
            boxes.append(box)
    body = cmds.polyUnite(boxes, constructionHistory=False, name="body")[0]
    cmds.skinCluster(cmds.ls(type="joint"), body, toSelectedBones=True)
    paint(body, SKIN)
    cmds.select(clear=True)


def add_props() -> None:
    """What must not be on the sheet: a wall before the character, a curve and a locator."""
    wall = cmds.polyCube(name="wall", width=5, height=300, depth=600)[0]
    cmds.move(-60, 100, 60, wall)
    paint(wall, WALL)
    cmds.circle(name="control", radius=80, normal=(0, 1, 0))
    cmds.spaceLocator(name="mark")
    cmds.select(clear=True)


def walking_body() -> None:
    build_skeleton()
    add_body()
    key_walk()


def sheet(**params: object) -> Shown:
    """The sheet as the command writes it, and the stage it was drawn on."""
    stages = []
    draw = _motionstage.draw_frame

    def kept(image: object, stage: _motionstage.Stage, index: int) -> None:
        stages.append(stage)
        draw(image, stage, index)

    with mock.patch.object(_motionstage, "draw_frame", kept):
        reply = assert_read_only("get_motion", image=True, **params)
    return Shown(reply, pixels_of(reply["path"]), stages[0] if stages else None)


def place_of(stage: _motionstage.Stage, path: str, index: int) -> tuple[float, float]:
    return _motionstage.on_sheet(stage, _motionstage.joint_place(stage, path, index))


def like(pixels: np.ndarray, color: tuple[int, ...], off: int = 40) -> np.ndarray:
    return np.abs(pixels - color).max(axis=-1) < off


def green(pixels: np.ndarray) -> np.ndarray:
    return pixels[..., 1] - np.maximum(pixels[..., 0], pixels[..., 2]) > 40


def blue(pixels: np.ndarray) -> np.ndarray:
    return pixels[..., 2] - np.maximum(pixels[..., 0], pixels[..., 1]) > 60


def around(pixels: np.ndarray, at: tuple[float, float], reach: int = 3) -> np.ndarray:
    x, y = round(at[0]), round(at[1])
    return pixels[y - reach : y + reach + 1, x - reach : x + reach + 1]


def assert_whole(shown: Shown, body: np.ndarray) -> None:
    """The character fills its place in one direction and is nowhere outside of it."""
    assert shown.stage
    area = _motionstage.figure_area(shown.stage.plan)
    rows, columns = np.nonzero(body)
    wide, high = np.ptp(columns) / area.width, np.ptp(rows) / area.height
    assert max(wide, high) > 0.93, f"it takes {wide:.0%} by {high:.0%} of its place"
    assert columns.min() >= area.left - 4 and columns.max() <= area.right + 4, "it is cut"
    assert rows.min() >= area.top - 4 and rows.max() <= area.bottom + 4, "it is cut"


def check_motionstage_character() -> str:
    walking_body()
    add_props()
    shown = sheet(**WALK, at="6")
    assert shown.stage and shown.reply["at"] == 6
    body = green(shown.pixels)
    assert_whole(shown, body)
    assert not blue(shown.pixels).any(), "the wall is on the sheet"

    nodes = shown.stage.figure.body.nodes
    joints = {path.rsplit("|", 1)[-1]: path for path in nodes}
    for name in ("thigh_l", "calf_l", "foot_l", "thigh_r", "calf_r", "foot_r"):
        at = place_of(shown.stage, joints[name], 6)
        assert like(around(shown.pixels, at, 1), (255, 255, 255)).all(), f"no joint at {name}"
        ring = around(shown.pixels, at, 6)
        assert like(ring, _board.CLIP).any(), f"{name} is measured and not marked so"
    return f"{body.sum()} pixels of the model, whole and alone, with its measured joints on it"


def check_motionstage_lines() -> str:
    """Every chart has its own line, and it runs from the chart to the joint of the chart."""
    walking_body()
    drawn: list[Any] = []
    draw = _motionstage.draw_lines

    def kept(board: _board.Board, lines: list[Any]) -> None:
        drawn.extend(lines)
        draw(board, lines)

    write = _board.Board.text
    with (
        mock.patch.object(_motionstage, "draw_lines", kept),
        mock.patch.object(_board.Board, "text", autospec=True, side_effect=write) as written,
    ):
        shown = sheet(**WALK, at="6")
    assert shown.stage
    plan, nodes = shown.stage.plan, shown.stage.figure.body.nodes
    words = [line.args[3] for line in written.call_args_list]
    said = {(joint["name"], joint["against"] == "ground") for joint in reply_joints(shown)}
    assert said == {(joint.name, joint.kind == "ground") for joint in plan.joints}

    for joint, plot, line in zip(plan.joints, plan.angles, drawn, strict=True):
        assert plot.rect.top <= line.start[1] <= plot.rect.bottom, (joint.name, line)
        for share in (0.1, 0.3):
            x = line.bend[0] + share * (line.joint[0] - line.bend[0])
            y = line.bend[1] + share * (line.joint[1] - line.bend[1])
            assert like(around(shown.pixels, (x, y), 1), INK, 90).any(), f"{joint.name}: no line"
        path = next(path for path, node in nodes.items() if node.name == joint.name)
        ankle = place_of(shown.stage, path, 6)
        away = float(np.hypot(line.joint[0] - ankle[0], line.joint[1] - ankle[1]))
        assert away < (60 if joint.kind == "ground" else 1), f"{joint.name}: {away:.0f} px off"
        value = motionlayout.fixed(joint.angle[6], 1) + "°"
        assert value in words, f"{joint.name}: {value} is not written"
    return f"{len(drawn)} lines"


def reply_joints(shown: Shown) -> list[dict[str, Any]]:
    return shown.reply["joints"]["items"]


def check_motionstage_frame() -> str:
    """The frame is on every chart, bar and the speed, and nowhere else."""
    walking_body()
    for at in (6, 15):
        shown = sheet(**WALK, at=str(at))
        assert shown.stage and shown.reply["at"] == at
        plan = shown.stage.plan
        assert len(plan.bars) == 2 and len(plan.angles) >= 6, plan
        for plot in [*plan.angles, *plan.bars, plan.speed]:
            x = round(plot.x(plan.axis.place(at)))
            column = part(shown.pixels, plot.rect)[:, x - round(plot.rect.left)]
            marked = like(column, _motionstage.MARK, 60).mean()
            assert marked > 0.4, f"frame {at} is not marked at {plot.rect}: {marked:.0%}"
        fast = motionlayout.fastest(plan.joints)
        values = [joint.angle[at] for joint in plan.joints] + [fast.speed[at]]
        for plot, value in zip([*plan.angles, plan.speed], values, strict=True):
            dot = around(shown.pixels, (plot.x(plan.axis.place(at)), plot.y(value)), 2)
            assert like(dot, _board.CLIP).all(), f"no dot at {value} on {plot.rect}"

    first = sheet(names="hips", at="")
    slide = first.reply.get("issues", {}).get("items", [])
    assert first.reply["at"] == 0 and not slide, first.reply
    expect_error("get_motion", "--at 24", image=True, at="100", **WALK)
    expect_error("get_motion", "--at 6", image=True, at="6.3", **WALK)
    expect_error("get_motion", "--at 14", image=True, at="soon", **WALK)
    return "marked in 2 places, the first by default"


def check_motionstage_first_issue() -> str:
    """Without --at the sheet shows the frame its first issue begins at."""
    build_skeleton()
    key_walk()
    cmds.setKeyframe("hips", attribute="translateY", time=11, value=95)
    cmds.setKeyframe("hips", attribute="translateY", time=12, value=140)
    cmds.setKeyframe("hips", attribute="translateY", time=13, value=95)
    shown = sheet(names="hips")
    issue = shown.reply["issues"]["items"][0]
    assert shown.reply["at"] == issue["frames"][0] > 0, (shown.reply["at"], issue)
    return f"frame {shown.reply['at']}, {issue['type']}"


def check_motionstage_bones_only() -> str:
    build_skeleton()
    key_walk()
    add_props()
    shown = sheet(**WALK, at="6")
    assert shown.stage and not shown.stage.figure.meshes
    assert not blue(shown.pixels).any(), "the wall is on the sheet"
    area = part(shown.pixels, _motionstage.figure_area(shown.stage.plan))
    dark, red = like(area, INK).sum(), like(area, _board.CLIP).sum()
    assert dark > 1000 and red > 1000, (dark, red)
    return f"{dark} dark and {red} red pixels of bones"


def check_motionstage_with_a_sample() -> str:
    """Lines pick the order of the charts, and the samples go with their joints."""
    walking_body()
    before = str(WORK_DIR / "stage_before.json")
    call("get_motion", save=before, **WALK)
    cmds.scaleKey("calf_l", attribute="rotateX", valueScale=0.6)
    shown = sheet(against=before, **WALK)
    assert shown.stage
    plan = shown.stage.plan
    names = [(joint.name, joint.kind) for joint in plan.joints]
    in_reply = [
        (joint["name"], "ground" if joint["against"] == "ground" else "joint")
        for joint in shown.reply["joints"]["items"]
    ]
    assert names != in_reply and sorted(names) == sorted(in_reply), "the order is not put to test"
    pairs = [(match.joint.name, match.joint.kind) for match in plan.compared.joints]
    assert pairs == names, (pairs, names)
    worst = shown.reply["against"]["joints"]["items"][0]
    assert worst["name"] == "calf_l", worst
    return f"{len(names)} samples follow their joints"


def check_motionstage_no_skeleton() -> str:
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=0, maxTime=24, animationStartTime=0, animationEndTime=24)
    cmds.polyCube(name="door")
    cmds.setKeyframe("door", attribute="rotateY", time=0, value=0)
    cmds.setKeyframe("door", attribute="rotateY", time=24, value=90)
    shown = sheet(names="door", joints="door", at="12")
    assert shown.stage is None and shown.reply["at"] == 12
    marked = like(shown.pixels, _motionstage.MARK, 60).sum(axis=0).max()
    assert marked > 300, f"the frame is not marked: {marked}"
    return "the frame is marked on wide charts"


def scene_state() -> dict[str, object]:
    cameras = cmds.ls(cameras=True, long=True)
    return {
        "nodes": sorted(cmds.ls(long=True)),
        "time": cmds.currentTime(query=True),
        "hidden": [
            node for node in cmds.ls(dag=True, long=True) if not cmds.getAttr(node + ".visibility")
        ],
        "cameras": [
            cmds.xform(camera, query=True, worldSpace=True, matrix=True)
            for camera in cmds.listRelatives(cameras, parent=True, fullPath=True)
        ],
        "globals": [
            cmds.getAttr(plug) or ""
            for plug in (
                "defaultRenderGlobals.imageFormat",
                "defaultRenderGlobals.imageFilePrefix",
                "hardwareRenderingGlobals.multiSampleEnable",
                "hardwareRenderingGlobals.transparencyAlgorithm",
            )
        ],
        "modified": cmds.file(query=True, modified=True),
    }


@contextlib.contextmanager
def scene_the_same() -> Iterator[None]:
    before = scene_state()
    yield
    after = scene_state()
    for name, value in before.items():
        assert after[name] == value, f"{name} changed from {value} to {after[name]}"


def check_motionstage_keeps_the_scene() -> str:
    walking_body()
    add_props()
    cmds.pointLight(name="lamp")
    cmds.setKeyframe("wall", attribute="visibility", time=0, value=1)
    cmds.setKeyframe("wall", attribute="visibility", time=20, value=0)
    cmds.hide("mark")
    cmds.select("wall", "calf_l")
    cmds.currentTime(3)
    cmds.file(modified=False)
    with scene_the_same():
        sheet(**WALK, at="6")
        with mock.patch.object(_motionstage, "draw_frame", side_effect=RuntimeError("stop")):
            with contextlib.suppress(RuntimeError):
                assert_read_only("get_motion", image=True, at="6", **WALK)
    return "nodes, time, visibility, cameras, render settings, after an error too"


def check_motionstage_up_and_unit() -> str:
    """The same picture with Z up and in metres as with Y up and in centimetres."""
    walking_body()
    plain = sheet(**WALK, at="6")
    cmds.file(modified=False)
    top = cmds.group(empty=True, name="turned", world=True)
    cmds.parent("hips", top)
    axis = cmds.upAxis(query=True, axis=True)
    try:
        cmds.upAxis(axis="z")
        cmds.setAttr("turned.rotateX", 90)
        cmds.currentUnit(linear="m")
        turned = sheet(**WALK, at="6")
    finally:
        cmds.upAxis(axis=axis)
        cmds.currentUnit(linear="cm")
    assert plain.stage and turned.stage
    assert_whole(turned, green(turned.pixels))
    area = _motionstage.figure_area(plain.stage.plan)
    off = part(green(plain.pixels), area) != part(green(turned.pixels), area)
    assert off.mean() < 0.01, f"{off.mean():.1%} of the picture differs"
    return f"{off.mean():.2%} of the pixels differ"


def check_motionstage_clean_edges() -> str:
    """An edge of the model gets the color of the model beside it, as much as it covers."""
    gui = qt_gui()
    rendered = gui.QImage(3, 3, gui.QImage.Format_ARGB32)
    rendered.fill(0)
    for row in range(3):
        rendered.setPixelColor(0, row, gui.QColor(220, 120, 40, 255))
    rendered.setPixelColor(1, 0, gui.QColor(97, 32, 34, 64))
    rendered.setPixelColor(2, 2, gui.QColor(200, 200, 200, 128))

    image = _motionstage.clean_edges(rendered)
    assert image.format() == gui.QImage.Format_ARGB32_Premultiplied
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(3, 3, 4)[..., [2, 1, 0, 3]]
    assert rows[:, 0].tolist() == [[220, 120, 40, 255]] * 3, rows[:, 0]
    assert rows[0, 1].tolist() == [55, 30, 10, 64], rows[0, 1]
    assert rows[2, 2].max() == 128, f"lighter than it covers: {rows[2, 2]}"
    assert not rows[1, 1:].any(), "something is drawn on nothing"
    return "beside the model and alone"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("motionstage character", check_motionstage_character),
    ("motionstage lines", check_motionstage_lines),
    ("motionstage frame", check_motionstage_frame),
    ("motionstage first issue", check_motionstage_first_issue),
    ("motionstage bones only", check_motionstage_bones_only),
    ("motionstage with a sample", check_motionstage_with_a_sample),
    ("motionstage no skeleton", check_motionstage_no_skeleton),
    ("motionstage keeps the scene", check_motionstage_keeps_the_scene),
    ("motionstage up and unit", check_motionstage_up_and_unit),
    ("motionstage clean edges", check_motionstage_clean_edges),
]
