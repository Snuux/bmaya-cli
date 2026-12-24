from __future__ import annotations

import time
from collections.abc import Callable

import numpy as np
from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds

QUADRANTS = ((220, 40, 40), (40, 90, 220), (240, 220, 60), (240, 240, 240))


def quadrant_texture(
    name: str, size: int, colors: tuple[tuple[int, int, int], ...] = QUADRANTS
) -> str:
    from bmaya_bridge.handlers._qt import qt_gui

    gui = qt_gui()
    image = gui.QImage(size, size, gui.QImage.Format_RGB32)
    painter = gui.QPainter(image)
    half = size // 2
    for index, color in enumerate(colors):
        painter.fillRect(index % 2 * half, index // 2 * half, half, half, gui.QColor(*color))
    painter.end()
    path = str(WORK_DIR / name).replace("\\", "/")
    assert image.save(path), path
    return path


def textured_plane(name: str, texture_size: int) -> list[str]:
    plane = cmds.polyPlane(name=name, width=10, height=10, axis=(0, 0, 1), sx=1, sy=1)[0]
    material = cmds.shadingNode("lambert", asShader=True, name=f"{name}_mat")
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=f"{name}_SG")
    texture = cmds.shadingNode("file", asTexture=True, name=f"{name}_tex")
    cmds.connectAttr(material + ".outColor", engine + ".surfaceShader")
    cmds.connectAttr(texture + ".outColor", material + ".color")
    path = quadrant_texture(f"{name}.png", texture_size)
    cmds.setAttr(texture + ".fileTextureName", path, type="string")
    cmds.sets(plane, edit=True, forceElement=engine)
    return [plane, material, engine, texture]


def assert_quadrants(
    path: str, what: str, colors: tuple[tuple[int, int, int], ...] = QUADRANTS
) -> None:
    from bmaya_bridge.handlers._qt import qt_gui

    image = qt_gui().QImage(path)
    for index, wanted in enumerate(colors):
        x = image.width() // 2 + (index % 2 * 2 - 1) * image.width() // 6
        y = image.height() // 2 + (index // 2 * 2 - 1) * image.height() // 6
        pixel = image.pixelColor(x, y)
        drawn = (pixel.red(), pixel.green(), pixel.blue())
        off = max(abs(drawn[channel] - wanted[channel]) for channel in range(3))
        assert off <= 8, f"{what}: quadrant {index} drawn as {drawn}, not {wanted}"


def check_new_large_texture() -> str:
    """A 4096 texture that joins a scene Maya has already rendered once."""
    made = textured_plane("quad_small", 512)
    camera = cmds.camera(orthographic=True, orthographicWidth=12)[0]
    cmds.setAttr(camera + ".translateZ", 100)
    try:
        views = {"views": "front", "style": "shaded", "light": "unlit", "max_size": 400}
        assert_quadrants(call("get_model_views", names="quad_small", **views)["path"], "512")

        made += textured_plane("quad_views", 4096)
        for turn in ("first", "second"):
            sheet = call("get_model_views", names="quad_views", **views)
            assert_quadrants(sheet["path"], f"views, {turn} time")

        turned = QUADRANTS[::-1]
        quadrant_texture("quad_views.png", 4096, turned)
        sheet = call("get_model_views", names="quad_views", **views)
        assert_quadrants(sheet["path"], "written again on disk", turned)

        made += textured_plane("quad_shot", 4096)
        shot = {"camera": camera, "aspect": "1:1", "light": "unlit", "max_size": 400}
        alone = call("get_viewport_screenshot", only="quad_shot", **shot)
        assert_quadrants(alone["path"], "shot")

        made += textured_plane("quad_exec", 4096)
        cmds.ogsRender(camera=camera, width=64, height=64, currentFrame=True)
        sheet = call("get_model_views", names="quad_exec", **views)
        assert_quadrants(sheet["path"], "views after a render of the caller's own")
    finally:
        cmds.delete(camera, *made)
    return "4096 textures added after the first render keep their colors in views and shot"


def check_views_dense() -> str:
    dense = cmds.polyPlane(name="dense", width=10, height=10, sx=1000, sy=500, ch=False)[0]
    other = cmds.polyCube(name="dense_other")[0]
    try:
        start = time.perf_counter()
        sheet = assert_read_only("get_model_views", names=dense, max_size=800)
        seconds = time.perf_counter() - start
        assert sheet["triangles"] == 1_000_000 and sheet["style"] == "shaded", sheet
        assert "1000000 triangles in 4 views" in sheet["note"], sheet["note"]
        assert "edges" in sheet["note"] and "cut line" not in sheet["note"], sheet["note"]
        assert "wire" not in sheet and "parts" not in sheet, sheet
        assert seconds < 30, f"{seconds:.1f} s for a million triangles"

        cut = call("get_model_views", names=dense, views="front,top,right", section="x")
        assert cut["style"] == "shaded" and cut["section"]["axis"] == "x", cut
        assert "red cut line" in cut["note"], cut["note"]

        for style in ("parts", "xray", "silhouette", "materials"):
            expect_error("get_model_views", "--style shaded", names=dense, style=style)
        expect_error("get_model_views", "--style weights", names=dense, joint="head")
        expect_error("get_model_views", "--style shaded", names=dense, light="soft")
        expect_error("get_model_views", "fewer --views", names=dense, compare=other)
        few = call("get_model_views", names=dense, views="top", max_size=400)
        assert few["style"] == "parts", few
    finally:
        cmds.delete(dense, other)
    return f"a million triangles come out shaded with a note in {seconds:.1f} s"


def check_view_names() -> str:
    expect_error("get_model_views", "Did you mean left or right?", names="body", views="side")
    expect_error("get_model_views", "Did you mean persp?", names="body", views="perspective")
    error = expect_error("get_model_views", "front, back", names="body", views="under")
    assert "Did you mean" not in error.hint, error.hint
    return "side offers left or right"


def finished(height: np.ndarray, marked: tuple[slice, slice] | None = None) -> np.ndarray:
    """The brightness, rows by columns, of a white square after the finish. `height` is how far
    each pixel stands towards the camera, -inf where there is no model; the picture is 10 wide."""
    from bmaya_bridge import softrender
    from bmaya_bridge.handlers import _finish
    from bmaya_bridge.projection import View

    size = len(height)
    identity = tuple(float(value) for value in np.eye(4).ravel())
    view = View(identity, -5.0, 5.0, -5.0, 5.0, True, 0.1)
    canvas = softrender.Canvas(size, size)
    depth = np.where(np.isfinite(height), height, softrender.NOWHERE)
    np.frombuffer(canvas.depth, dtype=np.float64)[:] = depth.ravel()
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32).reshape(size, size)
    pixels[np.isfinite(height)] = softrender.pack((255, 255, 255))
    if marked:
        pixels[marked] = softrender.pack(softrender.CUT)
    _finish.finish(canvas, view, 2, keep=[softrender.CUT])
    return (pixels >> 8 & 255).astype(int)


def check_views_finish() -> str:
    """Only a hollow gets darker and only an outline is inked: not a slope, not a plane with the
    rounding noise of its place, not a line drawn over the model."""
    size = 800
    level = np.full((size, size), -np.inf)
    body = (slice(100, 700), slice(100, 700))
    inside = (slice(110, 690), slice(110, 690))
    level[body] = -1000.0

    noisy = level.copy()
    noisy[body] += np.random.default_rng(1).uniform(-1e-9, 1e-9, (600, 600))
    assert finished(noisy)[inside].min() == 255, "rounding noise is drawn on a plane"
    assert finished(noisy)[100, 400] < 150, "the plane has no outline"

    slope = level.copy()
    slope[body] += np.linspace(0.0, 6.0, 600)
    assert finished(slope)[inside].min() >= 254, "a slope is taken for a hollow"

    groove = level.copy()
    across = np.abs(np.arange(100, 700) - 400) / 80
    groove[body] -= 1.5 * np.clip(1.0 - across, 0.0, 1.0)
    groove[100, 100] += 3.0
    shaded = finished(groove, marked=(slice(300, 320), slice(100, 700)))
    assert shaded[500, 400] < 215, f"the bottom of a groove is {shaded[500, 400]} bright"
    assert shaded[500, 200] == 255, "the plane beside the groove is not white"
    assert set(shaded[300:320, 100:700].ravel()) == {30}, "a line over the model changed"
    return f"a groove is {shaded[500, 400]} of 255, noise and slopes stay white"


def check_views_trimmed() -> str:
    """Each line of tiles is cut to what is drawn in it; states of one model are cut alike."""
    from bmaya_bridge.handlers import _images
    from bmaya_bridge.handlers._qt import qt_gui

    gui = qt_gui()
    tiles = []
    for top, bottom in ((90, 110), (40, 60), (10, 190)):
        image = gui.QImage(200, 200, gui.QImage.Format_RGB32)
        image.fill(gui.QColor(240, 240, 240))
        painter = gui.QPainter(image)
        painter.fillRect(80, top, 40, bottom - top, gui.QColor(200, 0, 0))
        painter.end()
        tiles.append(("", image))

    room = round(200 * _images.TRIM_MARGIN)
    above = room + _images.LABEL_HEIGHT
    own, heights = _images.trimmed(tiles, 1, 200)
    assert heights == [above + 20 + room, above + 20 + room, 200], heights
    assert _images.drawn_rows(own[1][1]) == (above, above + 20), "the model is cut or moved"

    alike, heights = _images.trimmed(tiles[:2], 1, 200, alike=True)
    assert heights == [above + 70 + room] * 2, heights
    assert _images.drawn_rows(alike[0][1]) == (above + 50, above + 70), "the lines do not match"
    return f"lines of 200 cut to {above + 20 + room}, two states to {heights[0]}"


def check_views_perspective_fills() -> str:
    """The perspective camera comes as close as the model lets it, wherever the model stands."""
    from bmaya_bridge.handlers import _sampling, views
    from bmaya_bridge.projection import project

    long_box = cmds.polyCube(name="views_long", width=40, height=2, depth=3)[0]
    cmds.xform(long_box, translation=(-1234, 987, -4321), rotation=(0, 30, 10))
    try:
        corners = np.array(
            cmds.xform(long_box + ".vtx[*]", query=True, worldSpace=True, translation=True)
        ).reshape(-1, 3)
        found = cmds.exactWorldBoundingBox(long_box)
        box = (tuple(found[:3]), tuple(found[3:]))
        tiles = [views.Tile(name, name, False) for name in ("persp", "persp-back")]
        spans = []
        with views.view_cameras(tiles, box, corners) as cameras:
            for tile in tiles:
                view = _sampling.camera_view(cameras[tile.label], 100, 100)
                spots = [project(tuple(corner), view, 100, 100) for corner in corners.tolist()]
                assert None not in spots, f"{tile.label}: a corner is behind the camera"
                low, high = np.min(spots, axis=0), np.max(spots, axis=0)
                wide = 100.0 / views.ORTHO_MARGIN
                assert abs((high - low).max() - wide) < 0.5, f"{tile.label} fills {high - low}"
                assert np.abs((high + low) / 2.0 - 50.0).max() < 0.5, f"{tile.label} is off center"
                spans.append(round(float((high - low).max()), 1))
        return f"a long box far from the origin fills {spans} of 100"
    finally:
        cmds.delete(long_box)


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("views large texture", check_new_large_texture),
    ("views dense mesh", check_views_dense),
    ("view names", check_view_names),
    ("views finish", check_views_finish),
    ("views trimmed", check_views_trimmed),
    ("views perspective", check_views_perspective_fills),
]
