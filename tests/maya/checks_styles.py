from __future__ import annotations

from collections.abc import Callable

import numpy as np
from harness import assert_read_only, expect_error, pixels_of
from maya import cmds

PAPER = 30


def drawn(name: str, style: str, **params: object) -> np.ndarray:
    """One view of a model that fills the middle of the picture, without the size lines."""
    options: dict[str, object] = {"views": "front", "max_size": 650, **params}
    result = assert_read_only("get_model_views", names=name, style=style, **options)
    assert result["style"] == style, result
    picture = pixels_of(result["path"]).astype(int)
    return picture[100:500, 100:500]


def on_paper(picture: np.ndarray) -> np.ndarray:
    return (np.abs(picture - (240, 242, 245)).max(axis=2)) < PAPER


def cube(name: str) -> str:
    return cmds.polyCube(name=name, w=10, h=10, d=10, constructionHistory=False)[0]


def check_wire() -> str:
    box = cube("wire_box")
    behind = cmds.polyPlane(name="wire_behind", w=8, h=8, sx=8, sy=8, axis=(0, 0, 1), ch=False)[0]
    cmds.move(0, 0, -20, behind)
    dense = cmds.polyPlane(name="wire_dense", w=10, h=10, sx=400, sy=400, axis=(0, 0, 1))[0]
    try:
        alone = drawn(box, "wire")
        assert on_paper(alone).mean() > 0.99, "a face of the box has a fill"
        both = drawn(f"{box},{behind}", "wire")
        assert on_paper(both).mean() > 0.99, "edges behind the box show through it"
        assert on_paper(drawn(behind, "wire")).mean() < 0.97, "the edges of the plane are missing"
        expect_error("get_model_views", "--style clay", names=box, style="wire", no_wire=True)
        expect_error("get_model_views", "--fit", names=dense, style="wire")
    finally:
        cmds.delete(box, behind, dense)
    return "edges alone, those behind a surface hidden; --no-wire and a dense mesh refused"


def check_clay() -> str:
    box = cube("clay_box")
    ball = cmds.polySphere(name="clay_ball", r=5, constructionHistory=False)[0]
    turned = cube("clay_turned")
    cmds.polyNormal(turned, normalMode=0, constructionHistory=False)
    cmds.select(clear=True)
    try:
        flat = drawn(box, "clay")
        middle = flat[200, 200]
        assert np.ptp(middle) < 12 and 150 < middle.mean() < 225, middle
        assert np.abs(flat[150:250, 150:250] - middle).max() < 6, "a flat face is not even"

        corner = drawn(box, "clay", views="persp")
        tones = np.unique(corner[~on_paper(corner)].mean(axis=1) // 10)
        assert len(tones) >= 3, f"the three sides of a box look alike: {tones}"

        round_one = drawn(ball, "clay")
        lit, dark = round_one[120, 120].mean(), round_one[300, 300].mean()
        assert lit > dark + 40, f"no light from the upper left: {lit} against {dark}"
        steps = np.abs(np.diff(round_one[120:280, 200].mean(axis=1)))
        assert steps.max() < 8, "a smooth sphere is drawn faceted"

        assert drawn(turned, "clay")[200, 200].mean() < 0.6 * middle.mean(), "inside out is lit"
        expect_error("get_model_views", "--section x", names=box, style="clay", section="x")
    finally:
        cmds.delete(box, ball, turned)
    return "one even grey, light from the upper left, smooth as shaded in a game, inside out dark"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("views wire", check_wire),
    ("views clay", check_clay),
]
