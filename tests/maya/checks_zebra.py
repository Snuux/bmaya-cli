from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
from harness import assert_read_only, call, expect_error
from maya import cmds

# Tones 0-255 are apart when they cannot be the same stripe with a softer edge.
APART = 60
DENTED = (1.8, 1.2, 4.5)
RADIUS = 5.0
ORTHO_MARGIN = 1.3


def tones(path: str) -> np.ndarray:
    """The green channel of a picture, rows by columns."""
    from bmaya_bridge.handlers._qt import qt_gui

    gui = qt_gui()
    image = gui.QImage(path).convertToFormat(gui.QImage.Format_RGB32)
    data = np.frombuffer(image.constBits(), dtype=np.uint8)
    return data.reshape(image.height(), image.width(), 4)[:, :, 1].astype(int)


def zebra(name: str, **params: object) -> np.ndarray:
    options: dict[str, Any] = {"views": "front", "max_size": 600, **params}
    return tones(assert_read_only("get_model_views", names=name, style="zebra", **options)["path"])


def share_apart(first: np.ndarray, second: np.ndarray) -> float:
    return float((np.abs(first - second) > APART).mean())


def ball(name: str) -> str:
    return cmds.polySphere(
        name=name, radius=RADIUS, subdivisionsX=40, subdivisionsY=30, constructionHistory=False
    )[0]


def vertex_near(name: str, spot: tuple[float, float, float]) -> str:
    points = np.array(cmds.xform(name + ".vtx[*]", query=True, worldSpace=True, translation=True))
    gaps = np.linalg.norm(points.reshape(-1, 3) - np.array(spot), axis=1)
    return f"{name}.vtx[{int(gaps.argmin())}]"


def push_in(vertex: str, share: float) -> tuple[float, float, float]:
    x, y, z = cmds.xform(vertex, query=True, worldSpace=True, translation=True)
    cmds.move(x * share, y * share, z * share, vertex, worldSpace=True)
    return x, y, z


def check_zebra_dent() -> str:
    made = ball("zebra_ball")
    try:
        smooth = zebra(made)
        size = smooth.shape[1]
        per_unit = size / (2.0 * RADIUS * ORTHO_MARGIN)
        margin = int(size / 2 - RADIUS * per_unit) + 3
        body = smooth[margin:-margin, margin:-margin]
        uneven = share_apart(body, body[:, ::-1])
        assert uneven < 0.005, f"{uneven:.2%} of a smooth ball differs from its mirror image"
        assert body.min() < 40 and body.max() > 240, (body.min(), body.max())

        x, y, _ = push_in(vertex_near(made, DENTED), 0.97)
        rows, columns = np.nonzero(np.abs(zebra(made) - smooth) > APART)
        away = np.hypot(columns - size / 2 - x * per_unit, rows - size / 2 + y * per_unit)
        assert len(rows) > 300, f"a dent changed {len(rows)} pixels"
        assert away.max() < 2.0 * per_unit, f"a dent changed pixels {away.max():.0f} px away"
        return f"ball {uneven:.2%} off its mirror image, a dent changes {len(rows)} pixels near it"
    finally:
        cmds.delete(made)


def flips(column: np.ndarray) -> int:
    """How often a column of tones goes from a light stripe to a dark one or back."""
    clear = column[(column < 80) | (column > 180)] > 128
    return int((clear[1:] != clear[:-1]).sum())


def check_zebra_normals() -> str:
    """Corner normals: a hard edge jumps, a soft one flows, a locked normal bends the stripes."""
    size = 400
    fold = cmds.polyPlane(
        name="zebra_fold",
        width=10,
        height=10,
        axis=(0, 0, 1),
        sx=1,
        sy=2,
        constructionHistory=False,
    )[0]
    flat = cmds.polyPlane(
        name="zebra_flat",
        width=10,
        height=10,
        axis=(0, 0, 1),
        sx=1,
        sy=1,
        constructionHistory=False,
    )[0]
    try:
        # Leaning back 18.75 degrees reflects 37.5 degrees up: the middle of a dark stripe.
        back = -5.0 * float(np.tan(np.radians(18.75)))
        cmds.move(0, 0, back, fold + ".vtx[4:5]", relative=True)
        cmds.polySoftEdge(fold, angle=0, constructionHistory=False)
        cmds.select(clear=True)
        middle = slice(size // 2 - 140, size // 2 + 140)
        hard = zebra(fold, max_size=size)[middle, size // 2]
        cmds.polySoftEdge(fold, angle=180, constructionHistory=False)
        cmds.select(clear=True)
        soft = zebra(fold, max_size=size)[middle, size // 2]
        assert hard[:135].max() < 60 and hard[145:].min() > 200, hard.tolist()
        assert flips(hard) == 1, f"a hard edge gave {flips(hard)} stripe changes"
        assert flips(soft) > 2, f"a soft edge gave {flips(soft)} stripe changes"

        before = zebra(flat, max_size=size)[middle, middle]
        assert before.min() > 240, "a flat plane that faces the view is one light stripe"
        cmds.polyNormalPerVertex(flat + ".vtx[0]", xyz=(0, 0.6, 0.8))
        after = zebra(flat, max_size=size)[middle, middle]
        turned = share_apart(before, after)
        assert 0.05 < turned < 0.5, f"a locked normal changed {turned:.0%} of the plane"
        assert share_apart(before[:100, -100:], after[:100, -100:]) == 0, "the far corner changed"
        return (
            f"1 change over a hard edge, {flips(soft)} over a soft one, locked normal {turned:.0%}"
        )
    finally:
        cmds.delete(fold, flat)


def check_zebra_scale() -> str:
    """World normals under an uneven scale, against the same shape with the scale frozen."""
    scaled = ball("zebra_scaled")
    frozen = ball("zebra_frozen")
    try:
        for name in (scaled, frozen):
            cmds.setAttr(name + ".scale", 1, 3, 1)
            cmds.setAttr(name + ".rotate", 0, 0, 30)
        cmds.makeIdentity(frozen, apply=True, rotate=True, scale=True)
        off = share_apart(zebra(scaled), zebra(frozen))
        assert off < 0.005, f"{off:.2%} of a scaled ball differs from the frozen one"
        return f"scale 1,3,1 is {off:.2%} off the frozen mesh"
    finally:
        cmds.delete(scaled, frozen)


def check_zebra_rows() -> str:
    made = ball("zebra_face")
    # Triangles, or Maya may cut the pushed quads of the target along the other diagonal.
    cmds.polyTriangulate(made, constructionHistory=False)
    target = cmds.duplicate(made, name="zebra_smile")[0]
    push_in(vertex_near(target, DENTED), 0.95)
    try:
        shapes = cmds.blendShape(target, made, name="zebra_shapes")[0]
        sheet = assert_read_only(
            "get_model_views",
            names=made,
            views="front",
            style="zebra",
            rows=["", f"{shapes}.{target}=1"],
            max_size=800,
        )
        assert sheet["style"] == "zebra" and sheet["wire"] is False, sheet
        assert "note" not in sheet and "parts" not in sheet, sheet
        assert cmds.getAttr(f"{shapes}.{target}") == 0
        assert cmds.ls("bmaya_views*") == [], cmds.ls("bmaya_views*")

        picture = tones(sheet["path"])
        rest, posed = picture[30:400], picture[430:800]
        changed = share_apart(rest, posed)
        assert changed > 0.001, f"the held shape changed {changed:.2%} of the row"
        alone = zebra(target, max_size=400)[30:400]
        off = np.abs(posed - alone).max()
        assert off == 0, f"the held row is {off} tones off the shape itself"
        return f"the held shape changes {changed:.2%} of its row, shaded like the target mesh"
    finally:
        cmds.delete(made, target)


def check_zebra_refusals() -> str:
    refused = {
        "section": ("--style xray --section y=1", {"section": "y=1"}),
        "compare": ("--compare OTHER --style silhouette", {"compare": "crate"}),
        "light": ("--style shaded", {"light": "soft"}),
        "joint": ("--style weights", {"joint": "root"}),
    }
    for hint, params in refused.values():
        expect_error("get_model_views", hint, names="body", style="zebra", **params)
    call("get_model_views", names="body", views="front", style="xray", section="y=1", max_size=400)
    expect_error("get_model_views", "zebra (reflection stripes", names="body", style="stripes")
    return ", ".join(refused) + " refused with a command that works"


def split_triangle(steps: int) -> tuple[Any, np.ndarray, np.ndarray]:
    """One steep triangle, near to far from a camera at the origin, cut into steps x steps
    smaller ones, with corner normals that change evenly over its surface."""
    from bmaya_bridge import softrender

    corners = np.array([(-1.0, -0.8, -2.0), (1.0, -0.9, -2.5), (0.5, 3.0, -12.0)])
    turned = np.array([(-0.5, 0.2, 1.0), (0.6, 0.9, 1.0), (0.1, -0.7, 1.0)])
    index = {}
    shares = []
    for row in range(steps + 1):
        for column in range(steps + 1 - row):
            index[row, column] = len(shares)
            shares.append((steps - row - column, column, row))
    triangles = []
    for row, column in index:
        if row + column < steps:
            triangles += [index[row, column], index[row, column + 1], index[row + 1, column]]
        if row + column < steps - 1:
            triangles += [
                index[row, column + 1],
                index[row + 1, column + 1],
                index[row + 1, column],
            ]
    weights = np.array(shares) / steps
    points = [tuple(point) for point in (weights @ corners).tolist()]
    part = softrender.Part(points, triangles, [], (0, 0, 0))
    return part, weights @ turned, np.array(triangles)


def check_zebra_perspective() -> str:
    """Normals blend along the surface and not along the picture: cutting a steep triangle into
    small ones changes nothing. Seen from behind it is the same picture, darker. Each pixel has its
    own eye direction, so a plane that faces the camera has level stripes."""
    from bmaya_bridge import softrender
    from bmaya_bridge.handlers import _zebra
    from bmaya_bridge.projection import View

    size = 300
    identity = tuple(float(value) for value in np.eye(4).ravel())
    view = View(identity, -0.6, 0.6, -0.6, 0.6, False, 0.1)

    def drawn(part: Any, normals: np.ndarray, corners: np.ndarray) -> np.ndarray:  # noqa: ANN401
        canvas = _zebra.draw([part], [normals], [corners], view, size)
        green = np.frombuffer(canvas.pixels, dtype=np.uint32) >> 8 & 255
        return green.astype(int).reshape(size, size)

    part, normals, corners = split_triangle(1)
    whole = drawn(part, normals, corners)
    cut = drawn(*split_triangle(24))
    covered = whole != softrender.BACKGROUND[1]
    off = float((np.abs(whole - cut) > 3).sum() / covered.sum())
    assert covered.sum() > 5000 and flips(whole[covered]) > 100, covered.sum()
    assert off < 0.002, f"{off:.2%} of a steep triangle changed when it was cut into small ones"

    behind = drawn(part._replace(triangles=part.triangles[::-1]), normals, corners[::-1])
    dark = np.abs(behind - whole * softrender.BACK_FACE)[covered]
    assert dark.max() <= 1, f"seen from behind it is {dark.max()} off the dark of `parts`"

    wall = softrender.Part([(-9, -9, -3), (9, -9, -3), (0, 18, -3)], [0, 1, 2], [], (0, 0, 0))
    column = drawn(wall, np.array([(0.0, 0.0, 1.0)] * 3), np.arange(3))[:, size // 2]
    first_dark = int(size / 2 - np.tan(np.radians(7.5)) / 1.2 * size)
    assert flips(column) == 8 and column[first_dark] < 60, column.tolist()
    return f"a steep triangle in 576 pieces is {off:.2%} off, dark from behind"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("zebra dent", check_zebra_dent),
    ("zebra normals", check_zebra_normals),
    ("zebra scale", check_zebra_scale),
    ("zebra rows", check_zebra_rows),
    ("zebra refusals", check_zebra_refusals),
    ("zebra perspective", check_zebra_perspective),
]
