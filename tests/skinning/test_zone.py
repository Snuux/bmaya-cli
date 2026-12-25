from __future__ import annotations

import numpy as np
from bmaya_bridge.skinning.zone import across, bone_gaps, grown, touching
from bmaya_bridge.wrapping.mesh import Mesh, edges

WIDE = 11


def sheet(height: float = 0.0) -> Mesh:
    """A square of unit cells round x = 0."""
    side = np.arange(WIDE) - WIDE // 2
    points = np.array([[x, height, z] for z in side for x in side], float)
    here = np.array([z * WIDE + x for z in range(WIDE - 1) for x in range(WIDE - 1)])
    halves = [
        np.c_[here, here + 1, here + WIDE + 1],
        np.c_[here, here + WIDE + 1, here + WIDE],
    ]
    return Mesh.of(points, np.concatenate(halves))


def two_sheets() -> Mesh:
    """Two that nearly touch, like an arm at rest beside the body."""
    low, high = sheet(), sheet(0.1)
    corners = np.concatenate([low.triangles, high.triangles + len(low.points)])
    return Mesh.of(np.concatenate([low.points, high.points]), corners)


def test_a_zone_grows_along_the_surface_and_not_across_a_gap() -> None:
    mesh = two_sheets()
    count = len(mesh.points) // 2
    middle = np.arange(len(mesh.points)) == count // 2
    found = grown(mesh, middle, 2.0)
    assert not found[count:].any()
    assert found[np.linalg.norm(mesh.points, axis=1) <= 1.0][:1].all()
    assert np.abs(mesh.points[found]).max() == 2.0


def test_a_zone_does_not_shrink_when_it_grows_by_nothing() -> None:
    mesh = sheet()
    zone = mesh.points[:, 0] > 3.0
    assert (grown(mesh, zone, 0.0) == zone).all()


def test_the_other_side_is_where_the_mirror_image_falls() -> None:
    mesh = sheet()
    zone = mesh.points[:, 0] > 2.0
    assert (across(mesh, zone, 0, 0.0) == (mesh.points[:, 0] < -2.0)).all()
    assert not across(mesh, zone, 0, 40.0).any()


def test_zones_touch_when_an_edge_joins_them() -> None:
    mesh = sheet()
    a, b = edges(mesh).T
    left, right = mesh.points[:, 0] < 0.0, mesh.points[:, 0] > 0.0
    assert not touching(left, right, a, b)
    assert touching(left, mesh.points[:, 0] >= 0.0, a, b)
    assert touching(left, left, a, b)


def test_a_bone_reaches_to_the_joints_under_it_and_past_the_last() -> None:
    at = np.array([[0.0, 0.0, 0.0], [0.0, 10.0, 0.0]])
    points = np.array([[1.0, 5.0, 0.0], [1.0, 14.0, 0.0], [0.0, 17.0, 0.0]])
    gaps = bone_gaps(points, at, [-1, 0], [0, 1])
    assert np.allclose(gaps[:, 0], [1.0, np.hypot(1.0, 4.0), 7.0])
    assert np.allclose(gaps[:, 1], [np.hypot(1.0, 5.0), 1.0, 2.0])
