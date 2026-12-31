"""Bodies for the skinning stand, built by code round the skeleton of `body_sample`.

Centimeters, Y up, facing +Z, left on +X. The flesh is a union of tapered capsules between the
joints, so a body with other proportions or with its arms down is the same code with other numbers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import pairwise

import numpy as np
from bmaya_bridge import bodyposes
from bmaya_bridge.bodyroles import unit
from bmaya_bridge.wrapping.mesh import Mesh, triangulate_polygons, vertex_normals
from body_sample import DIGITS, skeleton
from wrapping.body import Points, Sdf, smin, surface_nets
from wrapping.heads_and_hands import FINGERS as HAND_CAPSULES
from wrapping.heads_and_hands import curl, hand_sdf
from wrapping.stand_shapes import HAND

from skinning.stand_score import Case, Index, Mask

Joints = dict[str, tuple[str, Points]]
Chain = list[tuple[Points, float]]
"""Points along a limb with the radius of the flesh there."""

FINGERS = ("index", "middle", "pinky", "thumb")
HAND_FINGERS = ("pinky", "ring", "middle", "index", "thumb")
SIDES = {"l": 1.0, "r": -1.0}
UP, AHEAD = np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0])
ROOM = 5.0


@dataclass(frozen=True)
class Build:
    """How thick a body is: radii at the joints. `wide` stretches the trunk sideways."""

    hips: float
    waist: float
    chest: float
    wide: float
    belly: float
    """How far the belly stands out."""
    neck: float
    shoulder: float
    elbow: float
    wrist: float
    finger: float
    thigh: float
    knee: float
    ankle: float
    along_ribs: float = 14.0
    """How far from the shoulder the arm stops growing into the ribs: from there it only touches
    them."""


THIN = Build(8.5, 7.5, 9.0, 1.35, 0.0, 4.8, 4.4, 3.4, 2.5, 0.95, 6.6, 4.8, 3.4)
USUAL = Build(10.0, 9.5, 11.0, 1.35, 1.0, 5.6, 5.6, 4.2, 2.9, 1.0, 8.0, 5.6, 3.9)
HEAVY = Build(15.0, 16.0, 14.5, 1.25, 8.0, 7.0, 7.6, 5.8, 3.6, 1.05, 10.5, 7.5, 5.0, 10.0)
BLEND = 4.0
WEB = 1.6
"""How round the skin is between two fingers. A sharper corner comes out as a pinched mesh."""
FAN = 0.3
"""How much farther from the middle finger each joint of the others goes, as a share."""


def round_chain(p: Points, chain: Chain) -> Points:
    distance = np.full(len(p), 1e3)
    for (a, first), (b, last) in pairwise(chain):
        line = b - a
        share = np.clip((p - a) @ line / (line @ line), 0.0, 1.0)
        gap = np.linalg.norm(p - a - share[:, None] * line, axis=1)
        distance = np.minimum(distance, gap - (first + share * (last - first)))
    return distance


def joined(p: Points, chains: list[Chain], blend: float) -> Points:
    distance = round_chain(p, chains[0])
    for chain in chains[1:]:
        distance = smin(distance, round_chain(p, chain), blend)
    return distance


def standing() -> Joints:
    """The skeleton of `body_sample` with its fingers spread like a fan: side by side they are too
    close for the cells of a body, and their skins would grow together."""
    joints = skeleton()
    for side in SIDES:
        hand = joints[f"hand_{side}"][1]
        along = unit(hand - joints[f"lowerarm_{side}"][1])
        for finger in FINGERS:
            names = [f"{finger}_{number}_{side}" for number in DIGITS]
            apart = FAN * (joints[names[0]][1] - hand)[2] * AHEAD
            for place, name in enumerate(names):
                over, at = joints[name]
                out = apart * (1.0 + place) if finger != "thumb" else 0.5 * apart * place
                joints[name] = (over, at + out - 0.3 * place * abs(out[2]) * along)
    return joints


def with_arms_down(joints: Joints, degrees: float) -> Joints:
    """Both arms turned toward the sides about the shoulders."""
    out = dict(joints)
    for side, sign in SIDES.items():
        turn = bodyposes.turned(np.array([0.0, 0.0, 1.0]), -sign * degrees)
        shoulder = joints[f"upperarm_{side}"][1]
        for name, (parent, at) in joints.items():
            above = name
            while above and above != f"upperarm_{side}":
                above = joints[above][0]
            if above:
                out[name] = (parent, shoulder + (at - shoulder) @ turn)
    return out


class Flesh:
    """The signed distance to a body round its joints."""

    def __init__(self, joints: Joints, build: Build) -> None:
        self.joints = joints
        self.build = build

    def at(self, name: str) -> Points:
        return self.joints[name][1]

    def trunk(self, p: Points) -> Points:
        b = self.build
        pelvis, waist, chest = self.at("pelvis"), self.at("spine_01"), self.at("chest")
        neck, head = self.at("neck"), self.at("head")
        flat = p / np.array([b.wide, 1.0, 1.0])
        torso: list[Chain] = [
            [
                (pelvis - 2.0 * UP, b.hips),
                (waist + 3.0 * UP, b.waist),
                (chest - 2.0 * UP, b.chest),
                (chest + 3.0 * UP, 0.9 * b.chest),
            ]
        ]
        if b.belly:
            front = b.belly * AHEAD
            torso.append([(pelvis + 4.0 * UP + front, b.waist), (waist + front, 0.9 * b.waist)])
        whole = joined(flat, torso, 6.0)

        girdle = [self.at(f"upperarm_{side}") for side in SIDES]
        yoke: Chain = [
            (girdle[0], 0.9 * b.shoulder),
            (chest + 9.0 * UP, b.shoulder + 1.5),
            (girdle[1], 0.9 * b.shoulder),
        ]
        throat: Chain = [(neck - 5.0 * UP, b.neck + 1.5), (neck, b.neck), (head, b.neck)]
        whole = smin(whole, joined(p, [yoke, throat], 4.0), 6.0)

        skull: Chain = [(head + 9.0 * UP, 8.4), (head + 11.0 * UP, 8.4)]
        jaw: Chain = [(head + 2.0 * UP + 3.0 * AHEAD, 5.0), (head + 6.0 * UP + 3.0 * AHEAD, 6.5)]
        return smin(whole, joined(p, [skull, jaw], 4.0), 2.5)

    def arm(self, p: Points, side: str) -> Points:
        b = self.build
        shoulder, elbow, hand = (self.at(f"{n}_{side}") for n in ("upperarm", "lowerarm", "hand"))
        along = unit(hand - elbow)
        across = 2.6 * AHEAD
        palm = hand + 6.0 * along
        limb: Chain = [
            (self.at(f"clavicle_{side}"), 0.8 * b.shoulder),
            (shoulder, b.shoulder),
            (elbow, b.elbow),
            (elbow + 0.3 * (hand - elbow), 1.08 * b.elbow),
            (hand, b.wrist),
            (palm, 2.0),
        ]
        distance = joined(p, [limb, [(palm - across, 1.7), (palm + across, 1.7)]], 2.5)
        for finger in FINGERS:
            one, two, three = (self.at(f"{finger}_{number}_{side}") for number in DIGITS)
            tip = three + 2.6 * unit(three - two)
            chain = [
                (one - 1.5 * unit(two - one), b.finger),
                (one, b.finger),
                (three, b.finger),
                (tip, 0.8 * b.finger),
            ]
            distance = smin(distance, round_chain(p, chain), WEB)
        return distance

    def leg(self, p: Points, side: str) -> Points:
        b = self.build
        thigh, shin, foot, toe = (self.at(f"{n}_{side}") for n in ("thigh", "shin", "foot", "toe"))
        limb: Chain = [
            (thigh, b.thigh),
            (shin, b.knee),
            (shin + 0.3 * (foot - shin), 1.08 * b.knee),
            (foot, b.ankle),
        ]
        heel = foot + np.array([0.0, 3.4 - foot[1], -3.0])
        sole: Chain = [(heel, 3.6), (toe, 3.0), (toe + 5.0 * AHEAD - 0.5 * UP, 2.4)]
        return joined(p, [limb, sole], 2.5)

    def __call__(self, p: Points) -> Points:
        """Limbs grow into the trunk but never into each other. Where an arm lies on the ribs or
        a thigh on the other one, a slit keeps their skins apart; it is cut last, for no other
        part to close it again."""
        trunk = self.trunk(p)
        legs = {side: self.leg(p, side) for side in SIDES}
        arms = {side: self.arm(p, side) for side in SIDES}
        along = self.build.along_ribs
        off = {
            side: np.linalg.norm(p - self.at(f"upperarm_{side}"), axis=1) - along for side in SIDES
        }
        whole = trunk
        for side in SIDES:
            whole = np.minimum(whole, smin(trunk, legs[side], BLEND))
            blend = BLEND * np.clip(-off[side] / along, 0.02, 1.0)
            whole = np.minimum(whole, smin(trunk, arms[side], blend))

        crotch = self.at("thigh_l")[1] - self.build.thigh
        whole = slit(whole, legs["l"], legs["r"], (crotch - p[:, 1]) / 2.0)
        for side in SIDES:
            whole = slit(whole, arms[side], np.minimum(trunk, legs[side]), off[side] / 4.0)
        return whole


SLIT = 2.0
"""The narrowest gap that a mesh with cells of 1.3 cm keeps open."""


def slit(whole: Points, one: Points, other: Points, free: Points) -> Points:
    """Cuts a gap where two parts meet; `free` is 0 where they are one flesh, 1 where not."""
    cut = 0.5 * (SLIT - np.abs(one - other)) - 10.0 * (1.0 - np.clip(free, 0.0, 1.0))
    return np.maximum(whole, cut)


def box_of(joints: Joints, build: Build, cell: float) -> tuple[Points, Points]:
    """Room for the whole body, with a layer of the grid in the middle plane: both sides of the
    body get the same mesh."""
    at = np.array([at for _, at in joints.values()])
    deep = max(build.hips, build.belly + build.waist) + ROOM
    wide = max(at[:, 0].max(), build.hips * build.wide + SLIT) + 2.0 * ROOM
    wide = cell * np.ceil(wide / cell)
    top = at[:, 1].max() + 22.0
    return np.array([-wide, -2.0, -deep]), np.array([wide, top, max(deep, at[:, 2].max() + 10.0)])


class Pieces:
    """Meshes put side by side in one, without welding."""

    def __init__(self) -> None:
        self.points: list[Points] = []
        self.corners: list[Index] = []

    def add(self, points: Points, quads: Index, kept: Mask) -> slice:
        """The quads whose vertices are all kept; where they stop, the edge is open."""
        quads = quads[kept[quads].all(axis=1)]
        used, again = np.unique(quads, return_inverse=True)
        start = sum(map(len, self.points))
        self.points.append(points[used])
        self.corners.append(again.reshape(-1, 4) + start)
        return slice(start, start + len(used))

    def case(self, name: str, joints: Joints) -> Case:
        names = list(joints)
        corners = np.concatenate(self.corners)
        return Case(
            name=name,
            names=names,
            parents=np.array([names.index(up) if up else -1 for up, _ in joints.values()]),
            at=np.array([at for _, at in joints.values()]),
            points=np.concatenate(self.points),
            counts=np.full(len(corners), 4),
            corners=corners.ravel(),
        )


def everywhere(points: Points) -> Mask:
    return np.ones(len(points), dtype=bool)


def meshed(sdf: Sdf, cell: float, box: tuple[Points, Points]) -> tuple[Points, Index]:
    points, quads = surface_nets(sdf, cell, *box)
    return points, np.asarray(quads)


def body(name: str, build: Build, down: float, cell: float) -> Case:
    joints = with_arms_down(standing(), down)
    points, quads = meshed(Flesh(joints, build), cell, box_of(joints, build, cell))
    made = Pieces()
    made.add(points, quads, everywhere(points))
    return made.case(name, joints)


def thin(cell: float = 1.1) -> Case:
    return body("thin", THIN, 0.0, cell)


def heavy(cell: float = 1.3) -> Case:
    """The arms hang so close that skin faces skin from the armpit to the wrist."""
    return body("heavy", HEAVY, 31.0, cell)


def dense(cell: float = 0.7) -> Case:
    return body("dense", USUAL, 0.0, cell)


def past(p: Points, joints: Joints, start: str, end: str) -> Points:
    """How far along a bone, and on past it, each point lies: 0 at `start`, 1 at `end`."""
    line = joints[end][1] - joints[start][1]
    return (p - joints[start][1]) @ line / (line @ line)


def on_arm(p: Points, flesh: Flesh) -> dict[str, Mask]:
    """The points of each arm from the shoulder on."""
    trunk = flesh.trunk(p)
    return {
        side: (flesh.arm(p, side) < trunk)
        & (past(p, flesh.joints, f"upperarm_{side}", f"lowerarm_{side}") > 0)
        for side in SIDES
    }


def pieces(cell: float = 1.2) -> Case:
    """A head, a chest, a lower body and two hands, each its own shell with open rims that reach
    a little into the next one. The hands have a finer mesh."""
    joints = standing()
    flesh = Flesh(joints, USUAL)
    made = Pieces()
    points, quads = meshed(flesh, cell, box_of(joints, USUAL, cell))
    arms = on_arm(points, flesh)
    hand = np.zeros(len(points), dtype=bool)
    for side in SIDES:
        hand |= arms[side] & (past(points, joints, f"lowerarm_{side}", f"hand_{side}") > 1.0)
    arm = arms["l"] | arms["r"]
    high = points[:, 1]
    made.add(points, quads, high > 152.0)
    made.add(points, quads, (high < 154.0) & (arm | (high > 108.0)) & ~hand)
    made.add(points, quads, (high < 110.0) & ~arm)
    for side in SIDES:
        at = joints[f"hand_{side}"][1]
        box = at - 20.0, at + 20.0
        points, quads = meshed(flesh, 0.6 * cell, box)
        made.add(points, quads, past(points, joints, f"lowerarm_{side}", f"hand_{side}") > 0.94)
    return made.case("pieces", joints)


CLOTH = 1.5
"""How far clothes stand off the skin."""


def clothes(cell: float = 1.1) -> Case:
    """A shirt down over the hips and trousers over a whole body, all in one mesh: the sleeves,
    the collar, the hems and the waist are open. The cloth has a coarser mesh than the skin."""
    joints = standing()
    flesh = Flesh(joints, USUAL)
    made = Pieces()
    points, quads = meshed(flesh, cell, box_of(joints, USUAL, cell))
    skin = made.add(points, quads, everywhere(points))
    cell *= 1.3
    box = box_of(joints, USUAL, cell)

    points, quads = meshed(lambda p: flesh(p) - CLOTH, cell, box)
    high = points[:, 1]
    arms = on_arm(points, flesh)
    made.add(points, quads, (high > 14.0) & (high < 101.0) & ~arms["l"] & ~arms["r"])

    points, quads = meshed(lambda p: flesh(p) - 2.0 * CLOTH, cell, box)
    kept = points[:, 1] > 88.0
    kept &= np.linalg.norm(points - joints["neck"][1] - 4.0 * UP, axis=1) > 13.0
    kept &= points[:, 1] < 153.0
    for side, arm in on_arm(points, flesh).items():
        kept &= ~arm | (past(points, joints, f"lowerarm_{side}", f"hand_{side}") < 0.8)
    made.add(points, quads, kept)

    case = made.case("clothes", joints)
    cloth = np.ones(len(case.points), dtype=bool)
    cloth[skin] = False
    return replace(case, cloth=cloth)


TROUSER_LEGS = {"shin": 1.4, "foot": 3.2, "toe": 3.2}
"""How far each joint of a leg goes to the middle for the thighs and knees to touch."""
STUDS = (112.0, 120.0, 128.0, 136.0)
"""How high the buttons are; the buckle is under them."""
BUCKLE = 104.0


def dressed(cell: float = 1.2) -> Case:
    """Legs together and arms near the ribs, in baggy clothes that are a mesh of their own: the
    trouser legs reach into each other and the sleeves into the shirt. Four buttons and a buckle
    lie on it."""
    joints = with_arms_down(standing(), 18.0)
    for side, sign in SIDES.items():
        for name, back in TROUSER_LEGS.items():
            over, at = joints[f"{name}_{side}"]
            joints[f"{name}_{side}"] = (over, at - [sign * back, 0.0, 0.0])
    build = replace(USUAL, thigh=9.6, knee=6.6, ankle=4.6)
    flesh = Flesh(joints, build)
    made = Pieces()
    points, quads = meshed(flesh, cell, box_of(joints, build, cell))
    skin = made.add(points, quads, everywhere(points))

    cell *= 1.3
    points, quads = meshed(flesh, cell, box_of(joints, build, cell))
    corners = triangulate_polygons(np.full(len(quads), 4), quads.ravel())
    out = vertex_normals(Mesh.of(points, corners))
    legs = np.minimum(flesh.leg(points, "l"), flesh.leg(points, "r"))
    arms = {
        side: on & (flesh.arm(points, side) < legs) for side, on in on_arm(points, flesh).items()
    }
    arm = arms["l"] | arms["r"]
    high = points[:, 1]
    made.add(points + CLOTH * out, quads, (high > 14.0) & (high < 101.0) & ~arm)

    kept = (high > 88.0) & (high < 153.0)
    kept &= np.linalg.norm(points - joints["neck"][1] - 4.0 * UP, axis=1) > 13.0
    for side in SIDES:
        kept &= ~arms[side] | (past(points, joints, f"lowerarm_{side}", f"hand_{side}") < 0.8)
    shirt = points + 1.6 * CLOTH * out
    made.add(shirt, quads, kept)
    front = shirt[kept & ~arm & (np.abs(points[:, 0]) < cell) & (points[:, 2] > 0.0)]
    for height in STUDS:
        fastened(made, front, height, np.array([0.7, 0.7, 0.35]))
    fastened(made, front, BUCKLE, np.array([3.2, 2.2, 0.6]))

    case = made.case("dressed", joints)
    cloth = np.ones(len(case.points), dtype=bool)
    cloth[skin] = False
    return replace(case, cloth=cloth, apart=True)


def fastened(made: Pieces, front: Points, height: float, half: Points) -> None:
    """A closed box with round edges on the front of a shirt."""
    middle = front[np.abs(front[:, 1] - height).argmin()] + half[2] * AHEAD
    edge = 0.5 * half[2]

    def box(p: Points) -> Points:
        return np.linalg.norm((np.abs(p - middle) - half + edge).clip(0.0), axis=1) - edge

    points, quads = meshed(box, 0.8 * half[2], (middle - half - 1.0, middle + half + 1.0))
    made.add(points, quads, everywhere(points))


PHALANGES = (0.0, 0.42, 0.72)
APART = np.array([20.0, 0.0, 0.0])


def hand_joints() -> Joints:
    """Two arms that stand on end with the palms to the front, as in a game seen by the player.
    The skin starts in the forearm. The hand of `heads_and_hands` is a right one."""
    joints: Joints = {"root": ("", np.array([0.0, -60.0, 0.0]))}
    arm = {
        "upperarm": ("root", np.array([0.0, -60.0, 0.0])),
        "lowerarm": ("upperarm", np.array([0.0, -34.0, -0.5])),
        "hand": ("lowerarm", np.array([0.0, -10.0, 0.0])),
    }
    for finger, (knuckle, tip, _) in zip(HAND_FINGERS, HAND_CAPSULES, strict=True):
        shares = np.array(PHALANGES)[:, None]
        chain = relaxed(np.array(knuckle) + shares * np.subtract(tip, knuckle))
        over = "hand"
        for number, at in zip(DIGITS, chain, strict=True):
            arm[f"{finger}_{number}"] = (over, at)
            over = f"{finger}_{number}"
    for side in SIDES:
        for name, (over, at) in arm.items():
            above = over if over == "root" else f"{over}_{side}"
            joints[f"{name}_{side}"] = (above, on_side(at, side))
    return joints


def relaxed(points: Points) -> Points:
    """Meters to centimeters, with the fingers a little bent: straight ones do not tell the palm
    from the back of the hand."""
    return 100.0 * curl(points, (25.0,) * len(HAND_FINGERS))


def on_side(points: Points, side: str) -> Points:
    """The right hand in its place, or its mirror image on the left."""
    return points - APART if side == "r" else points * [-1.0, 1.0, 1.0] + APART


def hands(cell: float = 0.4) -> Case:
    """Four fingers a few millimeters apart and a thumb, on forearms that are cut open."""
    low, high = np.array(HAND)
    low[1] = -0.28
    points, quads = meshed(hand_sdf, cell / 100.0, (low, high))
    points = relaxed(points)
    made = Pieces()
    made.add(on_side(points, "l"), quads[:, ::-1], everywhere(points))
    made.add(on_side(points, "r"), quads, everywhere(points))
    return made.case("hands", hand_joints())


CASES: dict[str, Callable[..., Case]] = {
    build.__name__: build for build in (thin, heavy, dense, pieces, hands, clothes, dressed)
}
