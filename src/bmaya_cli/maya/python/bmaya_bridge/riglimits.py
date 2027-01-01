"""What a limb does while its control goes past its reach and back: joints that leave their
parent, joints that jump, a pose that does not come back. No maya import.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import NamedTuple

import numpy as np

PULLED = "pulled"
JUMP = "jump"
NOT_BACK = "not_back"

REACH = 1.3
"""How far a control travels, in lengths of its limb."""
STEPS = 24
TURN = 120.0
TURN_STEPS = 12
ROUND = 150.0
"""A pole goes this far round to each side: at a half turn any joint that shares out the twist of
a limb turns over."""
ROUND_STEPS = 15
HALVINGS = 3
"""A step in which a joint moves much is cut in half this often: a limb that opens fast slows
down with the step, a flip stays as large as it was."""

# Shares of the length of the limb.
LEAST_PULL = 0.01
MOST_ASIDE = 0.1
LEAST_JUMP = 0.1
LEAST_DRIFT = 0.01
STRAIGHT = 0.995
# Below this Maya's own IK leaves the plane of the pole and swings back when the limb opens.
FOLDED = 0.25
FOLD_MARGIN = 0.05
LEAST_TURN = 45.0
LEAST_TURN_DRIFT = 5.0
# How unlike the bones of an evenly stretched limb may be.
EVEN = 0.03
STRETCHED = 0.005


class Limb(NamedTuple):
    """The joints a control moves. `parents` are indices into them, -1 for none, `sockets` where
    each joint stands in its parent's space, `chains` the runs of joints from the top of the limb
    to its end, the longest first, `spans` per chain which joints are on it or right under it,
    `length` the length of the longest chain, and `aside` the joints that the turn of another one
    is meant to move off their place."""

    parents: np.ndarray
    sockets: np.ndarray
    chains: list[list[int]]
    spans: list[np.ndarray]
    length: float
    aside: np.ndarray


class Pose(NamedTuple):
    """Where the joints are and their axes as rows, without scale."""

    at: np.ndarray
    axes: np.ndarray


class Find(NamedTuple):
    """One place where the limb fails: the joint, how far it is off, how far it turned in degrees
    and where the control was. `was` is the pose it should be compared with, `start` where a pull
    begins, `step` how far the control went in a jump, `returning` that it was on its way back."""

    what: str
    joint: int
    size: float
    degrees: float
    offset: float
    was: Pose
    now: Pose
    start: float = 0.0
    step: float = 0.0
    returning: bool = False


class Trip(NamedTuple):
    finds: list[Find]
    pull: float
    stretch: float
    end: Pose
    aside: np.ndarray


def pose_of(matrices: np.ndarray) -> Pose:
    """World matrices in Maya's row order."""
    axes = matrices[:, :3, :3]
    sizes = np.linalg.norm(axes, axis=2, keepdims=True)
    return Pose(matrices[:, 3, :3], axes / np.maximum(sizes, 1e-12))


def limb_of(
    rest: Pose, parents: list[int], chains: list[list[int]], aside: Collection[int] = ()
) -> Limb:
    over = np.array(parents, dtype=int)
    apart = rest.at - rest.at[over]
    sockets = np.einsum("nij,nj->ni", rest.axes[over], apart)
    sockets[over < 0] = 0.0
    chains = sorted(chains, key=lambda chain: -length_of(rest, chain))
    spans = [np.isin(np.arange(len(over)), chain) | np.isin(over, chain) for chain in chains]
    meant = np.isin(np.arange(len(over)), list(aside))
    return Limb(over, sockets, chains, spans, length_of(rest, chains[0]), meant)


def bones_of(pose: Pose, chain: list[int]) -> np.ndarray:
    return np.linalg.norm(np.diff(pose.at[chain], axis=0), axis=1)


def length_of(pose: Pose, chain: list[int]) -> float:
    return float(bones_of(pose, chain).sum())


def turned(one: Pose, other: Pose) -> np.ndarray:
    """How far every joint turned between two poses, in degrees."""
    trace = np.einsum("nij,nij->n", one.axes, other.axes)
    return np.degrees(np.arccos(np.clip((trace - 1.0) / 2.0, -1.0, 1.0)))


def moved(one: Pose, other: Pose) -> np.ndarray:
    return np.linalg.norm(one.at - other.at, axis=1)


def stretch_of(pose: Pose, limb: Limb, chain: list[int]) -> float:
    """How many times longer the chain is than at rest when all of its bones grew alike, else 1."""
    if len(chain) < 3:
        return 1.0
    rest = np.linalg.norm(limb.sockets[chain[1:]], axis=1)
    if rest.min() < LEAST_PULL * limb.length:
        return 1.0
    ratios = bones_of(pose, chain) / rest
    even = float(ratios.max() - ratios.min()) <= EVEN * float(ratios.max())
    if not even or abs(float(ratios.mean()) - 1.0) <= STRETCHED:
        return 1.0
    return float(ratios.mean())


def gaps(pose: Pose, limb: Limb) -> tuple[np.ndarray, float]:
    """How far each joint is from its place on its parent, and the even stretch of the limb,
    which moves that place along."""
    held = limb.parents >= 0
    over = np.where(held, limb.parents, 0)
    offsets = np.einsum("nj,nji->ni", limb.sockets, pose.axes[over])
    apart = pose.at - pose.at[over]
    off = np.linalg.norm(apart - offsets, axis=1)
    stretch = 1.0
    for chain in limb.chains:
        found = stretch_of(pose, limb, chain)
        if found != 1.0:
            off = np.minimum(off, np.linalg.norm(apart - offsets * found, axis=1))
            stretch = max(stretch, found)
    return np.where(held, off, 0.0), stretch


def folded(pose: Pose, limb: Limb) -> np.ndarray:
    """The joints of the chains that are closed so far that the end is at the top, where the way
    a limb points turns round at once in any rig."""
    found = np.zeros(len(limb.parents), dtype=bool)
    for chain, span in zip(limb.chains, limb.spans, strict=True):
        bones = np.linalg.norm(limb.sockets[chain[1:]], axis=1)
        length = float(bones.sum())
        core = max(0.0, 2.0 * float(bones.max()) - length)
        reach = float(np.linalg.norm(pose.at[chain[-1]] - pose.at[chain[0]]))
        if len(chain) > 2 and reach < max(FOLDED * length, core + FOLD_MARGIN * length):
            found |= span
    return found


def straight(pose: Pose, limb: Limb) -> np.ndarray:
    """The joints of the chains that are open all the way: their axes may turn round their line."""
    found = np.zeros(len(limb.parents), dtype=bool)
    for chain, span in zip(limb.chains, limb.spans, strict=True):
        reach = float(np.linalg.norm(pose.at[chain[-1]] - pose.at[chain[0]]))
        if len(chain) > 2 and reach >= STRAIGHT * length_of(pose, chain):
            found |= span
    return found


def turns_between(one: Pose, other: Pose, limb: Limb) -> np.ndarray:
    return np.where(straight(one, limb) & straight(other, limb), 0.0, turned(one, other))


def leap(one: Pose, other: Pose, limb: Limb, own: float = 0.0) -> tuple[float, int]:
    """The largest move between two poses, 1 where it starts to be a jump, and its joint. `own` is
    how far the control went meanwhile."""
    moves = np.maximum(moved(one, other) - own, 0.0) / (LEAST_JUMP * limb.length)
    turns = turns_between(one, other, limb) / LEAST_TURN
    shut = folded(one, limb) | folded(other, limb)
    moves = np.where(shut, 0.0, moves)
    turns = np.where(shut, 0.0, turns)
    worst = moves if moves.max() >= 1.0 else turns
    return max(float(moves.max()), float(turns.max())), int(worst.argmax())


def flip(
    pose_at: Callable[[float], Pose], limb: Limb, low: float, high: float, linear: bool
) -> Find | None:
    """The jump between two places of the control, or None when it melts away in smaller steps."""
    before = pose_at(low)
    after = pose_at(high)
    for _ in range(HALVINGS):
        middle = (low + high) / 2.0
        between = pose_at(middle)
        if leap(before, between, limb)[0] > leap(between, after, limb)[0]:
            high, after = middle, between
        else:
            low, before = middle, between
    size, joint = leap(before, after, limb, abs(high - low) if linear else 0.0)
    if size < 1.0:
        return None
    distance = float(moved(before, after)[joint])
    degrees = float(turned(before, after)[joint])
    return Find(JUMP, joint, distance, degrees, high, before, after, step=high - low)


def travel(
    pose_at: Callable[[float], Pose], limb: Limb, offsets: list[float], linear: bool
) -> Trip:
    """Takes the control through `offsets`, from 0 to the last, and back. `linear` offsets are
    lengths, others are degrees."""
    there = [pose_at(offset) for offset in offsets]
    back = [pose_at(offset) for offset in reversed(offsets[:-1])][::-1]

    finds = []
    pull, stretch, found, aside = pulled(there, limb, offsets)
    if found:
        finds.append(found)

    jumps = []
    for index in range(1, len(offsets)):
        if leap(there[index - 1], there[index], limb)[0] >= 1.0:
            jumps.append(flip(pose_at, limb, offsets[index - 1], offsets[index], linear))
    finds += sorted((each for each in jumps if each), key=lambda each: -rank(each, limb))[:1]

    drifts = []
    for offset, one, other in zip(offsets, there, back, strict=False):
        drift = drifted(one, other, limb)
        if drift:
            joint, distance, degrees = drift
            drifts.append(
                Find(NOT_BACK, joint, distance, degrees, offset, one, other, returning=True)
            )
    finds += sorted(drifts, key=lambda each: -rank(each, limb))[:1]
    return Trip(finds, pull, stretch, there[-1], aside)


def pulled(
    there: list[Pose], limb: Limb, offsets: list[float]
) -> tuple[float, float, Find | None, np.ndarray]:
    """The largest gap of the trip, the largest even stretch, the gap as a find, and how far each
    joint went aside that is meant to."""
    each_gap, stretches = zip(*(gaps(pose, limb) for pose in there), strict=True)
    off = np.array(each_gap)
    stretch = max(stretches)
    meant = limb.aside & (off.max(axis=0) <= MOST_ASIDE * limb.length)
    aside = np.where(meant, off.max(axis=0), 0.0)
    off = np.where(meant, 0.0, off)
    largest = off.max(axis=1).tolist()
    index = int(np.argmax(largest))
    least = LEAST_PULL * limb.length
    if largest[index] < least:
        return largest[index], stretch, None, aside
    joint = int(off[index].argmax())
    start = next(offset for offset, size in zip(offsets, largest, strict=True) if size >= least)
    find = Find(
        PULLED, joint, largest[index], 0.0, offsets[index], there[0], there[index], start=start
    )
    return largest[index], stretch, find, aside


def drifted(one: Pose, other: Pose, limb: Limb) -> tuple[int, float, float] | None:
    shut = folded(one, limb) | folded(other, limb)
    moves = np.where(shut, 0.0, moved(one, other))
    turns = np.where(shut, 0.0, turns_between(one, other, limb))
    off = np.maximum(moves / (LEAST_DRIFT * limb.length), turns / LEAST_TURN_DRIFT)
    if off.max() < 1.0:
        return None
    joint = int(moves.argmax() if moves.max() >= LEAST_DRIFT * limb.length else turns.argmax())
    return joint, float(moves[joint]), float(turns[joint])


def rank(find: Find, limb: Limb) -> float:
    """How bad a find is: a share of the limb, or of a half turn for a joint that only turned."""
    return max(find.size / limb.length, find.degrees / 360.0 if find.what != PULLED else 0.0)


def steps(end: float, count: int) -> list[float]:
    return [end * index / count for index in range(count + 1)]


def circle(at: np.ndarray, start: np.ndarray, end: np.ndarray, degrees: float) -> np.ndarray:
    """A point carried round the line from `start` to `end`."""
    line = (end - start) / np.linalg.norm(end - start)
    middle = start + line * float((at - start) @ line)
    out = at - middle
    angle = np.radians(degrees)
    return middle + out * np.cos(angle) + np.cross(line, out) * np.sin(angle)


def off_line(at: np.ndarray, start: np.ndarray, end: np.ndarray) -> float:
    return float(np.linalg.norm(at - circle(at, start, end, 180.0))) / 2.0


def angle(one: np.ndarray, other: np.ndarray) -> float:
    """Between two vectors, in degrees."""
    across = float(np.linalg.norm(np.cross(one, other)))
    return float(np.degrees(np.arctan2(across, float(one @ other))))
