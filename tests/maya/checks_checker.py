from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
from checks_zebra import split_triangle
from harness import assert_read_only, expect_error, pixels_of
from maya import cmds

ORTHO_MARGIN = 1.3


def checker(name: str, **params: object) -> tuple[dict[str, Any], np.ndarray]:
    """The reply and the picture of one front view, 650 pixels wide with the model in 500."""
    options: dict[str, Any] = {"views": "front", "max_size": 650, **params}
    result = assert_read_only("get_model_views", names=name, style="checker", **options)
    return result, pixels_of(result["path"])


def model_of(picture: np.ndarray) -> np.ndarray:
    """The part of a front view that a square model fills, without its outline."""
    size = picture.shape[1]
    margin = round(size * (1.0 - 1.0 / ORTHO_MARGIN) / 2.0) + 3
    middle = slice(margin, size - margin)
    return picture[middle, middle]


def off_by(first: np.ndarray, second: np.ndarray) -> float:
    """The share of pixels whose colors are clearly different."""
    return float((np.abs(first - second).max(axis=2) > 30).mean())


def seam_pixels(picture: np.ndarray) -> int:
    red, green, blue = (picture[:, :, channel] for channel in range(3))
    return int(((red > 200) & (green < 80) & (blue < 90)).sum())


def card(name: str, side: float = 10.0, steps: int = 1) -> str:
    """A square that faces the front view and has the whole texture on it."""
    return cmds.polyPlane(
        name=name,
        width=side,
        height=side,
        axis=(0, 0, 1),
        subdivisionsX=steps,
        subdivisionsY=steps,
        constructionHistory=False,
    )[0]


def check_checker_cells() -> str:
    """The whole texture lies on a side of 4 units, so the size of a cell is known, and so is where
    every stroke of the F is: up is +V and right is +U."""
    box = cmds.polyCube(name="cells_box", w=4, h=4, d=4, createUVs=2, constructionHistory=False)[0]
    try:
        result, picture = checker(box)
        found = result["checker"]
        assert found["cells"] == 16 and found["px"] == 64, found
        assert found["cell"] == found["from"] == found["to"] == 0.25, found
        assert "no_uv" not in result and "flipped" not in result and "note" not in result, result

        cell = 500.0 / 16.0
        left, bottom = 75.0, 575.0
        green = picture[:, :, 1]

        def tone(column: float, row: float) -> int:
            return int(green[int(bottom - row * cell), int(left + column * cell)])

        paper, dark, ink = tone(2.15, 2.5), tone(3.5, 2.5), tone(2.37, 2.5)
        assert paper > dark + 25 and dark > ink + 25, (paper, dark, ink)
        strokes = {"stem": (2.37, 2.3), "top arm": (2.6, 2.74), "middle arm": (2.55, 2.5)}
        for stroke, place in strokes.items():
            assert abs(tone(*place) - ink) < 8, f"no {stroke} of the F at {place}"
        for place in ((2.6, 2.62), (2.6, 2.3), (2.85, 2.74)):
            assert abs(tone(*place) - paper) < 8, f"the F is where it should not be, at {place}"
        for column in range(16):
            for row in (0, 7, 15):
                wanted = paper if (column + row) % 2 == 0 else dark
                assert abs(tone(column + 0.15, row + 0.5) - wanted) < 8, (column, row)
        return "16 cells of 0.25 on a side of 4, light at (0, 0), F upright"
    finally:
        cmds.delete(box)


def check_checker_scale() -> str:
    """The count is a power of two that makes a cell about 1/14 of the model, whatever its size and
    however much of the texture it uses."""
    counts = {}
    try:
        for index, (side, share) in enumerate(
            ((10, 1), (10, 0.5), (10, 0.05), (2000, 1), (10, 9), (10, 40))
        ):
            made = card(f"scale_card{index}", side)
            cmds.polyEditUV(made + ".map[*]", scaleU=share, scaleV=share)
            found = checker(made, max_size=400)[0]["checker"]
            assert np.isclose(found["cell"], side / share / found["cells"], rtol=1e-3), found
            counts[side, share] = found["cells"]
        assert list(counts.values()) == [16, 32, 256, 16, 2, 1], counts
        return f"cells for side and share of the texture: {counts}"
    finally:
        cmds.delete(cmds.ls("scale_card*", type="transform"))


def check_checker_perspective() -> str:
    """Cutting a steep triangle into small ones changes nothing when the UVs follow the surface."""
    from bmaya_bridge import softrender
    from bmaya_bridge.handlers import _checker
    from bmaya_bridge.projection import View

    size = 400
    identity = tuple(float(value) for value in np.eye(4).ravel())
    view = View(identity, -0.6, 0.6, -0.6, 0.6, False, 0.1)

    def drawn(steps: int, z: float = 0.0) -> np.ndarray:
        part, normals, corners = split_triangle(steps)
        points = np.array(part.points) + (0.0, 0.0, z)
        part = part._replace(points=[tuple(point) for point in points.tolist()])
        count = len(corners) // 3
        plan = _checker.Checker(
            points[corners][:, 1:].reshape(-1, 3, 2) * 2.0,
            np.tile([[250.0] * 3, [150.0] * 3, [50.0] * 3], (count, 1, 1)),
            np.ones(count),
            np.zeros((count, 3), dtype=bool),
            np.zeros((count, 3), dtype=bool),
            [],
            {},
        )
        canvas = _checker.draw([part], [normals], [corners], plan, view, size, 1)
        green = np.frombuffer(canvas.pixels, dtype=np.uint32) >> 8 & 255
        return green.astype(int).reshape(size, size)

    whole, cut = drawn(1), drawn(24)
    covered = whole != softrender.BACKGROUND[1]
    off = float((np.abs(whole - cut) > 12).sum() / covered.sum())
    assert covered.sum() > 9000 and np.ptp(whole[covered]) > 100, covered.sum()
    assert off < 0.01, f"{off:.2%} of a steep triangle changed when it was cut into small ones"

    behind = drawn(24, 5.0)
    kept = int((behind != softrender.BACKGROUND[1]).sum())
    assert kept > 0, "what is in front of the camera is gone with what is behind it"
    return (
        f"a steep triangle in 576 pieces is {off:.2%} off; half behind the camera draws {kept} px"
    )


def check_checker_mirrored() -> str:
    plain = card("mirror_plain")
    turned = card("mirror_turned")
    folded = card("mirror_folded", steps=2)
    try:
        cmds.polyEditUV(turned + ".map[*]", pivotU=0.5, scaleU=-1)
        first, one = checker(plain)
        second, two = checker(turned)
        assert "flipped" not in first, first
        assert second["flipped"]["items"] == [{"mesh": turned, "islands": 1}], second
        assert off_by(model_of(one), model_of(two)[:, ::-1]) < 0.01
        assert off_by(model_of(one), model_of(two)) > 0.2

        cmds.setAttr(plain + ".scaleX", -1)
        assert checker(plain)[0]["flipped"]["total"] == 1
        cmds.setAttr(turned + ".scaleX", -1)
        assert "flipped" not in checker(turned)[0]

        # The left half lies on the right one, as on the two sides of a face.
        for vertex in (0, 3, 6):
            cmds.polyEditUV(f"{folded}.map[{vertex}]", relative=False, uValue=1.0)
        found, _ = checker(folded)
        assert found["checker"]["islands"] == 2 and found["checker"]["seams"] == 0, found
        assert found["flipped"]["items"] == [{"mesh": folded, "islands": 1}], found
        return "a turned card is the mirror image; negative scale and a folded half count too"
    finally:
        cmds.delete(plain, turned, folded)


def check_checker_no_uvs() -> str:
    from bmaya_bridge.handlers import _checker

    bare = card("bare_card")
    half = card("half_card", steps=2)
    emptied = card("empty_set_card")
    cmds.move(0, 10, 0, half)
    try:
        cmds.polyMapDel(bare + ".f[*]", constructionHistory=False)
        cmds.polyMapDel(half + ".f[0:1]", constructionHistory=False)
        result, picture = checker(bare)
        grey = np.array(_checker.NO_UVS)
        assert np.abs(model_of(picture) - grey).max() <= 1, "a mesh without UVs is not even grey"
        assert result["checker"] == {"islands": 0, "seams": 0}, result
        assert result["no_uv"]["items"] == [{"mesh": bare}] and "guide uv" in result["note"]

        both, picture = checker(f"{bare},{half}", max_size=1300)
        assert both["checker"]["cells"] == 8 and both["checker"]["islands"] == 1, both
        assert both["no_uv"]["items"] == [{"mesh": bare}, {"mesh": half, "faces": 2}], both
        share = (np.abs(picture - grey).max(axis=2) <= 1).sum() / 500.0**2
        assert 1.45 < share < 1.5, f"{share:.2f} cards are grey, not 1.5"

        cmds.polyUVSet(emptied, create=True, uvSet="second")
        cmds.polyUVSet(emptied, currentUVSet=True, uvSet="second")
        assert checker(emptied)[0]["no_uv"]["items"] == [{"mesh": emptied}]
        return "named and grey: a mesh, 2 of 4 faces, an empty UV set"
    finally:
        cmds.delete(bare, half, emptied)


def check_checker_seams() -> str:
    box = cmds.polyCube(name="seam_box", w=5, h=5, d=5, constructionHistory=False)[0]
    can = cmds.polyCylinder(name="seam_can", r=2.5, h=5, sx=20, constructionHistory=False)[0]
    fine = cmds.polySphere(name="seam_fine", r=5, sx=1000, sy=12, constructionHistory=False)[0]
    split = card("seam_split", steps=4)
    try:
        # A cross of 6 faces hangs together by 5 of the 12 edges.
        found, picture = checker(box)
        assert found["checker"]["seams"] == 7 and found["checker"]["islands"] == 1, found
        assert seam_pixels(model_of(picture)) == 0, "a seam behind the front face shows through"

        found, picture = checker(can, views="right")
        assert found["checker"]["seams"] == 41 and found["checker"]["islands"] == 3, found
        line = seam_pixels(model_of(picture))
        assert 450 < line < 2500, f"the seam down the side is {line} pixels"

        # Near the pole the triangles are thinner than the line and must not break it.
        found, picture = checker(fine, views="top")
        half = model_of(picture)[:, 255:]
        columns = (half[:, :, 0] - half[:, :, 1] > 80).any(axis=0)
        assert columns.all(), f"the seam of a dense mesh has {(~columns).sum()} holes"

        # Cut apart but not moved: the texture runs on. Borders of the mesh are no seams.
        cmds.polyMapCut(split + ".e[*]", constructionHistory=False)
        assert cmds.polyEvaluate(split, uvcoord=True) > 25
        found, picture = checker(split)
        assert found["checker"]["seams"] == 0 and found["checker"]["islands"] == 1, found
        assert seam_pixels(picture) == 0
        return f"cube 7, cylinder 41 with {line} px of line, whole on a dense ball"
    finally:
        cmds.delete(box, can, fine, split)


def check_checker_rows() -> str:
    """The posed points with the same UVs: a row is the picture of the shape itself."""
    made = card("row_card", steps=4)
    # Triangles, or Maya may cut the moved quads of the target along the other diagonal.
    cmds.polyTriangulate(made, constructionHistory=False)
    target = cmds.duplicate(made, name="row_target")[0]
    cmds.move(1.2, 0.8, 0, target + ".vtx[12]", relative=True)
    try:
        shapes = cmds.blendShape(target, made, name="row_shapes")[0]
        sheet, picture = checker(made, rows=["", f"{shapes}.{target}=1"], max_size=1300)
        assert cmds.getAttr(f"{shapes}.{target}") == 0
        rest, posed = picture[40:650], picture[690:1300]
        off = np.abs(posed - checker(target)[1][40:650]).max()
        assert off == 0, f"the held row is {off} tones off the shape itself"
        changed = off_by(rest, posed)
        assert changed > 0.02 and sheet["checker"]["cell"] == 0.625, (changed, sheet["checker"])
        return f"the held shape moves {changed:.1%} of the picture"
    finally:
        cmds.delete(made, target)


def check_checker_leaves_scene() -> str:
    """Materials, UV sets and the nodes of the scene stay, and what it cannot draw is refused."""
    made = card("kept_card")
    worn = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="kept_cardSG")
    try:
        cmds.sets(made, edit=True, forceElement=worn)
        nodes = cmds.ls()
        cmds.file(modified=False)
        checker(made, views="front,persp")
        assert cmds.ls() == nodes, set(cmds.ls()) ^ set(nodes)
        assert not cmds.file(query=True, modified=True), "the scene is marked as changed"
        shape = cmds.listRelatives(made, shapes=True)[0]
        assert cmds.listSets(object=shape) == [worn], cmds.listSets(object=shape)

        refused = {"section": "--style xray --section x", "compare": "--style silhouette"}
        for option, hint in refused.items():
            given = {"section": "x", "compare": "crate"}[option]
            expect_error("get_model_views", hint, names=made, style="checker", **{option: given})
        return "no node, material or flag changed; --section and --compare refused"
    finally:
        cmds.delete(made, worn)


def check_checker_degenerate() -> str:
    """No crash, no NaN in the reply (`harness.call` checks that), and the same picture for a model
    far away or tiny."""
    from maya.api import OpenMaya

    made = card("odd_card", steps=2)
    flat = card("odd_flat", steps=2)
    broken = card("odd_broken", steps=2)
    try:
        usual, picture = checker(made)
        for name, place in (("far", 30000.0), ("frozen", 30000.0)):
            cmds.move(place, place, place, made, absolute=True)
            if name == "frozen":
                cmds.makeIdentity(made, apply=True, translate=True)
            moved, there = checker(made)
            assert moved["checker"] == usual["checker"], (name, moved["checker"])
            assert off_by(picture, there) < 0.01, f"{name}: {off_by(picture, there):.2%} changed"

        cmds.setAttr(flat + ".scale", 0.001, 0.001, 0.001)
        small, there = checker(flat)
        assert small["checker"]["cells"] == 16, small
        assert small["checker"]["cell"] == 0.000625, small
        assert off_by(model_of(picture), model_of(there)) < 0.01

        # One face without an area on the model, one that is a line on the texture.
        cmds.setAttr(flat + ".scale", 1, 1, 1)
        cmds.move(0, -5, 0, flat + ".vtx[3:4]", relative=True)
        cmds.polyEditUV(flat + ".map[5]", relative=False, uValue=1.0, vValue=1.0)
        partly = checker(flat)[0]
        assert partly["checker"]["cells"] > 0, partly
        cmds.polyEditUV(flat + ".map[*]", relative=False, uValue=0.3, vValue=0.3)
        point, there = checker(flat)
        assert point["checker"] == {"islands": 1, "seams": 0} and point["note"], point
        assert np.ptp(model_of(there)[-100:], axis=(0, 1)).max() <= 1, "cells without an area"

        selection = OpenMaya.MSelectionList()
        selection.add(broken)
        mesh = OpenMaya.MFnMesh(selection.getDagPath(0))
        us, vs = mesh.getUVs()
        us[0] = float("nan")
        mesh.setUVs(us, vs)
        lost = checker(broken)[0]
        assert lost["no_uv"]["items"] == [{"mesh": broken, "faces": 1}], lost
        return "far, tiny, faces without area and a UV that is no number"
    finally:
        cmds.delete(made, flat, broken)


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("checker cells", check_checker_cells),
    ("checker scale", check_checker_scale),
    ("checker perspective", check_checker_perspective),
    ("checker mirrored", check_checker_mirrored),
    ("checker no uvs", check_checker_no_uvs),
    ("checker seams", check_checker_seams),
    ("checker rows", check_checker_rows),
    ("checker leaves the scene", check_checker_leaves_scene),
    ("checker degenerate", check_checker_degenerate),
]
