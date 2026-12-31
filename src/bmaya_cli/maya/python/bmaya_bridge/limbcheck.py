"""Where the joints of a body stand in its limbs, and how many rows of vertices a bend has.
Points in any unit, joints as `bodyroles` found them. No maya import."""

from __future__ import annotations

from collections.abc import Mapping, Set
from itertools import permutations
from typing import NamedTuple

import numpy as np

from bmaya_bridge import sections
from bmaya_bridge.bodyroles import SIDES, Body
from bmaya_bridge.sections import Outline, unit

SAMPLES = (0.3, 0.42, 0.54, 0.66, 0.78, 0.9)
"""Where along a bone its limb is measured, from the joint in question."""
FEWEST = 3
"""Measures of a limb that make a line."""
SAME_LIMB = 1.4
"""An outline wider than this many times the limb takes in more than the limb: a palm, a hip."""
MOST_AWAY = 1.0
"""How far from a joint its limb is looked for, in lengths of its bone."""
FINGER_WIDE = 0.6
"""The widest finger, as a share of the length of its first bone."""
PALM_WIDE = 2.0
"""How far from the middle of the fingers another finger can be, in widths of the hand."""
MOST_FINGERS = 8
AHEAD = 0.25
"""A joint with no flesh this far ahead, in lengths of its bone, marks the end of a finger."""
BEND_REACH = 1.0
"""How far from a joint its bend goes, in radii of the limb."""


class Place(NamedTuple):
    """A joint between the joints `before` and `after` (-1 for a tip). `side` is the way across
    the limb in which a joint has no reason to leave the middle, zero where that is not known.
    `shift` leads from the joint to its own finger, when it stands in another one or in none."""

    joint: int
    kind: str
    before: int
    after: int
    side: np.ndarray
    shift: np.ndarray
    thin: float = 0.0
    """The radius of a finger farther out, where nothing has grown to it; 0 for other limbs."""


class Sample(NamedTuple):
    """The limb on a plane across a bone: how far along it, from the bone to the middle."""

    along: float
    aside: np.ndarray
    radius: float


class Stand(NamedTuple):
    """How a joint stands in its limb. `aside` and `off` are shares of the way from the middle to
    the skin: along `side` only, and in all. `outline` is None where the limb has grown into
    something wider and its middle is carried on from the bone next to it."""

    place: Place
    middle: np.ndarray
    way: np.ndarray
    radius: float
    off: float
    aside: float
    outline: Outline | None


def carried_on(lane: list[Sample]) -> np.ndarray:
    """From the joint to the line of the limb's middles, carried on to where the joint is."""
    return np.polyfit([one.along for one in lane], [one.aside for one in lane], 1)[1]


class Limbs:
    def __init__(self, body: Body, points: np.ndarray, triangles: np.ndarray) -> None:
        self.body = body
        self.points = points
        self.triangles = triangles
        self.at = np.array([joint.at for joint in body.joints], float)
        self.places = self.find_places()

    def find_places(self) -> list[Place]:
        roles, left = self.body.roles, np.cross(self.body.up, self.body.front)
        nowhere = np.zeros(3)
        found = []

        def add(kind: str, joint: str, before: str, after: str, side: np.ndarray) -> None:
            if joint in roles and before in roles:
                around = (roles[joint], kind, roles[before], roles.get(after, -1))
                found.append(Place(*around, side, nowhere))

        for end in SIDES:
            add("shoulder", f"arm_{end}", f"clavicle_{end}", f"forearm_{end}", nowhere)
            add("elbow", f"forearm_{end}", f"arm_{end}", f"hand_{end}", nowhere)
            add("wrist", f"hand_{end}", f"forearm_{end}", "", nowhere)
            add("hip", f"thigh_{end}", "pelvis", f"shin_{end}", left)
            add("knee", f"shin_{end}", f"thigh_{end}", f"foot_{end}", left)
            add("ankle", f"foot_{end}", f"shin_{end}", "", left)
            found += self.finger_places(end)
        trunk = [*self.body.spine, *self.body.neck]
        for before, joint, after in zip(trunk, trunk[1:], trunk[2:], strict=False):
            kind = "neck" if joint in self.body.neck else "spine"
            found.append(Place(joint, kind, before, after, left, nowhere))
        return found

    def finger_places(self, end: str) -> list[Place]:
        chains = self.body.fingers.get(end, [])
        thumb = self.body.thumbs.get(end, [])
        hand = self.body.roles.get(f"hand_{end}")
        if hand is None:
            return []
        side = np.zeros(3)
        if len(chains) > 1:
            side = self.at[chains[-1][0]] - self.at[chains[0][0]]
        shifts = [*self.shifts(chains), self.thumb_shift(thumb)]

        found = []
        for chain, shift in zip([*chains, thumb], shifts, strict=True):
            across = side if chain is not thumb else np.zeros(3)
            chain = chain[:-1] if self.ends_at_tip(chain, shift) else chain
            thin = self.thinnest(chain, shift)
            for number, joint in enumerate(chain):
                before = chain[number - 1] if number else hand
                after = chain[number + 1] if number + 1 < len(chain) else -1
                kind = "finger" if number else "knuckle"
                found.append(Place(joint, kind, before, after, across, shift, thin))
        return found

    def ends_at_tip(self, chain: list[int], shift: np.ndarray) -> bool:
        if len(chain) < 3:
            return False
        line = self.at[chain[-1]] - self.at[chain[-2]]
        spot = self.at[chain[-1]] + AHEAD * line + shift
        cut = sections.outlines(self.points, self.triangles, spot, unit(line))
        return not any(sections.holds(one, spot) for one in cut)

    def thinnest(self, chain: list[int], shift: np.ndarray) -> float:
        found = []
        for before, joint in zip(chain, chain[1:], strict=False):
            line = self.at[joint] - self.at[before]
            length = float(np.linalg.norm(line))
            if length > 1e-6:
                found.append(self.outline_at(self.at[joint] + shift, line / length, length))
        return min((one.radius for one in found if one is not None), default=0.0)

    def shifts(self, chains: list[list[int]]) -> list[np.ndarray]:
        """From each chain of joints to its own finger. All fingers of a hand are matched at once:
        joints that stand a finger's width aside are inside a finger, but the next one."""
        none = [np.zeros(3) for _ in chains]
        if len(chains) < 2:
            return none
        first = np.array([self.at[chain[0]] for chain in chains])
        second = np.array([self.at[chain[1]] for chain in chains])
        bones = second - first
        spot, normal = second.mean(axis=0), unit(bones.mean(axis=0))
        steps = ((spot - first) @ normal) / np.maximum(bones @ normal, 1e-6)
        passes = first + steps[:, None] * bones

        wide = PALM_WIDE * float(np.linalg.norm(first[-1] - first[0]))
        most = FINGER_WIDE * float(np.linalg.norm(bones, axis=1).mean())
        cut = sections.outlines(self.points, self.triangles, spot, normal)
        fingers = [
            one.middle
            for one in cut
            if one.radius < most and np.linalg.norm(one.middle - spot) < wide
        ]
        if not len(chains) <= len(fingers) <= MOST_FINGERS:
            return none
        middles = np.array(fingers)
        cost = ((passes[:, None] - middles[None]) ** 2).sum(axis=2)
        rows = np.arange(len(chains))
        best = min(
            permutations(range(len(fingers)), len(chains)),
            key=lambda taken: float(cost[rows, list(taken)].sum()),
        )
        found = middles[list(best)] - passes
        kept = zip(chains, found, strict=True)
        return [none[0] if self.at_home(chain, shift) else shift for chain, shift in kept]

    def at_home(self, chain: list[int], shift: np.ndarray) -> bool:
        """Whether the last joint stands in its own finger, so that only the ones before it can
        be out of place."""
        last, line = self.at[chain[-1]], self.at[chain[-1]] - self.at[chain[-2]]
        length = float(np.linalg.norm(line))
        if len(chain) < 3 or length < 1e-6:
            return False
        cut = sections.outlines(self.points, self.triangles, last, line / length)
        own = min(cut, key=lambda one: sections.gap(one, last + shift), default=None)
        return own is not None and sections.holds(own, last)

    def thumb_shift(self, chain: list[int]) -> np.ndarray:
        """From a thumb's joints to the thumb, when they stand in the palm or beside it."""
        if len(chain) < 2:
            return np.zeros(3)
        here = self.at[chain[-1]]
        line = here - self.at[chain[-2]]
        length = float(np.linalg.norm(line))
        if length < 1e-6:
            return np.zeros(3)
        cut = sections.outlines(self.points, self.triangles, here, line / length)
        thin = [one for one in cut if one.radius < FINGER_WIDE * length]
        if not thin or any(sections.holds(one, here) for one in thin):
            return np.zeros(3)
        near = min((one.middle - here for one in thin), key=lambda way: float(way @ way))
        return near if np.linalg.norm(near) < 2.0 * length else np.zeros(3)

    def outline_at(self, spot: np.ndarray, way: np.ndarray, most: float) -> Outline | None:
        """The innermost skin round a point, or the nearest skin when it is in none."""
        cut = sections.outlines(self.points, self.triangles, spot, way)
        around = [one for one in cut if sections.holds(one, spot)]
        if around:
            return min(around, key=lambda one: one.radius)
        near = [(sections.gap(one, spot), number) for number, one in enumerate(cut)]
        away, number = min(near, default=(np.inf, -1))
        return cut[number] if away < most else None

    def stand(self, place: Place) -> Stand | None:
        """None when the mesh does not cover the bones on both sides of the joint, or when
        nothing tells the limb from the rest of the body."""
        here = self.at[place.joint]
        lines = [here - self.at[place.before]]
        if place.after >= 0:
            lines.append(self.at[place.after] - here)
        lengths = [float(np.linalg.norm(line)) for line in lines]
        if min(lengths) < 1e-6:
            return None
        way = unit(sum(unit(line) for line in lines))

        signs = (-1.0, 1.0)
        bones = [self.samples(place, *one) for one in zip(lines, signs, strict=False)]
        if min(map(len, bones)) < FEWEST:
            return None
        radius = place.thin or min(float(np.median([one.radius for one in seen])) for seen in bones)
        most = SAME_LIMB * radius
        own = self.outline_at(here + place.shift, way, MOST_AWAY * max(lengths))
        if own is None:
            return None
        if own.radius <= most:
            middle, radius = own.middle, own.radius
        else:
            own = None
            lanes = [[one for one in seen if one.radius <= most] for seen in bones]
            starts = [carried_on(lane) for lane in lanes if len(lane) >= FEWEST]
            if not starts and np.linalg.norm(place.shift) < radius:
                return None
            middle = here + (np.mean(starts, axis=0) if starts else place.shift)
        gone = here - middle
        return Stand(
            place,
            middle,
            way,
            radius,
            self.share(gone, own, radius),
            self.share(self.along_side(place, way, gone), own, radius),
            own,
        )

    def samples(self, place: Place, line: np.ndarray, sign: float) -> list[Sample]:
        """The limb along one bone of the joint; `sign` is -1 for the bone that comes to it."""
        here, length = self.at[place.joint], float(np.linalg.norm(line))
        found = []
        for share in SAMPLES:
            step = sign * share * line
            one = self.outline_at(here + step + place.shift, line / length, MOST_AWAY * length)
            if one is not None:
                found.append(Sample(share, one.middle - here - step, one.radius))
        return found

    def along_side(self, place: Place, way: np.ndarray, gone: np.ndarray) -> np.ndarray:
        side = place.side - (place.side @ way) * way
        size = float(np.linalg.norm(side))
        return (gone @ side) * side / size**2 if size > 1e-6 else np.zeros(3)

    def share(self, gone: np.ndarray, outline: Outline | None, radius: float) -> float:
        size = float(np.linalg.norm(gone))
        if size < 1e-6:
            return 0.0
        return size / (sections.reach(outline, gone / size) if outline is not None else radius)


def rows_across(
    points: np.ndarray, neighbours: Mapping[int, Set[int]], stand: Stand
) -> float | None:
    """How many rows of vertices the skin has from one side of a bend to the other: the steps
    along edges, taken as the middle over all ways round the limb. The inner side of a good
    elbow may have fewer rows than the outer one."""
    if stand.outline is None:
        return None
    offsets = (points - stand.middle) / stand.radius
    along = offsets @ stand.way
    away = np.linalg.norm(offsets - along[:, None] * stand.way, axis=1)
    low, high = along < -BEND_REACH, along > BEND_REACH

    ends = stand.outline.edges
    over = int(((low[ends[:, 0]] & high[ends[:, 1]]) | (high[ends[:, 0]] & low[ends[:, 1]])).sum())
    waiting = [int(vertex) for vertex in np.unique(ends) if not low[vertex] and not high[vertex]]
    bend = set(waiting)
    while waiting:
        for other in neighbours[waiting.pop()]:
            near = away[other] < 2.0 and not low[other] and not high[other]
            if near and other not in bend:
                bend.add(other)
                waiting.append(other)

    row = {vertex: 1 for vertex in bend if any(low[other] for other in neighbours[vertex])}
    front = list(row)
    for vertex in front:
        for other in neighbours[vertex]:
            if other in bend and other not in row:
                row[other] = row[vertex] + 1
                front.append(other)
    passed: dict[int, int] = {}
    for vertex in front:
        for other in neighbours[vertex]:
            if high[other]:
                passed[other] = min(passed.get(other, row[vertex]), row[vertex])
    counts = [*passed.values(), *[0] * over]
    return float(np.median(counts)) if counts else None
