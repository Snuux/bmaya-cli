"""What the softening is for: a bent limb that keeps its volume."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.skinning.binding import bind
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.skinning.soften import limited
from bmaya_bridge.wrapping.mesh import Mesh
from scipy.spatial.transform import Rotation

AROUND = 24
RINGS = 81


def tube() -> Mesh:
    """Radius 0.2, from x = 0 to 4, both ends closed."""
    turn = np.linspace(0, 2 * np.pi, AROUND, endpoint=False)
    ring = np.c_[np.zeros(AROUND), 0.2 * np.cos(turn), 0.2 * np.sin(turn)]
    points = [ring + [x, 0, 0] for x in np.linspace(0, 4, RINGS)]
    here = np.arange((RINGS - 1) * AROUND)
    beside = here // AROUND * AROUND + (here + 1) % AROUND
    side = [np.c_[here, beside, beside + AROUND], np.c_[here, beside + AROUND, here + AROUND]]
    first, last = RINGS * AROUND, RINGS * AROUND + 1
    one = np.arange(AROUND)
    two = (one + 1) % AROUND
    end = (RINGS - 1) * AROUND
    caps = [
        np.c_[two, one, np.full(AROUND, first)],
        np.c_[one + end, two + end, np.full(AROUND, last)],
    ]
    return Mesh.of(
        np.concatenate([*points, [[0, 0, 0], [4, 0, 0]]]), np.concatenate([*side, *caps])
    )


def volume(points: np.ndarray, triangles: np.ndarray) -> float:
    a, b, c = (points[triangles[:, k]] for k in range(3))
    return abs(float(np.einsum("ni,ni->", a, np.cross(b, c)))) / 6


def test_a_bent_elbow_keeps_its_volume() -> None:
    mesh = tube()
    elbow = np.array([2.0, 0, 0])
    joints = Skeleton(["upper", "lower"], np.array([-1, 0]), np.array([[0.2, 0, 0], elbow]))

    weights = bind(mesh, joints, 4).weights
    turned = Rotation.from_euler("z", 120, degrees=True).apply(mesh.points - elbow) + elbow
    bent = weights[:, :1] * mesh.points + weights[:, 1:] * turned
    kept = volume(bent, mesh.triangles) / volume(mesh.points, mesh.triangles)
    assert kept > 0.97


def test_a_vertex_keeps_its_strongest_joints() -> None:
    weights = limited(np.array([[0.4, 0.05, 0.3, 0.25, 0.0], [1.0, 0, 0, 0, 0]]), 3)

    assert (weights[0] > 0).tolist() == [True, False, True, True, False]
    assert weights.sum(1) == pytest.approx([1, 1])
    assert weights[1, 0] == 1


def test_no_weight_jumps_where_neighbours_keep_different_joints() -> None:
    slope = np.linspace(-0.05, 0.05, 101)
    row = np.array([[0.4, 0.3, 0.1, 0.1, 0.1]])
    weights = limited(row + slope[:, None] * [0, 0, -1, 0, 1], 4)

    assert weights[0, 4] == 0 and weights[-1, 2] == 0
    assert abs(np.diff(weights, axis=0)).max() < 0.02
