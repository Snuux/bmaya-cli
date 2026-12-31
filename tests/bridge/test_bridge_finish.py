"""The finish of a tile: a dent is as dark as it is deep against what the tile shows."""

from __future__ import annotations

import importlib.util
from array import array
from pathlib import Path
from types import ModuleType

import bmaya_bridge
import numpy as np
import pytest
from bmaya_bridge import softrender
from bmaya_bridge.projection import View

SIZE = 400
WIDE = 10.0
AWAY = 1000.0
DENT = 0.15


def finish_module() -> ModuleType:
    """Loaded by its path: the package of the handlers needs Maya, this module does not."""
    path = Path(bmaya_bridge.__file__).parent / "handlers" / "_finish.py"
    spec = importlib.util.spec_from_file_location("finish_alone", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FINISH = finish_module()


def grey(behind: float | None, ortho: bool) -> np.ndarray:
    """A white slab with a shallow dent down its middle, finished; `behind` is how far off a
    second slab stands, beside the first in the picture. The tile is WIDE at the dent."""
    across = np.abs(np.arange(SIZE // 2) - SIZE // 4) / 40
    away = np.full((SIZE, SIZE), np.inf)
    away[50:350, 20:220] = AWAY + DENT * np.clip(1.0 - across, 0.0, 1.0)
    if behind is not None:
        away[50:350, 300:380] = AWAY + behind

    reach = WIDE / 2 if ortho else WIDE / 2 / AWAY
    identity = tuple(float(value) for value in np.eye(4).ravel())
    view = View(identity, -reach, reach, -reach, reach, ortho, 0.1)
    canvas = softrender.Canvas(SIZE, SIZE)
    nearness = -away if ortho else 1.0 / away
    canvas.depth = array("d", np.where(np.isfinite(away), nearness, softrender.NOWHERE).ravel())
    pixels = np.frombuffer(canvas.pixels, dtype=np.uint32).reshape(SIZE, SIZE)
    pixels[np.isfinite(away)] = softrender.pack((255, 255, 255))
    FINISH.finish(canvas, view, 2)
    return (pixels >> 8 & 255).astype(int)[60:340, 30:210]


@pytest.mark.parametrize("ortho", [True, False])
def test_what_stands_behind_does_not_darken_a_dent(ortho: bool) -> None:
    alone = grey(None, ortho)
    assert np.abs(alone - grey(3.0, ortho)).max() <= 1
    assert np.abs(alone - grey(300.0, ortho)).max() <= 1
    assert alone[140, 90] < 235, "the dent is not drawn"
    assert alone[140, 20] == 255, "the flat beside the dent is not white"
