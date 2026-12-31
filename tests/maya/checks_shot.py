from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
from harness import WORK_DIR, assert_read_only, call, pixels_of
from maya import cmds


def wall(name: str, color: tuple[int, int, int], turn: float) -> list[str]:
    """A wide plane high above the scene, painted in one color and turned about Y."""
    plane = cmds.polyPlane(name=name, width=200, height=200, axis=(0, 0, 1), sx=1, sy=1)[0]
    cmds.move(0, 5000, -40, plane)
    cmds.xform(plane, worldSpace=True, rotatePivot=(0, 5000, 0))
    cmds.rotate(0, turn, 0, plane)
    shader = cmds.shadingNode("surfaceShader", asShader=True, name=name + "_mat")
    cmds.setAttr(shader + ".outColor", *color, type="double3")
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "_SG")
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    cmds.sets(plane, edit=True, forceElement=group)
    return [plane, shader, group]


def strongest(path: str) -> int:
    """Which channel the middle of the picture is painted in."""
    pixels = pixels_of(path)
    height, width = pixels.shape[:2]
    middle = pixels[height // 3 : height * 2 // 3, width // 3 : width * 2 // 3]
    channels = middle.reshape(-1, 3).mean(axis=0)
    first, second = np.sort(channels)[::-1][:2]
    assert first > second + 100, channels
    return int(channels.argmax())


def check_shot_render_cameras() -> str:
    """Several cameras or layers set to render: the picture is still the named camera's."""
    made = [*wall("shot_red", (1, 0, 0), 0), *wall("shot_green", (0, 1, 0), 180)]
    ahead = cmds.rename(cmds.camera(position=(0, 5000, 0), rotation=(0, 0, 0))[0], "shot_ahead")
    behind = cmds.rename(cmds.camera(position=(0, 5000, 0), rotation=(0, 180, 0))[0], "shot_behind")
    made += [ahead, behind]
    shapes = [cmds.listRelatives(camera, shapes=True)[0] for camera in (ahead, behind)]
    for shape in shapes:
        cmds.setAttr(shape + ".renderable", True)
    cmds.setAttr(shapes[1] + ".renderable", lock=True)
    flags = {shape: cmds.getAttr(shape + ".renderable") for shape in cmds.ls(type="camera")}
    assert sum(flags.values()) > 1, flags

    def both_ways(what: str) -> None:
        for camera, channel in ((ahead, 0), (behind, 1)):
            shot = assert_read_only(
                "get_viewport_screenshot", camera=camera, light="unlit", max_size=200
            )
            assert shot["camera"]["name"] == camera, shot
            assert strongest(shot["path"]) == channel, f"{what}: another camera than {camera}"

    try:
        both_ways("cameras")
        folder = WORK_DIR / "render_cameras"
        call(
            "render_frames",
            frames="1:2",
            camera=behind,
            light="unlit",
            folder=str(folder),
            max_size=200,
        )
        films = sorted(folder.glob("frame_*.png"))
        assert [strongest(str(path)) for path in films] == [1, 1], films
        call("get_viewport_screenshot", camera=ahead, fit="shot_red", max_size=200)
        call("get_model_views", names="shot_red", style="shaded", views="front", max_size=200)

        made.append(cmds.createRenderLayer("shot_red", name="shot_layer"))
        both_ways("render layers")
        left = [path.name for path in Path(films[0]).parent.glob("offscreen-*")]
        assert not left, left
        now = {shape: cmds.getAttr(shape + ".renderable") for shape in flags}
        assert now == flags, now
    finally:
        cmds.setAttr(shapes[1] + ".renderable", lock=False)
        cmds.delete([node for node in made if cmds.objExists(node)])
        cmds.file(modified=False)
    return f"{sum(flags.values())} render cameras, one locked, and a render layer"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("shot render cameras", check_shot_render_cameras),
]
