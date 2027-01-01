"""How many bends lie between two joints of a skeleton: which skin may meet at a bend, and which
joint has no business with a part of the body. No maya import.
"""

from __future__ import annotations

import numpy as np

from bmaya_bridge.bodyroles import SIDES, Body

NEVER = 99
"""Bends between joints of two skeletons."""
SAME_BEND = 3e-3
"""Joints nearer to each other than this share of the skeleton's size stand at one bend."""


def digits_of(body: Body) -> list[list[int]]:
    """The fingers and the thumbs, each from its first joint to its last."""
    chains = [chain for side in SIDES for chain in body.fingers.get(side, [])]
    return chains + [body.thumbs[side] for side in SIDES if body.thumbs.get(side)]


def trunk_of(body: Body) -> set[int]:
    """The spine with the pelvis, the neck and the clavicles, without the head."""
    pelvis, head = (body.roles.get(role, -1) for role in ("pelvis", "head"))
    return {*body.spine, *body.neck, *joints_in(body, "clavicle"), pelvis} - {head}


def bending(body: Body) -> set[int]:
    """The joints a limb really bends at. Not among them: twist joints, half joints and pieces of
    a split bone, the bones inside the palm, nor a joint without a role that stands at the place
    of one with a role, stands alone outside the skeleton, or carries nothing on beside a chain
    that goes on, like a breast or a jaw."""
    joints = body.joints
    carries = [False] * len(joints)
    for index in reversed(range(len(joints))):
        over = joints[index].parent
        if over >= 0 and (joints[index].skins or carries[index]):
            carries[over] = True
    forked = {-1} | {joint.parent for index, joint in enumerate(joints) if carries[index]}
    chained = [
        index for index in body.unknown if carries[index] or joints[index].parent not in forked
    ]
    digits = [joint for chain in digits_of(body) for joint in chain]
    known = {*body.roles.values(), *body.spine, *body.neck, *digits}
    near = beside(body)[:, sorted(known)].any(axis=1)
    return known | {index for index in chained if not near[index]} - palm_of(body)


def beside(body: Body) -> np.ndarray:
    """(joints, joints): whether the two stand at one place."""
    at = np.array([joint.at for joint in body.joints])
    size = float(np.linalg.norm(np.ptp(at, axis=0)))
    return np.linalg.norm(at[:, None] - at, axis=2) <= SAME_BEND * size


def palm_of(body: Body) -> set[int]:
    """The joints between a hand and the first joint of each finger."""
    hands = joints_in(body, "hand")
    found = set()
    for chain in digits_of(body):
        over = body.joints[chain[0]].parent
        while over >= 0 and over not in hands:
            found.add(over)
            over = body.joints[over].parent
    return found


def standing_for(body: Body) -> np.ndarray:
    """(joints, joints): the joints that bend for each one. Such a joint stands for itself, a
    helper for the one it hangs on, and a half joint for the one at its place too: it lies
    between the two. A helper apart from the skeleton goes with the joint nearest to it."""
    at = np.array([joint.at for joint in body.joints])
    near = beside(body)
    own = np.array(sorted(bending(body)), int)
    out = np.eye(len(at), dtype=bool)
    if not len(own):
        return out
    over = np.array([bent_over(body, index, own) for index in range(len(at))])
    for index in np.setdiff1d(np.arange(len(at)), own).tolist():
        if over[index] >= 0:
            out[index, own] = near[index, own] & (over[own] == over[index])
            out[index, over[index]] = True
        else:
            out[index, own[np.linalg.norm(at[own] - at[index], axis=1).argmin()]] = True
        out[index, index] = False
    return out


def bent_over(body: Body, index: int, own: np.ndarray) -> int:
    """The nearest of the joints `own` over this one, or -1."""
    index = body.joints[index].parent
    while index >= 0 and index not in own:
        index = body.joints[index].parent
    return index


def bends_between(body: Body) -> np.ndarray:
    """(joints, joints): how many bends the way along the skeleton has. The trunk bends a little
    at every joint, so it is one part, and the arm hangs on it, not on the clavicle alone."""
    count = len(body.joints)
    costs = bending(body) - trunk_of(body)
    out = np.zeros((count, count), int)
    # Parents stand before their children, so the way to any joint before this one goes over
    # its parent.
    for index, joint in enumerate(body.joints):
        way = NEVER if joint.parent < 0 else out[joint.parent, :index] + (index in costs)
        out[index, :index] = way
        out[:index, index] = way
    return out


def folds_of(body: Body) -> np.ndarray:
    """(joints, joints): whether skin of the two that meets is the fold of a bend, which is
    normal: at most one bend lies between them, or they are one finger. So the shin folds on the
    thigh, the upper arm on the chest, the thigh on the belly and the palm on the first bone of a
    finger. A shin on the buttock, two thighs, a fingertip in the palm and two lids are parts
    that met.
    The far end of the trunk is no fold either: a thigh on the chest, an upper arm on the
    pelvis."""
    out = bends_between(body) <= 1
    for chain in digits_of(body):
        out[np.ix_(chain, chain)] = True

    roles = body.roles
    top = [*body.spine[1:][-1:], *body.neck, *joints_in(body, "clavicle")]
    far = (
        (joints_in(body, "thigh"), top),
        (joints_in(body, "arm"), [roles["pelvis"]] if "pelvis" in roles else []),
    )
    for limbs, ends in far:
        out[np.ix_(limbs, ends)] = False
        out[np.ix_(ends, limbs)] = False
    stands = standing_for(body)
    return ((stands @ out @ stands.T) > 0) & ~apart_on_face(body)


def apart_on_face(body: Body) -> np.ndarray:
    """(joints, joints): two joints under the head, neither of them right under the other."""
    head = body.roles.get("head", -1)
    parents = np.array([joint.parent for joint in body.joints])
    face = np.zeros(len(parents), bool)
    for index, over in enumerate(parents):
        face[index] = over >= 0 and (over == head or face[over])
    linked = parents[:, None] == np.arange(len(parents))
    return face[:, None] & face & ~(linked | linked.T | np.eye(len(parents), dtype=bool))


def joints_in(body: Body, role: str) -> list[int]:
    """The joints of both sides that have the role."""
    names = [f"{role}_{side}" for side in SIDES]
    return [body.roles[name] for name in names if name in body.roles]
