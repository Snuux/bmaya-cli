"""The wrap on a procedural body, against the known answer.

Errors are in percent of the base's bounding-box diagonal. Thresholds leave a margin over what the
solver reaches.
"""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.align import (
    AsideTarget,
    Similarity,
    axis_rotations,
    fit,
    spread_out,
)
from bmaya_bridge.wrapping.asked import Cancelled, Marks, Masks
from bmaya_bridge.wrapping.engine import place
from bmaya_bridge.wrapping.evenness import spread_of
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Mesh, edges, mirror_twins
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.surface import Surface, prepare_target
from numpy.typing import NDArray
from scipy.spatial.transform import Rotation

from wrapping.body import ROUGH, Case, make_case, transformed, unwelded
from wrapping.bulge import ball, bulged
from wrapping.test_geometry import sphere


def error(case: Case, result: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.asarray(np.linalg.norm(result - case.answer, axis=1) / case.base.diagonal * 100)


def landmarks(case: Case) -> Marks:
    p = case.base.points
    spots = [
        (0, 1.9, 0),
        (-0.75, 0.8, 0),
        (0.75, 0.8, 0),
        (-0.1, 0.0, 0.15),
        (0.1, 0.0, 0.15),
        (0.2, 1.42, 0.12),
        (-0.2, 1.42, 0.12),
        (0, 1.0, 0.2),
        (0.1, 0.5, 0.1),
        (-0.1, 0.5, 0.1),
    ]
    picks = [int(np.argmin(np.linalg.norm(p - s, axis=1))) for s in spots]
    return Marks.at_vertices(picks, case.answer[picks])


def net_of(case: Case) -> Net:
    return Net.of(
        case.base.points, np.full(len(case.base_quads), 4), np.concatenate(case.base_quads)
    )


def triangles(mesh: Mesh) -> Net:
    return Net.of(mesh.points, np.full(len(mesh.triangles), 3), mesh.triangles.ravel())


@pytest.fixture(scope="module")
def surface(case: Case) -> Surface:
    return Surface(prepare_target(case.target))


def test_fit_finds_a_turned_scaled_soup(case: Case) -> None:
    rng = np.random.default_rng(3)
    rotations = axis_rotations()
    for trial in range(3):
        tilt = Rotation.from_rotvec(rng.normal(size=3) * np.radians(5)).as_matrix()
        r = rotations[rng.integers(24)] @ tilt
        moved = transformed(case.target, 100.0, r, rng.normal(size=3) * 50)
        if trial == 1:
            moved = unwelded(moved)
        ready = prepare_target(moved)
        placed = fit(case.base, ready)
        off = Rotation.from_matrix(placed.transform.rotation @ r).magnitude()
        assert np.degrees(off) < 1.0
        points = placed.transform.apply(ready.points)
        assert np.ptp(points[:, 1]) == pytest.approx(np.ptp(case.base.points[:, 1]))
        assert points[:, 1].min() == pytest.approx(case.base.points[:, 1].min(), abs=1e-9)


def test_a_target_left_far_from_the_base_is_refused_and_one_beside_it_is_not(case: Case) -> None:
    width = float(np.ptp(case.base.points[:, 0]))
    for share, reached in ((1.2, True), (2.5, False)):
        aside = Similarity(1.0, np.eye(3), np.array([share * width, 0.0, 0.0]))
        if reached:
            assert place(case.base, case.target, transform=aside).fit.transform is aside
        else:
            with pytest.raises(AsideTarget, match="away from the base"):
                place(case.base, case.target, transform=aside)


def test_marks_bunched_on_a_hand_do_not_turn_the_target(case: Case) -> None:
    p = case.base.points
    hand = np.flatnonzero(case.fingers & (p[:, 0] > 0))[:6]
    assert not spread_out(p[hand], case.base)
    assert spread_out(landmarks(case).on(p), case.base)
    turn = Rotation.from_euler("y", 90, degrees=True).as_matrix()
    ready = prepare_target(transformed(case.target, 1.0, turn, np.zeros(3)))
    wrong = p[hand] + np.array([0.0, 0.3, 0.0]) @ turn.T
    placed = fit(case.base, ready, base_marks=p[hand], target_marks=wrong)
    off = Rotation.from_matrix(placed.transform.rotation @ turn).magnitude()
    assert np.degrees(off) < 1.0


def test_wrap_with_marks_lands_on_the_answer(case: Case, surface: Surface) -> None:
    marks = landmarks(case)
    result = lay(net_of(case), surface, marks).points
    e = error(case, result)
    assert e.mean() < 0.6
    assert np.quantile(e, 0.95) < 1.7
    assert np.quantile(e[case.fingers], 0.95) < 1.0
    quality = measure(net_of(case), result, surface, marks)
    assert quality.metrics["distance_p95"] < 0.2
    assert quality.metrics["flipped"] < 20


def test_marks_bring_an_arm_into_a_pose_it_does_not_find_alone() -> None:
    """Both arms of the target hang 75 degrees lower; three marks on the +X arm bring it there."""
    case = make_case(**ROUGH, arms_down=75.0)
    p = case.base.points
    e = error(case, laid_with(case, [(0.4, 1.2, 0.05), (0.58, 1.0, 0.04), (0.71, 0.84, 0.0)]))
    marked, unmarked = case.fingers & (p[:, 0] > 0), case.fingers & (p[:, 0] < 0)
    assert np.quantile(e[marked], 0.95) < 1.5
    assert np.quantile(e[unmarked], 0.95) > 10


def test_marks_on_curled_fingers_do_not_drag_the_arm_along() -> None:
    """The first steps move the hand only as a whole, and the fingertips ask it to follow them."""
    case = make_case(**ROUGH, curl=150.0, legs=0.0, belly=0.0)
    rows = [(-0.03, 0.5), (-0.03, 1), (0.0, 0.5), (0.0, 1), (0.03, 0.5), (0.03, 1)]
    e = error(case, laid_with(case, [(0.645 + t * 0.06, 0.925 - t * 0.08, z) for z, t in rows]))
    assert np.quantile(e[case.fingers & (case.base.points[:, 0] > 0)], 0.95) < 1.0
    assert np.quantile(e[~case.fingers], 0.95) < 0.4


def laid_with(case: Case, spots: list[tuple[float, float, float]]) -> NDArray[np.float64]:
    """The wrap with a mark at the vertex nearest each spot, landing on the answer."""
    p = case.base.points
    picks = [int(np.argmin(np.linalg.norm(p - spot, axis=1))) for spot in spots]
    marks = Marks.at_vertices(picks, case.answer[picks])
    return lay(net_of(case), Surface(prepare_target(case.target)), marks).points


def test_a_held_part_off_the_target_blends_in_without_a_step(case: Case, surface: Surface) -> None:
    """The held legs stand 3 % off the target's longer ones; laid hard on it, the edges next to
    them grow 4 times."""
    p, ends = case.base.points, edges(case.base)
    keep = p[:, 1] < 0.9
    laid = lay(net_of(case), surface, masks=Masks(keep=keep))
    assert np.array_equal(laid.points[keep], p[keep])
    over = ends[keep[ends[:, 0]] != keep[ends[:, 1]]]
    grew = lengths(laid.points, over) / lengths(p, over)
    assert np.quantile(grew, 0.95) < 2.8


def lengths(points: NDArray[np.float64], pairs: NDArray[np.int64]) -> NDArray[np.float64]:
    return np.asarray(np.linalg.norm(points[pairs[:, 0]] - points[pairs[:, 1]], axis=1))


def test_coverage_flags_a_target_the_base_leaves_bare(case: Case, surface: Surface) -> None:
    assert measure(net_of(case), case.answer, surface).metrics["uncovered"] < 1.0
    bare = measure(net_of(case), case.base.points, surface)
    assert bare.metrics["uncovered"] > 5.0
    assert "uncovered" in [p["kind"] for p in bare.problems]


def test_progress_can_cancel() -> None:
    seen = []

    def stop_after_two(stage: str, share: float, points: object) -> bool:
        seen.append(share)
        return len(seen) < 2

    with pytest.raises(Cancelled):
        lay(triangles(sphere()), Surface(sphere(40, 20)), progress=stop_after_two)
    assert len(seen) == 2


def test_a_morph_leaves_what_it_does_not_change_in_place() -> None:
    """Without it the skin around a new volume slides toward it."""
    base = ball(16)
    grown = bulged(base.points, 1.2)
    still = np.flatnonzero((grown == base.points).all(axis=1) & (base.points[:, 2] < 0))
    surface = Surface(prepare_target(base.mesh.moved(grown)))
    laid = lay(base, surface, morph=True).points
    assert np.array_equal(laid[still], base.points[still])
    assert surface.closest(laid).distances.max() < 1e-2


def skewed_sphere() -> Surface:
    """Bigger on the right than on the left."""
    fine = sphere(40, 20)
    skewed = fine.points * [1, 1.3, 1] * (1 + 0.06 * fine.points[:, :1])
    return Surface(prepare_target(fine.moved(skewed)))


def test_mirror_makes_the_result_exactly_symmetric_and_still_near_the_target() -> None:
    base, surface = sphere(), skewed_sphere()
    twin, found = mirror_twins(base)
    assert found.all()
    flip = np.array([-1.0, 1.0, 1.0])
    plain = lay(triangles(base), surface).points
    result = lay(triangles(base), surface, masks=Masks(mirror=twin)).points
    assert np.abs(plain[twin] * flip - plain).max() > 1e-3 * base.diagonal
    assert np.abs(result[twin] * flip - result).max() < 1e-9 * base.diagonal
    assert measure(triangles(base), result, surface).metrics["distance_p95"] < 3.0


def test_mirror_keeps_a_slightly_off_base_shape_and_holds_kept_vertices_still() -> None:
    sym = sphere()
    twin, _ = mirror_twins(sym)
    nudged = int(np.flatnonzero(sym.points[:, 0] > 0.5)[0])
    pair = edges(sym)
    own = pair[(pair == nudged).any(axis=1)]
    shortest = np.linalg.norm(sym.points[own[:, 0]] - sym.points[own[:, 1]], axis=1).min()
    points = sym.points.copy()
    points[nudged] += 0.1 * shortest * sym.points[nudged]
    base = sym.moved(points)
    keep = np.zeros(len(points), dtype=bool)
    held_side = int(np.flatnonzero(sym.points[:, 0] < -0.5)[-1])
    keep[[held_side, twin[held_side]]] = True
    flip = np.array([-1.0, 1.0, 1.0])
    twins, found = mirror_twins(base)
    assert found.all()
    result = lay(triangles(base), skewed_sphere(), masks=Masks(mirror=twins, keep=keep)).points
    move = result - base.points
    assert np.abs(move[twins] * flip - move).max() < 1e-9 * base.diagonal
    assert np.abs(result[twins] * flip - result).max() > 1e-3 * shortest
    assert np.array_equal(result[keep], base.points[keep])


def test_free_part_keeps_its_shape_while_the_rest_is_fitted() -> None:
    """The fingers of the +X hand curl in the target; as a free part they only ride along, a bit
    bigger or smaller as the hand is."""
    case = make_case(**ROUGH, legs=0.0, belly=0.0, curl=150.0)
    net = net_of(case)
    fingers = case.fingers & (case.base.points[:, 0] > 0)
    inside = np.logical_and.reduceat(fingers[net.indices], np.cumsum(net.counts) - net.counts)
    surface = Surface(prepare_target(case.target))

    def shear(result: NDArray[np.float64]) -> float:
        spread = spread_of(net.points, result, net.counts, net.indices)
        return float(np.quantile(spread.shear[inside & spread.known], 0.95))

    whole = lay(net, surface).points
    part = lay(net, surface, masks=Masks(free=fingers)).points
    assert shear(part) < 1.4 < shear(whole)
    assert np.quantile(error(case, part)[~case.fingers], 0.95) < 0.5


def test_mirror_with_a_keep_or_free_that_names_one_twin_only_is_refused() -> None:
    base = sphere()
    twin, _ = mirror_twins(base)
    one_side = base.points[:, 0] > 0.5
    with pytest.raises(AssertionError, match="keep to name both twins"):
        Masks(mirror=twin, keep=one_side)
    with pytest.raises(AssertionError, match="free to name both twins"):
        Masks(mirror=twin, free=one_side)
