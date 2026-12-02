from __future__ import annotations

import contextlib
import glob
import os
import re
from collections.abc import Iterator
from typing import Any

from maya import cmds

from bmaya_bridge import statespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    frame,
    select_only,
)
from bmaya_bridge.handlers._qt import qt_gui

TILE_TOKENS = re.compile(r"<udim>|<uvtile>|<u>|<v>|<f>|u<u>_v<v>", re.IGNORECASE)


OFFSCREEN_BACKGROUND = (72, 72, 72)


PNG_FORMAT = 32


LIGHTING_MODE = "hardwareRenderingGlobals.lightingMode"


LIGHTING_ALL = 1


LIGHTING_FULL_AMBIENT = 4


SOFT_AMBIENT = 0.6


SOFT_KEYS = (((-35.0, -30.0, 0.0), 0.5), ((-10.0, 40.0, 0.0), 0.25))


UNTONEMAPPED_VIEW = "Un-tone-mapped"


TEXTURE_CLAMP = "hardwareRenderingGlobals.enableTextureMaxRes"


ANTI_ALIASING = (
    ("hardwareRenderingGlobals.multiSampleEnable", True),
    ("hardwareRenderingGlobals.multiSampleCount", 4),
)


@contextlib.contextmanager
def render_settings(prefix: str) -> Iterator[None]:
    saved = {
        "imageFilePrefix": cmds.getAttr("defaultRenderGlobals.imageFilePrefix") or "",
        "imageFormat": cmds.getAttr("defaultRenderGlobals.imageFormat"),
        "animation": cmds.getAttr("defaultRenderGlobals.animation"),
    }
    cmds.setAttr("defaultRenderGlobals.imageFilePrefix", prefix, type="string")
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
def anti_aliasing(params: dict[str, Any]) -> Iterator[None]:
    """Smooth edges for the picture; an attribute the caller holds with --with stays theirs."""
    items = [str(item) for item in (params.get("state") or {}).get("set") or []]
    held = {plug for plug, _ in statespec.parse_sets(items)}
    saved = []
    try:
        for plug, value in ANTI_ALIASING:
            if plug not in held:
                saved.append((plug, cmds.getAttr(plug)))
                cmds.setAttr(plug, value)
        yield
    finally:
        for plug, was in saved:
            cmds.setAttr(plug, was)


@contextlib.contextmanager
def soft_lights(light: str, camera: str) -> Iterator[None]:
    if light != "soft":
        yield
        return
    selection = cmds.ls(selection=True, long=True) or []
    created = []
    try:
        ambient = cmds.ambientLight(intensity=SOFT_AMBIENT, ambientShade=0)
        created.append(cmds.listRelatives(ambient, parent=True, fullPath=True)[0])
        rig = cmds.group(empty=True, name="bmaya_soft_lights")
        created.append(rig)
        for rotation, intensity in SOFT_KEYS:
            shape = cmds.directionalLight(intensity=intensity)
            cmds.setAttr(shape + ".useRayTraceShadows", False)
            cmds.setAttr(shape + ".useDepthMapShadows", False)
            key = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
            key = cmds.parent(key, rig)[0]
            cmds.xform(key, rotation=rotation)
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
        return int(cmds.getAttr("hardwareRenderingGlobals.textureAutoMaxResolution"))
    return int(cmds.getAttr("hardwareRenderingGlobals.textureMaxResolution"))


def texture_files(node: str) -> list[str]:
    """The image files a file node reads: every tile of a UDIM texture, [] when none is on disk."""
    path = cmds.getAttr(node + ".fileTextureName") or ""
    if path and (cmds.getAttr(node + ".uvTilingMode") or TILE_TOKENS.search(path)):
        return sorted(glob.glob(TILE_TOKENS.sub("*", path)))
    return [path] if path and os.path.isfile(path) else []


def has_textures_over(limit: int) -> bool:
    # QImageReader reads the header only; getAttr .outSize loads the whole image.
    reader = qt_gui().QImageReader
    for node in cmds.ls(type="file") or []:
        for path in texture_files(node)[:1]:
            size = reader(path).size()
            if max(size.width(), size.height()) > limit:
                return True
    return False


@contextlib.contextmanager
def full_size_textures() -> Iterator[None]:
    # Without a window, the viewport's texture downscaling draws every texture above the
    # limit as flat grey. The shot turns it off and reloads; files on disk are untouched.
    if not cmds.getAttr(TEXTURE_CLAMP) or not has_textures_over(texture_limit()):
        yield
        return
    cmds.setAttr(TEXTURE_CLAMP, False)
    try:
        cmds.ogs(reloadTextures=True)
        yield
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


def ogs_frame(camera_path: str, at: float, path: str, size: tuple[int, int]) -> None:
    cmds.currentTime(at, update=True)
    written = cmds.ogsRender(camera=camera_path, width=size[0], height=size[1], currentFrame=True)
    if not written or not os.path.isfile(written):
        raise BridgeError(
            f"The offscreen renderer did not write frame {frame(at)}.",
            hint="Maya's hardware renderer may have no usable GPU here. Use a Maya with a UI, "
            "or inspect the scene with `bmaya scene` and `bmaya audit`.",
        )
    gui = qt_gui()
    try:
        rendered = gui.QImage(written)
        image = gui.QImage(rendered.size(), gui.QImage.Format_RGB32)
        image.fill(gui.QColor(*OFFSCREEN_BACKGROUND))
        painter = gui.QPainter(image)
        try:
            painter.drawImage(0, 0, rendered)
        finally:
            painter.end()
        if not image.save(path, "PNG"):
            raise BridgeError(f"Could not write the screenshot to {path}.")
    finally:
        os.remove(written)
