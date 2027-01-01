"""Skin that follows a joint of another part of the body: a hip that goes with the hand beside it,
one thigh with the other, the chest at the armpit with the forearm. No maya import.

A joint has no business with skin when two bends and more lie between it and the bone the skin is
on, or when it belongs to a limb of the other side, and it is clearly farther off than that bone.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.bendadvice import Advice, keeper, limb_of
from bmaya_bridge.bendcheck import Homes
from bmaya_bridge.bodyparts import bends_between, digits_of
from bmaya_bridge.bodyroles import SIDES, Body
from bmaya_bridge.sections import joined

# The finished skins of four bodies show two vertices over these limits at most.
HELD = 0.2
"""Skin with this much of its weight on such joints is told."""
ASIDE = 1.5
"""They are this many times farther from it than its own bone."""
APART = 2
MIDDLE = 0.02
"""Nearer to the middle than this share of the skeleton's height skin has no side."""
FEWEST = 3
"""Fewer vertices than this are a slip at a border, not a fault."""
SLIGHT = 0.05
"""And so much is mended along with them."""
ONE = 0.99
"""A piece that one joint holds by more than this all over is a thing on the body."""
GROW = 0.5
"""How far --fix grows, in distances from the skin to its bone."""
SPOTS = 40
"""The zone is written down as so many vertices at most; it grows to take the others in."""
HOLDS = 0.1
"""A joint with this much of the skin round the zone goes into --bones."""
HOLDERS = 6


class Stray(NamedTuple):
    """Skin at home with the joint `near` that follows `joint` and others of its limb. `verts`
    are those held too much, the worst first, `most` the greatest share. `fix` mends it."""

    joint: int
    near: int
    verts: np.ndarray
    most: float
    fix: Advice


class Ties(NamedTuple):
    """For every joint the one of the body it goes with, -1 for a tail or a sword, and its limb
    or finger. The trunk has no name: its joints, the clavicles too, may hold skin anywhere."""

    joint: np.ndarray
    part: list[str]


def ties_of(body: Body) -> Ties:
    digits = {joint: number for number, chain in enumerate(digits_of(body)) for joint in chain}
    known = {*body.roles.values(), *body.spine, *body.neck, *digits}
    tied = np.arange(len(body.joints))
    for index, joint in enumerate(body.joints):
        if index in known:
            continue
        strange = index in body.unknown or joint.parent < 0
        tied[index] = -1 if strange else tied[joint.parent]

    limbs = [limb_of(body, index) for index in range(len(body.joints))]
    part = [f"{limb} {digits[i]}" if i in digits else limb for i, limb in enumerate(limbs)]
    return Ties(tied, part)


def strangers(body: Body) -> np.ndarray:
    """(joints, joints): the second has no business with the skin of the first. Cloth may hang
    from any joint over its place. In a palm the bones are short, so skin there may go with the
    first two of a finger, and that of a finger with the first one of the next."""
    bends = bends_between(body)
    digits = [joint for chain in digits_of(body) for joint in chain]
    needed = np.full(bends.shape, APART)
    for side in SIDES:
        hand = body.roles.get(f"hand_{side}", -1)
        own = [joint for joint in digits if hand in over(body, joint)]
        needed[np.ix_(own, own)] += 2
        needed[own, hand] += 1
        needed[hand, own] += 1
    out = bends >= needed
    for index in range(len(body.joints)):
        out[index, over(body, index)] = False
    return out


def over(body: Body, joint: int) -> list[int]:
    found = []
    while (joint := body.joints[joint].parent) >= 0:
        found.append(joint)
    return found


def far_side(body: Body, points: np.ndarray, limbs: np.ndarray) -> np.ndarray:
    """(vertices, joints): the skin is across the middle of the body from the limb."""
    at = np.array([joint.at for joint in body.joints])
    trunk = [body.roles[role] for role in ("pelvis", "chest") if role in body.roles]
    out = np.zeros((len(points), len(limbs)), bool)
    if not trunk:
        return out
    least = MIDDLE * float(np.ptp(at @ body.up))
    for side in SIDES:
        across = (points - at[trunk[0]]) @ body.out[side] < -least
        out[np.ix_(across, np.char.endswith(limbs, f"_{side}"))] = True
    return out


def bone_gaps(homes: Homes) -> np.ndarray:
    """(vertices, joints): how far the nearest bone of each joint is. A hand without fingers has
    no bone here, so it goes with the forearm."""
    starts = [segment.start for segment in homes.segments]
    out = np.full((len(homes.points), len(homes.body.joints)), np.inf)
    for index in range(len(homes.body.joints)):
        holder = next((joint for joint in [index, *over(homes.body, index)] if joint in starts), -1)
        own = [bone for bone, start in enumerate(starts) if start == holder]
        if own:
            out[:, index] = homes.gaps[:, own].min(axis=1)
    return out


class Look:
    """Which joints have no business with each vertex, given the bones it may be on."""

    def __init__(self, homes: Homes, weights: np.ndarray) -> None:
        body = homes.body
        self.homes = homes
        self.ties = ties_of(body)
        self.starts = np.array([segment.start for segment in homes.segments])
        self.strangers = strangers(body)
        self.limbs = np.array([part.partition(" ")[0] for part in self.ties.part])
        self.across = far_side(body, homes.points, self.limbs)
        self.gaps = bone_gaps(homes)

        self.shares = np.zeros_like(weights)
        for index, joint in enumerate(self.ties.joint.tolist()):
            if joint >= 0 and self.ties.part[joint]:
                self.shares[:, joint] += weights[:, index]

    def strange(self, bones: np.ndarray) -> np.ndarray:
        """(vertices, joints): how much weight a joint has that is strange to any of `bones`, a
        mask of (vertices, bones)."""
        out = np.zeros_like(self.shares)
        limbs = self.limbs[self.starts]
        for joint in np.flatnonzero(self.shares.max(axis=0, initial=0.0) > 0.0).tolist():
            held = np.flatnonzero(self.shares[:, joint] > 0.0)
            others = (limbs != self.limbs[joint]) & self.across[held, joint, None]
            able = self.strangers[self.starts, joint] | others
            near = np.where(bones[held] & able, self.homes.gaps[held], np.inf).min(axis=1)
            told = held[self.gaps[held, joint] > ASIDE * near]
            out[told, joint] = self.shares[told, joint]
        return out


def astray(homes: Homes, weights: np.ndarray) -> list[Stray]:
    """What follows joints of another part, the most vertices first. `weights` has a column per
    joint of the body."""
    look = Look(homes, weights)
    rows = np.arange(len(homes.points))
    may_be = homes.rivals()
    may_be[rows, homes.behind.argmin(axis=1)] = True
    asked = look.strange(may_be).sum(axis=1) > SLIGHT
    if not asked.any():
        return []

    home = homes.nearest(asked)
    at_home = np.zeros_like(may_be)
    at_home[rows, home] = True
    strange = look.strange(at_home)
    strange[things(homes, weights)] = 0.0
    owner = look.starts[home]
    groups: dict[tuple[str, int], list[int]] = {}
    for vertex in np.flatnonzero(strange.sum(axis=1) > SLIGHT).tolist():
        joint, near = int(strange[vertex].argmax()), int(owner[vertex])
        # Away from a hand its fingers are one limb with it.
        same = look.limbs[joint] == look.limbs[near]
        part = look.ties.part[joint] if same else look.limbs[joint]
        groups.setdefault((part, near), []).append(vertex)

    found = []
    for (_, near), held in groups.items():
        among = np.array(held)
        share = strange[among].sum(axis=1)
        verts = among[np.argsort(-share, kind="stable")][: int((share > HELD).sum())]
        if len(verts) < FEWEST:
            continue
        joint = int(strange[verts].sum(axis=0).argmax())
        allowed = ~np.isin(look.ties.joint, np.flatnonzero(look.strangers[near]))
        fix = mended(homes, weights * allowed, strange, among, near)
        found.append(Stray(joint, near, verts, float(share.max()), fix))
    return sorted(found, key=lambda stray: -len(stray.verts))


def things(homes: Homes, weights: np.ndarray) -> np.ndarray:
    """A mask of the vertices of pieces that one joint holds all over: a sword, a button."""
    label = joined(homes.triangles[:, [0, 1, 1, 2]].reshape(-1, 2), len(homes.points))
    strongest = weights.argmax(axis=1)
    alone = (weights.max(axis=1) > ONE) & (strongest == strongest[label])
    whole = np.ones(len(label), bool)
    whole[label[~alone]] = False
    return whole[label]


def mended(
    homes: Homes, weights: np.ndarray, strange: np.ndarray, among: np.ndarray, near: int
) -> Advice:
    """The zone is a few of the vertices, as far apart as it grows; its joints are the one the
    skin is on and those of `weights` that hold the skin round it."""
    body = homes.body
    points = homes.points[among]
    grow = GROW * float(np.median(np.min(homes.gaps[among], axis=1)))
    spots = spread(points, grow / 2.0)
    while len(spots) > SPOTS:
        grow *= 1.25
        spots = spread(points, grow / 2.0)

    around = np.zeros(len(weights), bool)
    for spot in spots:
        around |= np.linalg.norm(homes.points - points[spot], axis=1) < 2.0 * grow
    around &= strange.sum(axis=1) == 0.0
    joints = [keeper(homes, weights, near)]
    if around.any():
        rows = weights[around]
        order = np.argsort(-rows.mean(axis=0), kind="stable").tolist()
        joints += [joint for joint in order if rows[:, joint].mean() >= HOLDS]
    joints = [joint for joint in dict.fromkeys(joints) if body.joints[joint].skins][:HOLDERS]
    zone = "vtx:" + ",".join(str(vertex) for vertex in sorted(among[spots].tolist()))
    return Advice("", {}, zone, grow, tuple(body.joints[joint].name for joint in joints))


def spread(points: np.ndarray, reach: float) -> list[int]:
    """A few of the points, so that each of them lies within `reach` of one."""
    left = np.ones(len(points), bool)
    found = []
    while left.any():
        found.append(int(left.argmax()))
        left &= np.linalg.norm(points - points[found[-1]], axis=1) > reach
    return found
