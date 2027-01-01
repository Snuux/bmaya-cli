"""One body for the skinning stand, the numbers its weights get, and the limits for them.

The bending is judged by the shipped measure: `bendcheck` and `bendreport`, the same poses and
scores as `bmaya skin --bend`. A score of 1 is what hand-made skins usually come to.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import NamedTuple

import numpy as np
from bmaya_bridge import bendcheck, bendreport, bodyposes, bodyroles, helperjoints, insidecheck
from bmaya_bridge.skinning import through
from bmaya_bridge.skinning.sight import Sight
from bmaya_bridge.wrapping.mesh import Mesh, vertex_normals
from numpy.typing import NDArray
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

Points = NDArray[np.float64]
Weights = NDArray[np.float64]
Index = NDArray[np.int64]
Mask = NDArray[np.bool_]


class Goal(NamedTuple):
    """Where a body of elastic flesh goes in a pose: `moves` carries the space round every joint,
    `verts` are the vertices round the bent joint, `size` is the limb's radius there."""

    pose: str
    moves: Points
    shape: Points
    verts: Index
    size: float


@dataclass(frozen=True)
class Case:
    """A mesh in centimeters with Y up on its skeleton, parents before their children."""

    name: str
    names: list[str]
    parents: Index
    at: Points
    points: Points
    counts: Index
    corners: Index
    riders: dict[int, tuple[int, float]] = field(default_factory=dict)
    """Helper joints: the joint each one follows and the share of its turn it takes."""
    cloth: Mask | None = None
    """The vertices that lie over the skin of the same mesh."""
    apart: bool = False
    """The clothes are a mesh of their own, put here beside the body to be judged with it."""
    ready: dict[str, Weights] = field(default_factory=dict)
    """Weights that do not come from our code, by method."""
    goals: tuple[Goal, ...] = ()
    helpers: tuple[helperjoints.Helper, ...] = ()
    """What `--helpers` added: the last of the joints, in this order."""

    @cached_property
    def body(self) -> bodyroles.Body:
        joints = [
            bodyroles.Joint(f"|{name}", name, int(up), tuple(at.tolist()), True, i in self.riders)
            for i, (name, up, at) in enumerate(zip(self.names, self.parents, self.at, strict=True))
        ]
        return bodyroles.find_body(joints, 1)

    @cached_property
    def skin(self) -> bendcheck.Skin:
        return bendcheck.Skin(self.body, self.points, self.counts, self.corners)

    @cached_property
    def poses(self) -> list[tuple[bodyposes.Pose, Points]]:
        """Every pose with what it does to the space round each joint."""
        return [(pose, self.moves_of(pose.turns)) for pose in bodyposes.poses_of(self.body)]

    def moves_of(self, given: dict[int, Points]) -> Points:
        turns = dict(given)
        for rider, (leader, share) in self.riders.items():
            if leader in given:
                whole = Rotation.from_matrix(given[leader])
                turns[rider] = Rotation.from_rotvec(share * whole.as_rotvec()).as_matrix()
        for joint, helper in enumerate(self.helpers, len(self.names) - len(self.helpers)):
            turns[joint] = helperjoints.turn_of(helper, given)
        return bodyposes.carried(self.body, turns)

    @cached_property
    def folds(self) -> Folds:
        return Folds(self)


def helped(case: Case, weights: Weights, most: int) -> tuple[Case, Weights] | None:
    """The body with what `--helpers` adds to it by itself, or None when it adds nothing."""
    bends = [kind for kind in helperjoints.USUAL if kind in helperjoints.BENDS]
    full = helperjoints.full_bends(case.skin, weights, bends)
    kinds = [kind for kind in helperjoints.USUAL if kind not in full]
    helpers = helperjoints.plan(case.body, kinds).helpers
    if not helpers:
        return None
    first = len(case.names)
    more = replace(
        case,
        names=[*case.names, *(helper.name for helper in helpers)],
        parents=np.array([*case.parents, *(helper.parent for helper in helpers)]),
        at=np.vstack([case.at, *(helper.at for helper in helpers)]),
        riders={
            **case.riders,
            **{first + i: (helper.bones[1], helper.share) for i, helper in enumerate(helpers)},
        },
        helpers=tuple(helpers),
        ready={},
    )
    goals = tuple(goal._replace(moves=followed(case, helpers, goal.moves)) for goal in case.goals)
    shared = helperjoints.shared_out(case.body, case.points, weights, helpers, most)
    return replace(more, goals=goals), shared


def followed(case: Case, helpers: list[helperjoints.Helper], moves: Points) -> Points:
    """The moves of a pose with those of the helpers behind them."""
    turns = {
        joint: moves[joint, :3, :3] @ moves[up, :3, :3].T
        for joint, up in enumerate(case.parents)
        if up >= 0
    }
    out = list(moves)
    for helper in helpers:
        over = moves[helper.parent]
        move = np.eye(4)
        move[:3, :3] = helperjoints.turn_of(helper, turns) @ over[:3, :3]
        move[3, :3] = helper.at @ over[:3, :3] + over[3, :3] - helper.at @ move[:3, :3]
        out.append(move)
    return np.array(out)


def moved(points: Points, weights: Weights, moves: Points) -> Points:
    """The skin in a pose, the way a plain skin cluster moves it."""
    blended = (weights @ moves.reshape(-1, 16)).reshape(-1, 4, 4)
    return np.einsum("ni,nik->nk", np.c_[points, np.ones(len(points))], blended)[:, :3]


PARTS = ("fingers", "wrist", "elbow", "shoulder", "ankle", "knee", "hip", "neck", "spine")

FAR = 3.0
"""A joint is far when the way to its bones along the skeleton is this many radii of the limb."""
ASIDE = 1.5
"""And its bones are this many times farther off than the nearest one."""
HELD = 0.1
"""Skin with this much of its weight on such joints is counted."""
TORN = 3.0
"""An edge this many times longer than at rest is a hole in the look of the skin."""
LOOKS = 4.0
"""How many centimeters a turn of the skin by a radian counts for."""
MIDDLE = 0.02
"""Closer to the middle plane than this share of the height, skin and joints have no side."""


RIGHT_ANGLE = {"elbow": "elbow_90", "knee": "knee_90", "fingers": "fist"}
IN_ITSELF = {"elbow": "in_elbow", "knee": "in_knee", "fingers": "in_finger"}
ROUND_A_BEND = 2.0
"""The skin of a bend is that so many radii of the limb round the joint."""
DEEPER = 2.0
"""Skin that lies in itself at rest counts where it goes this many times deeper."""


class Worst(NamedTuple):
    score: float
    text: str


@dataclass(frozen=True)
class Score:
    numbers: dict[str, float]
    worst: dict[str, Worst]
    """Per part of the body its worst place, measure and pose."""


def score(case: Case, weights: Weights) -> Score:
    cells = []
    longest = np.zeros(len(case.skin.edges))
    layers = None if case.cloth is None else Layers(case, case.cloth)
    for pose, moves in case.poses:
        posed = moved(case.points, weights, moves)
        cells += case.skin.measure(pose, posed, moves)
        sides = posed[case.skin.edges]
        longest = np.maximum(longest, np.linalg.norm(sides[:, 0] - sides[:, 1], axis=1))
        if layers is not None:
            layers.look(posed)

    worst = worst_places(cells)
    lost = [abs(100.0 - cell.volume) for cell in cells if cell.volume is not None]
    numbers = {part: found.score for part, found in worst.items()}
    numbers["loss"] = float(np.mean(lost))
    if case.goals:
        away = [distance(case, weights, goal) for goal in case.goals]
        numbers["away"] = float(np.mean(away))
        numbers["away_max"] = float(np.max(away))

    numbers |= case.folds.in_itself(weights)

    strange = (weights * far_joints(case)).sum(axis=1) > HELD
    finger, free = fingers_at(case)
    if free.any():
        others = (weights * other_fingers(case, finger)).sum(axis=1) > HELD
        numbers["mixed"] = 1000.0 * float(others[free].mean())
    numbers["far"] = 1000.0 * float(strange[finger < 0].mean())
    numbers["side"] = 1000.0 * float(((weights * other_side(case)).sum(axis=1) > HELD).mean())
    numbers["torn"] = 1000.0 * float((longest > TORN * case.skin.lengths).mean())
    if layers is not None:
        numbers["poke"] = 1000.0 * float(layers.under.mean())
    return Score(numbers, worst)


class Folds:
    """How much of the skin at a bend goes into other skin at a right angle, in percent: the
    elbows, the knees and the middle joints of the fingers, all bent at once."""

    def __init__(self, case: Case) -> None:
        self.case = case
        bare = case.skin.triangles
        if case.cloth is not None:
            bare = bare[~case.cloth[bare].any(axis=1)]
        self.mesh = insidecheck.Surfaces(case.points, bare)
        self.rest = self.depths(case.points)

        poses = {pose.name: pose.turns for pose in bodyposes.poses_of(case.body)}
        self.turns: dict[int, Points] = {}
        self.places: dict[str, list[Index]] = {}
        for joint, kind, side in self.bends():
            turn = poses.get(RIGHT_ANGLE[kind], {}).get(joint)
            own = case.skin.places.get(f"{kind}_{side}")
            if turn is None or own is None:
                continue
            away = np.linalg.norm(case.points[own] - case.at[joint], axis=1)
            near = own[away < ROUND_A_BEND * case.skin.radius[f"{kind}_{side}"]]
            self.turns[joint] = turn
            self.places.setdefault(kind, []).append(near)

    def bends(self) -> Iterator[tuple[int, str, str]]:
        body = self.case.body
        for side in bodyroles.SIDES:
            for kind, role in (("elbow", "forearm"), ("knee", "shin")):
                if f"{role}_{side}" in body.roles:
                    yield body.roles[f"{role}_{side}"], kind, side
            for chain in body.fingers.get(side, []):
                yield chain[-2], "fingers", side

    def depths(self, posed: Points) -> Points:
        found = self.mesh.look(posed)
        out = np.zeros(len(posed))
        np.maximum.at(out, found.verts, found.depths)
        return out

    def in_itself(self, weights: Weights) -> dict[str, float]:
        posed = moved(self.case.points, weights, self.case.moves_of(self.turns))
        sunk = self.depths(posed) > DEEPER * self.rest
        return {
            IN_ITSELF[kind]: 100.0 * float(sunk[np.concatenate(verts)].mean())
            for kind, verts in self.places.items()
        }


class Layers:
    """Which cloth sinks under the skin it lay over at rest, in any pose looked at, and can be
    seen there. Inside a fold of the body or under another garment nobody sees it."""

    def __init__(self, case: Case, cloth: Mask) -> None:
        self.every = case.skin.triangles
        self.least = through.SEEN * float(np.linalg.norm(np.ptp(case.points[~cloth], axis=0)))
        self.cloth = np.flatnonzero(cloth)
        self.triangles = case.skin.triangles[~cloth[case.skin.triangles].any(axis=1)]
        self.over = nearest_middle(case, self.triangles, self.cloth)
        self.rest = self.height(case.points)
        self.under = np.zeros(len(self.cloth), dtype=bool)

    def height(self, points: Points) -> Points:
        normals = bendcheck.normals_of(points, self.triangles[self.over])[0]
        middles = points[self.triangles[self.over]].mean(axis=1)
        return np.einsum("ni,ni->n", points[self.cloth] - middles, normals)

    def look(self, posed: Points) -> None:
        height = self.height(posed)
        sunk = np.flatnonzero((height < 0.0) & (self.rest > 0.0) & ~self.under)
        if len(sunk):
            self.under[sunk] = self.seen(posed, self.cloth[sunk], -height[sunk])

    def seen(self, posed: Points, verts: Index, depths: Points) -> Mask:
        """Whether the skin over each sunk vertex can be seen, as `through.Clothes` tells it."""
        normals = vertex_normals(Mesh(posed, self.every))[verts]
        places = posed[verts] + (self.least + depths)[:, None] * normals
        return Sight(posed, self.every).of(places, normals)


def nearest_middle(case: Case, triangles: Index, cloth: Index) -> Index:
    """The triangle of the skin under each vertex of the cloth. Baggy trousers of legs that stand
    together reach the other leg, so there the skin has to look the same way too."""
    middles = case.points[triangles].mean(axis=1)
    if not case.apart:
        return cKDTree(middles).query(case.points[cloth])[1]
    skin = bendcheck.normals_of(case.points, triangles)[0]
    sides, sizes = bendcheck.normals_of(case.points, case.skin.triangles)
    looks = np.zeros_like(case.points)
    for corner in range(3):
        np.add.at(looks, case.skin.triangles[:, corner], sides * sizes[:, None])
    looks /= np.linalg.norm(looks, axis=1, keepdims=True).clip(1e-12)
    asked = np.c_[case.points[cloth], LOOKS * looks[cloth]]
    return cKDTree(np.c_[middles, LOOKS * skin]).query(asked)[1]


def worst_places(cells: list[bendcheck.Cell]) -> dict[str, Worst]:
    out: dict[str, Worst] = {}
    for (place, measure, pose), (value, at) in bendreport.scores(cells).items():  # type: ignore[arg-type]
        part = place.partition("_")[0]
        if part not in out or at > out[part].score:
            told = bendreport.shown(measure, value)
            out[part] = Worst(at, f"{place} {measure} {told} in {pose}")
    return {part: out[part] for part in PARTS if part in out}


def distance(case: Case, weights: Weights, goal: Goal) -> float:
    """From the skin to the elastic body at the bent joint, in percent of the limb's radius."""
    posed = moved(case.points[goal.verts], weights[goal.verts], goal.moves)
    gaps = np.linalg.norm(posed - goal.shape[goal.verts], axis=1)
    return 100.0 * float(np.quantile(gaps, 0.95)) / goal.size


def bones_of(case: Case) -> list[list[int]]:
    """The bones of the shipped measure that go with every joint. A joint without one, like half
    of a split forearm, goes with the joint it follows or hangs under."""
    segments = case.skin.segments
    own: dict[int, list[int]] = {}
    for index, segment in enumerate(segments):
        own.setdefault(segment.start, []).append(index)

    out = []
    for joint in range(len(case.names)):
        at = case.riders.get(joint, (joint, 1.0))[0]
        while at >= 0 and at not in own:
            at = int(case.parents[at])
        if at < 0:
            starts = list(own)
            at = starts[int(np.linalg.norm(case.at[starts] - case.at[joint], axis=1).argmin())]
        out.append(own[at])
    return out


def ways(case: Case) -> Points:
    """How far every bone of the measure is from each vertex's own along the skeleton."""
    segments = case.skin.segments
    count = len(case.names)
    ends = [s.end if s.end >= 0 else count + i for i, s in enumerate(segments)]
    starts = [s.start for s in segments]
    lengths = np.array([np.linalg.norm(s.tip - case.at[s.start]) for s in segments])
    size = count + len(segments)
    net = csr_matrix((lengths, (starts, ends)), (size, size))
    between = dijkstra(net, directed=False)

    out = np.empty((len(case.points), len(segments)))
    for home in range(len(segments)):
        mine = np.flatnonzero(case.skin.home == home)
        spot = bendcheck.off_line(
            case.points[mine], case.at[starts[home]], np.array(segments[home].tip)
        )[1]
        back, on = spot * lengths[home], (1.0 - spot) * lengths[home]
        for other in range(len(segments)):
            there = [starts[other], ends[other]]
            out[mine, other] = np.minimum(
                back + between[starts[home], there].min(), on + between[ends[home], there].min()
            )
        out[mine, home] = 0.0
    return out


def far_joints(case: Case) -> Mask:
    """(vertices, joints): the joint has no business with the skin there: a long way along the
    skeleton, and clearly farther off than the skin's own bone. Between two knuckles, or where a
    thick waist is as near to the hand as to the spine, both are at home."""
    skin = case.skin
    radius = np.array([skin.radius.get(place, 0.0) for place in bendcheck.PLACES])
    thick = np.maximum(radius[skin.place_at], skin.depth)
    along = ways(case) > FAR * thick[:, None]
    gaps = np.stack(
        [
            np.linalg.norm(bendcheck.off_line(case.points, case.at[s.start], s.tip)[0], axis=1)
            for s in skin.segments
        ],
        axis=1,
    )
    strange = along & (gaps > ASIDE * skin.depth[:, None])
    return np.stack([strange[:, own].all(axis=1) for own in bones_of(case)], axis=1)


def digits(case: Case) -> dict[int, tuple[int, bool]]:
    """Joints of the fingers and thumbs: the number of the finger, and whether the joint is past
    its first bone. Round the first bones neighbours share the skin between them."""
    body = case.body
    chains = [chain for side in body.fingers.values() for chain in side]
    chains += body.thumbs.values()
    return {
        joint: (number, place > 0)
        for number, chain in enumerate(chains)
        for place, joint in enumerate(chain)
    }


def fingers_at(case: Case) -> tuple[Index, Mask]:
    """Per vertex its finger, -1 elsewhere, and whether that finger is alone there."""
    known = digits(case)
    found = [known.get(segment.start, (-1, False)) for segment in case.skin.segments]
    number = np.array([finger for finger, _ in found])
    free = np.array([alone for _, alone in found])
    return number[case.skin.home], free[case.skin.home]


def other_fingers(case: Case, finger: Index) -> Mask:
    """(vertices, joints): the skin is a finger's and the joint is another finger's."""
    known = digits(case)
    starts = [case.skin.segments[own[0]].start for own in bones_of(case)]
    number = np.array([known.get(start, (-1, False))[0] for start in starts])
    return (finger[:, None] >= 0) & (number >= 0) & (finger[:, None] != number)


def other_side(case: Case) -> Mask:
    """(vertices, joints): the skin is on one side of the body and the joint on the other."""
    middle = case.at[case.body.roles["pelvis"], 0] if "pelvis" in case.body.roles else 0.0
    least = MIDDLE * float(np.ptp(case.points[:, 1]))

    def side_of(across: Points) -> Points:
        return np.sign(across - middle) * (np.abs(across - middle) > least)

    return np.outer(side_of(case.points[:, 0]), side_of(case.at[:, 0])) < 0


# The worst that a good finished skin of the private bodies А, Б and В shows, rounded up: a skin
# over the limit is worse than any of the three. Written on 2026-12-31, before any change to the
# binding. Do not raise a number to let a skin pass: a new good skin has to ask for it.
LIMITS = {
    "fingers": 2.8,  # А 2.7, a light game mesh with few edges at a knuckle; Б 1.6, В 1.5
    "wrist": 1.8,  # Б 1.7
    "elbow": 1.8,  # А 1.7, Б 1.6
    "shoulder": 1.8,  # А 1.7
    "ankle": 1.7,  # Б and В 1.6
    "knee": 2.3,  # Б 2.2
    "hip": 2.3,  # В 2.2
    "neck": 1.9,  # Б 1.8
    "spine": 2.3,  # А 2.2
    "loss": 18.0,  # А 17.5; Б 7.0 has helper joints that hold the volume
    "away": 37.0,  # А 36.6
    "away_max": 100.0,  # А 99
    "mixed": 11.0,  # А 10.8, six vertices where the thumbs leave its palms; Б and В none
    "far": 17.0,  # В 16.6, the neck in the shoulders and the spine in the armpits
    "side": 0.1,  # none of them has any
    "torn": 2.0,  # В 1.9
    "in_elbow": 18.0,  # В 17.4, А and Б none
    "in_knee": 3.0,  # В 2.0, А and Б none
    "in_finger": 13.5,  # Б 13.2, its fingers are as thick as their bones are long
    "poke": 14.0,  # no finished skin wears clothes: the closest bones of the built case give 13.4
    # It was 40 over their 38 while cloth that nobody can see was counted too.
}


def failures(found: Score) -> list[str]:
    """The numbers above their limits, the parts of the body with their worst place."""
    out = []
    for name, limit in LIMITS.items():
        value = found.numbers.get(name, 0.0)
        if value > limit:
            where = f" ({found.worst[name].text})" if name in found.worst else ""
            out.append(f"{name} {value:.1f} > {limit:g}{where}")
    return out
