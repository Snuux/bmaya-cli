"""Folds too deep for the solver: the base is laid onto the target without them and led back in."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.corners import corners_in_folds
from bmaya_bridge.wrapping.engine import run
from bmaya_bridge.wrapping.folded import Evened
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import prepare_target

PLEATS = 14
WIDE = 20.0
LONG = 12.0


def cloth(across: int, down: int, deep: float) -> tuple[Points, np.ndarray]:
    """A bent piece of cloth, open all around, with pleats that grow from its top to its hem."""
    u, v = np.meshgrid(np.linspace(-1, 1, across + 1), np.linspace(0, 1, down + 1), indexing="ij")
    out = 10.0 + deep * v * np.cos(np.pi * PLEATS * u)
    turn = u * WIDE / 20.0
    points = np.stack([out * np.sin(turn), -LONG * v, out * np.cos(turn)], axis=-1)
    corner = (np.arange(across)[:, None] * (down + 1) + np.arange(down)).ravel()
    quads = np.stack([corner, corner + 1, corner + down + 2, corner + down + 1], axis=1)
    return points.reshape(-1, 3), quads


def folded_target(deep: float) -> Mesh:
    points, quads = cloth(560, 24, deep)
    return Mesh(points, np.concatenate([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]]))


def flat_base(across: int) -> Net:
    points, quads = cloth(across, 10, 0.0)
    return Net.of(points, np.full(len(quads), 4), quads.ravel())


@pytest.mark.parametrize(("deep", "per_pleat"), [(1.2, 8), (2.2, 12)])
def test_a_base_fine_enough_lies_in_deep_pleats(deep: float, per_pleat: int) -> None:
    base = flat_base(PLEATS * per_pleat)

    said = run(base, folded_target(deep), transform=Similarity.identity()).summary()

    assert said["folds"]["followed"] is True and "times" not in said["folds"], said
    assert said["quality"]["flipped"] == 0, said
    assert said["quality"]["distance_p95"] < 0.1 and said["quality"]["uncovered"] < 1.0, said
    assert said["ok"] and said["folds"]["stretched"] > 0, "stretched in folds is no problem"


def test_the_corners_of_a_base_go_to_the_ends_of_a_hem_in_folds() -> None:
    """Where a hem in folds ends, a ridge beside the corner turns as sharply as the corner."""
    target, base = folded_target(2.2), flat_base(PLEATS * 12)
    corners = [0, 24, len(target.points) - 25, len(target.points) - 1]
    rims = Evened(target, 5.0).border

    assert sorted(corners_in_folds(target, rims, 5.0)) == corners
    points = run(base, target, transform=Similarity.identity()).points
    mine = [0, 10, len(points) - 11, len(points) - 1]
    assert np.abs(points[mine] - target.points[corners]).max() < 0.02


def test_a_coarse_base_is_told_how_much_to_cut_and_not_led() -> None:
    said = run(flat_base(PLEATS * 2), folded_target(1.2), transform=Similarity.identity()).summary()

    assert "followed" not in said["folds"] and 2 <= said["folds"]["times"] <= 4, said


def test_evened_the_pleats_are_gone_and_every_spot_finds_its_way_back() -> None:
    target = prepare_target(folded_target(1.2))
    evened = Evened(target, 5.0)
    flat = evened.surface.mesh
    hem = target.points[:, 1] < -0.9 * LONG

    radius = np.hypot(flat.points[:, 0], flat.points[:, 2])
    middle = hem & (np.abs(target.points[:, 0]) < 7.0)
    assert np.ptp(radius[middle]) < 0.3, "folds are left"
    wide = np.ptp(flat.points[:, 0]) / (2 * 10.0 * np.sin(1.0))
    assert len(evened.corners) == 4 and 0.9 < wide < 1.15, "the open sides drew in"
    there = evened._at(target.points, flat.points[hem], flat, _triangle_of(flat)[hem])
    assert np.abs(there - target.points[hem]).max() < 1e-9


def _triangle_of(mesh: Mesh) -> np.ndarray:
    out = np.empty(len(mesh.points), dtype=np.int64)
    out[mesh.triangles.ravel()] = np.repeat(np.arange(len(mesh.triangles)), 3)
    return out
