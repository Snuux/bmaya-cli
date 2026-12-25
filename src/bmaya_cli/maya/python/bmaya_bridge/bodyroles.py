"""Which joint is the elbow: roles of a body's joints by their names, and by the build of the
limb where a name says nothing. A joint nothing speaks for gets no role. No maya import.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from typing import NamedTuple

import numpy as np

from bmaya_bridge.jointmotion import ESCAPED, Node, Place, read_rig

SIDES = ("l", "r")
LIMBS = {"arm": ("arm", "forearm", "hand"), "leg": ("thigh", "shin", "foot")}
SIDED = ("clavicle", "arm", "forearm", "hand", "thumb", "thigh", "shin", "foot", "toe")
CENTRAL = ("pelvis", "chest", "neck", "head")
ROLES = (*(f"{role}_{side}" for role in SIDED for side in SIDES), *CENTRAL)
NEEDED = (
    *(f"{role}_{side}" for side in SIDES for limb in LIMBS.values() for role in limb),
    "chest",
    "head",
)

STILL = (0.0, 0.0, 0.0, 1.0)
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
SIDE_WORDS = {"l", "r", "left", "right", "lf", "rt", "m"}
HELPER = re.compile(
    r"\b(twist|roll|helper|half|part|bulge|muscle|corrective|jiggle|ik|pole|end|tip|nub|eff)\b"
)
# Best word first: a joint called upperarm is the arm even under one called shoulder.
WORDS = {
    "clavicle": (r"clav|collar|scapula", r"shoulder"),
    "arm": (r"(upper|up) ?arm|arm ?(upper|up)\b|humerus", r"\barm\b", r"shoulder"),
    "forearm": (r"fore ?arm|(lower|low) ?arm|arm ?(lower|low)\b|elbow|\bfore\b",),
    "hand": (r"\bhand\b|wrist",),
    "thumb": (r"thumb",),
    "thigh": (r"thigh|(upper|up) ?leg|leg ?(upper|up)\b|femur", r"\bleg\b", r"\bhip\b"),
    "shin": (r"shin|calf|(lower|low) ?leg|leg ?(lower|low)\b|knee", r"\bleg\b"),
    "foot": (r"foot|ankle|\bboot\b",),
    "toe": (r"\btoes?|\bball\b",),
    "head": (r"\bhead\b",),
}
METACARPAL = re.compile(r"metacarpal|\bcup\b|\bpalm\b")
# The upper and the lower bone of a limb are about as long as each other.
MOST_UNLIKE = math.log(1.8)
LOW_FOOT = 0.2
SAME_PLACE = 0.01
OFF_MIDDLE = 0.01
FAN = 3


class Joint(NamedTuple):
    """`parent` is an index into the same list, parents first; `skins` says that the joint is
    an influence of the mesh, `rides` that the scene ties it to other joints of the skeleton."""

    path: str
    name: str
    parent: int
    at: tuple[float, float, float]
    skins: bool
    rides: bool = False


class Body(NamedTuple):
    """`spine` and `neck` run from the pelvis up, `fingers` holds the chains of a side without
    its thumb. `by_shape` lists the roles the build of the limb gave, `unknown` the joints that
    move skin and have no role. `out` is the way each side points from the middle."""

    joints: list[Joint]
    roles: dict[str, int]
    spine: list[int]
    neck: list[int]
    fingers: dict[str, list[list[int]]]
    thumbs: dict[str, list[int]]
    by_shape: list[str]
    missing: list[str]
    unknown: list[int]
    up: np.ndarray
    front: np.ndarray
    out: dict[str, np.ndarray]


def words(name: str) -> str:
    """The words of a joint's name without its side and numbers: "upper arm"."""
    plain = ESCAPED.sub(lambda found: chr(int(found[1])), name)
    leaf = re.split(r"[|:]", plain)[-1]
    found = [word.lower() for word in WORD.findall(leaf)]
    return " ".join(word for word in found if word not in SIDE_WORDS)


def unit(vector: np.ndarray) -> np.ndarray:
    size = float(np.linalg.norm(vector))
    return vector / size if size > 1e-9 else np.zeros(3)


class Finder:
    def __init__(self, joints: list[Joint], up: int, given: dict[str, int]) -> None:
        self.joints = joints
        self.at = np.array([joint.at for joint in joints])
        self.words = [words(joint.name) for joint in joints]
        self.given = given
        self.up = up
        self.useful = [joint.skins for joint in joints]
        for index in reversed(range(len(joints))):
            if self.useful[index] and joints[index].parent >= 0:
                self.useful[joints[index].parent] = True
        self.kids: list[list[int]] = [[] for _ in joints]
        for index, joint in enumerate(joints):
            if joint.parent >= 0 and self.useful[index]:
                self.kids[joint.parent].append(index)

        self.under = [0] * len(joints)
        for index in reversed(range(len(joints))):
            for kid in self.kids[index]:
                self.under[index] += 1 + self.under[kid]
        self.helper = [
            joint.rides or bool(HELPER.search(self.words[index])) or self.doubles(index)
            for index, joint in enumerate(joints)
        ]

        above = {index: joints[joint.parent].path for index, joint in enumerate(joints)}
        nodes = {
            joint.path: Node(
                joint.path, joint.name, above[index] if joint.parent >= 0 else "", [], []
            )
            for index, joint in enumerate(joints)
        }
        rig = read_rig(nodes, {joint.path: Place(joint.at, STILL) for joint in joints}, up, [])
        self.rig_front = np.array(rig.forward)
        self.side = [rig.sides[joint.path] for joint in joints]
        self.spread_sides()
        self.roles: dict[str, int] = dict(given)
        self.by_shape: list[str] = []

    def spread_sides(self) -> None:
        """A joint without a side of its own takes that of the limb it is in: the one over it,
        or the one under it when it stands off the middle itself."""
        left = np.cross(np.eye(3)[self.up], self.rig_front)
        heights = self.at[:, self.up]
        off = OFF_MIDDLE * float(heights.max() - heights.min())
        for index, joint in enumerate(self.joints):
            if not self.side[index] and joint.parent >= 0:
                self.side[index] = self.side[joint.parent]
        for index in reversed(range(len(self.joints))):
            under = {self.side[kid] for kid in self.kids[index]}
            if self.side[index] or len(under) != 1 or self.joints[index].parent < 0:
                continue
            step = float((self.at[index] - self.at[self.joints[index].parent]) @ left)
            if abs(step) > off:
                self.side[index] = under.pop()

    def doubles(self, index: int) -> bool:
        """A helper stands where the joint it helps stands, and carries less."""
        near = np.linalg.norm(self.at - self.at[index], axis=1) < SAME_PLACE
        return any(self.under[other] > self.under[index] for other in np.flatnonzero(near))

    def above(self, index: int) -> list[int]:
        """The joints over this one, nearest first."""
        found = []
        parent = self.joints[index].parent
        while parent >= 0:
            found.append(parent)
            parent = self.joints[parent].parent
        return found

    def below(self, index: int) -> list[int]:
        found = []
        waiting = list(self.kids[index])
        while waiting:
            found.append(waiting.pop(0))
            waiting.extend(self.kids[found[-1]])
        return found

    def gap(self, one: int, other: int) -> float:
        return float(np.linalg.norm(self.at[one] - self.at[other]))

    def called(self, role: str, among: Iterable[int], taken: Iterable[int] = ()) -> int | None:
        """The highest of these joints whose name says the role, by the best word that is there:
        a bone split along its length starts at its first joint."""
        pool = [
            index
            for index in among
            if self.useful[index] and index not in taken and not self.helper[index]
        ]
        for pattern in WORDS[role]:
            hits = [index for index in pool if re.search(pattern, self.words[index])]
            if hits:
                return min(hits, key=lambda index: len(self.above(index)))
        return None

    def set(self, role: str, index: int | None, by_shape: bool = False) -> None:
        if index is None or role in self.roles:
            return
        self.roles[role] = index
        if by_shape:
            self.by_shape.append(role)

    def longest(self, index: int) -> list[int]:
        """The way down from a joint that reaches farthest."""

        def reach(at: int) -> float:
            return max((self.gap(at, kid) + reach(kid) for kid in self.kids[at]), default=0.0)

        path = [index]
        while self.kids[path[-1]]:
            here = path[-1]
            path.append(max(self.kids[here], key=lambda kid: self.gap(here, kid) + reach(kid)))
        return path

    def limb_end(self, side: str, limb: str) -> int | None:
        """The hand where fingers fan out, the foot low over the ground."""
        sided = [i for i in range(len(self.joints)) if self.useful[i] and self.side[i] == side]
        if limb == "arm":
            fans = {index: len(self.finger_chains(index)) for index in sided}
            most = max(fans.values(), default=0)
            whole = [index for index, count in fans.items() if count == most]
            return max(whole, key=lambda i: len(self.above(i))) if most >= FAN else None
        heights = self.at[:, self.up]
        low = heights.min() + LOW_FOOT * (heights.max() - heights.min())
        for index in sided:
            over = self.above(index)
            reached = len(over) > 2 and self.side[over[1]] == side
            if heights[index] < low and reached and self.kids[index]:
                return index
        return None

    def solve_limb(self, side: str, limb: str) -> None:
        upper, lower, end = (f"{role}_{side}" for role in LIMBS[limb])
        sided = [i for i in range(len(self.joints)) if self.useful[i] and self.side[i] == side]
        self.set(end, self.called(LIMBS[limb][2], sided))
        if end not in self.roles:
            self.set(end, self.limb_end(side, limb), by_shape=True)
        if end not in self.roles:
            self.set(lower, self.called(LIMBS[limb][1], sided))
            self.set(upper, self.called(LIMBS[limb][0], sided, self.roles.values()))
            return

        chain = [index for index in self.above(self.roles[end]) if self.side[index] == side]
        if limb == "leg" and upper not in self.roles:
            # LeftUpLeg over LeftLeg, but leg_l over shin_l: "leg" is what the other is not.
            sure = [i for i in chain if re.search(WORDS["thigh"][0], self.words[i])]
            self.set(lower, self.called("shin", [i for i in chain if i not in sure]))
            if lower in self.roles and not sure:
                over = self.above(self.roles[lower])
                if self.called("thigh", [i for i in chain if i in over]) is None:
                    del self.roles[lower]
        self.set(lower, self.called(LIMBS[limb][1], chain))
        over = self.above(self.roles[lower]) if lower in self.roles else chain
        self.set(upper, self.called(LIMBS[limb][0], [index for index in chain if index in over]))
        self.fill(upper, lower, self.roles[end], chain)

    def fill(self, upper: str, lower: str, end: int, chain: list[int]) -> None:
        """The missing one or two bones over a known hand or foot: those that split the limb
        most evenly. A limb that has no even split keeps its holes."""
        if upper in self.roles and lower in self.roles:
            return
        best = None
        for middle in chain:
            if self.roles.get(lower, middle) != middle:
                continue
            for top in self.above(middle):
                if top not in chain or self.roles.get(upper, top) != top:
                    continue
                first = self.gap(top, middle)
                second = self.gap(middle, end)
                if min(first, second) < SAME_PLACE:
                    continue
                unlike = abs(math.log(first / second))
                if best is None or unlike < best[0]:
                    best = (unlike, top, middle)
        if best and best[0] < MOST_UNLIKE:
            self.set(upper, best[1], by_shape=True)
            self.set(lower, best[2], by_shape=True)

    def finger_chains(self, hand: int) -> list[list[int]]:
        """Chains of two joints and more under a hand, past the palm they share."""

        def real(index: int) -> list[int]:
            kept: list[int] = []
            for kid in self.kids[index]:
                doubled = any(self.gap(kid, other) < SAME_PLACE for other in kept)
                if not doubled and not self.helper[kid]:
                    kept.append(kid)
            return kept

        chains = []
        waiting = [[kid] for kid in real(hand)]
        while waiting:
            chain = waiting.pop(0)
            onward = real(chain[-1])
            if len(onward) > 1 and len(chain) == 1:
                waiting.extend([kid] for kid in onward)
            elif onward:
                waiting.insert(0, [*chain, onward[0]])
            else:
                chains.append(chain)
        skinned = [[index for index in chain if self.joints[index].skins] for chain in chains]
        bare = [[i for i in chain if not METACARPAL.search(self.words[i])] for chain in skinned]
        return [chain for chain in bare if len(chain) > 1]

    def common(self, indices: list[int]) -> int | None:
        """The nearest joint over all of these."""
        if not indices:
            return None
        lines = [self.above(index) for index in indices]
        shared = [index for index in lines[0] if all(index in line for line in lines)]
        return shared[0] if shared else None

    def way(self, top: int, bottom: int) -> list[int]:
        """The joints from under `top` down to `bottom`."""
        over = self.above(bottom)
        kept = over[: over.index(top)] if top in over else over
        return [*reversed(kept), bottom]


def between(finder: Finder) -> set[int]:
    """The pieces of split bones: joints on the way from one role to the next."""
    found: set[int] = set()
    for index in finder.roles.values():
        way = []
        for over in finder.above(index):
            if over in finder.roles.values():
                found.update(way)
                break
            way.append(over)
    return found


def find_body(joints: list[Joint], up: int, given: dict[str, int] | None = None) -> Body:
    """The roles of a skeleton at its bind pose; `given` holds the ones the caller names."""
    finder = Finder(joints, up, given or {})
    roles = finder.roles
    everything = range(len(joints))
    fingers: dict[str, list[list[int]]] = {}
    thumbs: dict[str, list[int]] = {}
    for side in SIDES:
        finder.solve_limb(side, "arm")
        finder.solve_limb(side, "leg")
        if f"arm_{side}" in roles:
            over = [i for i in finder.above(roles[f"arm_{side}"]) if finder.side[i] == side]
            finder.set(f"clavicle_{side}", finder.called("clavicle", over))
            if over:
                finder.set(f"clavicle_{side}", over[-1], by_shape=True)
        if f"foot_{side}" in roles:
            under = finder.below(roles[f"foot_{side}"])
            finder.set(f"toe_{side}", finder.called("toe", under))
        if f"hand_{side}" in roles:
            hand = roles[f"hand_{side}"]
            chains = finder.finger_chains(hand)
            named = [chain for chain in chains if "thumb" in finder.words[chain[0]]]
            if f"thumb_{side}" in roles:
                named = [chain for chain in chains if roles[f"thumb_{side}"] in chain]
            if not named and len(chains) >= FAN:
                named = [min(chains, key=lambda chain: finder.gap(hand, chain[0]))]
            thumbs[side] = named[0] if named else []
            fingers[side] = [chain for chain in chains if chain not in named]
            if thumbs[side]:
                finder.set(f"thumb_{side}", thumbs[side][0])

    limb_tops = [roles.get(f"clavicle_{side}", roles.get(f"arm_{side}")) for side in SIDES]
    finder.set("chest", finder.common([index for index in limb_tops if index is not None]))
    thighs = [roles[f"thigh_{side}"] for side in SIDES if f"thigh_{side}" in roles]
    finder.set("pelvis", finder.common(thighs))
    finder.set("head", finder.called("head", everything))

    spine: list[int] = []
    neck: list[int] = []
    if "chest" in roles:
        chest = roles["chest"]
        bottom = finder.common([chest, *thighs]) if thighs else None
        line = finder.way(bottom, chest) if bottom is not None else [chest]
        spine = [index for index in line if finder.useful[index]]
        if "head" in roles and chest in finder.above(roles["head"]):
            neck = finder.way(chest, roles["head"])
            finder.set("neck", neck[0])

    up_axis = np.eye(3)[up]
    front = finder.rig_front
    feet = np.zeros(3)
    for side in SIDES:
        if f"foot_{side}" in roles and f"toe_{side}" in roles:
            step = finder.at[roles[f"toe_{side}"]] - finder.at[roles[f"foot_{side}"]]
            feet += unit(step - up_axis * (step @ up_axis))
    if np.linalg.norm(feet) > 0.5:
        front = unit(feet)
    left = np.cross(up_axis, front)

    middle = finder.at.mean(axis=0)
    trunk = [roles[role] for role in ("chest", "pelvis") if role in roles]
    if trunk:
        middle = finder.at[trunk].mean(axis=0)
    out = {}
    for side in SIDES:
        own = [index for role, index in roles.items() if role.endswith(f"_{side}")]
        offset = (finder.at[own] - middle).mean(axis=0) @ left if own else 0.0
        fallback = 1.0 if side == "l" else -1.0
        out[side] = left * (math.copysign(1.0, offset) if offset else fallback)

    known = {*roles.values(), *spine, *neck, *between(finder)}
    for side in fingers:
        known.update(index for chain in [*fingers[side], thumbs[side]] for index in chain)
    unknown = [
        index
        for index, joint in enumerate(joints)
        if joint.skins and index not in known and not finder.helper[index]
    ]
    missing = [role for role in NEEDED if role not in roles]
    return Body(
        joints,
        roles,
        spine,
        neck,
        fingers,
        thumbs,
        finder.by_shape,
        missing,
        unknown,
        up_axis,
        front,
        out,
    )
