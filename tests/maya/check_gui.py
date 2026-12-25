"""Checks that need a Maya with a window: run with `bmaya exec -f tests/maya/check_gui.py`.

Start that Maya with `bmaya start --gui` and BMAYA_HOME pointed at a scratch folder, never
in the user's own Maya. `result` says per case where the marker was drawn and where the
projection put it, with and without the camera's overscan; `shadows` gives the ground's
value in the light and in a cast shadow per --light; `sheet` how much of the place of the
character on the motion sheet its model takes, how many frames of its film came out and in how
many milliseconds each, and what changed in the scene and the view.
"""

import os
import tempfile
from typing import Any

import bmaya_bridge
from bmaya_bridge.handlers import COMMANDS
from bmaya_bridge.handlers._sampling import camera_view
from bmaya_bridge.projection import project
from maya import cmds
from PySide6 import QtGui

POINT = (3.0, 2.0, -1.0)


def bright_centroid(path: str) -> tuple[float, float]:
    image = QtGui.QImage(path)
    xs = ys = count = 0.0
    for y in range(image.height()):
        for x in range(image.width()):
            if QtGui.qGray(image.pixel(x, y)) > 200:
                xs += x + 0.5
                ys += y + 0.5
                count += 1
    if not count:
        return -1.0, -1.0
    return xs / count, ys / count


def build() -> str:
    cmds.file(new=True, force=True)
    ball = cmds.polySphere(name="marker", radius=0.15)[0]
    cmds.move(*POINT, ball)
    shader = cmds.shadingNode("surfaceShader", asShader=True)
    cmds.setAttr(shader + ".outColor", 1, 1, 1, type="double3")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
    cmds.sets(ball, edit=True, forceElement=engine)
    camera = cmds.camera(focalLength=35, name="aim_cam")[0]
    cmds.move(9, 5, 14, camera)
    cmds.viewLookAt(camera, position=(0, 0, 0))
    cmds.select(clear=True)
    return camera


def miss(seen: tuple[float, float], pixel: tuple[float, float] | None) -> float:
    if pixel is None:
        return 1e9
    return round(max(abs(seen[0] - pixel[0]), abs(seen[1] - pixel[1])), 2)


def shadows() -> dict[str, Any]:
    """Ground pixel values (red) in the light and in a tower's cast shadow, per --light."""
    cmds.file(new=True, force=True)
    ground = cmds.polyPlane(width=30, height=30)[0]
    tower = cmds.polyCube(width=2, height=6, depth=2)[0]
    cmds.move(0, 3, 0, tower)
    cmds.rotate(0, 45, 0, tower)
    material = cmds.shadingNode("lambert", asShader=True)
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cmds.sets([ground, tower], edit=True, forceElement=engine)
    camera = cmds.camera(name="shadow_cam")[0]
    cmds.move(0, 20, 20, camera)
    cmds.viewLookAt(camera, position=(0, 0, 0))
    cmds.select(clear=True)
    found = {}
    for light in ("day", "scene"):
        if light == "scene":
            sun = cmds.directionalLight()
            cmds.setAttr(sun + ".useDepthMapShadows", True)
            cmds.xform(cmds.listRelatives(sun, parent=True)[0], rotation=(-40, -60, 0))
        params = {"camera": camera, "light": light, "max_size": 600, "aspect": "1:1"}
        shot = COMMANDS["get_viewport_screenshot"](params)
        size = shot["width"], shot["height"]
        image = QtGui.QImage(shot["path"])
        view = camera_view(camera, *size)
        values = {}
        for name, point in (("lit", (-4.0, 0.0, 3.0)), ("shadow", (3.5, 0.0, -2.0))):
            x, y = project(point, view, *size)
            values[name] = image.pixelColor(int(x), int(y)).red()
        found[light] = values
    return found


def view_state() -> dict[str, Any]:
    panels = cmds.getPanel(type="modelPanel")
    looking = {panel: cmds.modelPanel(panel, query=True, camera=True) for panel in panels}
    return {
        "looking": looking,
        "lights": {panel: cmds.modelEditor(panel, query=True, dl=True) for panel in panels},
        "cameras": {
            camera: cmds.xform(camera, query=True, worldSpace=True, matrix=True)
            for camera in looking.values()
        },
        "time": cmds.currentTime(query=True),
        "selected": cmds.ls(selection=True, long=True),
        "nodes": sorted(cmds.ls(long=True)),
        "modified": cmds.file(query=True, modified=True),
    }


def sheet() -> dict[str, Any]:
    """The motion sheet of a bending arm with a wall before it, in this Maya with a window."""
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=0, maxTime=24, animationStartTime=0, animationEndTime=24)
    for name, height in (("upper", 0), ("lower", 20), ("end", 40)):
        cmds.joint(name=name, position=(0, height, 0))
    arm = cmds.polyCylinder(name="arm", radius=4, height=40, subdivisionsHeight=12)[0]
    cmds.move(0, 20, 0, arm)
    cmds.skinCluster(["upper", "lower", "end"], arm, toSelectedBones=True)
    cmds.setKeyframe("lower", attribute="rotateX", time=0, value=0)
    cmds.setKeyframe("lower", attribute="rotateX", time=24, value=80)
    cmds.move(-30, 20, 0, cmds.polyCube(width=1, height=90, depth=90, name="wall")[0])
    cmds.select("arm")
    cmds.currentTime(5)
    cmds.file(modified=False)

    before = view_state()
    drawn = COMMANDS["get_motion"]({"names": "upper", "image": True, "at": "12"})
    folder = os.path.join(tempfile.gettempdir(), "bmaya_film_check")
    film = COMMANDS["get_motion"]({"names": "upper", "folder": folder, "offset": 9, "count": 6})
    after = view_state()
    image = QtGui.QImage(drawn["path"])
    paper = image.pixel(1360, 1060)
    taken = [image.pixel(x, y) != paper for x in range(760, 1340, 4) for y in range(84, 980, 4)]
    return {
        "path": drawn["path"],
        "taken": round(sum(taken) / len(taken), 3),
        "film": {"folder": folder, "rendered": film["rendered"], "ms": film["ms_per_frame"]},
        "changed": [name for name in before if before[name] != after[name]],
    }


def run() -> dict[str, Any]:
    found = shadows()
    motion_sheet = sheet()
    camera = build()
    shape = cmds.listRelatives(camera, shapes=True)[0]
    cases = []
    for fit, aspect, overscan in (
        (1, "16:9", 1.0),
        (1, "16:9", 1.3),
        (0, "1:1", 1.3),
        (3, "", 1.0),
    ):
        cmds.setAttr(shape + ".filmFit", fit)
        cmds.setAttr(shape + ".overscan", overscan)
        params = {"camera": camera, "light": "unlit", "max_size": 400, "aspect": aspect}
        shot = COMMANDS["get_viewport_screenshot"](params)
        width, height = shot["width"], shot["height"]
        seen = bright_centroid(shot["path"])
        plain = project(POINT, camera_view(camera, width, height, False), width, height)
        scanned = project(POINT, camera_view(camera, width, height, True), width, height)
        cases.append(
            {
                "fit": fit,
                "aspect": aspect or "view",
                "overscan": overscan,
                "size": [width, height],
                "miss_plain": miss(seen, plain),
                "miss_overscan": miss(seen, scanned),
            }
        )
    trail = COMMANDS["get_viewport_screenshot"](
        {"camera": camera, "frames": "1:4", "trail": "marker", "fit": "marker"}
    )
    return {
        "bridge": bmaya_bridge.__file__,
        "cases": cases,
        "trail": trail.get("trail"),
        "shadows": found,
        "sheet": motion_sheet,
    }


result = run()
