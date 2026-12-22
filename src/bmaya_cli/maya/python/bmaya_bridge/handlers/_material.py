from __future__ import annotations

import os
from collections.abc import Sequence

from maya import cmds

from bmaya_bridge import colorspace
from bmaya_bridge.errors import BridgeError

COLOR_ATTRS = ("baseColor", "color")


def rendering_space() -> str:
    prefs = cmds.colorManagementPrefs
    if not prefs(query=True, cmEnabled=True):
        return colorspace.RAW
    return prefs(query=True, renderingSpaceName=True)


def color_plug(shader: str) -> str:
    for attr in COLOR_ATTRS:
        if cmds.attributeQuery(attr, node=shader, exists=True):
            return f"{shader}.{attr}"
    return ""


def texture_node(plug: str) -> str:
    files = cmds.listConnections(plug, source=True, destination=False, type="file") or []
    return files[0] if files else ""


def texture_path(node: str) -> str:
    return (cmds.getAttr(node + ".fileTextureName") or "").replace("\\", "/")


def set_texture_path(node: str, path: str) -> None:
    # A new path makes Maya pick the colour space again by its file rules.
    space = cmds.getAttr(node + ".colorSpace")
    cmds.setAttr(node + ".fileTextureName", path, type="string")
    if cmds.getAttr(node + ".colorSpace") != space:
        cmds.setAttr(node + ".colorSpace", space, type="string")


def screen_color(plug: str, space: str) -> colorspace.Color:
    return colorspace.to_screen(cmds.getAttr(plug)[0], space)


def describe(screen: colorspace.Color | None, path: str) -> str:
    return f"texture {path}" if path else f"colour {colorspace.hex_color(screen or (0, 0, 0))}"


def existing(name: str, screen: colorspace.Color | None, path: str, space: str) -> str:
    if cmds.nodeType(name) != "lambert":
        raise BridgeError(
            f"'{name}' is taken by a {cmds.nodeType(name)}, not a lambert.",
            hint="Give bm.material another name.",
        )
    node = texture_node(name + ".color")
    has_path = texture_path(node) if node else ""
    has_screen = None if node else screen_color(name + ".color", space)
    if path and has_path == path:
        return name
    if (
        screen is not None
        and has_screen is not None
        and colorspace.same_on_screen(screen, has_screen)
    ):
        return name
    raise BridgeError(
        f"'{name}' exists with {describe(has_screen, has_path)}, not {describe(screen, path)}.",
        hint="Give bm.material another name, or change that material itself.",
    )


def make(name: str, color: str | Sequence[float] | None, texture: str) -> str:
    if (color is None) == (not texture):
        raise BridgeError(
            "bm.material takes a colour or a texture, one of the two.",
            hint='bm.material("crate", "#c82828"), or texture="C:/t/crate.png" instead.',
        )
    screen = colorspace.parse(color) if color is not None else None
    path = texture.replace("\\", "/")
    if path and not os.path.isfile(path):
        raise BridgeError(f"Texture not found: {path}", hint="Give the full path of an image file.")
    space = rendering_space()
    stored = colorspace.to_stored(screen, space) if screen is not None else None
    if cmds.objExists(name):
        return existing(name, screen, path, space)
    group_name = name + "SG"
    if cmds.objExists(group_name):
        raise BridgeError(
            f"'{group_name}' is taken, so the material '{name}' would get no shading group of "
            "its own.",
            hint="Give bm.material another name.",
        )
    shader = cmds.shadingNode("lambert", asShader=True, name=name)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=group_name)
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    if stored is not None:
        cmds.setAttr(shader + ".color", *stored, type="double3")
        return shader
    node = cmds.shadingNode("file", asTexture=True, isColorManaged=True, name=name + "_file")
    place = cmds.shadingNode("place2dTexture", asUtility=True, name=name + "_place2d")
    cmds.connectAttr(place + ".outUV", node + ".uvCoord")
    cmds.connectAttr(place + ".outUvFilterSize", node + ".uvFilterSize")
    cmds.setAttr(node + ".fileTextureName", path, type="string")
    cmds.setAttr(node + ".colorSpace", "sRGB", type="string")
    cmds.connectAttr(node + ".outColor", shader + ".color")
    return shader
