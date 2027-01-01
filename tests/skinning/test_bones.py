"""Which joints hold flesh, on a limb with the extra joints real skeletons have."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.skinning.bones import Holding, Skeleton, hold, stood_in, vacancies
from bmaya_bridge.skinning.volume import Volume

from skinning.test_volume import box, cubes, together

LIMB = {
    "upper": ("", (0.3, 0, 0)),
    "lower": ("upper", (2, 0, 0)),
}


def body() -> Volume:
    return cubes(box((0, -0.5, -0.5), (4, 0.5, 0.5)))


def held(joints: dict[str, tuple[str, tuple[float, float, float]]], skip: str = "") -> Holding:
    return hold(skeleton_of(joints, skip), body())


def skeleton_of(
    joints: dict[str, tuple[str, tuple[float, float, float]]], skip: str = "", riding: str = ""
) -> Skeleton:
    names = list(joints)
    parents = [names.index(parent) if parent else -1 for parent, _ in joints.values()]
    at = np.array([place for _, place in joints.values()], float)
    skipped = frozenset(names.index(name) for name in skip.split(",") if name)
    driven = frozenset(names.index(name) for name in riding.split(",") if name)
    return Skeleton(names, np.array(parents), at, skipped, driven)


def carried(holding: Holding, joint: int) -> int:
    return int((holding.owner == joint).sum())


def test_a_last_joint_holds_the_flesh_up_to_the_tip() -> None:
    holding = held(LIMB)

    assert carried(holding, 0) and carried(holding, 1)
    assert not (holding.outside or holding.helpers or holding.ends)
    np.testing.assert_allclose(holding.radius, 0.5, atol=0.05)


def test_joints_on_another_joint_or_along_its_bone_hold_nothing() -> None:
    holding = held(
        {
            "upper": ("", (0.3, 0, 0)),
            "half": ("upper", (2, 0, 0)),
            "lower": ("upper", (2, 0, 0)),
            "twist": ("upper", (1.2, 0.02, 0)),
            "twin": ("lower", (2, 0, 0)),
            "hand": ("lower", (3.2, 0, 0)),
        }
    )

    assert holding.helpers == ["half", "twist", "twin"]
    assert all(carried(holding, joint) == 0 for joint in (1, 3, 4))
    assert all(carried(holding, joint) for joint in (0, 2, 5))


def test_a_half_joint_with_joints_of_its_own_leaves_the_bone_to_the_chain() -> None:
    helped = {
        **LIMB,
        "hand": ("lower", (3.2, 0, 0)),
        "half": ("upper", (2, 0, 0)),
        "fold": ("half", (2.1, 0.3, 0)),
        "cap": ("half", (2, -0.3, 0)),
    }
    holding = hold(skeleton_of(helped, riding="half,cap"), body())

    assert holding.helpers == ["half", "fold", "cap"]
    plain = held({**LIMB, "hand": ("lower", (3.2, 0, 0))})
    np.testing.assert_array_equal(holding.owner, plain.owner)


def test_the_last_bone_belongs_to_its_joint_and_not_to_the_half_joint_there() -> None:
    limb = {"upper": ("", (0.3, 0, 0)), "half": ("upper", (2, 0, 0)), "lower": ("upper", (2, 0, 0))}
    holding = hold(skeleton_of(limb, riding="half"), body())

    assert holding.helpers == ["half"] and carried(holding, 2)


def test_a_driven_copy_of_a_chain_is_no_helper_joint() -> None:
    chain = {**LIMB, "hand": ("lower", (3.2, 0, 0))}
    copied = {**chain, "copy": ("upper", (2, 0, 0)), "copy_hand": ("copy", (3.2, 0, 0))}
    skeleton = skeleton_of(copied, skip="lower,hand", riding="copy,copy_hand")

    assert carried(hold(skeleton, body()), 3)


def test_a_joint_at_the_tip_is_an_end_and_one_beside_the_body_is_outside() -> None:
    holding = held({**LIMB, "tip": ("lower", (3.9, 0, 0)), "strap": ("upper", (1, 2, 0))})

    assert holding.ends == ["tip"]
    assert held({**LIMB, "tip": ("lower", (3.9, 0.3, 0))}).ends == ["tip"], "beside the middle"
    assert holding.outside == ["strap"]
    assert carried(holding, 1)


def test_a_collarbone_leaves_the_neck_to_the_neck() -> None:
    chest = {"chest": ("", (0.3, 0, 0)), "collar": ("chest", (1.5, 0.2, 0))}
    arm = {**chest, "arm": ("collar", (1.5, -0.4, 0))}
    neck = {"neck": ("chest", (2, 0, 0)), "head": ("neck", (3.2, 0, 0))}
    along = body().at[:, 0]

    assert along[held(arm).owner == 1].max() > 3
    assert along[held({**arm, **neck}).owner == 1].max() < 1.8


def test_a_hip_over_a_root_on_the_floor_leaves_the_trunk_to_the_spine() -> None:
    """A tall body along x: the way from the root runs on through all of it."""
    tall = cubes(box((0, -0.5, -0.5), (9, 0.5, 0.5)))
    joints = {
        "root": ("", (-3, 0, 0)),
        "pelvis": ("root", (0.5, 0, 0)),
        "thigh": ("pelvis", (0.5, 0.3, 0)),
        "spine": ("pelvis", (0.7, -0.35, 0)),
        "chest": ("spine", (5, -0.35, 0)),
    }
    along = tall.at[:, 0]
    assert along[hold(skeleton_of(joints), tall).owner == 1].max() < 1.5


def test_a_skipped_joint_leaves_its_flesh_to_the_joint_above() -> None:
    hand = {**LIMB, "hand": ("lower", (3, 0.3, 0))}
    whole, skipped = held(hand), held(hand, skip="hand")

    assert carried(whole, 2)
    np.testing.assert_array_equal(skipped.owner, np.where(whole.owner == 2, 1, whole.owner))
    assert not (skipped.outside or skipped.ends or skipped.helpers)


def test_a_skipped_joint_gives_way_to_its_twin() -> None:
    twins = {**LIMB, "twin": ("upper", (2, 0, 0))}

    assert carried(held(twins, skip="lower"), 2)


ARM = {
    "chest": ("", (0.2, 0, 0)),
    "upper": ("chest", (1, 0, 0)),
    "lower": ("upper", (2.2, 0, 0)),
    "hand": ("lower", (3.3, 0, 0)),
}
DOUBLES = {
    **ARM,
    "half": ("chest", (1, 0, 0)),
    "whole": ("chest", (1, 0, 0)),
    "whole_lower": ("upper", (2.2, 0, 0)),
}


def test_a_double_takes_the_whole_bone_of_a_joint_that_is_not_in_the_skin() -> None:
    skeleton = skeleton_of(DOUBLES, skip="upper,lower")
    assert vacancies(skeleton, 4.0) == {1: [4, 5], 2: [6]}

    alone = hold(skeleton, body())
    filled = hold(stood_in(skeleton, {1: 5, 2: 6}), body())

    assert alone.passed_on == {1: 0, 2: 0}, "the chest holds the arm, and nobody says so"
    assert filled.helpers == ["half"] and not filled.passed_on
    owner = held(ARM).owner
    np.testing.assert_array_equal(filled.owner, np.select([owner == 1, owner == 2], [5, 6], owner))


def test_a_double_under_another_joint_stays_there_when_nothing_holds_the_chain_above() -> None:
    leg = {
        "body": ("", (0.2, 0, 0)),
        "pelvis": ("body", (0.6, 0, 0)),
        "root": ("", (-3, 0, 0)),
        "thigh": ("root", (1, 0, 0)),
        "shin": ("thigh", (3, 0, 0)),
        "double": ("pelvis", (1, 0, 0)),
    }
    skeleton = skeleton_of(leg, skip="root,thigh")

    found = stood_in(skeleton, {3: 5})

    assert found.parents.tolist() == [-1, 0, -1, 5, 5, 1]


def test_only_a_joint_that_a_chain_needs_is_vacant() -> None:
    twin_chain = {**ARM, "copy": ("chest", (1, 0, 0)), "copy_lower": ("copy", (2.2, 0, 0))}
    assert not vacancies(skeleton_of(twin_chain, skip="copy"), 4.0)
    socket = {**ARM, "socket": ("hand", (3.3, 0, 0)), "weapon": ("socket", (3.3, 2, 0))}
    assert not vacancies(skeleton_of(socket, skip="socket,weapon"), 4.0)


def test_a_bone_runs_through_an_offset_joint() -> None:
    offset = {
        "chest": ("", (0.2, 0, 0)),
        "offset": ("chest", (1, 0, 0)),
        "upper": ("offset", (1, 0, 0)),
        "lower": ("upper", (2.2, 0, 0)),
        "hand": ("lower", (3.3, 0, 0)),
    }
    owner = held(ARM).owner

    found = held(offset)

    assert found.helpers == ["offset"]
    np.testing.assert_array_equal(found.owner, np.where(owner > 0, owner + 1, owner))


def test_a_toe_joint_holds_every_toe_though_the_ankle_points_it_into_the_floor() -> None:
    toes = [box((4, 0, z), (6, 0.8, z + 0.6)) for z in (0, 1.1, 2.2)]
    foot = cubes(together(box((0, 0, 0), (4.1, 0.8, 2.8)), *toes))
    joints = {
        "calf": ("", (0.3, 4, 1.4)),
        "ankle": ("calf", (0.5, 0.7, 1.4)),
        "ball": ("ankle", (3.6, 0.3, 1.4)),
    }

    holding = hold(skeleton_of(joints), foot)

    for z in (0.3, 1.4, 2.5):
        tip = np.linalg.norm(foot.at - (5.6, 0.4, z), axis=1).argmin()
        assert holding.owner[tip] == 2, z
