from __future__ import annotations

import contextlib
import glob
import math
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

from maya import cmds

from bmaya_bridge import framespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    display_name,
    fps,
    frame,
    int_param,
    resolve,
    scene_kept,
    select_only,
    text_param,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers._timeline import resolve_frames
from bmaya_bridge.handlers.framing import FIT_SAMPLES, fit_frames, fit_nodes, fitted_camera
from bmaya_bridge.handlers.trail import Trail, TrailPainter, build_trail, trail_nodes, trail_span

MAX_FRAMES = 12
TILE_TOKENS = re.compile(r"<udim>|<uvtile>|<u>|<v>|<f>|u<u>_v<v>", re.IGNORECASE)
SEQUENCE_SECONDS = 30.0
MAX_SEQUENCE = 1500
CHUNK_DEFAULT = 12
CHUNK_MAX = 120
LABEL_HEIGHT = 22
OFFSCREEN_BACKGROUND = (72, 72, 72)
PNG_FORMAT = 32

LIGHTS = ("unlit", "soft", "scene")
LIGHTING_MODE = "hardwareRenderingGlobals.lightingMode"
LIGHTING_ALL = 1
LIGHTING_FULL_AMBIENT = 4
DISPLAY_LIGHTS = {"unlit": "flat", "soft": "all", "scene": "all"}
SOFT_AMBIENT = 0.6
SOFT_KEYS = (((-35.0, -30.0, 0.0), 0.5), ((-10.0, 40.0, 0.0), 0.25))
UNTONEMAPPED_VIEW = "Un-tone-mapped"
TEXTURE_CLAMP = "hardwareRenderingGlobals.enableTextureMaxRes"

RenderFrame = Callable[[float, str, tuple[int, int]], None]
Decorate = Callable[[float, "QImage", bool], None]
Shoot = Callable[[RenderFrame, tuple[int, int], "Decorate | None"], dict[str, Any]]


def output_dir() -> str:
    folder = os.path.join(tempfile.gettempdir(), "bmaya")
    os.makedirs(folder, exist_ok=True)
    return folder


def new_image_path(tag: str) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    millis = int(time.time() * 1000) % 1000
    return os.path.join(output_dir(), f"{tag}-{stamp}-{millis:03d}.png").replace("\\", "/")


def parse_aspect(raw: str) -> tuple[int, int] | None:
    if not raw:
        return None
    if raw.lower() == "render":
        return render_resolution()
    parts = raw.lower().replace("x", ":").split(":")
    try:
        width, height = (float(part) for part in parts)
    except ValueError:
        width = height = 0.0
    if width <= 0 or height <= 0:
        raise BridgeError(
            f"Bad aspect '{raw}'.",
            hint="Pass width:height like --aspect 1:1 or --aspect 16:9, or --aspect render "
            "for the scene's render resolution.",
        )
    scale = 1000.0 / max(width, height)
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def parse_light(raw: str) -> str:
    light = raw.lower()
    if light and light not in LIGHTS:
        raise BridgeError(
            f"Unknown light '{raw}'.",
            hint="Use --light unlit (texture colors, no shading), soft (even studio light) "
            "or scene (the scene's lights).",
        )
    if light == "scene" and not cmds.ls(lights=True):
        raise BridgeError(
            "The scene has no lights, so --light scene would draw everything black.",
            hint="Use --light soft for a ready studio light, or add lights with bmaya exec "
            "(cmds.directionalLight, cmds.ambientLight).",
        )
    return light


def render_resolution() -> tuple[int, int]:
    width = cmds.getAttr("defaultResolution.width")
    height = cmds.getAttr("defaultResolution.height")
    return max(1, int(width)), max(1, int(height))


def model_panel() -> str:
    focused = cmds.getPanel(withFocus=True) or ""
    if focused and cmds.getPanel(typeOf=focused) == "modelPanel":
        return focused
    for panel in cmds.getPanel(visiblePanels=True) or []:
        if cmds.getPanel(typeOf=panel) == "modelPanel":
            return panel
    raise BridgeError(
        "No visible 3D viewport to capture.",
        hint="Show a perspective or camera view in Maya, then try again.",
    )


def camera_transform(name: str) -> str:
    numbered = name + "1"
    found = cmds.ls(numbered, long=True) or []
    if (
        not cmds.objExists(name)
        and len(found) == 1
        and cmds.listRelatives(found[0], shapes=True, type="camera")
    ):
        raise BridgeError(
            f"No camera named '{name}', but there is '{numbered}'.",
            hint=f"cmds.camera(name='{name}') names the new camera {numbered}: pass --camera "
            f"{numbered}, or rename it with cmds.rename('{numbered}', '{name}').",
        )
    path = resolve(name)
    if cmds.nodeType(path) == "camera":
        return cmds.listRelatives(path, parent=True, fullPath=True)[0]
    if cmds.listRelatives(path, shapes=True, type="camera"):
        return path
    raise BridgeError(
        f"'{name}' is not a camera.",
        hint="`bmaya scene --type camera` lists the cameras.",
    )


def view_size(panel: str) -> tuple[int, int]:
    import maya.api.OpenMayaUI as omui

    view = omui.M3dView.getM3dViewFromModelPanel(panel)
    width = view.portWidth()
    height = view.portHeight()
    if width <= 1 or height <= 1:
        raise BridgeError(
            "The viewport has not been drawn yet.",
            hint="Maya is still starting or its window is minimized. Try again in a few seconds.",
        )
    return width, height


def fit(width: int, height: int, longest: int) -> tuple[int, int]:
    scale = longest / float(max(width, height))
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def playblast_frame(panel: str, at: float, path: str, size: tuple[int, int]) -> None:
    cmds.playblast(
        editorPanelName=panel,
        frame=[at],
        format="image",
        compression="png",
        completeFilename=path,
        widthHeight=list(size),
        percent=100,
        quality=100,
        viewer=False,
        showOrnaments=False,
        offScreen=True,
        forceOverwrite=True,
        clearCache=True,
        throwOnError=True,
    )
    if not os.path.isfile(path):
        raise BridgeError(
            f"Playblast did not write frame {frame(at)}.",
            hint="Check the Script Editor for playblast errors.",
        )


def load_opaque(path: str) -> QImage:
    # Playblast PNGs have a transparent background; RGB32 drops the alpha so the background shows.
    gui = qt_gui()
    return gui.QImage(path).convertToFormat(gui.QImage.Format_RGB32)


def compose_sheet(
    tiles: list[tuple[str, QImage]], columns: int, size: tuple[int, int], path: str
) -> tuple[int, int]:
    """Lays labelled images out in a grid, saves it and returns the sheet's size."""
    gui = qt_gui()
    core = qt_core()
    rows = math.ceil(len(tiles) / columns)
    width, height = size
    sheet = gui.QImage(columns * width, rows * height, gui.QImage.Format_RGB32)
    sheet.fill(gui.QColor(40, 40, 40))

    painter = gui.QPainter(sheet)
    try:
        font = painter.font()
        font.setPixelSize(LABEL_HEIGHT - 6)
        font.setBold(True)
        painter.setFont(font)
        for index, (label, image) in enumerate(tiles):
            x = (index % columns) * width
            y = (index // columns) * height
            painter.drawImage(core.QRect(x, y, width, height), image)
            label_width = painter.fontMetrics().horizontalAdvance(label) + 12
            box = core.QRect(x, y, label_width, LABEL_HEIGHT)
            painter.fillRect(box, gui.QColor(0, 0, 0, 170))
            painter.setPen(gui.QColor(255, 255, 255))
            painter.drawText(box, core.Qt.AlignCenter, label)
    finally:
        painter.end()
    if not sheet.save(path, "PNG"):
        raise BridgeError(f"Could not write the contact sheet to {path}.")
    return sheet.width(), sheet.height()


def contact_sheet(
    tiles: list[tuple[float, str]],
    size: tuple[int, int],
    path: str,
    decorate: Decorate | None = None,
) -> None:
    images = []
    for index, (at, tile_path) in enumerate(tiles):
        image = load_opaque(tile_path)
        if decorate:
            decorate(at, image, index == 0)
        images.append((f"{frame(at)}", image))
    compose_sheet(images, math.ceil(math.sqrt(len(tiles))), size, path)


def capture(
    render: RenderFrame,
    view: tuple[int, int],
    frames: list[float],
    longest: int,
    decorate: Decorate | None = None,
) -> dict[str, Any]:
    view_width, view_height = view
    if len(frames) == 1:
        path = new_image_path("viewport")
        size = fit(view_width, view_height, longest)
        render(frames[0], path, size)
        image = load_opaque(path)
        if decorate:
            decorate(frames[0], image, True)
        if not image.save(path, "PNG"):
            raise BridgeError(f"Could not write the screenshot to {path}.")
        return {"path": path, "width": image.width(), "height": image.height()}

    columns = math.ceil(math.sqrt(len(frames)))
    rows = math.ceil(len(frames) / columns)
    sheet_width, sheet_height = fit(view_width * columns, view_height * rows, longest)
    tile = (max(1, sheet_width // columns), max(1, sheet_height // rows))

    tiles = []
    try:
        for at in frames:
            tile_path = new_image_path(f"tile-{len(tiles)}")
            render(at, tile_path, tile)
            tiles.append((at, tile_path))
        path = new_image_path("contact")
        contact_sheet(tiles, tile, path, decorate)
    finally:
        for _, tile_path in tiles:
            if os.path.isfile(tile_path):
                os.remove(tile_path)
    return {"path": path, "width": tile[0] * columns, "height": tile[1] * rows}


def finish_trail(result: dict[str, Any], painter: TrailPainter | None) -> dict[str, Any]:
    if painter:
        result["trail"] = painter.summary()
    return result


def write_sequence(
    render: RenderFrame,
    view: tuple[int, int],
    frames: list[float],
    longest: int,
    decorate: Decorate | None,
    folder: str,
    offset: int,
    deadline: float,
) -> dict[str, Any]:
    """Writes frame_NNNNN.png per frame, numbered by place in the whole range.

    Stops early once the deadline has passed, after at least one frame.
    """
    size = fit(view[0], view[1], longest)
    started = time.perf_counter()
    width = height = written = 0
    for index, at in enumerate(frames):
        if written and time.perf_counter() > deadline:
            break
        path = os.path.join(folder, f"frame_{offset + index:05d}.png").replace("\\", "/")
        render(at, path, size)
        image = load_opaque(path)
        if decorate:
            decorate(at, image, True)
        if not image.save(path, "PNG"):
            raise BridgeError(f"Could not write frame {frame(at)} to {path}.")
        width, height = image.width(), image.height()
        written += 1
    spent = (time.perf_counter() - started) * 1000.0
    return {
        "rendered": written,
        "width": width,
        "height": height,
        "ms_per_frame": int(spent / written),
    }


def capture_panel(
    camera_path: str,
    aspect: tuple[int, int] | None,
    light: str,
    trail: Trail | None,
    shoot: Shoot,
) -> dict[str, Any]:
    panel = model_panel()
    previous_camera = cmds.modelPanel(panel, query=True, camera=True)
    highlight = cmds.modelEditor(panel, query=True, selectionHiliteDisplay=True)
    display_lights = cmds.modelEditor(panel, query=True, displayLights=True)
    textures = cmds.modelEditor(panel, query=True, displayTextures=True)
    light_icons = cmds.modelEditor(panel, query=True, lights=True)

    def render(at: float, path: str, size: tuple[int, int]) -> None:
        playblast_frame(panel, at, path, size)

    try:
        if camera_path:
            cmds.modelPanel(panel, edit=True, camera=camera_path)
        cmds.modelEditor(panel, edit=True, selectionHiliteDisplay=False)
        if light:
            cmds.modelEditor(
                panel, edit=True, displayLights=DISPLAY_LIGHTS[light], displayTextures=True
            )
        if light == "soft":
            cmds.modelEditor(panel, edit=True, lights=False)
        camera = cmds.modelPanel(panel, query=True, camera=True)
        painter = TrailPainter(trail, camera, overscan=True) if trail else None
        with soft_lights(light, camera), viewer_transform(light):
            # Without a redraw the first playblast after a camera switch can come out empty.
            cmds.refresh(force=True)
            result = shoot(render, aspect or view_size(panel), painter)
            return finish_trail(result, painter)
    finally:
        cmds.modelEditor(
            panel,
            edit=True,
            displayLights=display_lights,
            displayTextures=textures,
            lights=light_icons,
        )
        cmds.modelEditor(panel, edit=True, selectionHiliteDisplay=highlight)
        if camera_path:
            cmds.modelPanel(panel, edit=True, camera=previous_camera)


def default_camera() -> str:
    if cmds.objExists("|persp"):
        return "|persp"
    cameras = cmds.ls(type="camera", long=True) or []
    if not cameras:
        raise BridgeError(
            "The scene has no camera to render from.",
            hint="Create one: bmaya exec 'cmds.camera()'.",
        )
    return cmds.listRelatives(cameras[0], parent=True, fullPath=True)[0]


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


@contextlib.contextmanager
def renderer_output(light: str) -> Iterator[None]:
    # ogsRender writes linear colors unless the renderer output transform is on, so offscreen
    # shots came out dark and overexposed. It gets the viewer's transform for the shot.
    prefs = cmds.colorManagementPrefs
    if not prefs(query=True, cmEnabled=True):
        yield
        return
    view = view_for(light)
    if view not in (prefs(query=True, outputTransformNames=True, outputTarget="renderer") or []):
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


def capture_offscreen(
    camera_path: str,
    aspect: tuple[int, int] | None,
    light: str,
    trail: Trail | None,
    shoot: Shoot,
) -> dict[str, Any]:
    prefix = new_image_path("offscreen")[: -len(".png")]

    def render(at: float, path: str, size: tuple[int, int]) -> None:
        ogs_frame(camera_path, at, path, size)

    with contextlib.ExitStack() as stack:
        stack.enter_context(render_settings(prefix))
        stack.enter_context(openpbr_as_lambert())
        stack.enter_context(full_size_textures())
        stack.enter_context(renderer_output(light))
        stack.enter_context(lighting_mode(light))
        stack.enter_context(soft_lights(light, camera_path))
        painter = TrailPainter(trail, camera_path, overscan=False) if trail else None
        result = shoot(render, aspect or render_resolution(), painter)
        return finish_trail(result, painter)


@contextlib.contextmanager
def framed(
    camera_path: str,
    nodes: list[str],
    samples: list[float],
    aspect: tuple[int, int] | None,
    offscreen: bool,
) -> Iterator[str]:
    """The camera to shoot through: the given one, or a copy that frames `nodes`."""
    if not nodes:
        yield camera_path
        return
    if not camera_path:
        camera_path = camera_transform(cmds.modelPanel(model_panel(), query=True, camera=True))
    shape = aspect or (render_resolution() if offscreen else view_size(model_panel()))
    with fitted_camera(camera_path, nodes, samples, shape) as copy:
        yield copy


def shoot_frames(
    params: dict[str, Any],
    frames: list[float],
    requested: list[float],
    fit_samples: list[float],
    shoot: Shoot,
) -> dict[str, Any]:
    """Sets up camera, light, trail and framing for `shoot`, and puts everything back."""
    camera = text_param(params, "camera")
    aspect = parse_aspect(text_param(params, "aspect"))
    light = parse_light(text_param(params, "light"))
    trail_paths = trail_nodes(text_param(params, "trail"))
    fit_paths = fit_nodes(text_param(params, "fit"))
    camera_path = camera_transform(camera) if camera else ""
    offscreen = bool(cmds.about(batch=True))
    with scene_kept():
        trail = None
        if trail_paths:
            trail = build_trail(trail_paths, trail_span(requested), frames)
            fit_samples = sorted(set(fit_samples) | set(framespec.thin(trail.frames, FIT_SAMPLES)))
        if offscreen:
            camera_path = camera_path or default_camera()
        with framed(camera_path, fit_paths, fit_samples, aspect, offscreen) as shooting:
            if offscreen:
                result = capture_offscreen(shooting, aspect, light, trail, shoot)
            else:
                result = capture_panel(shooting, aspect, light, trail, shoot)

    if light:
        result["light"] = light
    if offscreen:
        result["offscreen"] = True
    if camera:
        result["camera"] = camera_path.rsplit("|", 1)[-1]
    if fit_paths:
        result["fitted"] = [display_name(path) for path in fit_paths]
    return result


def get_viewport_screenshot(params: dict[str, Any]) -> dict[str, Any]:
    longest = int_param(params, "max_size", 800, 200, 2000)
    chosen = resolve_frames(params)
    requested = chosen.values if chosen else []
    frames = framespec.thin(requested, MAX_FRAMES) or [cmds.currentTime(query=True)]

    def shoot(render: RenderFrame, view: tuple[int, int], decorate: Decorate | None) -> dict:
        return capture(render, view, frames, longest, decorate)

    result = shoot_frames(params, frames, requested, fit_frames(frames, requested), shoot)
    result["frames"] = [frame(at) for at in frames]
    if len(requested) > MAX_FRAMES:
        result["requested"] = len(requested)
    if chosen and chosen.clip:
        result["clip"] = chosen.clip
    return result


def sequence_folder(raw: str) -> str:
    if not raw or not os.path.isabs(raw):
        raise BridgeError(
            f"render_frames needs an absolute folder, got {raw!r}.",
            hint="Use `bmaya playblast OUT`, which picks the folder.",
        )
    os.makedirs(raw, exist_ok=True)
    return raw.replace("\\", "/")


def playback_frames() -> list[float]:
    start = framespec.label(cmds.playbackOptions(query=True, minTime=True))
    end = framespec.label(cmds.playbackOptions(query=True, maxTime=True))
    return framespec.parse(f"{start}:{end}")


def render_frames(params: dict[str, Any]) -> dict[str, Any]:
    """Renders one chunk of a frame sequence; `bmaya playblast` calls it until done."""
    deadline = time.perf_counter() + SEQUENCE_SECONDS
    longest = int_param(params, "max_size", 640, 200, 2000)
    chosen = resolve_frames(params)
    values = chosen.values if chosen else playback_frames()
    if len(values) > MAX_SEQUENCE:
        raise BridgeError(
            f"{len(values)} frames to render; the most is {MAX_SEQUENCE}.",
            hint="Use a step (--frames 0:3000:2) or a shorter range.",
        )
    offset = int_param(params, "offset", 0, 0, len(values))
    count = int_param(params, "count", CHUNK_DEFAULT, 1, CHUNK_MAX)
    folder = sequence_folder(text_param(params, "folder"))
    batch = values[offset : offset + count]
    if not batch:
        raise BridgeError(
            f"Offset {offset} is past the last of {len(values)} frames.",
            hint="Start again from offset 0.",
        )

    def shoot(render: RenderFrame, view: tuple[int, int], decorate: Decorate | None) -> dict:
        return write_sequence(render, view, batch, longest, decorate, folder, offset, deadline)

    result = shoot_frames(params, batch, values, framespec.thin(values, FIT_SAMPLES), shoot)
    step = framespec.uniform_step(values)
    result.update(
        {
            "total": len(values),
            "offset": offset,
            "range": [frame(values[0]), frame(values[-1])],
            "last_frame": frame(batch[result["rendered"] - 1]),
            "fps": frame(fps()),
            "step": frame(step) if step else 0,
        }
    )
    if chosen and chosen.clip:
        result["clip"] = chosen.clip
    return result
