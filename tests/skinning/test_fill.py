from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.skinning.fill import CRUMB, Filled, fill, steps, tidied
from bmaya_bridge.wrapping.mesh import Mesh, edges

ROUND = 12
RINGS = 41
RADIUS = 2.0


def tube(rings: int = RINGS, at: float = 0.0) -> Mesh:
    """An open tube along z with a ring every unit."""
    angles = np.linspace(0.0, 2.0 * np.pi, ROUND, endpoint=False)
    ring = RADIUS * np.c_[np.cos(angles), np.sin(angles)]
    points = np.c_[np.tile(ring, (rings, 1)), np.repeat(np.arange(rings) + at, ROUND)]
    here = np.arange((rings - 1) * ROUND)
    side = here - here % ROUND + (here + 1) % ROUND
    halves = [np.c_[here, side, side + ROUND], np.c_[here, side + ROUND, here + ROUND]]
    return Mesh.of(points, np.concatenate(halves))


def joined(one: Mesh, two: Mesh) -> Mesh:
    corners = np.concatenate([one.triangles, two.triangles + len(one.points)])
    return Mesh.of(np.concatenate([one.points, two.points]), corners)


def ramp(mesh: Mesh, columns: int = 2) -> np.ndarray:
    """The weight passes evenly from the first joint to the second along the tube."""
    passed = mesh.points[:, 2] / (RINGS - 1)
    weights = np.zeros((len(mesh.points), columns))
    weights[:, 0], weights[:, 1] = 1.0 - passed, passed
    return weights


def wiped(mesh: Mesh, columns: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """The ramp with its middle given to the last joint, and the mask of that middle."""
    free = np.abs(mesh.points[:, 2] - 20.0) < 6.0
    weights = ramp(mesh, columns)
    weights[free] = np.eye(columns)[-1]
    return weights, free


def refilled(mesh: Mesh, weights: np.ndarray, free: np.ndarray, bones: list[int]) -> Filled:
    gaps = np.ones((len(mesh.points), len(bones)))
    return fill(mesh, weights, free, np.array(bones), gaps)


def test_the_weights_go_on_with_the_slope_they_come_in_with() -> None:
    mesh = tube()
    share = (mesh.points[:, 2] / (RINGS - 1)) ** 2
    curve = np.c_[1.0 - share, share]
    free = np.abs(mesh.points[:, 2] - 20.0) < 10.0
    weights = np.where(free[:, None], [0.0, 1.0], curve)
    found = refilled(mesh, weights, free, [0, 1])
    straight = 0.0625
    assert np.abs(found.weights - curve).max() < 0.1 * straight
    assert not len(found.by_distance) and not len(found.loose)


def test_no_other_joint_gets_weight_and_nothing_outside_changes() -> None:
    mesh = tube()
    weights, free = wiped(mesh, columns=3)
    weights[~free, 2] = 0.2
    weights[~free, :2] *= 0.8
    found = refilled(mesh, weights, free, [0, 1]).weights
    assert (found[free, 2] == 0.0).all()
    assert (found[~free] == weights[~free]).all()
    assert np.abs(found[free].sum(axis=1) - 1.0).max() < 1e-12


def test_a_seam_does_not_open() -> None:
    whole = tube()
    twin = whole.points[::ROUND]
    corners = whole.triangles.copy()
    past_seam = (corners % ROUND == ROUND - 1).any(axis=1)[:, None] & (corners % ROUND == 0)
    corners[past_seam] = len(whole.points) + corners[past_seam] // ROUND
    mesh = Mesh.of(np.concatenate([whole.points, twin]), corners)
    weights, free = wiped(mesh)
    found = refilled(mesh, weights, free, [0, 1]).weights
    assert np.abs(found[len(whole.points) :] - found[: len(whole.points) : ROUND]).max() < 1e-12


def test_a_joint_nobody_holds_nearby_comes_in_by_distance() -> None:
    mesh = tube()
    weights, free = wiped(mesh, columns=4)
    along = mesh.points[:, 2]
    gaps = np.ones((len(mesh.points), 4))
    gaps[:, 2] = np.hypot(along - 20.0, 1.0)
    gaps[:, 3] = 500.0
    found = fill(mesh, weights, free, np.arange(4), gaps)
    assert found.by_distance.tolist() == [2, 3]
    share = found.weights[:, 2]
    assert share[along == 20.0].min() > 0.5 > 0.2 > share[along == 25.0].max()
    assert found.weights[free, 3].max() < CRUMB


def test_a_piece_with_no_skin_round_it_goes_with_the_nearest() -> None:
    button = tube(rings=2, at=30.0)
    button = Mesh.of(button.points * [0.1, 0.1, 1.0] + [RADIUS + 0.5, 0.0, 0.0], button.triangles)
    body = tube()
    mesh = joined(body, button)
    weights = ramp(mesh)
    free = np.arange(len(mesh.points)) >= len(body.points)
    weights[free] = [1.0, 0.0]
    found = refilled(mesh, weights, free, [0, 1])
    assert found.loose.tolist() == np.flatnonzero(free).tolist()
    assert np.abs(found.weights - ramp(mesh)).max() < 0.03


def test_a_whole_mesh_with_no_known_skin_is_split_by_distance() -> None:
    mesh = tube()
    along = mesh.points[:, 2]
    gaps = np.c_[along + 1.0, RINGS - along]
    free = np.ones(len(along), bool)
    found = fill(mesh, np.zeros((len(along), 2)), free, np.arange(2), gaps).weights
    assert found[along == 0.0, 0].min() > 0.9 and found[along == RINGS - 1.0, 1].min() > 0.9
    assert np.abs(found[along == 20.0] - 0.5).max() < 0.05


@pytest.mark.parametrize("most", [1, 2, 4])
def test_the_biggest_weights_are_kept_and_add_up_to_one(most: int) -> None:
    rows = np.array([[0.4, 0.3, 0.2, 0.1], [0.25, 0.25, 0.25, 0.25], [0.9995, 0.0005, 0.0, 0.0]])
    kept = tidied(rows, most)
    assert ((kept > 0.0).sum(axis=1) <= most).all()
    assert np.abs(kept.sum(axis=1) - 1.0).max() < 1e-12
    assert (kept[0].argmax(), kept[2].tolist()) == (0, [1.0, 0.0, 0.0, 0.0])


def test_a_step_is_the_weight_that_changes_hands() -> None:
    rows = np.array([[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]])
    assert steps(rows, np.array([0, 0]), np.array([1, 2])).tolist() == [1.0, 0.5]


def test_the_border_of_a_filled_zone_has_no_step() -> None:
    mesh = tube()
    weights, free = wiped(mesh)
    a, b = edges(mesh).T
    crossing = free[a] != free[b]
    was = steps(weights, a, b)[crossing].max()
    now = steps(refilled(mesh, weights, free, [0, 1]).weights, a, b)[crossing].max()
    assert was > 0.3 and now < 0.04
