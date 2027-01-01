"""The skinning stand on two light cases, without Maya: ours keeps the limits, a spoiled skin
breaks its own number. `stand.py` runs all the cases."""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import numpy as np
import pytest
from bmaya_bridge import helperjoints

from skinning import stand_shapes
from skinning.stand import WORSE_FLOOR, bound, worsened
from skinning.stand_look import spoiled
from skinning.stand_score import (
    IN_ITSELF,
    LIMITS,
    Case,
    Goal,
    Layers,
    Weights,
    failures,
    fingers_at,
    helped,
    moved,
    score,
)
from skinning.test_worn import box

CELLS = {"hands": 0.9, "pieces": 2.2}
"""Coarser than in the stand, for speed."""
DRESSED = 2.0


@cache
def built(name: str) -> Case:
    return stand_shapes.CASES[name](CELLS[name])


@cache
def ours(name: str) -> Weights:
    return bound(built(name))


def given(case: Case, verts: np.ndarray, joint: str, share: float) -> Weights:
    """Our weights with a share of some vertices handed to a joint."""
    weights = ours(case.name).copy()
    weights[verts] *= 1.0 - share
    weights[verts, case.names.index(joint)] += share
    return weights


def broken(case: Case, weights: Weights) -> set[str]:
    return {text.split()[0] for text in failures(score(case, weights))}


def held_by(case: Case, joint: str) -> np.ndarray:
    return ours(case.name).argmax(axis=1) == case.names.index(joint)


@pytest.mark.parametrize("name", CELLS)
def test_our_skin_keeps_every_limit(name: str) -> None:
    case = built(name)
    np.testing.assert_allclose(ours(name).sum(axis=1), 1.0, atol=1e-9)
    assert broken(case, ours(name)) == set()


@pytest.mark.parametrize("name", CELLS)
def test_our_skin_bent_at_a_right_angle_is_not_in_itself(name: str) -> None:
    numbers = score(built(name), ours(name)).numbers
    found = {kind: numbers[number] for kind, number in IN_ITSELF.items() if number in numbers}
    # a finger of the coarse body has some fourteen vertices at the bend
    assert found.pop("fingers") < 4.0
    assert not any(found.values())


@pytest.mark.parametrize("name", CELLS)
def test_helper_joints_do_not_spoil_the_look(name: str) -> None:
    case = built(name)
    more = helped(case, ours(name), 4)
    assert more is not None
    assert spoiled(case, ours(name), *more) == []


def test_a_pointed_elbow_is_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(helperjoints, "ROUND", 0.0)
    monkeypatch.setattr(helperjoints, "WIDTH", 1.2)
    case = built("pieces")
    more = helped(case, ours("pieces"), 4)
    assert more is not None
    seen = {text.split()[0] for text in spoiled(case, ours("pieces"), *more)}
    assert {"elbow_l", "elbow_r", "knee_l", "knee_r"} <= seen


def test_helper_joints_keep_the_volume_and_every_limit() -> None:
    case = built("pieces")
    more = helped(case, ours("pieces"), 4)
    assert more is not None
    with_helpers = score(*more)
    assert failures(with_helpers) == []
    loss = score(case, ours("pieces")).numbers["loss"]
    assert with_helpers.numbers["loss"] < 0.7 * loss


def test_skin_under_a_shirt_is_held_by_its_own_limb() -> None:
    case = stand_shapes.clothes(DRESSED)
    weights = bound(case)
    skin, cloth = weights[~case.cloth], case.points[case.cloth]
    arm = [case.names.index(name) for name in ("lowerarm_l", "upperarm_l")]
    elbow = case.at[arm[0]]
    near = np.linalg.norm(case.points[~case.cloth] - elbow, axis=1) < 7.0
    sleeve = np.linalg.norm(cloth - elbow, axis=1) < 9.0

    assert near.sum() > 50 and sleeve.sum() > 20
    assert skin[near][:, arm].sum(axis=1).min() > 0.95
    assert weights[case.cloth][sleeve][:, arm].sum(axis=1).min() > 0.95


def test_a_finger_held_by_its_neighbour_is_mixed() -> None:
    case = built("hands")
    finger, alone = fingers_at(case)
    index = held_by(case, "index_02_l")
    assert alone[index].all() and len(set(finger[index])) == 1
    assert "mixed" in broken(case, given(case, index, "middle_02_l", 0.3))
    assert "mixed" not in broken(case, given(case, index, "index_01_l", 0.3))


def test_a_thigh_held_by_the_other_leg_is_on_the_wrong_side() -> None:
    case = built("pieces")
    wrong = broken(case, given(case, held_by(case, "thigh_l"), "thigh_r", 0.2))
    assert {"side", "far", "hip"} <= wrong


def test_skin_of_the_shin_left_with_the_arm_is_far_and_torn() -> None:
    case = built("pieces")
    shin = np.flatnonzero(held_by(case, "shin_l"))[::4]
    wrong = broken(case, given(case, shin, "hand_l", 0.9))
    assert {"far", "torn", "knee"} <= wrong
    assert "side" not in wrong


def test_a_skin_without_blending_fails_where_it_bends() -> None:
    case = built("pieces")
    stiff = np.eye(len(case.names))[ours("pieces").argmax(axis=1)]
    assert {"elbow", "knee", "shoulder", "hip"} <= broken(case, stiff)


def test_the_distance_to_an_elastic_shape_is_in_percent_of_the_limb() -> None:
    case = built("hands")
    pose, moves = case.poses[0]
    shape = moved(case.points, ours("hands"), moves)
    verts = np.arange(100)
    goal = Goal(pose.name, moves, shape + [0.0, 0.5, 0.0], verts, 2.0)
    near = score(replace(case, goals=(goal._replace(shape=shape),)), ours("hands")).numbers
    away = score(replace(case, goals=(goal,)), ours("hands")).numbers
    assert near["away"] == pytest.approx(0.0, abs=1e-6)
    assert away["away"] == away["away_max"] == pytest.approx(25.0)


def test_skin_that_comes_out_of_its_clothes_is_seen() -> None:
    case = stand_shapes.clothes(2.5)
    assert case.cloth is not None
    layers = Layers(case, case.cloth)
    layers.look(case.points)
    assert not layers.under.any()

    swollen = case.points.copy()
    middle = case.points[~case.cloth].mean(axis=0) * [1.0, 0.0, 1.0]
    swollen[~case.cloth] += 0.5 * (case.points[~case.cloth] - middle) * [1.0, 0.0, 1.0]
    layers.look(swollen)
    assert layers.under.mean() > 0.3


def test_cloth_that_sank_is_counted_in_the_open_and_not_in_a_closed_crease() -> None:
    """Two blocks of flesh side by side, and a patch of cloth over the side of one of them."""
    made = stand_shapes.Pieces()
    for x in (-15.0, 15.0):
        points, quads = box((x, 60.0, 0.0), 10.0)
        made.add(points, quads, stand_shapes.everywhere(points))
    patch = np.array([[4.0, 60.0 + y, z] for y, z in ((-3, -3), (-3, 3), (3, 3), (3, -3))])
    made.add(patch, np.array([[0, 1, 2, 3]]), stand_shapes.everywhere(patch))
    case = made.case("blocks", stand_shapes.standing())
    other, cloth = np.arange(8), np.arange(16, 20)
    sunk = case.points.copy()
    sunk[cloth, 0] += 2.0
    closed = sunk.copy()
    closed[other, 0] += 9.5

    for posed, share in ((case.points, 0.0), (closed, 0.0), (sunk, 1.0)):
        layers = Layers(case, np.arange(len(case.points)) >= cloth[0])
        layers.look(posed)
        assert layers.under.mean() == share


@pytest.mark.parametrize("build", [stand_shapes.THIN, stand_shapes.HEAVY], ids=["thin", "heavy"])
def test_the_fingers_of_a_built_body_do_not_grow_together(build: stand_shapes.Build) -> None:
    joints = stand_shapes.standing()
    hand = joints["hand_l"][1]
    points, quads = stand_shapes.meshed(
        stand_shapes.Flesh(joints, build), 1.1, (hand - 15.0, hand + 15.0)
    )
    sides = np.sort(np.concatenate([quads[:, [k, (k + 1) % 4]] for k in range(4)]), axis=1)
    # one for a hand cut off at the forearm, and each two fingers grown together take one away
    assert len(points) - len(np.unique(sides, axis=0)) + len(quads) >= 1


def test_a_thick_waist_is_not_the_skin_of_the_arm_beside_it() -> None:
    """The measure of `skin --bend` finds the bone of every vertex, here the nearest is wrong."""
    case = stand_shapes.heavy(1.8)
    joints = stand_shapes.with_arms_down(stand_shapes.standing(), 31.0)
    flesh = stand_shapes.Flesh(joints, stand_shapes.HEAVY)
    starts = [case.names[segment.start] for segment in case.skin.segments]
    on_arm = np.array([name.endswith(("_l", "_r")) and "thigh" not in name for name in starts])

    trunk = flesh.trunk(case.points)
    arm = np.minimum(flesh.arm(case.points, "l"), flesh.arm(case.points, "r"))
    high = case.points[:, 1]
    waist = (high > 104.0) & (high < 120.0) & (arm > trunk + 1.0)
    forearm = (high > 104.0) & (high < 120.0) & (trunk > arm + 1.0)
    assert waist.sum() > 100 and forearm.sum() > 100
    assert not on_arm[case.skin.home[waist]].any()
    assert on_arm[case.skin.home[forearm]].all()


def test_a_number_is_worse_only_when_it_shows() -> None:
    before = {"knee": 1.0, "loss": 10.0, "seconds": 1.0}
    assert worsened({"knee": 1.1, "loss": 11.4, "seconds": 9.0}, before) == []
    assert worsened({"knee": 1.2, "loss": 11.6}, before) == ["knee 1 -> 1.2", "loss 10 -> 11.6"]


def test_every_number_has_a_limit() -> None:
    assert set(LIMITS) == set(WORSE_FLOOR)
