"""Skin that follows a joint of another part of the body."""

from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import strayskin
from bmaya_bridge.bendcheck import Homes
from bmaya_bridge.sections import joined
from bmaya_bridge.strayskin import Stray

BODY = body_sample.body()
COUNT = 12


def column(name: str) -> int:
    return BODY.names.index(name)


def skin_near(joint: str, to: str = "") -> np.ndarray:
    """The vertices this joint holds most, those nearest to it or to another joint first."""
    own = np.flatnonzero(BODY.weights.argmax(axis=1) == column(joint))
    gaps = np.linalg.norm(BODY.points[own] - BODY.at[column(to or joint)], axis=1)
    return own[np.argsort(gaps, kind="stable")]


def given(joint: str, amount: float, verts: np.ndarray) -> np.ndarray:
    weights = BODY.weights.copy()
    weights[verts] *= 1.0 - amount
    weights[verts, column(joint)] += amount
    return weights


def told(weights: np.ndarray, points: np.ndarray = BODY.points) -> list[Stray]:
    body = body_sample.roles(BODY)
    homes = Homes(body, points, np.array(BODY.counts), np.array(BODY.corners))
    return strayskin.astray(homes, weights)


def test_a_good_skin_has_none() -> None:
    assert told(BODY.weights) == []


@pytest.mark.parametrize(
    ("joint", "near"),
    [
        ("hand_l", "thigh_l"),
        ("index_02_l", "thigh_l"),
        ("thigh_r", "shin_l"),
        ("lowerarm_l", "spine_02"),
        ("upperarm_l", "head"),
        ("thigh_r", "hand_r"),
    ],
)
def test_skin_on_a_joint_of_another_part_is_found(joint: str, near: str) -> None:
    verts = skin_near(near)[:COUNT]
    found = told(given(joint, 0.5, verts))
    assert {BODY.names[stray.joint] for stray in found} == {joint}
    assert set(np.concatenate([stray.verts for stray in found]).tolist()) == set(verts.tolist())
    assert near in {BODY.names[stray.near] for stray in found}


@pytest.mark.parametrize(
    ("joint", "near"),
    [
        ("upperarm_l", "chest"),
        ("thigh_l", "spine_01"),
        ("shin_l", "thigh_l"),
        ("index_01_l", "hand_l"),
        ("clavicle_r", "clavicle_l"),
        ("pelvis", "shin_l"),
    ],
)
def test_a_neighbour_and_what_a_skirt_hangs_on_are_fine(joint: str, near: str) -> None:
    assert told(given(joint, 0.5, skin_near(near, to=joint)[:COUNT])) == []


def test_a_little_weight_and_a_few_vertices_are_let_go() -> None:
    hip = skin_near("thigh_l")
    assert told(given("hand_l", 0.08, hip[:COUNT])) == []
    assert told(given("hand_l", 0.5, hip[:2])) == []


def test_skin_between_two_fingers_may_go_with_either() -> None:
    """Half way from bone to bone: nothing says whose it is."""
    verts = skin_near("index_03_l", to="middle_03_l")[:4]
    points = BODY.points.copy()
    points[verts, 2] = (BODY.at[column("index_03_l"), 2] + BODY.at[column("middle_03_l"), 2]) / 2
    weights = given("middle_03_l", 0.5, verts)
    assert told(weights, points) == []
    assert told(weights)


def test_the_belly_does_not_go_with_the_far_leg() -> None:
    belly = skin_near("pelvis")
    left = belly[BODY.points[belly, 0] > 5.0][:COUNT]
    assert {BODY.names[stray.joint] for stray in told(given("thigh_r", 0.5, left))} == {"thigh_r"}
    assert told(given("thigh_l", 0.5, left)) == []


def test_a_thing_one_joint_holds_all_over_is_fine() -> None:
    """The leg is a piece of its own, like a holster; here the hand carries all of it."""
    edges = np.stack([BODY.corners, np.roll(BODY.corners, -1)], axis=1)
    edges = np.delete(edges, np.cumsum(BODY.counts) - 1, axis=0)
    label = joined(edges, len(BODY.points))
    leg = np.flatnonzero(label == label[skin_near("thigh_l")[0]])
    assert told(given("hand_l", 1.0, leg)) == []
    assert told(given("hand_l", 1.0, leg[1:]))


def test_the_fix_names_joints_that_belong_there() -> None:
    verts = skin_near("thigh_l")[:COUNT]
    stray = told(given("hand_l", 0.5, verts))[0]
    assert "thigh_l" in stray.fix.holders
    assert not {"hand_l", "lowerarm_l"} & set(stray.fix.holders)
    zone = [int(vertex) for vertex in stray.fix.zone.removeprefix("vtx:").split(",")]
    assert set(zone) <= set(stray.verts.tolist())
    spread = np.linalg.norm(BODY.points[stray.verts][:, None] - BODY.points[zone], axis=2).min(
        axis=1
    )
    assert spread.max() <= stray.fix.grow
