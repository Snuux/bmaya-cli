"""How the skin passes from one bone of a limb to the next: how wide, and where its middle lies.

Lengths along the limb are counted in its radii from the joint, below 0 on the upper bone, so
the same numbers bend a body of another size the same way. No maya import.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

import numpy as np

from bmaya_bridge import sections
from bmaya_bridge.bendcheck import FACING, WRONG_SIDE, off_line
from bmaya_bridge.bodyroles import unit

LEAST = 0.05
"""The narrowest side of a passage: under this it is a step."""
INSIDE = 1.6
"""How far each way the skin has to pass on the inside of a bend to stay out of itself at a right
angle. From 2.0 on a half bent limb gets a dent there."""
SURE = 0.5
"""Skin whose nearest other bone is this share farther than its own belongs to the limb in full."""
SAME_LIMB = 1.4
NEAREST = 12
ROUNDS = 60
FIRST_WIDTHS = (0.4, 1.0, 2.0)
MIXED = 0.02
"""A bone with a smaller share of the two has none: it would take a place among the influences."""
FEW = 0.02
"""Under this share of the vertex the joints of a bone do not say how they divide it."""

Segment = tuple[np.ndarray, np.ndarray]


class Side(NamedTuple):
    """`up` and `down` are how far the passage reaches along the upper and the lower bone from
    its middle, `shift` how far the middle lies down the limb from the joint."""

    up: float
    down: float
    shift: float = 0.0


class Limb(NamedTuple):
    """The two bones that meet at a joint: from `start` to `at` and on to `end`. `inward` is the
    way the limb folds, `upper` and `lower` are the pieces of its skeleton, `others` the bones
    beside it."""

    start: np.ndarray
    at: np.ndarray
    end: np.ndarray
    inward: np.ndarray | None
    upper: list[Segment]
    lower: list[Segment]
    others: list[Segment]

    @property
    def way(self) -> np.ndarray:
        return unit(unit(self.at - self.start) + unit(self.end - self.at))

    @property
    def toward(self) -> np.ndarray:
        """The way to the inside of the bend, square to the limb."""
        return unit(self.inward - (self.inward @ self.way) * self.way)


class Field(NamedTuple):
    """What a vertex has to do with the joint: `along` in radii down the limb, `inner` from 0 on
    the outside of the bend to 1 on the inside, `own` from 0 to 1 how much it is of this limb."""

    radius: float
    along: np.ndarray
    inner: np.ndarray
    own: np.ndarray


def outward(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """The normal of every vertex, away from the flesh even when the faces are inside out."""
    first, second, third = (points[triangles[:, corner]] for corner in range(3))
    normals = np.cross(second - first, third - first)
    if (normals * first).sum() < 0.0:
        normals = -normals
    found = np.zeros_like(points)
    for corner in range(3):
        np.add.at(found, triangles[:, corner], normals)
    return found / np.linalg.norm(found, axis=1).clip(1e-12)[:, None]


def lengths(limb: Limb, radius: float) -> tuple[float, float]:
    """Of the upper and the lower bone, in radii of the limb."""
    ends = (limb.at - limb.start, limb.end - limb.at)
    up, down = (float(np.linalg.norm(bone)) / radius for bone in ends)
    return up, down


def field(limb: Limb, points: np.ndarray, triangles: np.ndarray, outward: np.ndarray) -> Field:
    way = limb.way
    radius = radius_at(limb, points, triangles)
    offsets = points - limb.at
    half = float(unit(limb.at - limb.start) @ way)
    along = offsets @ way
    aside = offsets - along[:, None] * way
    inner = np.zeros(len(points))
    if limb.inward is not None:
        inner = 0.5 + 0.5 * (aside @ limb.toward) / np.linalg.norm(aside, axis=1).clip(1e-9)

    own = nearest(points, outward, [*limb.upper, *limb.lower])
    other = nearest(points, outward, limb.others)
    farther = (other / own.clip(1e-9) - 1.0) / SURE
    return Field(radius, along / (radius * max(half, 0.1)), inner, eased(farther))


def nearest(points: np.ndarray, outward: np.ndarray, bones: list[Segment]) -> np.ndarray:
    """How far the nearest of the bones is; one the skin does not face away from counts as
    farther, like the bone of a thigh for the skin of the other."""
    found = np.full(len(points), np.inf)
    for start, end in bones:
        offsets, _ = off_line(points, start, end)
        gaps = np.linalg.norm(offsets, axis=1)
        inside = (offsets * outward).sum(axis=1) > FACING * gaps
        found = np.minimum(found, np.where(inside, gaps, WRONG_SIDE * gaps))
    return found


def radius_at(limb: Limb, points: np.ndarray, triangles: np.ndarray) -> float:
    """That of the skin round the joint; where a finger grows out of the palm, the finger's."""
    found = []
    for spot, way in (
        (limb.at, limb.way),
        ((limb.start + limb.at) / 2.0, unit(limb.at - limb.start)),
        ((limb.at + limb.end) / 2.0, unit(limb.end - limb.at)),
    ):
        cut = sections.outlines(points, triangles, spot, way)
        found.append(min((one.radius for one in cut if sections.holds(one, spot)), default=0.0))
    at_joint, *along = found
    thin = min((one for one in along if one > 0.0), default=0.0)
    if at_joint > 0.0:
        return thin if thin and at_joint > SAME_LIMB * thin else at_joint
    return thin or float(np.sort(np.linalg.norm(points - limb.at, axis=1))[:NEAREST].mean())


def eased(values: np.ndarray) -> np.ndarray:
    held = values.clip(0.0, 1.0)
    return held * held * (3.0 - 2.0 * held)


def passage(along: np.ndarray, up: np.ndarray, down: np.ndarray) -> np.ndarray:
    """The share of the lower bone: 0 at `-up`, a half at 0, 1 at `down`, flat at both ends and
    with no corner in the middle, however unlike the two widths are."""
    slope = 1.5 / (up + down)
    before = ((along + up) / up).clip(0.0, 1.0)
    after = (along / down).clip(0.0, 1.0)
    rising = before**2 * (1.5 - before) + slope * up * before**2 * (before - 1.0)
    going_on = after**2 * (1.5 - after) + slope * down * after * (after - 1.0) ** 2
    return np.where(along < 0.0, rising, 0.5 + going_on)


def shares(found: Field, outer: Side, inner: Side) -> np.ndarray:
    """The share of the lower bone everywhere, passing evenly from one side to the other."""
    up, down, shift = (a + found.inner * (b - a) for a, b in zip(outer, inner, strict=True))
    return passage(found.along - shift, up, down)


def crossing(found: Field, outer: Side, inner: Side) -> np.ndarray:
    """The skin of this limb that both bones have a share in."""
    share = shares(found, outer, inner)
    return (share > 0.0) & (share < 1.0) & (found.own > 0.5)


class Read(NamedTuple):
    outer: Side
    inner: Side
    off: float
    """How far the weights are from what the numbers say, on average where the bones mix."""


def read(
    found: Field, upper: np.ndarray, lower: np.ndarray, limb: Limb, sided: bool
) -> Read | None:
    """The two passages that come nearest to the weights there are; None without any."""
    most_up, most_down = (max(length, LEAST) for length in lengths(limb, found.radius))
    both = upper + lower
    trust = found.own * both
    near = (trust > MIXED) & (found.along > -most_up) & (found.along < most_down)
    if not near.any():
        return None
    kept = Field(found.radius, found.along[near], found.inner[near], found.own[near])
    share, trust = lower[near] / both[near], np.sqrt(trust[near])

    def sides(numbers: np.ndarray) -> tuple[Side, Side]:
        outer = Side(*numbers[:3].tolist())
        return outer, Side(*numbers[3:].tolist()) if sided else outer

    def miss(numbers: np.ndarray) -> np.ndarray:
        return trust * (shares(kept, *sides(numbers)) - share)

    copies = 2 if sided else 1
    low = np.tile([LEAST, LEAST, -most_up], copies)
    high = np.tile([most_up, most_down, most_down], copies)
    tried = [
        settled(miss, np.tile([width, width, 0.0], copies).clip(low, high), low, high)
        for width in FIRST_WIDTHS
    ]
    numbers = min(tried, key=lambda item: item[1])[0]
    said = shares(kept, *sides(numbers))
    mixed = (np.minimum(share, said) < 1.0 - MIXED) & (np.maximum(share, said) > MIXED)
    off = np.abs(said - share)[mixed]
    return Read(*sides(numbers), float(off.mean()) if len(off) else 0.0)


def settled(
    miss: Callable[[np.ndarray], np.ndarray], start: np.ndarray, low: np.ndarray, high: np.ndarray
) -> tuple[np.ndarray, float]:
    """Least squares by damped steps inside the limits: the numbers and what they still miss."""
    numbers = start
    here = miss(numbers)
    left = float(here @ here)
    damp = 0.01
    step = 1e-4
    for _ in range(ROUNDS):
        slopes = np.stack(
            [(miss(numbers + line) - here) / step for line in step * np.eye(len(numbers))], axis=1
        )
        square = slopes.T @ slopes
        hold = damp * np.diag(square) + 1e-9
        tried = numbers - np.linalg.solve(square + np.diag(hold), slopes.T @ here)
        tried = tried.clip(low, high)
        there = miss(tried)
        now = float(there @ there)
        if now >= left:
            damp *= 5.0
            continue
        gained = left - now
        numbers, here, left = tried, there, now
        damp /= 4.0
        if gained < 1e-9 * left:
            break
    return numbers, left


class Laid(NamedTuple):
    """`full` are the vertices that had no room for a second bone and got the greater one."""

    weights: np.ndarray
    full: np.ndarray


def laid(
    weights: np.ndarray,
    upper: list[int],
    lower: list[int],
    share: np.ndarray,
    own: np.ndarray,
    most: int,
) -> Laid:
    """Divides between the two bones what they hold together of every vertex. `upper` and
    `lower` are columns, the one nearest to the joint first; the joints of one bone keep their
    parts of it. `most` is how many influences a vertex may have, if it has no more already."""
    out = weights.copy()
    was_up, was_low = weights[:, upper].sum(axis=1), weights[:, lower].sum(axis=1)
    both = was_up + was_low
    held = both > 0.0
    was = np.divide(was_low, both, out=np.zeros_like(both), where=held)
    now = was + own * (share - was)
    now = np.where(now < MIXED, 0.0, np.where(now > 1.0 - MIXED, 1.0, now))
    changed = held & (np.abs(now - was) * both > 1e-6)

    parts = [divided(weights[:, group], both) for group in (upper, lower)]
    out[:, upper] = parts[0] * (both * (1.0 - now))[:, None]
    out[:, lower] = parts[1] * (both * now)[:, None]
    out[~changed] = weights[~changed]

    room = np.maximum((weights > 0.0).sum(axis=1), most)
    full = np.zeros(len(weights), bool)
    for vertex in np.flatnonzero(changed & ((out > 0.0).sum(axis=1) > room)).tolist():
        full[vertex] = squeezed(out[vertex], upper, lower, int(room[vertex]))
    return Laid(out, full)


def divided(rows: np.ndarray, both: np.ndarray) -> np.ndarray:
    """How the joints of one bone divide it; where they hold next to nothing, the first has it."""
    parts = np.where(rows > MIXED * both[:, None], rows, 0.0)
    parts[:, 0] += (FEW * both - parts.sum(axis=1)).clip(0.0)
    return parts / parts.sum(axis=1, keepdims=True).clip(1e-12)


def squeezed(row: np.ndarray, upper: list[int], lower: list[int], most: int) -> bool:
    """Leaves the vertex as few influences as it may have. True when one bone had to go."""
    for group in (upper, lower):
        order = sorted((i for i in group if row[i] > 0.0), key=lambda i: row[i])
        while len(order) > 1 and (row > 0.0).sum() > most:
            least = order.pop(0)
            row[order[-1]] += row[least]
            row[least] = 0.0
    if (row > 0.0).sum() <= most:
        return False
    one, other = sorted(
        (max(group, key=lambda i: row[i]) for group in (upper, lower)), key=row.item
    )
    row[other] += row[one]
    row[one] = 0.0
    return True
