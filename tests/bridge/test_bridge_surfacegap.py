from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge import nearest, surfacegap
from bmaya_bridge.surfacegap import Mesh


def sheet(count: int, size: float = 100.0) -> Mesh:
    """A flat square that faces up, `count` faces a side."""
    line = np.linspace(-size / 2.0, size / 2.0, count + 1)
    x, z = np.meshgrid(line, line, indexing="ij")
    points = np.stack([x.ravel(), np.zeros(x.size), z.ravel()], axis=1)
    first = (np.arange(count)[:, None] * (count + 1) + np.arange(count)).ravel()
    right, below = first + count + 1, first + 1
    triangles = np.concatenate(
        [np.stack([first, below, right], axis=1), np.stack([below, right + 1, right], axis=1)]
    )
    return Mesh(points, triangles)


def raised(mesh: Mesh, at: tuple[float, float], height: float, radius: float) -> Mesh:
    points = mesh.points.copy()
    away = np.hypot(points[:, 0] - at[0], points[:, 2] - at[1])
    points[:, 1] += height * np.clip(1.0 - away / radius, 0.0, 1.0)
    return mesh._replace(points=points)


def test_closest_is_the_closest_of_all_triangles() -> None:
    random = np.random.default_rng(3)
    points = random.normal(size=(300, 3))
    triangles = random.integers(0, 300, (500, 3))
    asked = random.normal(size=(400, 3)) * 1.6
    found = nearest.Surface(points, triangles).closest(asked)

    each = np.repeat(asked, len(triangles), axis=0)
    spots, _ = nearest.on_triangles(each, np.tile(points[triangles], (len(asked), 1, 1)))
    every = np.linalg.norm(spots - each, axis=1).reshape(len(asked), -1)
    assert np.abs(found.distances - every.min(axis=1)).max() < 1e-12
    corners = points[triangles[found.triangles]]
    assert np.allclose(np.einsum("nk,nkx->nx", found.shares, corners), found.points)


def test_what_hides_a_spot() -> None:
    ground = sheet(10)
    roof = Mesh(sheet(4, 20.0).points + (0.0, 10.0, 0.0), sheet(4).triangles + len(ground.points))
    both = Mesh(
        np.concatenate([ground.points, roof.points]),
        np.concatenate([ground.triangles, roof.triangles]),
    )
    spots = np.array([(0.0, 0.0, 0.0), (30.0, 0.0, 30.0)])
    up = np.array((0.0, 1.0, 0.0))
    assert surfacegap.seen_from(up, both, spots) == 0.5
    assert surfacegap.seen_from(up, ground, spots) == 1.0
    assert surfacegap.seen_from(-up, both, spots) == 1.0
    assert surfacegap.seen_from(-up, both, spots + (0.0, 5.0, 0.0)) == 0.0


@pytest.mark.parametrize("size", [1, 2, 5])
def test_grid_covers_the_triangle_once(size: int) -> None:
    mesh = Mesh(np.array([(0.0, 0, 0), (4, 0, 0), (0, 0, 3)]), np.array([(0, 1, 2)]))
    fine = surfacegap.refined(mesh, 5.0 / size + 1e-9)
    corners = fine.points[fine.triangles]
    across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    assert len(fine.triangles) == size * size
    assert np.allclose(across, across[0])
    assert np.allclose(np.linalg.norm(across, axis=1).sum(), 12.0)


def test_small_place_is_named_on_a_mesh_that_fits() -> None:
    dense = raised(raised(sheet(150), (20.0, 10.0), 3.0, 4.0), (-30.0, -30.0), -1.5, 4.0)
    coarse = sheet(5)
    gap = surfacegap.between(coarse, dense)
    middle, _, largest = surfacegap.usual(gap.there.distances)
    assert middle == 0.0
    assert largest < 3.0

    side, place = surfacegap.worst_places(gap, 0.01, 5)[0]
    assert side is gap.back
    assert place.value == pytest.approx(3.0, abs=0.2)
    assert np.allclose(side.spots[place.sample][[0, 2]], (20.0, 10.0), atol=0.6)
    assert side.lean[place.sample] > 0.5
    found = surfacegap.worst_places(gap, 0.01, 5)
    assert len(found) == 2, found
    assert found[1][0].lean[found[1][1].sample] < -0.5
    assert gap.paint.max() == pytest.approx(place.value)


def test_middle_of_a_big_face_is_looked_at() -> None:
    """A coarse mesh whose vertices all lie on the other one, off it between them."""
    angles = np.linspace(0.0, np.pi, 5)
    ring = np.stack([np.cos(angles), np.sin(angles)], axis=1) * 50.0
    points = np.concatenate([np.insert(ring, 2, -40.0, axis=1), np.insert(ring, 2, 40.0, axis=1)])
    quads = [(i, i + 1, i + 6, i + 5) for i in range(4)]
    coarse = Mesh(points, np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]))
    fine = surfacegap.refined(coarse, 2.0)
    onto = fine.points.copy()
    onto[:, :2] *= 50.0 / np.linalg.norm(onto[:, :2], axis=1, keepdims=True)
    gap = surfacegap.between(coarse, Mesh(onto, fine.triangles))
    sag = 50.0 * (1.0 - np.cos(np.pi / 8.0))
    assert gap.there.distances[: len(points)].max() < 1e-9
    assert gap.there.distances.max() == pytest.approx(sag, rel=0.02)


def test_one_wide_place_is_one_place() -> None:
    """Noise on a broad hill makes many small peaks, not many places."""
    mesh = sheet(80)
    away = np.hypot(mesh.points[:, 0], mesh.points[:, 2])
    noise = np.random.default_rng(1).uniform(0.9, 1.1, len(away))
    values = np.clip(1.0 - away / 45.0, 0.0, 1.0) * noise
    found = surfacegap.places(mesh.points, values, 0.01, 141.0, 5)
    assert len(found) == 1, found
    assert found[0].span > 40.0


def test_two_hills_with_a_valley_are_two_places() -> None:
    mesh = sheet(80)
    x, z = mesh.points[:, 0], mesh.points[:, 2]
    hills = [np.clip(1.0 - np.hypot(x - at, z) / 25.0, 0.0, 1.0) for at in (-20.0, 20.0)]
    values = np.maximum(hills[0], 0.6 * hills[1])
    found = surfacegap.places(mesh.points, values, 0.01, 141.0, 5)
    assert [round(each.value, 1) for each in found] == [1.0, 0.6]
