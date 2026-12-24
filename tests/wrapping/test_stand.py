"""The numbers of the wrap stand: the right answer keeps every limit, a spoiled one breaks its own.

No wrap runs here. `stand.py` checks the answers of the other cases before it wraps them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import cache

import numpy as np
import pytest
from bmaya_bridge.wrapping.mesh import Mesh, Points

from wrapping import stand_shapes
from wrapping.stand import worsened
from wrapping.stand_score import Case, failures, limits_of, score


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
    case = built(name)
    assert broken(case, answer(case)) == set()


@pytest.mark.parametrize("name", ["belly", "skirt"])
def test_an_untouched_base_is_a_failure(name: str) -> None:
    case = built(name)
    assert {"bare", "dist95", "err"} <= broken(case, case.points)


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
    ("spoil", "number"),
    [
        (inside_out, "turned"),
        (slid, "err"),
        (held_moved, "held"),
        (one_sided, "asym"),
        (spiked, "grow_max"),
        (spiked, "dist_max"),
    ],
)
def test_a_spoiled_answer_breaks_its_number(spoil: Callable[[Case], Points], number: str) -> None:
    case = built("belly")
    assert number in broken(case, spoil(case))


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
