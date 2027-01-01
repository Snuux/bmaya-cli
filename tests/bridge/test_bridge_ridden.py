"""Which driven joints of a rig are helpers, told by how they turn."""

from __future__ import annotations

from collections.abc import Callable

import body_sample
import numpy as np
import pytest
from bmaya_bridge import ridden
from bmaya_bridge.bodyposes import carried, turned

BODY = body_sample.roles(body_sample.body())
Turn = Callable[[np.ndarray], np.ndarray]


def rig_with(over: str, place: str, share: float, turn: Turn, aside: float = 0.0) -> list[str]:
    """What is known of a rig with one more driven joint: under `over`, that `share` of the way
    to `place`. It does `turn` of what the leader does, and moves aside by so many cm."""
    parent, end = BODY.roles[over], BODY.roles[place]
    ends = [np.array(BODY.joints[joint].at) for joint in (parent, end)]
    at = ends[0] + share * (ends[1] - ends[0])
    joint = BODY.joints[0]._replace(
        path="|driven", name="driven", parent=parent, at=tuple(at), skins=False, rides=True
    )
    body = BODY._replace(joints=[*BODY.joints, joint])
    trials = []
    for axis in np.eye(3):
        whole = turned(axis, ridden.TRIED)
        moves = carried(BODY, dict.fromkeys(ridden.leaders(body), whole))
        local = np.eye(4)
        local[:3, :3] = turn(whole)
        local[3, :3] = at - at @ local[:3, :3] + aside * axis
        trials.append(np.concatenate([moves, (local @ moves[parent])[None]]))
    return [f"{helper.place} {helper.share:.2f}" for helper in ridden.known(body, trials)]


def part(share: float) -> Turn:
    return lambda whole: turned(whole_axis(whole), share * ridden.TRIED)


def whole_axis(whole: np.ndarray) -> np.ndarray:
    return np.array(
        [whole[1, 2] - whole[2, 1], whole[2, 0] - whole[0, 2], whole[0, 1] - whole[1, 0]]
    )


def rolled(bone: str, end: str, share: float) -> Turn:
    line = np.subtract(BODY.joints[BODY.roles[end]].at, BODY.joints[BODY.roles[bone]].at)
    axis = line / np.linalg.norm(line)
    return lambda whole: turned(axis, share * ridden.angle_about(whole, axis))


def test_a_joint_that_takes_half_of_a_bend_is_a_half_joint() -> None:
    assert rig_with("arm_l", "forearm_l", 1.0, part(0.5)) == ["elbow_l 0.50"]
    assert rig_with("thigh_r", "shin_r", 1.0, part(0.5)) == ["knee_r 0.50"]


@pytest.mark.parametrize(("share", "aside"), [(1.0, 0.0), (0.1, 0.0), (0.5, 3.0)])
def test_a_joint_at_a_bend_that_moves_otherwise_is_not(share: float, aside: float) -> None:
    assert rig_with("arm_l", "forearm_l", 1.0, part(share), aside) == []


def test_joints_along_a_bone_are_known_by_their_share_of_the_roll() -> None:
    forearm = rolled("forearm_l", "hand_l", 0.3)
    assert rig_with("forearm_l", "hand_l", 0.4, forearm) == ["twist_forearm_l_1 0.30"]
    arm = rolled("arm_l", "forearm_l", -1.0)
    assert rig_with("arm_l", "forearm_l", 0.0, arm) == ["twist_arm_l_1 -1.00"]
    assert rig_with("forearm_l", "hand_l", 0.4, part(0.3)) == [], "it bends too"
