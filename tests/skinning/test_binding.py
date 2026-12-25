"""Weights on a whole body: what an arm at the side and a neighbouring leg must not pull."""

from __future__ import annotations

from functools import cache

import numpy as np
import pytest
from bmaya_bridge.skinning.binding import Bound, bind
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.wrapping.mesh import Mesh
from numpy.typing import NDArray

from skinning.figure import CLOSE, CROSSING, figure, parts, skeleton

ARM = ("arm", "forearm", "hand", "front", "middle", "back", "thumb")
LEG = ("thigh", "shin", "foot", "toes")


@cache
def bound_figure(degrees: float) -> Bound:
    return bind(figure(degrees)[0], skeleton(degrees), 4)


def pulled(
    bound: Bound, bones: Skeleton, part: NDArray[np.bool_], stems: tuple[str, ...], side: str
) -> float:
    """The most that joints of a limb hold of any vertex of a part."""
    columns = [bones.names.index(f"{stem}_{side}") for stem in stems]
    return float(bound.weights[part][:, columns].sum(1).max())


@pytest.mark.parametrize("degrees", [CLOSE, CROSSING], ids=["close", "crossing"])
def test_an_arm_at_the_side_and_a_leg_hold_only_their_own_flesh(degrees: float) -> None:
    bones = skeleton(degrees)
    bound = bound_figure(degrees)
    own = parts()

    assert not bound.holding.outside and not bound.holding.helpers
    np.testing.assert_allclose(bound.weights.sum(1), 1, atol=1e-9)
    assert bound.weights.min() >= 0
    assert (bound.weights > 0).sum(1).max() <= 4
    for side, other in (("l", "r"), ("r", "l")):
        assert pulled(bound, bones, own["trunk"], ARM, side) < 0.05
        assert pulled(bound, bones, own[f"leg_{side}"], ARM, side) < 0.01
        assert pulled(bound, bones, own[f"arm_{side}"], LEG, side) < 0.01
        assert pulled(bound, bones, own[f"leg_{other}"], LEG, side) < 0.05


def test_an_inside_out_mesh_is_bound_like_the_right_way_out() -> None:
    whole = figure(CLOSE)[0]
    mirrored = Mesh(whole.points, whole.triangles[:, ::-1])

    found = bind(mirrored, skeleton(CLOSE), 4)

    np.testing.assert_allclose(found.weights, bound_figure(CLOSE).weights, atol=1e-6)


def test_a_body_in_open_pieces_is_bound_like_a_whole_one() -> None:
    bones = skeleton(CLOSE)
    whole = figure(CLOSE)[0]
    reference = bound_figure(CLOSE).weights

    # cut at the waist and the neck without welding, with a hole in the belly
    x, y, z = whole.points[whole.triangles].mean(1).T
    hole = (abs(x) < 0.06) & (y > 1.05) & (y < 1.2) & (z > 0)
    band = np.digitize(y, [1.0, 1.5])
    points, triangles, source = [], [], []
    for number in range(3):
        faces = whole.triangles[(band == number) & ~hole]
        used, again = np.unique(faces, return_inverse=True)
        triangles.append(again.reshape(-1, 3) + sum(map(len, source)))
        points.append(whole.points[used])
        source.append(used)
    cut = Mesh.of(np.concatenate(points), np.concatenate(triangles))
    origin = np.concatenate(source)

    found = bind(cut, bones, 4).weights
    assert hole.sum() > 20
    x, y, z = cut.points.T
    away = ~((abs(x) < 0.12) & (y > 0.99) & (y < 1.26) & (z > 0))
    assert abs(found - reference[origin])[away].max() < 0.05
    seam = np.flatnonzero(np.bincount(origin) > 1)
    for vertex in seam[:20]:
        twins = found[origin == vertex]
        np.testing.assert_allclose(twins, twins[:1].repeat(len(twins), 0), atol=1e-12)
