"""What to do about a trouble `bmaya skin --bend` found: whose weight is wrong there, and the
`--fix` that mends it where one does. No maya import.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import NamedTuple

import numpy as np

from bmaya_bridge.bendcheck import Homes, Skin, verts_at
from bmaya_bridge.bodyposes import ROLLS
from bmaya_bridge.bodyroles import SIDES, Body

BEYOND = 1.2
"""A bone this many radii of the limb away from where the skin belongs has no business there. The
bones that meet at a joint come to 1.0 at most, those of another limb to 1.3 and more."""
SLIGHT = 0.05
MUCH = 0.25
"""With less than this from afar on the same limb or the other leg, skin tears or folds between
two bones of the joint all the same."""
FLAT = 1.7
"""How thin a limb may still be after `--bind`: past this score binding anew helps."""
SPREAD = 0.25
"""With so much of the skin round a zone held from afar too, `--fix` has nothing good to take."""
FOLDED = 1.2
"""The same for a wrist or an ankle after `--fold` with WIDTH."""
COLLAPSED = 5.0
"""An elbow or a knee past this score is blended half and half far up both bones. A helper there
folds it sharply, so the passage is narrowed first; the worst bends of finished skins and of
`--bind` come to 4.3."""
WIDTH = "1,1"
USUAL = 1.0
"""A joint more in the game is worth it only for what is worse than on hand-made skins."""
GROWN = (2.0, 3.0)
"""How far --fix grows round a spot of a finger, in its radii."""
HOLDS = 0.1
TWISTED = {"wrist": ("forearm", 0.06), "shoulder": ("arm", 0.3)}
"""Where twist joints bring back what a roll takes: the bone they share it along, and how much of
the skin there may be held from afar. With more, that skin does not go with them and creases."""
SAMPLES = 200
AROUND = 40
HOLDERS_SHOWN = 8


SHAPE = "Add a shape for this pose"
MOVE = "Move weight from {far} to {home}"
BLEND = "Blend {one} and {other} wider"
NO_FIX = "No --fix mends this: a shape, or leave it"
BY_HAND = "{words}, by hand"
WEIGHTS_FIRST = "Mend the weights here, then add twist joints"


class Rule(NamedTuple):
    """`words` names bones as {far}, {home}, {one} and {other}. `mend` is the command that does
    it: "side" is --fix of that side of the joint, by the bones that hold skin round it, "spot"
    --fix of the vertices, by the bone they belong to, "fold" --fold of the joint, "half" and
    "twist" --helpers, "shape" --shape of the place in that pose, "bind" --bind for the whole
    mesh, "" none."""

    words: str
    mend: str


# What a painter of weights does about each measure and cause. `mend` is what helped when every
# command was run on every trouble of three bodies, each bound in two ways; without one the words
# are all there is.
RULES = {
    ("bulge", "other leg"): Rule(MOVE, "side"),
    ("crease", "other leg"): Rule(MOVE, "bind"),
    ("stretch", "other leg"): Rule(MOVE, "bind"),
    ("bulge", "other limb"): Rule(MOVE, "bind"),
    ("crease", "other limb"): Rule(MOVE, "bind"),
    ("stretch", "other limb"): Rule(MOVE, "bind"),
    ("bulge", "other finger"): Rule(MOVE, "spot"),
    ("crease", "other finger"): Rule(MOVE, "spot"),
    ("stretch", "other finger"): Rule(MOVE, "spot"),
    ("bulge", "too far"): Rule(MOVE, "spot"),
    ("crease", "too far"): Rule(MOVE, "side"),
    ("stretch", "too far"): Rule(MOVE, "side"),
    ("bulge", "joint"): Rule("Give {home} more of the weight, {other} less", "side"),
    ("crease", "joint"): Rule(BLEND, "side"),
    ("stretch", "joint"): Rule(BLEND, "side"),
    ("crease", "deep bend"): Rule(SHAPE, ""),
    ("volume", "wide bend"): Rule("Narrow this bend", "fold"),
    ("volume", "flat"): Rule("Bind anew, or add a shape for this pose", "bind"),
    ("volume", "thin bend"): Rule("Let a helper joint take half of the bend", "half"),
    ("crease", "one pose"): Rule(SHAPE, "shape"),
    ("volume", "one pose"): Rule(SHAPE, "shape"),
    ("volume", "joint"): Rule(SHAPE, ""),
    ("volume", "roll"): Rule("Let a twist joint take part of the turn", "twist"),
}
DEEP = ("elbow", "knee")
BENDS = ("elbow", "knee", "wrist", "ankle")
SHAPES = {
    ("shoulder", "volume"): ("arm_back",),
    ("hip", "volume"): ("leg_side",),
    ("wrist", "volume"): ("wrist_up",),
    ("ankle", "volume"): ("foot_down",),
    ("elbow", "volume"): ("elbow_90", "elbow_140"),
    ("knee", "volume"): ("knee_90", "knee_140"),
    ("elbow", "crease"): ("elbow_90",),
    ("knee", "crease"): ("knee_90",),
}
"""The poses where `--shape` made the trouble smaller on every skin it was run on. With an arm or
a leg in front it did nothing for some, or refused."""
WHOLE = ("fingers", "spine")
"""Places without sides, whose skin has no good border to take weights from."""

SHAPELESS = (*WHOLE, "neck")
"""Places `--shape` makes nothing for."""


class Advice(NamedTuple):
    """`words` with the names of `bones` in them. `zone`, `grow` in cm and `holders` are what
    `--fix` is called with, `command` is what helps instead; without either nothing does."""

    words: str
    bones: dict[str, str]
    zone: str = ""
    grow: float = 0.0
    holders: tuple[str, ...] = ()
    command: str = ""

    def text(self, short: Callable[[str], str] = str) -> str:
        return self.words.format(**{key: short(name) for key, name in self.bones.items()})

    def flags(self, per_cm: float) -> str:
        """What follows `bmaya skin MESH`, with lengths in scene units."""
        if not self.zone:
            return self.command
        bones = ",".join(self.holders)
        if "|" in bones:  # a shell reads a bare one as a pipe
            bones = f'"{bones}"'
        return f"--fix {self.zone} --grow {self.grow * per_cm:.3g} --bones {bones}"


def once_bound(advice: Advice, place: str, issue: str, pose: str) -> Advice:
    """What is left to do when the weights are those of --bind already."""
    if advice.command != "--bind":
        return advice
    if issue == "thin" and place.partition("_")[0] not in SHAPELESS:
        return Advice(SHAPE, {}, command=f"--shape {place}={pose}")
    return Advice(NO_FIX, {})


def limb_of(body: Body, joint: int) -> str:
    """The limb a joint moves, "arm_l", or "" for the trunk; a helper goes with its parent."""
    limbs = {}
    for side in SIDES:
        for limb, roles in (
            ("arm", ("arm", "forearm", "hand")),
            ("leg", ("thigh", "shin", "foot")),
        ):
            limbs.update({body.roles.get(f"{role}_{side}", -1): f"{limb}_{side}" for role in roles})
    trunk = {*body.spine, *body.neck, body.roles.get("pelvis", -1)}
    while joint >= 0:
        if joint in limbs:
            return limbs[joint]
        if joint in trunk:
            return ""
        joint = body.joints[joint].parent
    return ""


def limb_of_place(place: str) -> str:
    part, _, side = place.partition("_")
    if not side:
        return ""
    return f"{'leg' if part in ('hip', 'knee', 'ankle') else 'arm'}_{side}"


def beyond(skin: Skin, joint: int, verts: np.ndarray, place: str) -> np.ndarray:
    """How far past its own part a joint would hold these vertices: from the point of the bone
    that each belongs to, to the nearest bone of the joint, in radii of the limb."""
    starts = np.array([skin.body.joints[segment.start].at for segment in skin.segments])
    tips = np.array([segment.tip for segment in skin.segments])
    homes = skin.home[verts]
    feet = nearest_on(skin.points[verts], starts[homes], tips[homes])
    own = [index for index, segment in enumerate(skin.segments) if segment.start == joint]
    if not own:
        at = np.array(skin.body.joints[joint].at)
        own = [int(np.linalg.norm(nearest_on(at, starts, tips) - at, axis=1).argmin())]
    gaps = [np.linalg.norm(nearest_on(feet, starts[i], tips[i]) - feet, axis=1) for i in own]
    return np.min(gaps, axis=0) / skin.radius[place]


def keeper(skin: Homes, weights: np.ndarray, joint: int) -> int:
    """The joint itself, or the helper under it that holds its skin when it holds none."""
    if weights[:, joint].max() >= HOLDS:
        return joint
    known = {segment.start for segment in skin.segments}
    under = [
        index
        for index, each in enumerate(skin.body.joints)
        if each.parent == joint and index not in known
    ]
    held = max(under, key=lambda index: float(weights[:, index].sum()), default=joint)
    return held if weights[:, held].max() >= HOLDS else joint


def taker(skin: Skin, weights: np.ndarray, vertex: int) -> int:
    """The joint the skin of a vertex's own bone goes with there: the bone's, or the helper on it
    that holds more of the skin round the vertex."""
    home = skin.segments[skin.home[vertex]].start
    own = np.flatnonzero(skin.home == skin.home[vertex])
    gaps = np.linalg.norm(skin.points[own] - skin.points[vertex], axis=1)
    held = weights[own[np.argsort(gaps)[:AROUND]]].sum(axis=0)
    known = {segment.start for segment in skin.segments}
    under = [
        index
        for index, joint in enumerate(skin.body.joints)
        if joint.parent == home and index not in known
    ]
    return max([home, *under], key=lambda index: float(held[index]))


def nearest_on(points: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    lines = ends - starts
    along = ((points - starts) * lines).sum(axis=-1) / (lines * lines).sum(axis=-1).clip(1e-12)
    return starts + along.clip(0.0, 1.0)[..., None] * lines


def advise(
    skin: Skin,
    weights: np.ndarray,
    place: str,
    side: str,
    measure: str,
    score: float,
    pose: str,
    verts: list[int],
    pulls: list[tuple[int, float]],
    missing: Collection[str],
) -> Advice:
    """`weights` has a column per joint of the body; `pulls` are the bones on `verts` with their
    shares, as `bendcheck.pulls` gives them. `missing` are the places where `--helpers` can put
    a joint (`helperjoints.Helper.place`)."""
    spot = np.array(verts)
    homes, first, counts = np.unique(skin.home[spot], return_index=True, return_counts=True)
    order = np.argsort(-counts)
    nearest = [skin.segments[index].start for index in homes[order]]
    owners = list(dict.fromkeys(taker(skin, weights, vertex) for vertex in spot[first[order]]))
    # The skin over the ribs is the chest's as much as the clavicle's, however far its bone runs.
    ribs = place.startswith("shoulder") and not limb_of(skin.body, nearest[0])
    far = [
        (joint, share)
        for joint, share in pulls
        if share >= SLIGHT
        and joint not in owners
        and not (ribs and joint in skin.body.spine)
        and np.average(beyond(skin, joint, spot, place), weights=weights[spot, joint]) > BEYOND
    ]
    stranger = limb_of(skin.body, far[0][0]) if far else ""
    foreign = sum(share for _, share in far)
    cause = cause_of(place, measure, score, pose, foreign, stranger, missing)
    rule = RULES[measure, cause]

    one, other = most_on(skin, weights, spot)
    named = {"home": owners[0], "one": one, "other": other}
    if measure == "bulge":
        named["other"] = next((joint for joint, _ in pulls if joint != owners[0]), owners[0])
    if far:
        named["far"] = far[0][0]
        pulled = spot[weights[spot, far[0][0]].argmax()]
        named["home"] = taker(skin, weights, pulled)
    names = [joint.name for joint in skin.body.joints]
    bones = {key: names[joint] for key, joint in named.items() if f"{{{key}}}" in rule.words}

    radius = skin.radius[place]
    fingers = place.startswith("fingers")
    if rule.mend == "spot":
        zone, name = spot, "vtx:" + ",".join(map(str, verts))
        grow = radius if place == "neck" else GROWN[0] * radius
        if fingers:
            grow = past_damage(skin, weights, spot, far, radius)
        near = round_zone(skin, zone, grow)
        holders = owners
    elif rule.mend == "side" and len(zone := side_at(skin, place, side)):
        name = f"{place}:{side}"
        grow = radius
        near = round_zone(skin, zone, grow)
        holders = holders_in(skin, weights, near, limb_of_place(place))
    elif rule.mend == "fold":
        return Advice(rule.words, bones, command=f"--fold {place} --width {WIDTH}")
    elif rule.mend == "half":
        return Advice(rule.words, bones, command=f"--helpers {place.partition('_')[0]}")
    elif rule.mend == "shape":
        return Advice(rule.words, bones, command=f"--shape {place}={pose}")
    elif rule.mend == "twist":
        near = np.isin(np.arange(len(skin.points)), skin.places[place])
        _, most = TWISTED[place.partition("_")[0]]
        helps = score > USUAL and held_from_afar(skin, weights, near, place) <= most
        if not helps:
            return Advice(WEIGHTS_FIRST, {})
        return Advice(rule.words, bones, command="--helpers twist")
    elif rule.mend == "side":
        if place.partition("_")[0] in SHAPELESS:
            return Advice(BY_HAND.format(words=rule.words), bones)
        return Advice(NO_FIX, {})
    else:
        return Advice(rule.words, bones, command="--bind" if rule.mend == "bind" else "")
    near[zone] = False
    if not fingers and held_from_afar(skin, weights, near, place) > SPREAD:
        return Advice(rule.words, bones, command="--bind")
    return Advice(rule.words, bones, name, grow, tuple(names[i] for i in holders))


def most_on(skin: Skin, weights: np.ndarray, spot: np.ndarray) -> tuple[int, int]:
    """The two joints that hold most of the spot, or of what lies on one bone of it: the worst
    skin of a fist is on several fingers."""
    held = weights[spot[skin.home[spot] == skin.home[spot[0]]]].mean(axis=0)
    if np.count_nonzero(held > SLIGHT) < 2:
        held = weights[spot].mean(axis=0)
    one, other = np.argsort(-held, kind="stable")[:2].tolist()
    return one, other


def cause_of(
    place: str,
    measure: str,
    score: float,
    pose: str,
    far: float,
    stranger: str,
    missing: Collection[str],
) -> str:
    """`far` is the weight of the bones that have no business there, `stranger` the limb of the
    first of them, "" for the trunk."""
    own = limb_of_place(place)
    part, _, side = place.partition("_")
    rolled = pose in ROLLS
    shaped = score > USUAL and pose in SHAPES.get((part, measure), ())
    if measure == "volume":
        if rolled and own:
            bone, _ = TWISTED.get(part, ("", 0.0))
            return "roll" if f"twist_{bone}_{side}_1" in missing else "joint"
        if part in DEEP:
            if score > COLLAPSED:
                return "wide bend"
            if score > USUAL and place in missing:
                return "thin bend"
        elif part in BENDS:
            if score > FOLDED:
                return "wide bend"
        elif score > FLAT:
            return "flat"
        return "one pose" if shaped else "joint"
    near = stranger in ("", own)
    twin = not near and own[:3] == stranger[:3]
    if far >= SLIGHT and not near and not twin:
        return "other limb"
    if far >= (SLIGHT if measure == "bulge" else MUCH):
        if twin:
            return "other leg"
        return "other finger" if place.startswith("fingers") else "too far"
    if shaped:
        return "one pose"
    if measure == "crease" and not rolled and part in DEEP:
        return "deep bend"
    return "joint"


def mends(place: str, side: str) -> bool:
    """Not over the neck, where a zone takes in the skull and bends it, and not between the
    thighs: what the skin there gains the front of the hip loses."""
    part = place.partition("_")[0]
    return part not in WHOLE and (part, side) not in (("neck", "over"), ("hip", "under"))


def past_damage(
    skin: Skin,
    weights: np.ndarray,
    spot: np.ndarray,
    far: list[tuple[int, float]],
    radius: float,
) -> float:
    """How far a zone round the spot has to grow to hold all of the skin on its bones that the
    wrong joints pull, and the good skin next to it: a whole tip of a finger, not a few of its
    vertices."""
    held = weights[:, [joint for joint, _ in far]].max(axis=1) >= HOLDS
    wrong = skin.points[held & np.isin(skin.home, skin.home[spot])]
    gaps = np.linalg.norm(wrong[:, None] - skin.points[spot][None], axis=2).min(axis=1)
    return float(np.clip(gaps.max(initial=0.0) + radius, *(radius * np.array(GROWN))))


def side_at(skin: Skin, place: str, side: str) -> np.ndarray:
    """The skin --fix takes on that side; a mesh that ends there, like a shirt, may have none."""
    if not side or not mends(place, side):
        return np.empty(0, int)
    return verts_at(skin, place, side)


def round_zone(skin: Skin, zone: np.ndarray, grow: float) -> np.ndarray:
    """A mask of the vertices of the zone and of those nearer to it than `grow`."""
    near = np.zeros(len(skin.points), bool)
    for at in skin.points[zone[:: max(len(zone) // SAMPLES, 1)]]:
        near |= np.linalg.norm(skin.points - at, axis=1) < grow
    return near


def holders_in(skin: Skin, weights: np.ndarray, near: np.ndarray, limb: str) -> list[int]:
    """The joints that hold the skin there, but for those of another limb."""
    rows = weights[near]
    held = [
        joint
        for joint in np.argsort(-rows.mean(axis=0), kind="stable").tolist()
        if rows[:, joint].max() >= HOLDS and limb_of(skin.body, joint) in ("", limb)
    ]
    return held[:HOLDERS_SHOWN]


def held_from_afar(skin: Skin, weights: np.ndarray, near: np.ndarray, place: str) -> float:
    """How much of the weight there belongs to bones that have no business there."""
    verts = np.flatnonzero(near)
    if not len(verts):
        return 0.0
    held = 0.0
    for joint in np.flatnonzero(weights[verts].max(axis=0) >= SLIGHT).tolist():
        share = weights[verts, joint]
        held += float(share[beyond(skin, joint, verts, place) > BEYOND].sum())
    return held / len(verts)
