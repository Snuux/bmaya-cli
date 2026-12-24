from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping import engine
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.cutting import CutError, border_loops, cut_out, euler, split_fans
from bmaya_bridge.wrapping.even import lay_changed
from bmaya_bridge.wrapping.mesh import Mesh, Points, face_normals, mirror_twins
from bmaya_bridge.wrapping.parts import ChartError, moving, skins
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.solver import Marks, Masks
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import EDGE, ball, bulged

SIZE = 1.2
"""A bulge bigger than the ball it grows from: 5 times the skin that was there."""


@pytest.fixture(scope="module")
def base() -> Mesh:
    return ball(16)


@pytest.fixture(scope="module")
def fine() -> Mesh:
    return ball(41)


@pytest.fixture(scope="module")
def target(fine: Mesh) -> Surface:
    return Surface(fine.moved(bulged(fine.points, SIZE)))


def test_a_big_bulge_is_covered_with_no_face_inside_out(base: Mesh, target: Surface) -> None:
    laid = lay_changed(base, target)
    numbers = measure(base, laid.points, target, None, laid.moved).metrics

    assert laid.growth > 4
    assert numbers["uncovered"] < 2 and numbers["flipped"] == 0, numbers
    assert numbers["distance_max"] < 0.3, numbers


def test_rings_around_the_top_stay_rings(base: Mesh, target: Surface) -> None:
    laid = lay_changed(base, target)
    spokes = laid.moved & (np.linalg.norm(base.points[:, :2], axis=1) > 0.05)
    rest, now = base.points[spokes, :2], laid.points[spokes, :2]
    rest_turn, turn = np.arctan2(rest[:, 1], rest[:, 0]), np.arctan2(now[:, 1], now[:, 0])
    twist = np.degrees(np.abs((turn - rest_turn + np.pi) % (2 * np.pi) - np.pi))

    tip = laid.points[np.argmax(base.points[:, 2])]
    assert np.linalg.norm(tip[:2]) < 0.02 and twist.max() < 15

    foot = np.arccos(np.clip(base.points[laid.moved, 2], -1, 1))
    height = laid.points[laid.moved, 2]
    for start in np.arange(0.2, EDGE, 0.1):
        ring = (foot >= start) & (foot < start + 0.03)
        assert np.ptp(height[ring]) < 0.45, "a ring of the ball runs up and down on the bulge"


def test_everything_outside_the_part_stays_exactly(base: Mesh, target: Surface) -> None:
    laid = lay_changed(base, target)
    assert np.array_equal(laid.points[~laid.moved], base.points[~laid.moved])


def test_a_symmetric_base_gives_a_symmetric_result(base: Mesh, target: Surface) -> None:
    twins, _ = mirror_twins(base)
    laid = lay_changed(base, target, masks=Masks(mirror=twins)).points
    assert np.allclose(laid[twins] * [-1, 1, 1], laid, atol=1e-12)


def test_a_point_lands_and_brings_the_skin_around_it(base: Mesh, target: Surface) -> None:
    top = int(np.argmax(base.points[:, 2]))
    goal = target.closest(np.array([[0.5, 0.2, 2.6]])).points
    laid = lay_changed(base, target, Marks.at_vertices([top], goal))
    numbers = measure(base, laid.points, target, None, laid.moved).metrics

    assert np.allclose(laid.points[top], goal[0], atol=1e-6)
    assert numbers["flipped"] == 0 and numbers["uncovered"] < 3, numbers


def test_a_border_off_the_target_blends_over_the_feather(base: Mesh, target: Surface) -> None:
    raised = Surface(target.mesh.moved(target.mesh.points * 1.01))
    keep = base.points[:, 2] < np.cos(EDGE + 0.1)
    laid = lay_changed(base, raised, masks=Masks(keep=keep, feather=0.1))
    off = raised.closest(laid.points).distances
    deep = base.points[:, 2] > np.cos(EDGE - 0.4)

    assert np.array_equal(laid.points[keep], base.points[keep])
    assert off[deep].max() < 1e-6 and 1e-3 < off[laid.moved].max() < 0.011


def test_the_method_is_chosen_by_how_much_the_part_grows(fine: Mesh) -> None:
    coarse = ball(8)
    up = np.clip((fine.points[:, 2:] - np.cos(EDGE)) / (1 - np.cos(EDGE)), 0, 1)
    slight, big = fine.points * (1 + 0.1 * up), bulged(fine.points, SIZE)

    def layout(points: Points, **options: object) -> dict[str, object]:
        place = Similarity.identity()
        done = engine.run(coarse, fine.moved(points), transform=place, preset="fast", **options)
        return done.extra["layout"]

    assert layout(big, morph=True)["method"] == "even"
    assert layout(big) == {"method": "nearest"}
    assert layout(big, morph=True, layout="nearest") == {"method": "nearest"}
    kept = layout(slight, morph=True)
    assert kept["method"] == "nearest" and "grows only" in kept["not_even"], kept
    assert layout(slight, layout="even")["method"] == "even"


def test_a_target_that_is_a_little_off_everywhere_does_not_join_the_part(
    base: Mesh, fine: Mesh
) -> None:
    below = np.clip((np.cos(EDGE + 0.1) - fine.points[:, 2:]) / 0.1, 0, 1)
    waves = np.sin(9 * fine.points).sum(axis=1, keepdims=True) / 3
    rough = Surface(fine.moved(bulged(fine.points, SIZE) + fine.points * (0.015 * below * waves)))
    laid = lay_changed(base, rough)
    numbers = measure(base, laid.points, rough, None, laid.moved).metrics

    assert laid.parts == 1 and laid.growth > 3
    assert numbers["uncovered"] < 2 and numbers["flipped"] == 0, numbers
    far = base.points[:, 2] < -0.6
    slid = np.linalg.norm(laid.points - base.points, axis=1)[far].max()
    assert 0 < slid < 0.02, "far from the part the skin only settles on the target"


def test_a_part_around_most_of_the_body_keeps_its_border(base: Mesh, fine: Mesh) -> None:
    laid = lay_changed(base, Surface(fine.moved(bulged(fine.points, SIZE, 2.4))))
    assert laid.parts == 1 and not laid.moved.all()


def test_twin_sides_do_not_close_a_part_into_a_ring(base: Mesh) -> None:
    around = np.degrees(np.arctan2(base.points[:, 1], base.points[:, 0])) % 360
    changed = (np.abs(base.points[:, 2]) < 0.2) & ((around < 240) | (around > 285))
    twins, _ = mirror_twins(base)
    movable = moving(base, changed, np.ones(len(changed), dtype=bool), twins)

    (triangles, _), *rest = skins(base, movable)
    assert not rest and len(border_loops(triangles)) == 1


def test_a_part_that_hardly_grows_goes_to_the_closest_points(base: Mesh, fine: Mesh) -> None:
    down = np.clip((-fine.points[:, 2:] - np.cos(EDGE)) / (1 - np.cos(EDGE)), 0, 1)
    target = fine.moved(bulged(fine.points, SIZE) * (1 + 0.1 * down))
    done = engine.run(base, target, transform=Similarity.identity(), preset="fast", morph=True)
    bottom = base.points[:, 2] < -0.9

    assert done.extra["layout"]["method"] == "even" and done.extra["layout"]["parts"] == 1
    assert "grows only" in done.extra["layout"]["not_even"]
    assert Surface(target).closest(done.points[bottom]).distances.max() < 0.01


def test_a_single_held_vertex_inside_the_part_stays(base: Mesh, target: Surface) -> None:
    keep = base.points[:, 2] < np.cos(EDGE + 0.2)
    lone = int(np.argmin(np.abs(np.arccos(np.clip(base.points[:, 2], -1, 1)) - EDGE - 0.02)))
    keep[lone] = True
    laid = lay_changed(base, target, masks=Masks(keep=keep))
    numbers = measure(base, laid.points, target, None, laid.moved).metrics

    assert np.array_equal(laid.points[lone], base.points[lone])
    assert numbers["flipped"] <= 4 and numbers["uncovered"] < 2, numbers


def test_free_vertices_in_the_part_are_refused(base: Mesh, target: Surface) -> None:
    with pytest.raises(ChartError, match="free vertices"):
        lay_changed(base, target, masks=Masks(free=base.points[:, 2] > 0.95))


@pytest.mark.parametrize(
    ("words", "still"),
    [
        ("2 edges", lambda p: (p[:, 2] < 0.3) | (p[:, 2] > 0.95)),
        ("stands? up|does not lie|no target", lambda p: p[:, 2] < 0.95),
    ],
)
def test_a_part_that_does_not_suit_is_refused_with_advice(
    base: Mesh, target: Surface, words: str, still: object
) -> None:
    with pytest.raises(ChartError, match=words) as refused:
        lay_changed(base, target, masks=Masks(keep=still(base.points)))
    assert "--region" in refused.value.advice


def test_a_whole_changed_body_is_refused(base: Mesh, fine: Mesh) -> None:
    with pytest.raises(ChartError, match="whole closed piece"):
        lay_changed(base, Surface(fine.moved(fine.points * 1.1)))


def test_a_point_outside_the_part_is_refused(base: Mesh, target: Surface) -> None:
    bottom = int(np.argmin(base.points[:, 2]))
    with pytest.raises(ChartError, match="1 of the set points"):
        lay_changed(base, target, Marks.at_vertices([bottom], [[0.6, 0, -0.8]]))


def loop_on(mesh: Mesh, height: float, count: int) -> tuple[np.ndarray, np.ndarray]:
    turn = np.linspace(0, 2 * np.pi, count, endpoint=False)
    radius = np.sqrt(1 - height**2)
    circle = np.stack(
        [radius * np.cos(turn), radius * np.sin(turn), np.full(count, height)], axis=1
    )
    hits = Surface(mesh).closest(circle)
    return hits.points, hits.triangles


def test_a_cut_is_a_disc_with_the_loop_as_its_border(fine: Mesh) -> None:
    loop, triangles = loop_on(fine, 0.6, 30)
    every = np.ones(30, dtype=bool)
    cut = cut_out(fine.points, fine.triangles, loop, triangles, loop, every)

    assert euler(cut.triangles) == 1 and len(border_loops(cut.triangles)) == 1
    assert cut.left_out == 0
    on_loop = [np.abs(cut.points[cut.border] - p).sum(axis=1).min() for p in loop]
    assert max(on_loop) < 1e-3
    assert cut.points[:, 2].min() > 0.55, "the piece reaches past the loop"
    piece = Mesh(cut.points, cut.triangles)
    assert (np.einsum("ij,ij->i", face_normals(piece), piece.points[cut.triangles[:, 0]]) > 0).all()


def test_a_loop_that_turns_a_hair_from_a_vertex_is_followed() -> None:
    x, y = np.meshgrid(np.arange(6.0), np.arange(6.0))
    points = np.stack([x.ravel(), y.ravel(), np.zeros(36)], axis=1)
    corner = (np.arange(5)[:, None] * 6 + np.arange(5)).ravel()
    halves = [corner, corner + 1, corner + 7], [corner, corner + 7, corner + 6]
    sheet = Mesh.of(points, np.concatenate([np.stack(half, axis=1) for half in halves]))
    loop = np.array([[1, 1, 0], [4, 1, 0], [4, 4, 0], [1, 4, 0]], dtype=float)
    loop[1] += [0.9e-4, -0.9e-4, 0]
    up = np.tile([0.0, 0.0, 1.0], (4, 1))

    triangles = Surface(sheet).closest(loop).triangles
    cut = cut_out(sheet.points, sheet.triangles, loop, triangles, up, np.ones(4, dtype=bool))
    assert cut.left_out == 0 and euler(cut.triangles) == 1


def test_a_knot_in_the_loop_is_left_out(fine: Mesh) -> None:
    loop, triangles = loop_on(fine, 0.6, 30)
    loop[[7, 8]], triangles[[7, 8]] = loop[[8, 7]], triangles[[8, 7]]
    every = np.ones(30, dtype=bool)
    cut = cut_out(fine.points, fine.triangles, loop, triangles, loop, every)
    assert 1 <= cut.left_out <= 2 and euler(cut.triangles) == 1


def test_a_loop_folded_all_over_is_refused(fine: Mesh) -> None:
    loop, triangles = loop_on(fine, 0.6, 30)
    mixed = np.random.default_rng(1).permutation(30)
    with pytest.raises(CutError):
        cut_out(fine.points, fine.triangles, loop[mixed], triangles[mixed], loop, mixed >= 0)


def test_split_fans_parts_surfaces_that_only_touch() -> None:
    bow_tie = np.array([[0, 1, 2], [0, 3, 4]])
    triangles, source = split_fans(bow_tie)
    assert len(source) == 6 and sorted(source.tolist()) == [0, 0, 1, 2, 3, 4]
    assert len(border_loops(triangles)) == 2
