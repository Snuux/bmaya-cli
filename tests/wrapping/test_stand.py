"""The numbers of the wrap stand: the right answer keeps every limit, a spoiled one breaks its own.

No wrap runs here. `stand.py` checks the answers of the other cases before it wraps them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import cache

import numpy as np
import pytest
from bmaya_bridge.wrapping.evenness import spread_of
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.surface import Surface

from wrapping import stand_shapes
from wrapping.stand import worsened
from wrapping.stand_score import EVEN, Case, answer_failures, failures, limits_of, score, unsaid


@cache
def built(name: str) -> Case:
    return stand_shapes.CASES[name]()


def answer(case: Case) -> Points:
    assert case.answer is not None
    return case.answer.copy()


@cache
def own(name: str) -> dict[str, float]:
    return score(built(name), answer(built(name)))


def broken(case: Case, result: Points) -> set[str]:
    limits = limits_of(case, own(case.name))
    return {line.split(" > ")[0] for line in failures(score(case, result), limits)}


@pytest.mark.parametrize("name", ["belly", "hand", "hair", "skirt"])
def test_the_right_answer_keeps_every_limit(name: str) -> None:
    assert answer_failures(built(name), own(name)) == []


@pytest.mark.parametrize("name", ["belly", "skirt"])
def test_an_untouched_base_is_a_failure(name: str) -> None:
    case = built(name)
    assert {"bare", "dist95"} <= broken(case, case.points)


def tip(case: Case) -> int:
    return int(np.linalg.norm(answer(case) - case.points, axis=1).argmax())


def beside(case: Case, vertex: int) -> int:
    pair = case.sides[(case.sides == vertex).any(axis=1)][0]
    return int(pair[pair != vertex][0])


def folded_over(case: Case) -> Points:
    result = answer(case)
    vertex = tip(case)
    result[vertex] += 1.8 * (result[beside(case, vertex)] - result[vertex])
    return result


def inside_out(case: Case) -> Points:
    """The ball pushed through itself to the other side of its middle."""
    result = answer(case)
    middle = result[case.changing].mean(axis=0)
    result[case.changing] = 2 * middle - result[case.changing]
    return result


def crumpled(case: Case) -> Points:
    """On the target, every vertex pushed aside by a third of its way to a neighbour."""
    result = answer(case)
    rng = np.random.default_rng(0)
    first, second = rng.permutation(case.sides).T
    aside = result.copy()
    aside[first] += 0.35 * (result[second] - result[first])
    near = Surface(case.target).closest(aside).points
    result[case.changing] = near[case.changing]
    return result


def slid(case: Case) -> Points:
    """On the target, but turned round: the left half lies where the right one belongs."""
    result = answer(case)
    result[case.changing] = (answer(case) * [-1, 1, 1])[case.changing]
    return result


def held_moved(case: Case) -> Points:
    result = answer(case)
    result[np.flatnonzero(~case.changing)[0]] += 1e-6
    return result


def one_sided(case: Case) -> Points:
    result = answer(case)
    side = (case.points[:, 0] > 0) & case.changing
    result[side, 1] += 0.02 * case.base.diagonal
    return result


def spiked(case: Case) -> Points:
    result = answer(case)
    vertex = tip(case)
    result[vertex] += 6.0 * (result[vertex] - result[beside(case, vertex)])
    return result


@pytest.mark.parametrize(
    ("name", "spoil", "number"),
    [
        ("belly", inside_out, "turned"),
        ("skirt", slid, "err"),
        ("belly", held_moved, "held"),
        ("belly", one_sided, "asym"),
        ("belly", spiked, "grow_max"),
        ("belly", spiked, "dist_max"),
    ],
)
def test_a_spoiled_answer_breaks_its_number(
    name: str, spoil: Callable[[Case], Points], number: str
) -> None:
    case = built(name)
    assert number in broken(case, spoil(case))


@pytest.mark.parametrize("name", ["hand", "skirt"])
def test_a_crumpled_net_on_the_target_is_a_failure(name: str) -> None:
    case = built(name)
    broke = broken(case, crumpled(case))
    assert {"shear95", "jump95"} <= broke
    assert not broke & {"dist95", "dist_max", "bare", "turned"}


def test_evenness_does_not_see_how_a_quad_is_cut() -> None:
    case = built("belly")
    whole = np.ones(len(case.points), dtype=bool)
    result = crumpled(case)
    turned = np.roll(case.indices.reshape(-1, 4), 1, axis=1).ravel()
    one = spread_of(case.points, result, case.counts, case.indices).numbers(whole)
    other = spread_of(case.points, result, case.counts, turned).numbers(whole)
    assert one == pytest.approx(other)


def test_a_turned_and_grown_copy_is_perfectly_even() -> None:
    case = built("hair")
    turn = np.linalg.qr(np.random.default_rng(1).normal(size=(3, 3)))[0]
    got = spread_of(case.points, 2.5 * case.points @ turn, case.counts, case.indices).numbers(
        case.changing
    )
    assert [got[name] for name in EVEN] == pytest.approx([1, 1, 1, 0], abs=1e-4)


def test_one_folded_vertex_shows() -> None:
    case = built("belly")
    right, spoiled = score(case, answer(case)), score(case, folded_over(case))
    assert right["folds"] == right["turned"] == 0
    assert spoiled["folds"] > 0
    assert spoiled["turned"] > 0


def test_what_the_job_leaves_alone_may_not_slide() -> None:
    case = built("hand")
    result = answer(case)
    result[~case.changing] += 0.01 * case.base.diagonal
    assert "rest" in broken(case, result)


def test_skin_may_slide_between_the_features_but_no_feature_may() -> None:
    case = built("hand_of_body")
    assert case.spots is not None
    edge = np.median(np.linalg.norm(np.diff(case.points[case.sides], axis=1), axis=2))
    slid, moved = answer(case), answer(case)
    slid[np.setdiff1d(np.arange(len(slid)), case.spots)] += 2 * edge
    moved[case.spots[0]] += 2 * edge
    assert "spot" not in broken(case, slid)
    assert "spot" in broken(case, moved)


def test_skin_may_slide_beside_a_cut_end_and_nowhere_else() -> None:
    case = built("hand_of_body")
    far = case.told
    assert 0.5 < far[case.changing].mean() < 1.0
    near_cut, elsewhere = answer(case), answer(case)
    near_cut[~far] += 0.05 * case.base.diagonal
    elsewhere[far] += 0.05 * case.base.diagonal
    assert score(case, near_cut)["slide"] > 5.0
    assert not {"err", "err95"} & broken(case, near_cut)
    assert {"err", "err95"} <= broken(case, elsewhere)


def test_a_wrist_that_ends_on_the_target_too_is_no_cut_end() -> None:
    assert built("hand").told.all()


def test_an_unfit_target_passes_only_when_the_reply_says_so() -> None:
    fits = replace(built("cape"), unfit=("coarse",))
    assert unsaid(fits, answer(fits)) == ["the reply does not say coarse"]

    case = built("crinkled")
    laid = Surface(case.target).closest(stand_shapes.loose_cloth(56, 36, folds=0.0)[0]).points
    assert unsaid(case, laid) == []
    assert unsaid(case, laid * [1.0, 0.5, 1.0]) == ["the reply does not say coarse"]


def test_the_bag_of_a_mouth_may_not_come_out_through_the_lips() -> None:
    case = built("head_shut")
    assert case.bag is not None
    result = answer(case)
    assert "out" not in broken(case, result)
    result[case.bag] += [0.0, 0.0, 0.3 * case.base.diagonal]
    assert broken(case, result) == {"out"}


def test_a_crease_of_the_target_is_no_fold() -> None:
    """A strip doubled back on itself is right on such a target and a fault on a flat one."""
    along, across = np.meshgrid(np.linspace(-1, 1, 21), np.linspace(0, 1, 11), indexing="ij")
    flat = np.stack([along.ravel(), across.ravel(), np.zeros(along.size)], axis=1)
    shut = np.stack([np.abs(flat[:, 0]), flat[:, 1], 0.05 * np.maximum(flat[:, 0], 0)], axis=1)
    corner = np.arange(20)[:, None] * 11 + np.arange(10)
    quads = np.stack([corner, corner + 11, corner + 12, corner + 1], axis=-1).reshape(-1, 4)
    target = stand_shapes.split(shut, quads)
    case = Case("strip", "clothes", flat, np.full(200, 4), quads.ravel(), target)
    assert score(case, shut)["folds"] == 0
    level = Mesh.of(flat, target.triangles)
    assert score(replace(case, target=level), shut)["folds"] > 0.2


def test_noise_is_not_worse_and_a_loss_is() -> None:
    before = {"seconds": 5.0, "bare": 0.2, "err": 20.0, "held": 0.0}
    assert worsened({"seconds": 50.0, "bare": 0.6, "err": 22.0, "held": 0.0}, before) == []
    lost = worsened({"seconds": 5.0, "bare": 1.0, "err": 24.0, "held": 1e-6}, before)
    assert [line.split()[0] for line in lost] == ["bare", "err", "held"]
