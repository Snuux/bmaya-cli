"""Joints that help a skin where weights alone cannot: one that takes half of a bend, two along a
bone that share out its roll. Which of them a body gets, what each one follows, and how much of
the skin it takes from its two bones. No maya import.

A joint of a roll keeps to the axis of its bone. The roll of a turn is the part of its quaternion
about that axis, so it does not jump before half a turn either way, however the limb is bent.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from typing import NamedTuple

import numpy as np

from bmaya_bridge import bodyposes
from bmaya_bridge.bendcheck import Skin, narrowest
from bmaya_bridge.bodyposes import Poser
from bmaya_bridge.bodyroles import SIDES, Body, unit

BENDS = {
    "elbow": ("forearm", "hand"),
    "knee": ("shin", "foot"),
    "hip": ("thigh", "shin"),
    "shoulder": ("arm", "forearm"),
}
"""The joint that bends, and the one its bone runs to."""
ROLLS = {"forearm": "hand", "arm": "forearm", "thigh": "shin"}
TWIST = "twist"
FINGER = "finger"
PALM = "palm"
"""Half of a bend of the wrist. Only a rig brings it: it has to go along with the whole roll."""
KINDS = (*BENDS, FINGER, TWIST)
WRIST = "wrist"
"""The word for the joints of a roll along the forearms alone."""
WORDS = (*KINDS, WRIST)
"""What a caller may ask for, each also for one side, elbow_l."""
USUAL = ("elbow", "knee", TWIST)
"""What a body gets unasked. A hip or a shoulder gains little and may fold sharper."""
FULLEST = {
    "elbow": "elbow_140",
    "knee": "knee_140",
    "hip": "squat",
    "shoulder": "arm_front",
    FINGER: "fist",
}
FULL = 97.0
"""A bend that keeps this much of its volume, in percent, has no use for more."""

HALF = 0.5
STATIONS = {"forearm": (0.45, 0.9), "arm": (0.1, 0.55), "thigh": (0.1, 0.55)}
"""Where along a bone the joints of its roll stand: the skin there gets that share of the roll.
The bone itself is the station that is missing, the end that keeps still or the one that rolls."""
WIDTH = 1.8
"""How far from a hinge the half joint reaches along the limb, in radii of the limb."""
ROUND = 0.75
"""How blunt the peak of its share is. At 0 the row of vertices in the middle goes out alone, and
a folded knee comes to a point."""
OUTER = (-0.2, 0.8)
"""Round the joint, from the fold to the outer side: where the half joint starts to take skin,
and where it takes all it can. Cosines of the angle to the outer side."""
OUTER_OF_BALL = (-0.5, 0.5)
MOST_OF_BALL = 0.6
"""More of a hip or a shoulder to the half joint makes a corner of the buttock in a squat."""
ROLLS_ALONE = re.compile(r"twist|roll", re.IGNORECASE)
"""A joint of a roll that stands at a bend does nothing for the bend."""
SAME_PLACE = 1e-3
"""Joints this near, as a share of the bone, stand in one place."""
ON_BONE = 0.1
CROWDED = 0.01
"""A joint with more weight than this on a vertex keeps its place there when a roll is shared."""
SLIGHT = 0.05
"""One with more than this keeps it when a bend is."""
LEAST = 0.001
"""An FBX leaves smaller weights out, and the skin in the file would not be that of the scene."""
WAY_OFF = 0.7
"""How far the skin round a crowded spot is still held back, as a share of the bone."""
ROUNDS = 4
CHUNK = 64
UNTOUCHED = 1e-5

SIDE_ENDING = re.compile(r"^(.+?)([_.]?(?:left|right|lf|rt|l|r))$", re.IGNORECASE)


class Helper(NamedTuple):
    """`parent`, `leader`, `base`, `end`, `bones` are numbers of joints. A bend follows `share` of
    the leader's turn against the parent. A roll follows `share` of the roll of `leader` against
    `base` about `axis`; `share` is below 0 where the bone rolls and the joint has to lag behind
    it. The joint stands `station` of the way from its parent to `end`."""

    place: str
    """elbow_l, twist_arm_r_2: one of a kind on a body."""
    name: str
    kind: str
    side: str
    parent: int
    leader: int
    base: int
    end: int
    station: float
    at: np.ndarray
    share: float
    axis: np.ndarray | None
    bones: tuple[int, int]
    """The joints its weight comes from; one joint twice for a roll."""
    stands: int = -1
    """The joint of the rig that does this already, or -1."""


class Bend(NamedTuple):
    """A joint that bends, the way its bone runs and how far, and the way it folds: None for a
    joint that bends to all sides."""

    kind: str
    side: str
    joint: int
    lower: np.ndarray
    length: float
    fold: np.ndarray | None

    @property
    def hinge(self) -> bool:
        return self.kind in ("elbow", "knee", FINGER)


class Plan(NamedTuple):
    helpers: list[Helper]
    skipped: list[str]
    """What a body does not get, and why."""


def asked_for(place: str, words: Iterable[str]) -> bool:
    """`place` is that of a helper, `words` are some of WORDS, with or without a side."""
    part, side = re.fullmatch(r"(.+)_([lr])(?:_\d)?", place).groups()
    known = [part.partition("_")[0]]
    if part in (f"{TWIST}_forearm", PALM):
        known.append(WRIST)
    return any(word in (name, f"{name}_{side}") for name in known for word in words)


def bends_of(body: Body) -> dict[str, Bend]:
    """By place, as in `Helper.place`."""
    poser = Poser(body)
    found = {}
    for kind, (role, beyond) in BENDS.items():
        for side in SIDES:
            joint, end = (body.roles.get(f"{one}_{side}") for one in (role, beyond))
            if joint is None or end is None:
                continue
            out = body.out[side] if kind == "hip" else 0.0
            fold = -body.front if kind == "knee" else body.front - out
            length = float(np.linalg.norm(poser.at[end] - poser.at[joint]))
            lower = poser.bone(joint, end)
            found[f"{kind}_{side}"] = Bend(kind, side, joint, lower, length, fold)
    for side in SIDES:
        for number, digit in enumerate(poser.digits(side), 1):
            line = [body.joints[digit.joints[0]].parent, *digit.joints]
            for index, joint in enumerate(digit.joints, 1):
                start, end = line[index : index + 2] if index < len(digit.joints) else line[-2:]
                length = float(np.linalg.norm(poser.at[end] - poser.at[start]))
                bend = Bend(FINGER, side, joint, poser.bone(start, end), length, digit.fold)
                found[f"{FINGER}_{number}_{index}_{side}"] = bend
        picked = poser.pick(side, "forearm", "hand")
        if picked is not None:
            forearm, hand = picked
            length = float(np.linalg.norm(poser.at[hand] - poser.at[forearm]))
            lower = poser.bone(forearm, hand)
            found[f"{PALM}_{side}"] = Bend(PALM, side, hand, lower, length, None)
    return found


def plan(
    body: Body,
    words: Collection[str],
    own: Collection[int] = (),
    known: Iterable[Helper] = (),
) -> Plan:
    """`own` are the joints made here before: they do not stand in their own way. `known` are
    those the rig brought along (`ridden.known`), which are taken instead of new ones."""
    builder = _Builder(body, own)
    there = [helper for helper in known if asked_for(helper.place, words)]
    builder.helpers += there
    builder.covered = {re.sub(r"_\d$", "", helper.place) for helper in there}
    for kind in KINDS:
        for side in SIDES:
            if kind in BENDS:
                if asked_for(f"{kind}_{side}", words):
                    builder.limb(kind, side)
                continue
            if kind == FINGER:
                builder.fingers(side, words)
                continue
            for bone, end in ROLLS.items():
                if asked_for(f"{TWIST}_{bone}_{side}", words):
                    builder.roll(bone, end, side)
    return Plan(builder.helpers, builder.skipped)


def left_of_wrist(skin: Skin, weights: np.ndarray, side: str, degrees: float) -> float:
    """The share of its thickness a wrist keeps at its narrowest when the hand rolls so far and
    every vertex goes with its joints in a straight line, as in a linear skin."""
    body, place = skin.body, f"{WRIST}_{side}"
    hand, forearm = (body.roles.get(f"{role}_{side}") for role in ("hand", "forearm"))
    if hand is None or forearm is None or place not in skin.places:
        return 1.0
    verts = skin.places[place]
    at = np.array(body.joints[hand].at)
    axis = unit(at - np.array(body.joints[forearm].at))
    offsets = skin.points[verts] - at
    height = offsets @ axis
    away = np.linalg.norm(offsets - height[:, None] * axis, axis=1)
    rolled = weights[verts][:, [hand, *below(body, hand)]].sum(axis=1)
    wrung = 2.0 * rolled * (1.0 - rolled) * (1.0 - np.cos(np.radians(degrees)))
    now = away * np.sqrt((1.0 - wrung).clip(0.0))

    kept = narrowest(height, away, now, skin.radius[place])
    return 1.0 if kept is None else min(1.0, kept)


def full_bends(skin: Skin, weights: np.ndarray, kinds: Iterable[str]) -> dict[str, str]:
    """The bends a helper has nothing to give, with the reason. How full they are is the mean of
    both sides, so that a body does not get a helper on one side only."""
    body = skin.body
    poses = {pose.name: pose for pose in bodyposes.poses_of(body)}
    flat = np.c_[skin.points, np.ones(len(skin.points))]
    found = {}
    for kind in kinds:
        pose = poses.get(FULLEST[kind])
        if pose is None:
            continue
        moves = bodyposes.carried(body, pose.turns)
        blended = (weights @ moves.reshape(-1, 16)).reshape(-1, 4, 4)
        posed = np.einsum("ni,nik->nk", flat, blended)[:, :3]
        cells = [cell for cell in skin.measure(pose, posed, moves) if cell.place.startswith(kind)]
        kept = [cell.volume for cell in cells if cell.volume is not None]
        if kept and np.mean(kept) >= FULL:
            found[kind] = f"full already, {np.mean(kept):.0f} % volume"
        elif cells and not kept:
            found[kind] = "too little skin round the joint to lose volume"
    return found


class _Builder:
    def __init__(self, body: Body, own: Collection[int]) -> None:
        self.body = body
        self.own = own
        self.joints = body.joints
        self.at = np.array([joint.at for joint in body.joints])
        self.helpers: list[Helper] = []
        self.skipped: list[str] = []
        self.covered: set[str] = set()
        self.bends = bends_of(body)
        self.names = {
            leaf_of(joint.name) for index, joint in enumerate(body.joints) if index not in own
        }

    def holder_above(self, joint: int) -> int:
        """The nearest joint above that holds skin and does not itself ride on others, or -1."""
        up = self.joints[joint].parent
        while up >= 0 and (self.joints[up].rides or not self.joints[up].skins):
            up = self.joints[up].parent
        return up

    def limb(self, kind: str, side: str) -> None:
        role, beyond = BENDS[kind]
        place = f"{kind}_{side}"
        if place in self.bends:
            self.bend(place)
        else:
            self.skipped.append(f"{place}: no {role}_{side} or {beyond}_{side} in this skeleton")

    def fingers(self, side: str, words: Collection[str]) -> None:
        for place, bend in self.bends.items():
            if bend.kind == FINGER and bend.side == side and asked_for(place, words):
                self.bend(place)

    def bend(self, place: str) -> None:
        if place in self.covered:
            return
        kind, side, joint, _, length, _ = self.bends[place]
        over = self.holder_above(joint)
        if over < 0 or not self.joints[joint].skins:
            self.skipped.append(f"{place}: the skin does not have the joints on both sides")
            return
        near = SAME_PLACE * length
        here = np.linalg.norm(self.at - self.at[joint], axis=1) < near
        others = [j for j in np.flatnonzero(here) if not ROLLS_ALONE.search(self.joints[j].name)]
        if there := self.riding(others):
            self.skipped.append(f"{place}: {there} is there already")
            return
        name = self.named(self.joints[joint].name, "half")
        self.helpers.append(
            Helper(
                place=place,
                name=name,
                kind=kind,
                side=side,
                parent=over,
                leader=joint,
                base=over,
                end=joint,
                station=1.0,
                at=self.at[joint],
                share=HALF,
                axis=None,
                bones=(over, joint),
            )
        )

    def roll(self, role: str, end_role: str, side: str) -> None:
        """A forearm keeps still at the elbow while the hand rolls; an upper arm or a thigh rolls
        itself, and its joints lag behind, those next to the body most."""
        start = self.body.roles.get(f"{role}_{side}")
        end = self.body.roles.get(f"{end_role}_{side}")
        place = f"{TWIST}_{role}_{side}"
        if start is None or end is None:
            self.skipped.append(f"{place}: no {role}_{side} or {end_role}_{side} in this skeleton")
            return
        if place in self.covered:
            return
        still = role == "forearm"
        axis = unit(self.at[end] - self.at[start])
        chain = self.chain(start, end)
        # a bone in pieces shares out the roll by itself: only the piece at the joint that rolls
        # still gets it all
        start, stop = (chain[-2], chain[-1]) if still else (chain[0], chain[1])
        base = start if still else self.holder_above(start)
        if base < 0 or not self.joints[start].skins:
            self.skipped.append(f"{place}: the skin does not have the joints for it")
            return
        if there := self.riding(self.along(start, stop)):
            self.skipped.append(f"{place}: {there} is there already")
            return
        leader = stop if still else start
        line = self.at[stop] - self.at[start]
        for number, station in enumerate(STATIONS[role], 1):
            name = self.named(self.joints[start].name, TWIST, number)
            self.helpers.append(
                Helper(
                    place=f"{place}_{number}",
                    name=name,
                    kind=TWIST,
                    side=side,
                    parent=start,
                    leader=leader,
                    base=base,
                    end=stop,
                    station=station,
                    at=self.at[start] + station * line,
                    share=station if still else station - 1.0,
                    axis=axis,
                    bones=(start, start),
                )
            )

    def chain(self, start: int, end: int) -> list[int]:
        """The joints from a bone's start to its end that hold skin."""
        found = [end]
        while found[-1] != start:
            found.append(self.joints[found[-1]].parent)
        inner = [
            joint
            for joint in found[1:-1]
            if self.joints[joint].skins and not self.joints[joint].rides
        ]
        return [start, *reversed(inner), end]

    def along(self, start: int, stop: int) -> np.ndarray:
        """The other joints that stand on a bone."""
        line = self.at[stop] - self.at[start]
        share = (self.at - self.at[start]) @ line / (line @ line)
        off = np.linalg.norm(self.at - self.at[start] - share[:, None] * line, axis=1)
        inside = (share > SAME_PLACE) & (share < 1 - SAME_PLACE)
        return np.flatnonzero(inside & (off < ON_BONE * np.linalg.norm(line)))

    def riding(self, joints: np.ndarray) -> str:
        found = [
            self.joints[j].name
            for j in joints
            if self.joints[j].rides and self.joints[j].skins and j not in self.own
        ]
        return found[0] if found else ""

    def named(self, joint: str, word: str, number: int = 0) -> str:
        """The new name in the skeleton's own way of writing."""
        name = helper_name(joint, word, number)
        while leaf_of(name) in self.names:
            name = helper_name(name, "b")
        self.names.add(leaf_of(name))
        return name


def leaf_of(name: str) -> str:
    return name.rpartition("|")[2]


def helper_name(joint: str, word: str, number: int = 0) -> str:
    """lowerarm_l and "twist", 1 give lowerarm_twist_01_l, LeftForeArm gives LeftForeArmTwist1."""
    space, colon, leaf = leaf_of(joint).rpartition(":")
    found = SIDE_ENDING.match(leaf)
    base, ending = found.groups() if found and ends_in_side(*found.groups()) else (leaf, "")
    if re.search(r"[A-Z]", base) and "_" not in base:
        middle = word.capitalize() + (str(number) if number else "")
    else:
        middle = f"_{word}" + (f"_{number:02}" if number else "")
    return f"{space}{colon}{base}{middle}{ending}"


def ends_in_side(base: str, ending: str) -> bool:
    """The r of "finger" is not a side: a side stands after a sign or a change of case."""
    return ending[0] in "_." or (ending[0].isupper() and not base[-1].isupper())


def frame_along(frame: np.ndarray, axis: np.ndarray) -> tuple[np.ndarray, int]:
    """A bone's axes, in rows, turned as little as makes one of them run along `axis`, and which
    one does: a roll is read off that axis of the joint."""
    along = frame @ axis
    index = int(np.abs(along).argmax())
    way = np.copysign(1.0, along[index]) * axis
    return frame @ bodyposes.swing(frame[index], way, frame[index - 1]), index


def turn_of(helper: Helper, turns: Mapping[int, np.ndarray]) -> np.ndarray:
    """What the helper does in a pose: 3x3 for row vectors, against its parent, as in
    `bodyposes.Pose.turns`."""
    mover = helper.leader
    if mover not in turns:
        return np.eye(3)
    x, y, z, w = bodyposes.quaternion(turns[mover])
    if helper.axis is None:
        return shared_turn(np.array([x, y, z]), w, helper.share)
    along = float(np.array([x, y, z]) @ helper.axis)
    return shared_turn(along * helper.axis, w, helper.share)


def shared_turn(vector: np.ndarray, w: float, share: float) -> np.ndarray:
    size = float(np.linalg.norm(vector))
    if size < 1e-12:
        return np.eye(3)
    angle = 2.0 * np.degrees(np.arctan2(size, abs(w)))
    return bodyposes.turned(np.copysign(1.0, w) * vector, share * angle)


def smooth(values: np.ndarray, low: float, high: float) -> np.ndarray:
    share = ((values - low) / (high - low)).clip(0.0, 1.0)
    return share * share * (3.0 - 2.0 * share)


def shared_out(
    body: Body, points: np.ndarray, weights: np.ndarray, helpers: list[Helper], most: int
) -> np.ndarray:
    """The weights with a column more for every helper, in their order. Only the two bones of a
    helper give it weight, but where a vertex would get more than `most` joints: there the
    weakest go, whichever they are."""
    out = np.hstack([weights, np.zeros((len(weights), len(helpers)))])
    first = weights.shape[1]
    bends = bends_of(body)
    for number, helper in enumerate(helpers):
        if helper.kind != TWIST:
            take_half(body, bends[helper.place], points, out, helper, first + number, most)
    rolls: dict[int, list[int]] = {}
    for number, helper in enumerate(helpers):
        if helper.kind == TWIST:
            rolls.setdefault(helper.parent, []).append(number)
    if rolls:
        out = share_rolls(body, points, out, helpers, rolls, most)
    touched = out[:, first:].any(axis=1)
    rows = limited(out[touched], most)
    rows[rows < LEAST] = 0.0
    out[touched] = rows / rows.sum(axis=1, keepdims=True)
    return out


def pushed_out(out: np.ndarray, own: list[int], needed: int, most: int) -> np.ndarray:
    """What the strongest joint outside a group weighs that has to go when the group takes
    `needed` places at a vertex."""
    others = np.delete(out, own, axis=1)
    if others.shape[1] <= most - needed:
        return np.zeros(len(out))
    return np.sort(others, axis=1)[:, needed - most - 1]


def below(body: Body, joint: int) -> list[int]:
    found = {joint}
    for index, other in enumerate(body.joints):
        if other.parent in found:
            found.add(index)
    return sorted(found - {joint})


def distances(points: np.ndarray, others: np.ndarray) -> np.ndarray:
    """From every point to the nearest of the others, endless without any."""
    out = np.full(len(points), np.inf)
    for start in range(0, len(others), CHUNK):
        gaps = points[:, None] - others[None, start : start + CHUNK]
        out = np.minimum(out, np.einsum("nmi,nmi->nm", gaps, gaps).min(axis=1))
    return np.sqrt(out)


def take_half(
    body: Body,
    bend: Bend,
    points: np.ndarray,
    out: np.ndarray,
    helper: Helper,
    column: int,
    most: int,
) -> None:
    """Skin half way between the two bones goes to the half joint, on the outer side only: the
    fold keeps its two bones. Round a hinge the half joint gets a wider band than two bones may
    share, which a limb with few rows of edges has not got at all."""
    over, joint = helper.bones
    offsets = points - helper.at
    along, lower, outer = bend.lower, bend.lower, np.zeros(3)
    if bend.hinge:
        poser = Poser(body)
        upper = poser.bone(over, joint)
        axis = poser.hinge(upper, lower, bend.fold)
        outer = -np.cross(axis, upper) - np.cross(axis, lower)
        along = unit(upper + lower)
    elif bend.fold is not None:
        outer = -bend.fold
    outer = unit(outer - (outer @ along) * along)

    height = offsets @ along
    across = offsets - height[:, None] * along
    distance = np.linalg.norm(across, axis=1)
    facing = across @ outer / distance.clip(1e-9)
    if bend.fold is None:
        given = np.ones(len(points))
    elif bend.hinge:
        given = smooth(facing, *OUTER)
    else:
        given = MOST_OF_BALL * smooth(facing, *OUTER_OF_BALL)
    given *= (1.0 - pushed_out(out, [over, joint], 3, most) / SLIGHT).clip(0.0)

    both = out[:, over] + out[:, joint]
    held = both > 1e-9
    before = np.where(held, out[:, joint] / both.clip(1e-9), 0.0)
    after = before
    if bend.hinge:
        near = held & (distance < bend.length) & (abs(height) < HALF * bend.length)
        thick = radius_at(height[near], distance[near], both[near], bend.length)
        after = np.where(near, smooth(height / thick, -WIDTH, WIDTH), before)
    after = before + given * (after - before)
    half = given * (np.hypot(1.0, ROUND) - np.hypot(2.0 * after - 1.0, ROUND))
    out[:, column] = both * half
    out[:, over] = both * (1.0 - after - half / 2.0)
    out[:, joint] = both * (after - half / 2.0)


def radius_at(height: np.ndarray, distance: np.ndarray, held: np.ndarray, length: float) -> float:
    """How thick the limb is at its joint: the skin of its two bones closest to it."""
    order = np.argsort(np.hypot(height, distance))
    own = order[held[order] > HALF][:12]
    return max(float(np.hypot(height[own], distance[own]).mean()), 1e-6) if len(own) else length


def share_rolls(
    body: Body,
    points: np.ndarray,
    weights: np.ndarray,
    helpers: list[Helper],
    rolls: dict[int, list[int]],
    most: int,
) -> np.ndarray:
    """Round an elbow the joints of two bones want the same places. Where that is too many, the
    roll is shared anew with those spots held back, so that it thins out towards them."""
    first = weights.shape[1] - len(helpers)
    columns = {bone: [bone, *(first + n for n in numbers)] for bone, numbers in rolls.items()}
    crowded = {bone: np.zeros(len(weights), dtype=bool) for bone in rolls}
    for _ in range(ROUNDS):
        out = weights.copy()
        for bone, numbers in rolls.items():
            joints = [(first + number, helpers[number]) for number in numbers]
            share_roll(body, points, out, bone, joints, most, crowded[bone])
        over = np.sort(out, axis=1)[:, -most - 1] > 2.0 * CROWDED
        found = {bone: over & ((out[:, columns[bone]] > 0.0).sum(axis=1) > 1) for bone in rolls}
        if not any((found[bone] & ~crowded[bone]).any() for bone in rolls):
            break
        crowded = {bone: crowded[bone] | found[bone] for bone in rolls}
    for bone in rolls:
        merge_crowded(out, columns[bone], most)
    return out


def share_roll(
    body: Body,
    points: np.ndarray,
    out: np.ndarray,
    bone: int,
    joints: list[tuple[int, Helper]],
    most: int,
    crowded: np.ndarray,
) -> None:
    """The bone's weight between it and the joints on it, by the place along it: skin between two
    of them follows both. `crowded` are vertices known to have no room for two."""
    start = np.array(body.joints[bone].at)
    first = joints[0][1]
    still = first.leader != bone
    shares = [helper.share if still else 1.0 + helper.share for _, helper in joints]
    length = float((np.array(body.joints[first.end].at) - start) @ first.axis)
    stops = [(share, column) for share, (column, _) in zip(shares, joints, strict=True)]
    stops = sorted([*stops, (0.0 if still else 1.0, bone)])
    places = np.array([at for at, _ in stops])
    along = (points - start) @ first.axis / length
    weight = out[:, bone].copy()
    columns = [column for _, column in stops]
    # Skin at either end that has no room for two of them stays with the one at that end, and the
    # skin round it leaves that one little by little: a step would crease in a roll.
    tight = crowded | (pushed_out(out, columns, 2, most) > CROWDED) & (weight > CROWDED)
    if first.place.startswith(f"{TWIST}_arm_"):
        # The skin of an armpit goes with the chest however far down the arm it lies.
        others = [j for j in range(len(body.joints)) if j not in (*columns, *below(body, bone))]
        nearer = out[:, others].sum(axis=1) > CROWDED
    else:
        nearer = along < HALF
    for end, own in ((places[-1], ~nearer), (places[0], nearer)):
        off = distances(points, points[tight & own]) / (WAY_OFF * length)
        along = end + off.clip(0.0, 1.0) * (along - end)
    parts = np.stack([np.interp(along, places, row) for row in np.eye(len(stops))], axis=1)
    out[:, columns] = weight[:, None] * parts


def merge_crowded(out: np.ndarray, columns: list[int], most: int) -> None:
    """Of two joints of one bone the weaker goes to the stronger where a vertex would lose a joint
    that matters: only a roll shows it, a bend moves both alike."""
    for _ in columns[1:]:
        crowded = np.flatnonzero(np.sort(out, axis=1)[:, -most - 1] > 2.0 * CROWDED)
        own = out[np.ix_(crowded, columns)]
        crowded, own = (part[(own > 0.0).sum(axis=1) > 1] for part in (crowded, own))
        weakest = np.where(own > 0.0, own, np.inf).argmin(axis=1)
        rows = np.arange(len(own))
        given = own[rows, weakest]
        own[rows, weakest] = 0.0
        own[rows, own.argmax(axis=1)] += given
        out[np.ix_(crowded, columns)] = own


class Shared(NamedTuple):
    """The weights of the vertices that helpers took skin from: a row for each of `verts`, a
    column for each joint of the skin, before and after."""

    verts: np.ndarray
    before: np.ndarray
    after: np.ndarray


def given_back(
    weights: np.ndarray, helpers: list[tuple[int, int, int]], known: Shared | None
) -> tuple[np.ndarray, int]:
    """The weights without the helpers, and how many vertices got back the very ones they had.
    `helpers` are columns: the joint and the two bones its weight came from. A vertex that was
    painted since shares it between them the way it did before, or in halves."""
    out = weights.copy()
    for column, over, under in helpers:
        lower = np.full(len(weights), HALF)
        if known is not None:
            both = known.before[:, over] + known.before[:, under]
            held = both > 1e-9
            lower[known.verts[held]] = known.before[held, under] / both[held]
        given = out[:, column].copy()
        out[:, column] = 0.0
        out[:, over] += (1.0 - lower) * given
        out[:, under] += lower * given
    if known is None:
        return out, 0
    same = np.abs(weights[known.verts] - known.after).max(axis=1, initial=0.0) < UNTOUCHED
    out[known.verts[same]] = known.before[same]
    return out, int(same.sum())


def limited(weights: np.ndarray, most: int) -> np.ndarray:
    """The weights with at most so many joints a vertex. The strongest one that has to go pulls
    the others down with it, those nearest to it to almost nothing: where two neighbours keep
    different joints, no weight jumps, and the skin does not crumple along that line."""
    if weights.shape[1] <= most:
        return weights
    first_out = np.sort(weights, axis=1)[:, -most - 1, None]
    above = np.maximum(weights, first_out).clip(1e-12)
    kept = weights * (1 - (first_out / above) ** 4)
    return kept / kept.sum(1, keepdims=True)
