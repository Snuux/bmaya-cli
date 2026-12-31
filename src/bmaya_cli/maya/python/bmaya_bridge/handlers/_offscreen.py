from __future__ import annotations

import contextlib
import glob
import os
import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import statespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    frame,
    select_only,
)
from bmaya_bridge.handlers._qt import qt_gui
from bmaya_bridge.handlers._state import holding
from bmaya_bridge.handlers.framing import look_rotation

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

TILE_TOKENS = re.compile(r"<udim>|<uvtile>|<u>|<v>|<f>|u<u>_v<v>", re.IGNORECASE)


OFFSCREEN_BACKGROUND = (72, 72, 72)


PNG_FORMAT = 32


# With several renderable cameras or layers and no token for them in the file name, ogsRender puts
# a folder per camera and layer before the name, and before an absolute path that writes nothing.
NAME_TOKENS = "-<Camera>-<RenderLayer>"


LIGHTING_MODE = "hardwareRenderingGlobals.lightingMode"


LIGHTING_ALL = 1


LIGHTING_FULL_AMBIENT = 4


class Key(NamedTuple):
    rotation: tuple[float, float, float]
    intensity: float
    shadows: bool = False


class Rig(NamedTuple):
    ambient: float
    keys: tuple[Key, ...]
    # Turns only about the scene's up axis, so the sun keeps its height under any camera.
    upright: bool
    replaces_scene_lights: bool


LIGHT_RIGS = {
    "soft": Rig(
        ambient=0.6,
        keys=(Key((-35.0, -30.0, 0.0), 0.5), Key((-10.0, 40.0, 0.0), 0.25)),
        upright=False,
        replaces_scene_lights=False,
    ),
    "day": Rig(
        ambient=0.4,
        keys=(Key((-40.0, -60.0, 0.0), 1.0, shadows=True), Key((-15.0, 60.0, 0.0), 0.3)),
        upright=True,
        replaces_scene_lights=True,
    ),
}


SHADOW_MAP_SIZE = 4096


UNTONEMAPPED_VIEW = "Un-tone-mapped"


TEXTURE_CLAMP = "hardwareRenderingGlobals.enableTextureMaxRes"


AUTO_TEXTURE_LIMIT = 2048


# The textures over the limit that a shot has loaded whole: file node UUID, path, time written.
WHOLE_TEXTURES: set[tuple[str, str, float]] = set()


PICTURE_SETTINGS = (
    ("hardwareRenderingGlobals.multiSampleEnable", True),
    ("hardwareRenderingGlobals.multiSampleCount", 4),
    # Depth Peeling; the enum has no 4. Object Sorting blends the faces of one mesh out of order.
    ("hardwareRenderingGlobals.transparencyAlgorithm", 3),
)


@contextlib.contextmanager
def render_settings(prefix: str) -> Iterator[None]:
    saved = {
        "imageFilePrefix": cmds.getAttr("defaultRenderGlobals.imageFilePrefix") or "",
        "imageFormat": cmds.getAttr("defaultRenderGlobals.imageFormat"),
        "animation": cmds.getAttr("defaultRenderGlobals.animation"),
    }
    cmds.setAttr("defaultRenderGlobals.imageFilePrefix", prefix + NAME_TOKENS, type="string")
    cmds.setAttr("defaultRenderGlobals.imageFormat", PNG_FORMAT)
    cmds.setAttr("defaultRenderGlobals.animation", False)
    try:
        yield
    finally:
        cmds.setAttr(
            "defaultRenderGlobals.imageFilePrefix", saved["imageFilePrefix"], type="string"
        )
        cmds.setAttr("defaultRenderGlobals.imageFormat", saved["imageFormat"])
        cmds.setAttr("defaultRenderGlobals.animation", saved["animation"])


@contextlib.contextmanager
def picture_settings(
    params: dict[str, Any], row_sets: list[tuple[str, object]] | None = None
) -> Iterator[None]:
    """Smooth edges and depth-peeled transparency for the picture; a plug held with --with stays."""
    items = [str(item) for item in (params.get("state") or {}).get("set") or []]
    held = {plug for plug, _ in statespec.parse_sets(items) + (row_sets or [])}
    saved = []
    try:
        for plug, value in PICTURE_SETTINGS:
            if plug not in held:
                saved.append((plug, cmds.getAttr(plug)))
                cmds.setAttr(plug, value)
        yield
    finally:
        for plug, was in saved:
            cmds.setAttr(plug, was)


def upright_rotation(camera: str) -> list[float]:
    """The camera's rotation turned only about the scene's up axis."""
    matrix = cmds.xform(camera, query=True, worldSpace=True, matrix=True)
    up = om.MVector(0, 0, 1) if cmds.upAxis(query=True, axis=True) == "z" else om.MVector(0, 1, 0)
    forward = -om.MVector(matrix[8:11])
    level = forward - up * (forward * up)
    if level.length() < 1e-6:
        # Looking straight down: the top of the picture stands in for forward.
        screen_up = om.MVector(matrix[4:7])
        level = screen_up - up * (screen_up * up)
    return look_rotation([0.0, 0.0, 0.0], list(level))


@contextlib.contextmanager
def preset_lights(light: str, camera: str) -> Iterator[None]:
    if light not in LIGHT_RIGS:
        yield
        return
    rig_spec = LIGHT_RIGS[light]
    scene_lights = []
    if rig_spec.replaces_scene_lights:
        shapes = cmds.ls(lights=True, long=True) or []
        scene_lights = [(shape + ".visibility", False) for shape in shapes]
    selection = cmds.ls(selection=True, long=True) or []
    created = []
    try:
        with holding(scene_lights, None):
            ambient = cmds.ambientLight(intensity=rig_spec.ambient, ambientShade=0)
            created.append(cmds.listRelatives(ambient, parent=True, fullPath=True)[0])
            rig = cmds.group(empty=True, name=f"bmaya_{light}_lights")
            created.append(rig)
            for key_spec in rig_spec.keys:
                shape = cmds.directionalLight(intensity=key_spec.intensity)
                cmds.setAttr(shape + ".useRayTraceShadows", False)
                cmds.setAttr(shape + ".useDepthMapShadows", key_spec.shadows)
                if key_spec.shadows:
                    cmds.setAttr(shape + ".dmapResolution", SHADOW_MAP_SIZE)
                key = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
                key = cmds.parent(key, rig)[0]
                cmds.xform(key, rotation=key_spec.rotation)
            if rig_spec.upright:
                rotation = upright_rotation(camera)
            else:
                rotation = cmds.xform(camera, query=True, worldSpace=True, rotation=True)
            cmds.xform(rig, worldSpace=True, rotation=rotation)
            select_only(selection)
            yield
    finally:
        existing = [node for node in created if cmds.objExists(node)]
        if existing:
            cmds.delete(existing)
        select_only(selection)


@contextlib.contextmanager
def lighting_mode(light: str) -> Iterator[None]:
    if not light:
        yield
        return
    saved = cmds.getAttr(LIGHTING_MODE)
    cmds.setAttr(LIGHTING_MODE, LIGHTING_FULL_AMBIENT if light == "unlit" else LIGHTING_ALL)
    try:
        yield
    finally:
        cmds.setAttr(LIGHTING_MODE, saved)


def view_for(light: str) -> str:
    prefs = cmds.colorManagementPrefs
    view = prefs(query=True, viewTransformName=True)
    if light != "unlit":
        return view
    display = prefs(query=True, displayName=True)
    untonemapped = f"{UNTONEMAPPED_VIEW} ({display})"
    if untonemapped in (prefs(query=True, viewTransformNames=True) or []):
        return untonemapped
    return view


def renderer_view(light: str) -> str:
    """The view transform the renderer output can apply, or "" when it cannot apply one."""
    prefs = cmds.colorManagementPrefs
    if not prefs(query=True, cmEnabled=True):
        return ""
    view = view_for(light)
    names = prefs(query=True, outputTransformNames=True, outputTarget="renderer") or []
    return view if view in names else ""


def picture_view(light: str, offscreen: bool) -> str:
    """The view transform the picture went through; "none" when colors are written as they are."""
    if offscreen:
        return renderer_view(light) or "none"
    if not cmds.colorManagementPrefs(query=True, cmEnabled=True):
        return "none"
    return view_for(light)


@contextlib.contextmanager
def renderer_output(light: str) -> Iterator[None]:
    # ogsRender writes linear colors unless the renderer output transform is on, so offscreen
    # shots came out dark and overexposed. It gets the viewer's transform for the shot.
    prefs = cmds.colorManagementPrefs
    view = renderer_view(light)
    if not view:
        yield
        return
    enabled = prefs(query=True, outputTransformEnabled=True, outputTarget="renderer")
    name = prefs(query=True, outputTransformName=True, outputTarget="renderer")
    prefs(edit=True, outputTransformEnabled=True, outputTarget="renderer")
    prefs(edit=True, outputTransformName=view, outputTarget="renderer")
    try:
        yield
    finally:
        prefs(edit=True, outputTransformName=name, outputTarget="renderer")
        prefs(edit=True, outputTransformEnabled=enabled, outputTarget="renderer")


@contextlib.contextmanager
def viewer_transform(light: str) -> Iterator[None]:
    prefs = cmds.colorManagementPrefs
    if light != "unlit" or not prefs(query=True, cmEnabled=True):
        yield
        return
    saved = prefs(query=True, viewTransformName=True)
    view = view_for(light)
    if view == saved:
        yield
        return
    prefs(edit=True, viewTransformName=view)
    try:
        yield
    finally:
        prefs(edit=True, viewTransformName=saved)


def texture_limit() -> int:
    if cmds.getAttr("hardwareRenderingGlobals.textureMaxResMode") == 0:
        # The first render writes what the GPU could take here (32768) and goes on clamping
        # at the default, so a larger value is not the limit in force.
        auto = int(cmds.getAttr("hardwareRenderingGlobals.textureAutoMaxResolution"))
        return min(auto, AUTO_TEXTURE_LIMIT)
    return int(cmds.getAttr("hardwareRenderingGlobals.textureMaxResolution"))


def texture_files(node: str) -> list[str]:
    """The image files a file node reads: every tile of a UDIM texture, [] when none is on disk."""
    path = cmds.getAttr(node + ".fileTextureName") or ""
    return image_files(path, bool(cmds.getAttr(node + ".uvTilingMode")))


def image_files(path: str, tiled: bool) -> list[str]:
    path = os.path.expandvars(path)
    if path and (tiled or TILE_TOKENS.search(path)):
        return sorted(glob.glob(TILE_TOKENS.sub("*", path)))
    return [path] if path and os.path.isfile(path) else []


def textures_over(limit: int) -> set[tuple[str, str, float]]:
    # QImageReader reads the header only; getAttr .outSize loads the whole image.
    reader = qt_gui().QImageReader
    found = set()
    for node in cmds.ls(type="file") or []:
        for path in texture_files(node)[:1]:
            size = reader(path).size()
            if max(size.width(), size.height()) > limit:
                found.add((cmds.ls(node, uuid=True)[0], path, os.path.getmtime(path)))
    return found


@contextlib.contextmanager
def full_size_textures() -> Iterator[None]:
    # Without a window, the viewport's texture downscaling draws every texture above the
    # limit as flat grey or as green and black garbage. The shot turns it off; a texture
    # drawn with it on stays broken until a reload. Files on disk are untouched.
    large = textures_over(texture_limit()) if cmds.getAttr(TEXTURE_CLAMP) else set()
    if not large:
        yield
        return
    cmds.setAttr(TEXTURE_CLAMP, False)
    try:
        if not large <= WHOLE_TEXTURES:
            cmds.ogs(reloadTextures=True)
        yield
        WHOLE_TEXTURES.update(large)
    finally:
        cmds.setAttr(TEXTURE_CLAMP, True)


def shading_plugs(shader: str) -> list[str]:
    plugs = cmds.listConnections(shader + ".outColor", plugs=True, source=False, destination=True)
    return [plug for plug in plugs or [] if plug.endswith(".surfaceShader")]


@contextlib.contextmanager
def openpbr_as_lambert() -> Iterator[None]:
    # Without a UI the hardware renderer draws openPBRSurface, the default material, as flat
    # green. A lambert with the same base color stands in while the frames render.
    try:
        shaders = cmds.ls(type="openPBRSurface") or []
    except RuntimeError:
        shaders = []
    swapped = []
    try:
        for shader in shaders:
            plugs = shading_plugs(shader)
            if not plugs:
                continue
            stand_in = cmds.createNode("lambert", skipSelect=True)
            swapped.append((shader, stand_in, plugs))
            source = cmds.listConnections(
                shader + ".baseColor", plugs=True, source=True, destination=False
            )
            if source:
                cmds.connectAttr(source[0], stand_in + ".color")
            else:
                color = cmds.getAttr(shader + ".baseColor")[0]
                cmds.setAttr(stand_in + ".color", *color, type="double3")
            for plug in plugs:
                cmds.connectAttr(stand_in + ".outColor", plug, force=True)
        yield
    finally:
        for shader, stand_in, plugs in swapped:
            for plug in plugs:
                cmds.connectAttr(shader + ".outColor", plug, force=True)
            cmds.delete(stand_in)


def ogs_picture(camera_path: str, at: float, size: tuple[int, int]) -> QImage:
    """What the camera sees at the frame, see-through where nothing is drawn."""
    cmds.currentTime(at, update=True)
    layer = cmds.editRenderLayerGlobals(query=True, currentRenderLayer=True)
    written = cmds.ogsRender(
        camera=camera_path, width=size[0], height=size[1], currentFrame=True, layer=layer
    )
    if not written or not os.path.isfile(written):
        raise BridgeError(
            f"The offscreen renderer did not write frame {frame(at)}.",
            hint=f"Maya answered with the file {written or '(none)'}. If that is not a path in "
            "the temp folder, a render setting of the scene changed it: look at "
            "defaultRenderGlobals. If it is, the newest launch-*.log in ~/.bmaya/logs has Maya's "
            "own error; it can be a GPU that Maya cannot use without a window.",
        )
    try:
        return qt_gui().QImage(written)
    finally:
        os.remove(written)


def ogs_frame(camera_path: str, at: float, path: str, size: tuple[int, int]) -> None:
    gui = qt_gui()
    rendered = ogs_picture(camera_path, at, size)
    image = gui.QImage(rendered.size(), gui.QImage.Format_RGB32)
    image.fill(gui.QColor(*OFFSCREEN_BACKGROUND))
    painter = gui.QPainter(image)
    try:
        painter.drawImage(0, 0, rendered)
    finally:
        painter.end()
    if not image.save(path, "PNG"):
        raise BridgeError(f"Could not write the screenshot to {path}.")
