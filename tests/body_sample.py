"""A body made of tubes, and the four ways its skin gets spoiled: for the bend checks, with Maya
and without. It stands in an A-pose, faces +z with y up, and is left on +x."""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np
from bmaya_bridge import bodyposes, bodyroles

SIDES_ROUND = 12
RING_STEP = 2.0

CENTRE = (
    ("pelvis", "", (0.0, 98.0, 0.0)),
    ("spine_01", "pelvis", (0.0, 108.0, 0.0)),
    ("spine_02", "spine_01", (0.0, 120.0, 0.0)),
    ("chest", "spine_02", (0.0, 132.0, 0.0)),
    ("neck", "chest", (0.0, 149.0, 0.0)),
    ("head", "neck", (0.0, 159.0, 0.0)),
)
SIDED = (
    ("clavicle", "chest", (3.0, 143.0, 0.0)),
    ("upperarm", "clavicle", (17.0, 143.0, 0.0)),
    ("lowerarm", "upperarm", (37.0, 123.0, -1.0)),
    ("hand", "lowerarm", (54.0, 106.0, 2.0)),
    ("thigh", "pelvis", (9.0, 93.0, 0.0)),
    ("shin", "thigh", (9.5, 51.0, 1.0)),
    ("foot", "shin", (10.0, 9.0, -1.0)),
    ("toe", "foot", (10.0, 3.0, 12.0)),
)
FINGERS = (("index", 3.0), ("middle", 0.0), ("pinky", -3.0))
KNUCKLE = 9.0
PHALANX = 3.0
DIGITS = ("01", "02", "03")


class Sample(NamedTuple):
    """`parents` are indices, `weights` has a row per vertex and a column per joint."""

    names: list[str]
    parents: list[int]
    at: np.ndarray
    points: np.ndarray
    counts: list[int]
    corners: list[int]
    weights: np.ndarray


class Tube(NamedTuple):
    """A skin round a line; `reach` is how far a joint's bend spreads along it."""

    line: list[tuple[np.ndarray, float]]
    joints: list[str]
    reach: list[float]


def skeleton() -> dict[str, tuple[str, np.ndarray]]:
    found = {name: (parent, np.array(at)) for name, parent, at in CENTRE}
    for side, sign in (("l", 1.0), ("r", -1.0)):
        mirror = np.array([sign, 1.0, 1.0])
        for name, parent, at in SIDED:
            over = parent if parent in found else f"{parent}_{side}"
            found[f"{name}_{side}"] = (over, np.array(at) * mirror)

        hand = found[f"hand_{side}"][1]
        along = bodyroles.unit(hand - found[f"lowerarm_{side}"][1])
        chains = [(name, along * KNUCKLE + np.array([0.0, 0.0, z]), along) for name, z in FINGERS]
        ahead = bodyroles.unit(along + np.array([0.0, 0.0, 1.2]))
        chains.append(("thumb", along * 2.0 + np.array([0.0, 0.0, 3.0]), ahead))
        for name, offset, way in chains:
            over = f"hand_{side}"
            for number in range(3):
                joint = f"{name}_0{number + 1}_{side}"
                found[joint] = (over, hand + offset + way * PHALANX * number)
                over = joint
    return found


def tubes(joints: dict[str, tuple[str, np.ndarray]]) -> list[Tube]:
    def at(name: str) -> np.ndarray:
        return joints[name][1]

    up = np.array([0.0, 1.0, 0.0])
    made = [
        Tube(
            [
                (at("pelvis") - 10.0 * up, 12.0),
                (at("pelvis"), 15.0),
                (at("spine_02"), 12.0),
                (at("chest") + 4.0 * up, 15.0),
                (at("neck") - 3.0 * up, 8.0),
                (at("neck"), 5.5),
                (at("head"), 6.0),
                (at("head") + 8.0 * up, 9.0),
                (at("head") + 17.0 * up, 5.0),
            ],
            [name for name, _, _ in CENTRE],
            [6.0, 6.0, 6.0, 6.0, 5.0],
        )
    ]
    for side in ("l", "r"):
        hand = at(f"hand_{side}")
        along = bodyroles.unit(hand - at(f"lowerarm_{side}"))
        made.append(
            Tube(
                [
                    (at(f"clavicle_{side}"), 6.5),
                    (at(f"upperarm_{side}"), 6.0),
                    (at(f"lowerarm_{side}"), 4.5),
                    (hand, 3.0),
                    (hand + along * KNUCKLE, 4.0),
                ],
                [f"{name}_{side}" for name in ("clavicle", "upperarm", "lowerarm", "hand")],
                [6.0, 4.0, 6.0],
            )
        )
        toe = at(f"toe_{side}")
        made.append(
            Tube(
                [
                    (at(f"thigh_{side}") + 6.0 * up, 8.0),
                    (at(f"thigh_{side}"), 9.0),
                    (at(f"shin_{side}"), 6.0),
                    (at(f"foot_{side}"), 4.0),
                    (toe, 3.0),
                    (toe + np.array([0.0, 0.0, 6.0]), 2.0),
                ],
                ["pelvis", *(f"{name}_{side}" for name in ("thigh", "shin", "foot", "toe"))],
                [8.0, 6.0, 4.0, 2.0],
            )
        )
        for name in ("index", "middle", "pinky", "thumb"):
            chain = [f"{name}_0{number}_{side}" for number in (1, 2, 3)]
            way = bodyroles.unit(at(chain[1]) - at(chain[0]))
            line = [(at(chain[0]) - way * 2.0, 1.2), *((at(joint), 1.2) for joint in chain)]
            line.append((at(chain[2]) + way * PHALANX, 0.8))
            made.append(Tube(line, [f"hand_{side}", *chain], [1.0, 0.8, 0.8]))
    return made


def ring_frames(centres: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Two directions across the line at each centre, carried along it without a twist."""
    ways = np.gradient(centres, axis=0)
    ways /= np.linalg.norm(ways, axis=1)[:, None]
    side = np.cross(ways[0], [0.0, 0.0, 1.0])
    firsts = []
    for way in ways:
        side = bodyroles.unit(side - way * (side @ way))
        firsts.append(side)
    first = np.array(firsts)
    return first, np.cross(ways, first)


def smooth(values: np.ndarray) -> np.ndarray:
    held = values.clip(0.0, 1.0)
    return held * held * (3.0 - 2.0 * held)


def body() -> Sample:
    joints = skeleton()
    names = list(joints)
    points: list[np.ndarray] = []
    counts: list[int] = []
    corners: list[int] = []
    rows: list[np.ndarray] = []
    for tube in tubes(joints):
        spots = np.array([spot for spot, _ in tube.line])
        reached = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(spots, axis=0), axis=1))]
        rings = max(4, round(reached[-1] / min(RING_STEP, reached[-1] / 8.0)))
        along = np.linspace(0.0, reached[-1], rings)
        centres = np.stack([np.interp(along, reached, spots[:, axis]) for axis in range(3)], 1)
        radii = np.interp(along, reached, [radius for _, radius in tube.line])
        first, second = ring_frames(centres)

        base = sum(map(len, points))
        for turn in range(SIDES_ROUND):
            angle = 2.0 * math.pi * turn / SIDES_ROUND
            across = math.cos(angle) * first + math.sin(angle) * second
            points.append(centres + across * radii[:, None])
        for turn in range(SIDES_ROUND):
            here = base + turn * rings
            there = base + (turn + 1) % SIDES_ROUND * rings
            for ring in range(rings - 1):
                counts.append(4)
                corners += [here + ring, there + ring, there + ring + 1, here + ring + 1]
        starts = [base + turn * rings for turn in range(SIDES_ROUND)]
        counts += [SIDES_ROUND, SIDES_ROUND]
        corners += [*reversed(starts), *(start + rings - 1 for start in starts)]

        share = np.zeros((rings, len(names)))
        left = np.ones(rings)
        for joint, over, reach in reversed(
            list(zip(tube.joints[1:], tube.joints[:-1], tube.reach, strict=True))
        ):
            gaps = np.linalg.norm(centres - joints[joint][1], axis=1)
            passed = along - along[gaps.argmin()]
            taken = smooth(0.5 + passed / (2.0 * reach))
            share[:, names.index(joint)] = left * taken
            left = left * (1.0 - taken)
            share[:, names.index(over)] = left
        rows += [share] * SIDES_ROUND
    parents = [names.index(over) if over else -1 for over, _ in joints.values()]
    at = np.array([spot for _, spot in joints.values()])
    return Sample(names, parents, at, np.concatenate(points), counts, corners, np.concatenate(rows))


def turned(sample: Sample, matrix: np.ndarray) -> Sample:
    """The same body lying or facing another way."""
    return sample._replace(at=sample.at @ matrix, points=sample.points @ matrix)


def renamed(sample: Sample, names: dict[str, str]) -> Sample:
    return sample._replace(names=[names.get(name, name) for name in sample.names])


def fingerless(sample: Sample) -> Sample:
    """The fingers' skin on the hand, and the hand the end of the arm."""
    fingers = [i for i, name in enumerate(sample.names) if name.split("_")[-2:][0] in DIGITS]
    kept = [index for index in range(len(sample.names)) if index not in fingers]
    weights = sample.weights.copy()
    for index in fingers:
        hand = sample.names.index(f"hand_{sample.names[index][-1]}")
        weights[:, hand] += weights[:, index]
    return sample._replace(
        names=[sample.names[index] for index in kept],
        parents=[kept.index(sample.parents[index]) if index else -1 for index in kept],
        at=sample.at[kept],
        weights=weights[:, kept],
    )


def roles(sample: Sample, given: dict[str, int] | None = None, up: int = 1) -> bodyroles.Body:
    joints = [
        bodyroles.Joint(f"|{name}", name, parent, tuple(at.tolist()), True)
        for name, parent, at in zip(sample.names, sample.parents, sample.at, strict=True)
    ]
    return bodyroles.find_body(joints, up, given)


def deformed(sample: Sample, found: bodyroles.Body, pose: bodyposes.Pose) -> np.ndarray:
    """The skin in a pose, the way a plain skin cluster moves it."""
    moves = bodyposes.carried(found, pose.turns)
    whole = np.c_[sample.points, np.ones(len(sample.points))]
    blended = (sample.weights @ moves.reshape(-1, 16)).reshape(-1, 4, 4)
    return np.einsum("ni,nik->nk", whole, blended)[:, :3]


def off_joint(sample: Sample, joint: str) -> np.ndarray:
    return sample.points - sample.at[sample.names.index(joint)]


def given_to(sample: Sample, side: str, amount: np.ndarray, shares: dict[str, float]) -> Sample:
    """Every vertex of a side hands over that much of its weight."""
    own = [index for index, name in enumerate(sample.names) if name.endswith(side)]
    taken = np.where(sample.weights[:, own].sum(axis=1) > 0.01, amount, 0.0)[:, None]
    goal = np.array([shares.get(name, 0.0) for name in sample.names])
    return sample._replace(weights=(1.0 - taken) * sample.weights + taken * goal)


def thin_elbow(sample: Sample) -> Sample:
    """Half and half all round the elbow: it folds flat."""
    gaps = np.linalg.norm(off_joint(sample, "lowerarm_l"), axis=1)
    shares = {"upperarm_l": 0.5, "lowerarm_l": 0.5}
    return given_to(sample, "_l", smooth((12.0 - gaps) / 5.0), shares)


def swollen_knee(sample: Sample) -> Sample:
    """The front of the thigh goes with the shin and swings out."""
    _, over, ahead = off_joint(sample, "shin_l").T
    amount = smooth((over + 8.0) / 8.0) * smooth((26.0 - over) / 18.0) * smooth(ahead / 5.0)
    return given_to(sample, "_l", amount, {"shin_l": 1.0})


def torn_armpit(sample: Sample) -> Sample:
    """The skin under the arm stays with the chest."""
    offsets = off_joint(sample, "upperarm_l")
    under = (np.linalg.norm(offsets, axis=1) < 12.0) & (offsets[:, 1] < -4.0)
    return given_to(sample, "_l", under.astype(float), {"chest": 1.0})


def twisted_wrist(sample: Sample) -> Sample:
    """All of the hand's turn happens in one ring of the forearm."""
    hand, forearm = (sample.at[sample.names.index(name)] for name in ("hand_l", "lowerarm_l"))
    along = off_joint(sample, "hand_l") @ bodyroles.unit(hand - forearm)
    near = np.linalg.norm(off_joint(sample, "hand_l"), axis=1) < 10.0
    held = given_to(sample, "_l", (near & (along <= 0.0)).astype(float), {"lowerarm_l": 1.0})
    return given_to(
        held, "_l", (near & (along > 0.0) & (along < 2.0)).astype(float), {"hand_l": 1.0}
    )


SPOILED = {
    "thin": (thin_elbow, "elbow_l"),
    "bulge": (swollen_knee, "knee_l"),
    "tear": (torn_armpit, "shoulder_l"),
    "twist": (twisted_wrist, "wrist_l"),
}
