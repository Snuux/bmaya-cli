"""Where the wide passage of the volume weights goes over the softened ones."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.skinning.passages import PULLED, arms, body_of, widened

from skinning.figure import skeleton

LIMB = 0.05


AXES = [2, 0, 1]
"""The figure turned so that Z is up."""


def z_up(figure: Skeleton) -> Skeleton:
    return Skeleton(figure.names, figure.parents, figure.at[:, AXES], up=2)


def turning(figure: Skeleton) -> dict[str, int]:
    return arms(*body_of(figure))


def taken(
    spot: tuple[float, float, float], joint: str, edge: float, figure: Skeleton | None = None
) -> float:
    """How much of the wide passage a vertex takes that far from the joint, in limb radii."""
    figure = figure or skeleton(0.0)
    at = figure.at[figure.names.index(joint)]
    points = np.array([at, at + LIMB * np.array(spot)])
    root, own = 0, figure.names.index(joint)
    soft, wide = np.zeros((2, 2, len(figure.names)))
    soft[:, root] = 1
    wide[:, own] = 1
    full = np.full(2, edge * LIMB)
    return float(
        widened(points, full, figure, turning(figure), soft, wide, np.full(2, LIMB))[1, own]
    )


def test_the_top_of_a_shoulder_is_widened_as_far_as_the_mesh_is_coarse() -> None:
    assert taken((0, 1, 0), "arm_l", 0.8) == pytest.approx(1)
    assert 0 < taken((0, 1, 0), "arm_l", 0.4) < 0.6
    assert taken((0, 1, 0), "arm_l", 0.1) == 0


def test_the_armpit_and_the_wrist_take_a_part_on_any_mesh() -> None:
    for edge in (0.1, 0.8):
        assert taken((0, -1, 0), "arm_r", edge) == pytest.approx(PULLED)
        assert taken((1, 0, 0), "hand_r", edge) == pytest.approx(PULLED)


def test_the_rest_of_the_body_keeps_its_softened_weights() -> None:
    assert taken((0, 1, 0), "shin_l", 0.8) == 0
    assert taken((0, 0, 1), "spine", 0.8) == 0


def test_a_hand_on_the_hip_takes_nothing_of_the_leg() -> None:
    figure = skeleton(0.0)
    hand, leg, hips = (figure.names.index(name) for name in ("hand_l", "thigh_l", "hips"))
    soft, wide = np.zeros((2, 1, len(figure.names)))
    soft[0, hand] = 1
    wide[0, [hand, hips, leg]] = 0.4, 0.1, 0.5

    spot, size = figure.at[[hand]], np.full(1, LIMB)
    found = widened(spot, size, figure, turning(figure), soft, wide, size)[0]
    assert found[leg] == 0
    assert found[hips] == pytest.approx(PULLED * 0.2)
    assert found.sum() == pytest.approx(1)


def test_up_is_the_axis_of_the_scene() -> None:
    turned = z_up(skeleton(0.0))

    assert list(turning(turned)) == ["arm_l", "arm_r", "hand_l", "hand_r"]
    assert taken((0, 0, 1), "arm_l", 0.8, turned) == pytest.approx(1)
    assert taken((0, 0, -1), "arm_l", 0.8, turned) == pytest.approx(PULLED)


def test_a_parent_may_be_listed_after_its_child() -> None:
    figure = skeleton(0.0)
    last = len(figure.names) - 1
    back = Skeleton(
        figure.names[::-1],
        np.array([last - up if up >= 0 else -1 for up in figure.parents[::-1]]),
        figure.at[::-1],
    )

    assert turning(back) == {role: last - joint for role, joint in turning(figure).items()}


def test_a_skeleton_without_arms_is_left_alone() -> None:
    assert turning(Skeleton(["upper", "lower"], np.array([-1, 0]), np.eye(3)[:2])) == {}
