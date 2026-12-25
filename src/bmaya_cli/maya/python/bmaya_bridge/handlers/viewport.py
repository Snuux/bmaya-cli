from __future__ import annotations

import contextlib
import math
import os
import time
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

import maya.api.OpenMayaRender as omr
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
    text_param,
)
from bmaya_bridge.handlers._images import (
    compose_sheet,
    load_opaque,
    new_image_path,
)
from bmaya_bridge.handlers._offscreen import (
    LIGHT_RIGS,
    full_size_textures,
    lighting_mode,
    ogs_frame,
    openpbr_as_lambert,
    picture_settings,
    picture_view,
    preset_lights,
    render_settings,
    renderer_output,
    viewer_transform,
)
from bmaya_bridge.handlers._state import holding
from bmaya_bridge.handlers._timeline import resolve_frames
from bmaya_bridge.handlers.framing import (
    FIT_SAMPLES,
    camera_info,
    fit_frames,
    fit_nodes,
    fitted_camera,
    placed_camera,
)
from bmaya_bridge.handlers.trail import Trail, TrailPainter, build_trail, trail_nodes, trail_span

MAX_FRAMES = 12
SEQUENCE_SECONDS = 30.0
MAX_SEQUENCE = 1500
CHUNK_DEFAULT = 12
CHUNK_MAX = 120

LIGHTS = ("unlit", "soft", "day", "scene")
DISPLAY_LIGHTS = {"unlit": "flat", "soft": "all", "day": "all", "scene": "all"}

RenderFrame = Callable[[float, str, tuple[int, int]], None]
Decorate = Callable[[float, "QImage", bool], None]
Shoot = Callable[[RenderFrame, tuple[int, int], "Decorate | None"], dict[str, Any]]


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
    return max(1, round(width * 1000)), max(1, round(height * 1000))


def parse_light(raw: str) -> str:
    light = raw.lower()
    if light and light not in LIGHTS:
        raise BridgeError(
            f"Unknown light '{raw}'.",
            hint="Use --light unlit (texture colors, no shading), soft (even studio light), "
            "day (a sun with shadows and a fill) or scene (the scene's lights).",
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
    shadows = cmds.modelEditor(panel, query=True, shadows=True)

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
        if light in LIGHT_RIGS:
            cmds.modelEditor(panel, edit=True, lights=False)
        if light in ("day", "scene"):
            cmds.modelEditor(panel, edit=True, shadows=True)
        camera = cmds.modelPanel(panel, query=True, camera=True)
        painter = TrailPainter(trail, camera, overscan=True) if trail else None
        with preset_lights(light, camera), viewer_transform(light):
            # A Maya with a window draws no shadow maps after a new scene until told to.
            omr.MRenderer.setLightsAndShadowsDirty()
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
            shadows=shadows,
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
def offscreen_drawing(camera_path: str, light: str) -> Iterator[None]:
    """The scene lit and the renderer set up for pictures taken without a panel."""
    prefix = new_image_path("offscreen")[: -len(".png")]
    with contextlib.ExitStack() as stack:
        stack.enter_context(render_settings(prefix))
        stack.enter_context(openpbr_as_lambert())
        stack.enter_context(full_size_textures())
        stack.enter_context(renderer_output(light))
        stack.enter_context(lighting_mode(light))
        stack.enter_context(preset_lights(light, camera_path))
        yield


def capture_offscreen(
    camera_path: str,
    aspect: tuple[int, int] | None,
    light: str,
    trail: Trail | None,
    shoot: Shoot,
) -> dict[str, Any]:
    def render(at: float, path: str, size: tuple[int, int]) -> None:
        ogs_frame(camera_path, at, path, size)

    with offscreen_drawing(camera_path, light):
        painter = TrailPainter(trail, camera_path, overscan=False) if trail else None
        result = shoot(render, aspect or render_resolution(), painter)
        return finish_trail(result, painter)


def hidden_for(keep: list[str]) -> list[str]:
    """One path per visible geometry shape with no instance under the `keep` nodes."""
    paths = cmds.ls(geometry=True, noIntermediate=True, long=True, allPaths=True) or []
    kept = {
        cmds.ls(path, uuid=True)[0]
        for path in paths
        if any(path == node or path.startswith(node + "|") for node in keep)
    }
    hide: dict[str, str] = {}
    for path in paths:
        uuid = cmds.ls(path, uuid=True)[0]
        if uuid not in kept and uuid not in hide and cmds.getAttr(path + ".visibility"):
            hide[uuid] = path
    return list(hide.values())


def shown_for(node: str) -> list[tuple[str, object]]:
    """The settings that make a hidden `node` visible: its own, its parents' and their layers'."""
    sets: list[tuple[str, object]] = []
    path = cmds.ls(node, long=True)[0]
    while path:
        if not cmds.getAttr(path + ".visibility"):
            sets.append((path + ".visibility", True))
        if cmds.getAttr(path + ".overrideEnabled") and not cmds.getAttr(
            path + ".overrideVisibility"
        ):
            layers = cmds.listConnections(path + ".drawOverride", type="displayLayer")
            plug = f"{layers[0]}.visibility" if layers else f"{path}.overrideVisibility"
            sets.append((plug, True))
        path = path.rpartition("|")[0]
    return list(dict.fromkeys(sets))


def view_camera() -> str:
    return camera_transform(cmds.modelPanel(model_panel(), query=True, camera=True))


@contextlib.contextmanager
def framed(
    camera_path: str, nodes: list[str], samples: list[float], shape: tuple[int, int]
) -> Iterator[str]:
    """The camera to shoot through: the given one, or a copy that frames `nodes`."""
    if not nodes:
        yield camera_path
        return
    with fitted_camera(camera_path or view_camera(), nodes, samples, shape) as copy:
        yield copy


def shoot_frames(
    params: dict[str, Any],
    frames: list[float],
    requested: list[float],
    fit_samples: list[float],
    shoot: Shoot,
) -> dict[str, Any]:
    """Sets up camera, light, trail and framing for `shoot`, and puts everything back."""
    place = params.get("camera") if isinstance(params.get("camera"), dict) else None
    camera = "" if place else text_param(params, "camera")
    aspect = parse_aspect(text_param(params, "aspect"))
    light = parse_light(text_param(params, "light"))
    trail_paths = trail_nodes(text_param(params, "trail"))
    fit_paths = fit_nodes(text_param(params, "fit"))
    only = fit_nodes(text_param(params, "only"))
    camera_path = camera_transform(camera) if camera else ""
    offscreen = bool(cmds.about(batch=True))
    with scene_kept(), contextlib.ExitStack() as stack:
        hidden = hidden_for(only) if only else []
        stack.enter_context(holding([(path + ".visibility", False) for path in hidden], None))
        trail = None
        if trail_paths:
            trail = build_trail(trail_paths, trail_span(requested), frames)
            fit_samples = sorted(set(fit_samples) | set(framespec.thin(trail.frames, FIT_SAMPLES)))
        if place:
            camera_path = stack.enter_context(placed_camera(place))
        if offscreen:
            camera_path = camera_path or default_camera()
        shape = aspect or (render_resolution() if offscreen else view_size(model_panel()))
        with (
            framed(camera_path, fit_paths, fit_samples, shape) as shooting,
            picture_settings(params),
        ):
            if offscreen:
                result = capture_offscreen(shooting, aspect, light, trail, shoot)
            else:
                result = capture_panel(shooting, aspect, light, trail, shoot)
            cmds.currentTime(frames[0], update=True)
            source = camera_path or view_camera()
            result["camera"] = camera_info(shooting or source, shape)
            if not place:
                result["camera"]["name"] = source.rsplit("|", 1)[-1]

    if light:
        result["light"] = light
    result["view"] = picture_view(light, offscreen)
    result["unit"] = cmds.currentUnit(query=True, linear=True)
    result["up"] = cmds.upAxis(query=True, axis=True)
    if offscreen:
        result["offscreen"] = True
    if fit_paths:
        result["fitted"] = [display_name(path) for path in fit_paths]
    if only:
        result["only"] = {"hidden": len(hidden)}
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
