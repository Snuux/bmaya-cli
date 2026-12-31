from __future__ import annotations

import time
from collections.abc import Callable

import numpy as np
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of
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
        expect_error("get_model_views", "One view is too many already", names=dense, compare=other)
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


def check_fit_far_from_origin() -> str:
    """The pivot of a mesh or a group and the shape a skin was bound in are not framed."""
    chip = cmds.polyCube(name="fit_chip", width=4, height=4, depth=4)[0]
    cmds.move(300, 40, 0, chip + ".vtx[*]", relative=True)
    holder = cmds.group(chip, name="fit_holder", world=True)
    cmds.xform(holder, worldSpace=True, pivots=(0, 0, 0))
    skinned = cmds.polyCube(name="fit_skin", width=4, height=4, depth=4)[0]
    joint = cmds.createNode("joint", name="fit_joint", skipSelect=True)
    cmds.skinCluster(joint, skinned, toSelectedBones=True)
    cmds.move(0, 0, 500, joint)
    try:
        for name, middle in ((chip, (300, 40, 0)), (holder, (300, 40, 0)), (skinned, (0, 0, 500))):
            shot = assert_read_only("get_viewport_screenshot", fit=name, max_size=200)
            off = np.abs(np.array(shot["camera"]["target"]) - middle).max()
            assert off < 0.1, f"{name}: the shot looks at {shot['camera']['target']}, not {middle}"
        sheet = call("get_model_views", names="fit_chip,fit_skin", fit=holder, views="front")
        assert sheet["size"] == [4, 4, 4], sheet["size"]
        return "a frozen mesh, its group and a skin that walked away fill the picture"
    finally:
        cmds.delete(holder, skinned, joint)


def check_fit_small_place() -> str:
    """A place of a few centimetres on a big model fills most of every tile that can see it."""
    from bmaya_bridge import softrender

    slab = cmds.polyCube(name="fit_slab", width=180, height=180, depth=20, sx=90, sy=90, sz=1)[0]
    chip = cmds.polyCube(name="fit_chip", width=4, height=4, depth=1)[0]
    cmds.move(70, 60, 10.5, chip)
    try:
        shares = {}
        for view in ("front", "persp"):
            sheet = assert_read_only(
                "get_model_views", names=f"{slab},{chip}", fit=chip, views=view, max_size=400
            )
            assert max(sheet["size"]) == 4 and sheet["wire"] and "note" not in sheet, sheet
            tile = pixels_of(sheet["path"])[:400]
            # The chip is the second mesh: orange, where the slab is blue.
            shares[view] = float((tile[:, :, 0] > tile[:, :, 2]).mean())
        assert shares["front"] > 0.5 and shares["persp"] > 0.25, shares

        zone = call("get_model_views", names=slab, fit=f"near:{chip}:3", views="front")
        assert max(zone["size"]) <= 6, zone["size"]
        point = call("get_model_views", names=slab, fit="vtx:100", views="front")
        assert point["size"] == [18, 18, 18], point["size"]
        cut = call("get_model_views", names=slab, fit=chip, views="front", section="x=0")
        assert cut["section"] == {"axis": "x", "at": 0}, cut["section"]
        blue = softrender.PALETTE[0]
        assert blue[2] > blue[0], "the palette changed, count the chip another way"
        return f"4 cm on 180 cm fill {shares['front']:.0%} of a front tile"
    finally:
        cmds.delete(slab, chip)


def check_fit_cuts_nothing() -> str:
    """The camera of a close-up stands outside the model: what is in front of the place is whole."""
    chip = cmds.polyCube(name="fit_chip", width=4, height=4, depth=4)[0]
    screen = cmds.polyCube(name="fit_screen", width=60, height=60, depth=4)[0]
    cmds.move(0, 0, 90, screen)
    try:
        sheet = call(
            "get_model_views", names=f"{chip},{screen}", fit=chip, views="front", max_size=400
        )
        tile = pixels_of(sheet["path"])[40:360, 40:360]
        assert (tile[:, :, 0] > tile[:, :, 2]).mean() > 0.9, "the screen before the chip was cut"
        return "a wall 90 cm before a 4 cm place hides it"
    finally:
        cmds.delete(chip, screen)


def check_fit_sets() -> str:
    """A set frames its members, vertices, faces, nodes and sets alike; nothing to frame is said."""
    left = cmds.polyCube(name="fit_left", width=2, height=2, depth=2)[0]
    right = cmds.polyCube(name="fit_right", width=2, height=2, depth=2)[0]
    cmds.move(0, 500, 0, left)
    cmds.move(10, 500, 0, right)
    cmds.select(clear=True)
    made = [
        cmds.sets(f"{left}.vtx[0:3]", name="fit_vertices"),
        cmds.sets(f"{right}.f[0]", name="fit_faces"),
        cmds.sets(left, right, name="fit_objects"),
        cmds.sets(name="fit_empty", empty=True),
    ]
    made.append(cmds.sets("fit_vertices", "fit_faces", name="fit_nest"))
    cases = {
        "fit_vertices": (0, 500, 1),
        "fit_faces": (10, 500, 1),
        "fit_objects": (5, 500, 0),
        "fit_nest": (5, 500, 1),
        "fit_left,fit_right": (5, 500, 0),
        f"near:{left}:2": (0, 500, 0),
    }
    try:
        for fit, middle in cases.items():
            shot = assert_read_only("get_viewport_screenshot", fit=fit, max_size=200)
            off = np.abs(np.array(shot["camera"]["target"]) - middle).max()
            assert off < 0.1, f"{fit}: the shot looks at {shot['camera']['target']}, not {middle}"
            assert_read_only("get_model_views", names=f"{left},{right}", fit=fit, views="front")
        sheet = call("get_model_views", names=f"{left},{right}", fit="fit_faces", views="front")
        assert sheet["size"][:2] == [2, 2] and sheet["size"][2] <= 1, sheet["size"]
        for command in ("get_viewport_screenshot", "get_model_views"):
            expect_error(command, "holds nothing to frame", fit="fit_empty")
            expect_error(command, "holds nothing to frame", fit="lambert1")
        expect_error("get_viewport_screenshot", "names vertex numbers", fit="vtx:0:3")
        return "sets of vertices, faces, objects and sets are framed; an empty one is refused"
    finally:
        cmds.delete(left, right, *[name for name in made if cmds.objExists(name)])


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("views large texture", check_new_large_texture),
    ("views dense mesh", check_views_dense),
    ("view names", check_view_names),
    ("views finish", check_views_finish),
    ("views trimmed", check_views_trimmed),
    ("views perspective", check_views_perspective_fills),
    ("fit far from origin", check_fit_far_from_origin),
    ("fit small place", check_fit_small_place),
    ("fit cuts nothing", check_fit_cuts_nothing),
    ("fit sets", check_fit_sets),
]
