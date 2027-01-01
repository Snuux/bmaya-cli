"""The extreme poses a skin is judged in, for any skeleton whose roles are known.

A pose is a turn per joint in the world axes of the bind pose, counted against its parent, so
neither the joints' own axes nor the way the body faces matter. Matrices take row vectors, the
way Maya's do. No maya import.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from bmaya_bridge.bodyroles import SIDES, Body, unit

Direction = tuple[float, float, float]

# Where the bone points, as out, up and front of the body; then the collarbone, up and front.
ARMS: dict[str, tuple[Direction, float, float]] = {
    "arm_up": ((0.25, 1.0, 0.0), 25.0, 0.0),
    "arm_side": ((1.0, 0.0, 0.0), 5.0, 0.0),
    "arm_front": ((0.05, 0.0, 1.0), 5.0, 12.0),
    "arm_down": ((0.12, -1.0, 0.0), 0.0, 0.0),
    "arm_back": ((0.25, -0.75, -0.7), 0.0, -10.0),
}
LEGS: dict[str, tuple[Direction, float]] = {
    "leg_front": ((0.1, 0.0, 1.0), 0.0),
    "leg_side": ((1.0, -1.0, 0.0), 0.0),
    "leg_back": ((0.1, -0.87, -0.5), 0.0),
    "squat": ((0.25, 0.25, 1.0), 130.0),
}
# Degrees from a straight limb.
ELBOWS = {"elbow_90": 90.0, "elbow_140": 140.0}
KNEES = {"knee_90": 90.0, "knee_140": 140.0}
# Degrees from the bind pose.
ARM_ROLLS = {"arm_roll_in": 70.0, "arm_roll_out": -70.0}
FOREARM_ROLLS = {"forearm_roll_in": 80.0, "forearm_roll_out": -80.0}
WRISTS = {"wrist_down": 70.0, "wrist_up": -60.0}
FEET = {"foot_up": 20.0, "foot_down": -50.0}
FIST = (70.0, 90.0, 60.0)
FIST_THUMB = (15.0, 40.0, 50.0)
HEADS = {
    "head_down": ("nod", 45.0),
    "head_back": ("nod", -45.0),
    "head_tilt": ("tilt", 40.0),
    "head_turn": ("turn", 70.0),
}
SPINES = {
    "spine_front": ("nod", 50.0),
    "spine_back": ("nod", -25.0),
    "spine_side": ("tilt", 25.0),
    "spine_twist": ("turn", 35.0),
}
ROLLS = frozenset({*ARM_ROLLS, *FOREARM_ROLLS, "head_turn", "spine_twist"})
TURNS = {
    **ARM_ROLLS,
    **FOREARM_ROLLS,
    **WRISTS,
    **FEET,
    **{pose: degrees for pose, (_, degrees) in {**HEADS, **SPINES}.items()},
}
"""The poses that turn a joint by an angle their name does not tell, in degrees."""
DEEPEST = ("arm_up", "elbow_140", "squat", "knee_140", "fist", "head_back", "spine_front")
"""The poses that ask most of a skin, for those who look at one that holds."""
CLEARLY_BENT = math.radians(8.0)


class Pose(NamedTuple):
    """`places` are the parts of the body the pose tries, `turns` a 3x3 matrix per joint."""

    name: str
    places: tuple[str, ...]
    turns: dict[int, np.ndarray]


class Digit(NamedTuple):
    """A finger: the joints that curl, the way it points, the way it folds."""

    joints: list[int]
    along: np.ndarray
    fold: np.ndarray
    thumb: bool


def with_degrees(pose: str) -> str:
    """The name of a pose for a picture: "forearm_roll_in 80°"."""
    return f"{pose} {abs(TURNS[pose]):.0f}°" if pose in TURNS else pose


def turned(axis: np.ndarray, degrees: float) -> np.ndarray:
    """The matrix that turns row vectors about an axis."""
    x, y, z = unit(axis)
    cross = np.array([[0.0, z, -y], [-z, 0.0, x], [y, -x, 0.0]])
    angle = math.radians(degrees)
    return np.eye(3) + math.sin(angle) * cross + (1.0 - math.cos(angle)) * cross @ cross


def angle_of(one: np.ndarray, other: np.ndarray) -> float:
    return math.atan2(float(np.linalg.norm(np.cross(one, other))), float(one @ other))


def angle_of_turn(matrix: np.ndarray) -> float:
    """In degrees."""
    x, y, z, w = quaternion(matrix)
    return math.degrees(2.0 * math.atan2(math.hypot(x, y, z), abs(w)))


def swing(start: np.ndarray, goal: np.ndarray, spare: np.ndarray) -> np.ndarray:
    """The shortest turn that points one direction along another; about `spare` when they are
    opposite."""
    axis = np.cross(start, goal)
    if np.linalg.norm(axis) < 1e-6:
        axis = spare
    return turned(axis, math.degrees(angle_of(start, goal)))


def quaternion(matrix: np.ndarray) -> tuple[float, float, float, float]:
    """(x, y, z, w) of a turn of row vectors, the way Maya reads it."""
    m = matrix
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    spread = [
        [trace, m[1, 2] - m[2, 1], m[2, 0] - m[0, 2], m[0, 1] - m[1, 0]],
        [m[1, 2] - m[2, 1], 2 * m[0, 0] - trace, m[0, 1] + m[1, 0], m[0, 2] + m[2, 0]],
        [m[2, 0] - m[0, 2], m[0, 1] + m[1, 0], 2 * m[1, 1] - trace, m[1, 2] + m[2, 1]],
        [m[0, 1] - m[1, 0], m[0, 2] + m[2, 0], m[1, 2] + m[2, 1], 2 * m[2, 2] - trace],
    ]
    w, x, y, z = np.linalg.eigh(np.array(spread))[1][:, -1]
    sign = -1.0 if w < 0 else 1.0
    return (float(sign * x), float(sign * y), float(sign * z), float(sign * w))


class Poser:
    """Builds the poses of one body; both sides move at once."""

    def __init__(self, body: Body) -> None:
        self.body = body
        self.at = np.array([joint.at for joint in body.joints])
        self.made: dict[str, tuple[list[str], dict[int, np.ndarray]]] = {}

    def bone(self, start: int, end: int) -> np.ndarray:
        return unit(self.at[end] - self.at[start])

    def add(self, name: str, place: str, turns: dict[int, np.ndarray]) -> None:
        places, whole = self.made.setdefault(name, ([], {}))
        places.append(place)
        whole.update(turns)

    def toward(self, goal: Direction, side: str) -> np.ndarray:
        out, up, front = goal
        body = self.body
        return unit(out * body.out[side] + up * body.up + front * body.front)

    def pick(self, side: str, *roles: str) -> list[int] | None:
        found = [self.body.roles.get(f"{role}_{side}") for role in roles]
        return None if None in found else [index for index in found if index is not None]

    def hinge(self, inward: np.ndarray, outward: np.ndarray, toward: np.ndarray) -> np.ndarray:
        """The axis that bends a limb toward a direction, its own when it is clearly bent."""
        axis = np.cross(outward, toward)
        if angle_of(inward, outward) > CLEARLY_BENT:
            own = np.cross(inward, outward)
            axis = own if np.cross(own, outward) @ toward > 0 else -own
        return unit(axis)

    def arms(self, side: str) -> None:
        body = self.body
        out = body.out[side]
        inward = 1.0 if np.cross(body.up, body.front) @ out > 0 else -1.0
        picked = self.pick(side, "arm", "forearm")
        if picked is None:
            return
        arm, forearm = picked
        upper = self.bone(arm, forearm)
        collar = body.roles.get(f"clavicle_{side}")
        for name, (goal, raised, pushed) in ARMS.items():
            shrug = turned(np.cross(out, body.front), pushed) @ turned(
                np.cross(out, body.up), raised
            )
            turns = {}
            aim = self.toward(goal, side)
            if collar is not None:
                turns[collar] = shrug
                aim = aim @ shrug.T
            turns[arm] = swing(upper, aim, body.front)
            self.add(name, f"shoulder_{side}", turns)
        for name, degrees in ARM_ROLLS.items():
            self.add(name, f"shoulder_{side}", {arm: turned(upper, inward * degrees)})

        hand = body.roles.get(f"hand_{side}")
        if hand is None:
            return
        lower = self.bone(forearm, hand)
        hinge = self.hinge(upper, lower, body.front)
        there = math.degrees(angle_of(upper, lower))
        for name, degrees in ELBOWS.items():
            self.add(name, f"elbow_{side}", {forearm: turned(hinge, degrees - there)})
        for name, degrees in FOREARM_ROLLS.items():
            self.add(name, f"wrist_{side}", {hand: turned(lower, inward * degrees)})
        self.hands(side, hand, lower)

    def palm(self, side: str, hand: int, knuckles: np.ndarray) -> np.ndarray:
        """The way the palm faces: the side the fingers curl to at rest, and with straight
        fingers down, or for a hand that hangs, toward the body."""
        body = self.body
        chains = body.fingers[side]
        along = unit(knuckles.mean(axis=0) - self.at[hand])
        across = knuckles[-1] - knuckles[0]
        if len(chains) < 2 or np.linalg.norm(across) < 1e-6:
            across = body.front
        normal = unit(np.cross(along, across))
        curl = 0.0
        for chain in chains:
            curl += float((self.bone(chain[-2], chain[-1]) - self.bone(hand, chain[0])) @ normal)
        if abs(curl) < 0.1 * len(chains):
            curl = float(-(body.up + body.out[side]) @ normal)
        return normal if curl > 0 else -normal

    def hands(self, side: str, hand: int, lower: np.ndarray) -> None:
        body = self.body
        chains = body.fingers.get(side) or []
        along = lower
        face = body.front
        if chains:
            knuckles = np.array([self.at[chain[0]] for chain in chains])
            along = unit(knuckles.mean(axis=0) - self.at[hand])
            face = self.palm(side, hand, knuckles)
        for name, degrees in WRISTS.items():
            self.add(name, f"wrist_{side}", {hand: turned(np.cross(along, face), degrees)})
        if not chains:
            return

        fist = {}
        for digit in self.digits(side):
            angles = FIST_THUMB if digit.thumb else FIST
            for index, degrees in zip(digit.joints, angles[-len(digit.joints) :], strict=True):
                fist[index] = turned(np.cross(digit.along, digit.fold), degrees)
        self.add("fist", f"fingers_{side}", fist)

    def digits(self, side: str) -> list[Digit]:
        body = self.body
        chains = body.fingers.get(side) or []
        hand = body.roles.get(f"hand_{side}")
        if not chains or hand is None:
            return []
        knuckles = np.array([self.at[chain[0]] for chain in chains])
        face = self.palm(side, hand, knuckles)
        found = [
            Digit(chain[-3:], self.bone(chain[-2], chain[-1]), face, False) for chain in chains
        ]
        thumb = body.thumbs.get(side) or []
        if len(thumb) > 1:
            across = unit(knuckles.mean(axis=0) - self.at[thumb[0]]) + face
            found.append(Digit(thumb[-3:], self.bone(thumb[0], thumb[-1]), across, True))
        return found

    def legs(self, side: str) -> None:
        body = self.body
        picked = self.pick(side, "thigh", "shin")
        if picked is None:
            return
        thigh, shin = picked
        upper = self.bone(thigh, shin)
        foot = body.roles.get(f"foot_{side}")
        lower = upper if foot is None else self.bone(shin, foot)
        hinge = self.hinge(upper, lower, -body.front)
        there = math.degrees(angle_of(upper, lower))
        for name, (goal, knee) in LEGS.items():
            turns = {thigh: swing(upper, self.toward(goal, side), body.out[side])}
            if knee:
                turns[shin] = turned(hinge, knee - there)
            self.add(name, f"hip_{side}", turns)
        if foot is None:
            return
        for name, degrees in KNEES.items():
            self.add(name, f"knee_{side}", {shin: turned(hinge, degrees - there)})
        toe = body.roles.get(f"toe_{side}")
        along = body.front if toe is None else self.bone(foot, toe)
        for name, degrees in FEET.items():
            self.add(name, f"ankle_{side}", {foot: turned(np.cross(along, body.up), degrees)})

    def trunk(self) -> None:
        body = self.body
        left = np.cross(body.up, body.front)
        axes = {"nod": left, "tilt": body.front, "turn": body.up}
        parts = (("neck", body.neck, HEADS), ("spine", body.spine, SPINES))
        for place, line, table in parts:
            if not line:
                continue
            for name, (move, degrees) in table.items():
                each = turned(axes[move], degrees / len(line))
                self.add(name, place, dict.fromkeys(line, each))


def poses_of(body: Body) -> list[Pose]:
    poser = Poser(body)
    for side in SIDES:
        poser.arms(side)
        poser.legs(side)
    poser.trunk()
    return [Pose(name, tuple(places), turns) for name, (places, turns) in poser.made.items()]


def carried(body: Body, turns: dict[int, np.ndarray]) -> np.ndarray:
    """What a pose does to the space round each joint: 4x4 matrices from the bind pose."""
    moves = np.tile(np.eye(4), (len(body.joints), 1, 1))
    for index, joint in enumerate(body.joints):
        if index in turns:
            at = np.array(joint.at)
            moves[index, :3, :3] = turns[index]
            moves[index, 3, :3] = at - at @ turns[index]
        if joint.parent >= 0:
            moves[index] = moves[index] @ moves[joint.parent]
    return moves
