"""The wrap on a procedural body, against the known answer.

Errors are in percent of the base's bounding-box diagonal. Thresholds leave a
margin over what the solver reaches; the comments give the measured values.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from bmaya_bridge.wrapping.align import axis_rotations, fit, spread_out
from bmaya_bridge.wrapping.mesh import edges, mirror_twins
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.solver import Cancelled, Marks, Masks, _symmetric, held, wrap
from bmaya_bridge.wrapping.surface import Surface, prepare_target
from numpy.typing import NDArray
from scipy.spatial.transform import Rotation

from wrapping.body import Case, make_case, transformed, unwelded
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
    started = time.perf_counter()
    result = wrap(case.base, surface, marks=marks, preset="normal")
    took = time.perf_counter() - started
    e = error(case, result)
    assert e.mean() < 0.6
    assert np.quantile(e, 0.95) < 1.7
    assert np.quantile(e[case.fingers], 0.95) < 1.0
    assert took < 30
    quality = measure(case.base, result, surface, marks)
    assert quality.metrics["distance_p95"] < 0.2
    assert quality.metrics["flipped"] < 20


def test_marks_turn_one_arm_into_a_new_pose(arms_down: Case) -> None:
    """Three marks on the +X arm bring it down; the unmarked -X arm shows they did it."""
    p = arms_down.base.points
    spots = [(0.4, 1.2, 0.05), (0.58, 1.0, 0.04), (0.71, 0.84, 0.0)]
    picks = [int(np.argmin(np.linalg.norm(p - s, axis=1))) for s in spots]
    marks = Marks.at_vertices(picks, arms_down.answer[picks])
    surface = Surface(prepare_target(arms_down.target))
    e = error(arms_down, wrap(arms_down.base, surface, marks=marks, preset="fast"))
    arm = (np.abs(p[:, 0]) > 0.3) & ~arms_down.fingers
    marked, unmarked = p[:, 0] > 0, p[:, 0] < 0
    assert np.quantile(e[arm & marked], 0.95) < 1.5
    assert np.quantile(e[arms_down.fingers & marked], 0.95) < 0.5
    assert np.quantile(e[arms_down.fingers & unmarked], 0.95) > 2.0


def test_marks_curl_the_fingers_of_one_hand(curled: Case) -> None:
    """Marks on three +X fingers roll them 150 degrees; the -X fingers stay open without them."""
    p = curled.base.points
    spots = [(0.645 + t * 0.06, 0.925 - t * 0.08, z) for z in (-0.03, 0.0, 0.03) for t in (0.5, 1)]
    picks = [int(np.argmin(np.linalg.norm(p - s, axis=1))) for s in spots]
    marks = Marks.at_vertices(picks, curled.answer[picks])
    surface = Surface(prepare_target(curled.target))
    e = error(curled, wrap(curled.base, surface, marks=marks, preset="fast"))
    along = np.stack([np.abs(p[:, 0]) - 0.645, p[:, 1] - 0.925], axis=1) @ [0.6, -0.8]
    fingers = curled.fingers & (along > 0.02)
    assert np.quantile(e[fingers & (p[:, 0] > 0)], 0.95) < 1.2
    assert np.quantile(e[fingers & (p[:, 0] < 0)], 0.95) > 2.0
    assert np.quantile(e[~curled.fingers], 0.95) < 1.2


def test_wrap_without_marks_still_sits_on_the_surface(case: Case, surface: Surface) -> None:
    result = wrap(case.base, surface, preset="fast")
    quality = measure(case.base, result, surface)
    assert quality.metrics["distance_p95"] < 0.7


def test_kept_vertices_do_not_move(case: Case, surface: Surface) -> None:
    keep = case.base.points[:, 1] > 1.6
    result = wrap(case.base, surface, masks=Masks(keep=keep), preset="fast")
    assert np.array_equal(result[keep], case.base.points[keep])
    assert np.abs(result[~keep] - case.base.points[~keep]).max() > 0.01


def test_held_part_blends_in_without_a_step(case: Case, surface: Surface) -> None:
    p = case.base.points
    keep = p[:, 1] < 0.9
    result = wrap(case.base, surface, masks=Masks(keep=keep), preset="fast")
    moved = np.linalg.norm(result - p, axis=1) / case.base.diagonal * 100
    hold = held(case.base, Masks(keep=keep))
    assert np.array_equal(result[keep], p[keep])
    assert ((hold > 0) & (hold < 1)).sum() > 20
    # one edge past the held part moves only a little of what the free part does
    ring = (hold > 0.9) & ~keep
    assert np.quantile(moved[ring], 0.95) < 0.15 * np.quantile(moved[hold == 0], 0.95)


def test_coverage_flags_a_target_the_base_leaves_bare(case: Case, surface: Surface) -> None:
    assert measure(case.base, case.answer, surface).metrics["uncovered"] < 1.0
    bare = measure(case.base, case.base.points, surface)
    assert bare.metrics["uncovered"] > 5.0
    assert "uncovered" in [p["kind"] for p in bare.problems]


def test_progress_can_cancel(case: Case, surface: Surface) -> None:
    seen = []

    def stop_after_two(stage: str, share: float, points: object) -> bool:
        seen.append(share)
        return len(seen) < 2

    with pytest.raises(Cancelled):
        wrap(case.base, surface, preset="fast", progress=stop_after_two)
    assert len(seen) == 2


def test_a_morph_leaves_what_it_does_not_change_in_place(belly: Case) -> None:
    """Vertices that already lie on the target stay put instead of sliding along the skin."""
    p = belly.base.points
    far = np.abs(p[:, 1] - 1.1) > 0.5  # head, shins, feet: the morph does not reach them
    result = wrap(belly.base, Surface(prepare_target(belly.target)), preset="fast", morph=True)
    e = error(belly, result)
    assert np.quantile(e[far], 0.99) < 0.06  # 0.38 without morph
    assert np.quantile(e[~far], 0.95) < 1.0


def test_mirror_makes_the_result_exactly_symmetric_and_still_near_the_target() -> None:
    """The right side of the target is bigger than the left: the result meets in the middle."""
    base = sphere()
    skewed = sphere(40, 20)
    skewed = skewed.moved(skewed.points * [1, 1.3, 1] * (1 + 0.06 * skewed.points[:, :1]))
    surface = Surface(prepare_target(skewed))
    twin, found = mirror_twins(base)
    assert found.all()
    flip = np.array([-1.0, 1.0, 1.0])
    plain = wrap(base, surface, preset="fast")
    result = wrap(base, surface, masks=Masks(mirror=twin), preset="fast")
    assert np.abs(plain[twin] * flip - plain).max() > 1e-3 * base.diagonal
    assert np.abs(result[twin] * flip - result).max() < 1e-9 * base.diagonal
    assert measure(base, result, surface).metrics["distance_p95"] < 3.0  # 1.6 measured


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
    skewed = sphere(40, 20)
    skewed = skewed.moved(skewed.points * [1, 1.3, 1] * (1 + 0.06 * skewed.points[:, :1]))
    surface = Surface(prepare_target(skewed))
    flip = np.array([-1.0, 1.0, 1.0])
    twins, found = mirror_twins(base)
    assert found.all()
    result = wrap(base, surface, masks=Masks(mirror=twins, keep=keep), preset="fast")
    move = result - base.points
    assert np.abs(move[twins] * flip - move).max() < 1e-9 * base.diagonal
    assert np.abs(result[twins] * flip - result).max() > 1e-3 * shortest
    assert np.array_equal(result[keep], base.points[keep])


def test_free_part_keeps_its_shape_while_the_rest_is_fitted() -> None:
    """The fingers of the +X hand curl in the target; as a free part they only ride along."""
    case = make_case(cell=0.018, target_cell=0.012, legs=0.0, belly=0.0, curl=150.0)
    p = case.base.points
    fingers = case.fingers & (p[:, 0] > 0)
    surface = Surface(prepare_target(case.target))
    pair = edges(case.base)
    inside = fingers[pair[:, 0]] & fingers[pair[:, 1]]
    rest = np.linalg.norm(p[pair[:, 0]] - p[pair[:, 1]], axis=1)[inside]

    def stretch(result: NDArray[np.float64]) -> float:
        now = np.linalg.norm(result[pair[:, 0]] - result[pair[:, 1]], axis=1)[inside]
        return float(np.abs(np.log(now / rest)).mean())

    whole = wrap(case.base, surface, preset="fast")
    part = wrap(case.base, surface, masks=Masks(free=fingers), preset="fast")
    plain, free = stretch(whole), stretch(part)
    assert free < 0.05  # 0.010 measured
    assert plain > 0.1  # 0.197 measured
    other = case.fingers & (p[:, 0] < 0)  # curled in the target too, and not free
    rest_plain = np.quantile(error(case, whole)[other], 0.95)
    rest_free = np.quantile(error(case, part)[other], 0.95)
    assert rest_free < 1.2 * rest_plain  # measured 2.65 and 2.66; 4.63 when nothing is pulled


def test_mirror_with_a_keep_or_free_that_names_one_twin_only_is_refused() -> None:
    base = sphere()
    twin, _ = mirror_twins(base)
    surface = Surface(prepare_target(sphere(40, 20)))
    one_side = base.points[:, 0] > 0.5
    with pytest.raises(AssertionError, match="keep to name both twins"):
        wrap(base, surface, masks=Masks(mirror=twin, keep=one_side), preset="fast")
    with pytest.raises(AssertionError, match="free to name both twins"):
        wrap(base, surface, masks=Masks(mirror=twin, free=one_side), preset="fast")


def test_symmetric_pins_a_weighted_pair_a_half_weighted_pair_and_a_self_twin() -> None:
    goal = np.array([[1, 2, 3], [-3, 4, 5], [7, 8, 9], [1, 1, 1], [2, 5, 6]], dtype=np.float64)
    weight = np.array([0.8, 0.5, 1.0, 0.0, 0.6])
    twin = np.array([1, 0, 3, 2, 4])
    out, w = _symmetric(goal, weight, twin, 0)
    # both weighted: the mean of the goal and the twin's reflected goal, the smaller weight
    assert out[:2].tolist() == [[2, 3, 4], [-2, 3, 4]]
    assert w[:2].tolist() == [0.5, 0.5]
    # only one of the pair weighted: goals stay as given, both weights drop to 0
    assert out[2:4].tolist() == goal[2:4].tolist()
    assert w[2:4].tolist() == [0.0, 0.0]
    # its own twin: the mirrored coordinate averages to 0, the others stay, the weight stays
    assert out[4].tolist() == [0, 5, 6]
    assert w[4] == 0.6
