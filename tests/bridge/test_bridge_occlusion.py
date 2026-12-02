import math

import pytest
from bmaya_bridge import occlusion


def test_the_hemisphere_is_unit_rays_above_the_surface_leaning_to_the_normal() -> None:
    rays = occlusion.hemisphere(64)
    assert len(rays) == 64
    assert all(math.isclose(math.hypot(*ray), 1.0) and ray[2] > 0 for ray in rays)
    assert sum(ray[2] for ray in rays) / 64 == pytest.approx(2 / 3, abs=0.02)
    assert abs(sum(ray[0] for ray in rays)) < 1 and abs(sum(ray[1] for ray in rays)) < 1


def test_turned_rays_lean_toward_the_given_normal() -> None:
    for normal in ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.6, 0.8)):
        for ray in occlusion.turned(occlusion.hemisphere(16), normal):
            assert math.isclose(math.hypot(*ray), 1.0)
            assert sum(a * b for a, b in zip(ray, normal, strict=True)) > 0


def test_a_hard_edge_splits_a_vertex_and_a_smooth_one_does_not() -> None:
    up = (0.0, 1.0, 0.0)
    side = (1.0, 0.0, 0.0)
    found = occlusion.samples([0, 1, 0, 2, 0], [up, up, side, side, (0.0, 1.00001, 0.0)])
    assert found.vertex == [0, 1, 0, 2]
    assert found.normal == [up, up, side, side]
    assert found.of_corner == [0, 1, 2, 3, 0]


def test_rays_start_off_both_faces_of_an_inner_corner() -> None:
    start = occlusion.origin((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.7071, 0.7071, 0.0), 0.01)
    assert start[0] > 0 and start[1] > 0 and math.hypot(*start) == pytest.approx(0.01)
    flat = occlusion.origin((1.0, 2.0, 3.0), (0.0, 0.0, 1.0), (0.0, 0.0, -1.0), 0.5)
    assert flat == (1.0, 2.0, 3.5)


def test_longest_edge_includes_the_closing_edge() -> None:
    points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 3.0, 0.0)]
    assert occlusion.longest_edge(points, [[0, 1, 2]]) == pytest.approx(math.hypot(1, 3))
    assert occlusion.longest_edge(points, []) == 0.0
