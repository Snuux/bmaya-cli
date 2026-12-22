from __future__ import annotations

import time
from collections.abc import Callable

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


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("views large texture", check_new_large_texture),
    ("views dense mesh", check_views_dense),
    ("view names", check_view_names),
]
