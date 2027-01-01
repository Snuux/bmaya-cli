"""Named places of a body, of a hand and of a face, found on a mesh by its shape, and paired
between two.

A `Reading` holds what one mesh says; `match` pairs what was found on a base with what was found on
a target and says how far each pair can be trusted: a pair is only as sure as its weaker end.
`hints` are the sure pairs of every kind, for a wrap nobody gave points to.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import combinations

import numpy as np
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.face import (
    DOUBTED,
    Face,
    opening_of,
    paired,
    read_face,
    with_corners_of,
)
from bmaya_bridge.wrapping.face import NAMES as FACE
from bmaya_bridge.wrapping.figure import RINGS, Figure, around_like, body_marks, figure_of
from bmaya_bridge.wrapping.fingers import NAMES as FINGERS
from bmaya_bridge.wrapping.fingers import Hand, hand_of, lone_hand
from bmaya_bridge.wrapping.lids import Rows, rows_onto
from bmaya_bridge.wrapping.limbs import graph_of
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, face_areas, vertex_normals
from bmaya_bridge.wrapping.points import CHECK_BELOW
from bmaya_bridge.wrapping.settle import Patch, lay_patch
from bmaya_bridge.wrapping.surface import Surface

KINDS = ("body", "hands", "face")
SIDES = ("l", "r")
JOINTS = ("wrist", "elbow", "shoulder", "toe", "heel", "ankle", "knee", "hip")
UNEVEN = 0.7
"""A finger paired with a hand that has fewer fingers is this much less sure."""
EYE = 0.15
SAME = 0.015
"""The skin around the corner of an eye, this share of the head's length each way, is the same skin
when it lies on the target nearer than this share of that: 0.005 on the same head with another
mouth, 0.04 and more on another head."""
AGREE = 0.3
"""Two people differ in their proportions: on the stand the same place lies up to a quarter of the
mean way nearer to the other places or farther from them (the toes of a heavy scan). A place that
is off by more is doubted, and by twice as much it is another place. This tells a finger from a
stump, not a finger from the next one."""
ALONE = 0.5
"""A target is no more than the base is when the base has at least half as much skin: a hand on
a piece of forearm against another has 0.8 to 1.2 of it, against the same hand on an arm with a
torso 0.17."""
ROUGH = 1500
"""A body shows its head, arms and legs with so few nodes; a wrap that is not led anyway asks no
more of it: every body of the stand reads the same with these as with all, in half the time."""
MOUTH_BAG = 0.25
"""The bag of a mouth is this many head lengths across, 5 cm: on a body no more than any pocket, on
a head alone the pocket has to be looked for so much deeper."""
FACING = 0.5
"""A vertex looks at the next finger when its normal is within 60 degrees of the way there."""
FLAT = 0.87
"""And it is on the palm or on the back of the hand when it looks within 30 degrees of their way."""


def kind_of(name: str) -> str | None:
    """The kind whose places carry this name, if any."""
    if name in FACE:
        return "face"
    stem, _, side = name.rpartition("_")
    if side not in SIDES:
        stem = name
    if name == "crown" or (stem in JOINTS and stem != name):
        return "body"
    finger, _, part = stem.rpartition("_")
    fingers = {finger for names in FINGERS.values() for finger in names}
    if (finger in fingers and part in ("tip", "web")) or stem in ("wrist_thumb", "wrist_little"):
        return "hands"
    return None


def feature_of(name: str) -> str:
    """What a person calls the thing a place is on: `nose`, `left eye`, `mouth`, `left index`."""
    side = {"l": "left ", "r": "right "}.get(name[-1] if name[-2:-1] == "_" else "", "")
    opening = opening_of(name)
    if opening == "mouth":
        return "mouth"
    if opening:
        return f"{side}eye"
    thing = name.partition("_")[0]
    return f"{side}{thing}"


@dataclass(frozen=True)
class Place:
    """A named place on a mesh: one of its vertices, and how sure the shape is about it."""

    vertex: int
    sure: float


@dataclass(frozen=True)
class Found:
    """What `find` read from a mesh."""

    places: dict[str, Place]
    hands: dict[str, Hand] = field(default_factory=dict)
    """By side, `l` and `r`; a hand alone has the side ``."""


@dataclass(frozen=True)
class Pair:
    base: int
    """A vertex of the base."""
    target: Points
    """Where it belongs on the target."""
    sure: float


@dataclass(frozen=True)
class Matched:
    pairs: dict[str, Pair]
    fused: list[str]
    """Fingers of the base that share one lump of the target with their neighbours."""
    between: Index
    """The vertices of the base on the sides of those fingers that face each other and in the
    valley between them: the target has no skin for them."""
    lumped: Index
    """The vertices of those fingers as a whole."""
    alone: list[str] = field(default_factory=list)
    """The places of those fingers, and the places of a face the target does not show: it has no
    place of its own for them."""


class Reading:
    """One mesh and what its shape says, read once."""

    def __init__(self, mesh: Mesh) -> None:
        self.mesh = mesh

    @cached_property
    def surface(self) -> Surface:
        return Surface(self.mesh)

    @cached_property
    def normals(self) -> Points:
        return vertex_normals(self.mesh)

    def patch(self, hand: Hand, node: int, reach: float) -> Patch:
        """The skin of a hand within `reach` of one of its nodes."""
        vertices = hand.around(node, reach)
        return Patch(self.mesh.points[vertices], self.normals[vertices], reach)

    @cached_property
    def figure(self) -> Figure | None:
        return figure_of(graph_of(self.mesh))

    @cached_property
    def body(self) -> Found:
        """The places of a body. A ValueError says what the mesh does not read as."""
        figure = self.figure
        if figure is None:
            raise ValueError(
                "it does not read as a whole body: a head, two arms and two legs that stand clear "
                "of each other"
            )
        marks = body_marks(figure)
        vertices = figure.graph.vertices
        return Found({name: Place(int(vertices[at.node]), at.sure) for name, at in marks.items()})

    @cached_property
    def hands(self) -> Found:
        """The places of the hands: of both on a body, with their side, or of a hand alone."""
        figure = self.figure
        if figure is None:
            hand = lone_hand(self.mesh)
            if hand is None:
                raise ValueError(
                    "it reads neither as a whole body nor as one hand with its fingers"
                )
            return Found(_hand_places(hand, "", 1.0), {"": hand})
        places, hands = {}, {}
        for side in SIDES:
            hand = _hand_of_arm(self.mesh, figure, side)
            if hand is None:
                continue
            hands[side] = hand
            places.update(_hand_places(hand, f"_{side}", figure.sure))
        if not hands:
            raise ValueError("the hands of this body have no fingers that stand clear")
        return Found(places, hands)

    @cached_property
    def seen_face(self) -> Face:
        """The face as it was read. A ValueError says what the mesh does not read as."""
        return read_face(self.mesh)

    @cached_property
    def face(self) -> Found:
        seen = with_corners_of(self.seen_face, self.mesh).places
        return Found({name: Place(at.vertex, at.sure) for name, at in seen.items()})

    def find(self, kind: str) -> Found:
        assert kind in KINDS, kind
        return {"body": lambda: self.body, "hands": lambda: self.hands, "face": lambda: self.face}[
            kind
        ]()

    def apart(self, vertices: list[int], side: str | None) -> Points:
        """How far along the skin these vertices lie from each other, for their mean 1: of the
        body, or of the hand on `side`."""
        if side is None:
            assert self.figure is not None
            graph = self.figure.graph
            nodes = graph.node_of[vertices]
        else:
            hand = self.hands.hands[side]
            graph = hand.graph
            nodes = graph.node_of[np.searchsorted(hand.vertices, vertices)]
        ways = np.array([graph.away(int(node))[nodes] for node in nodes])
        return np.asarray(ways / ways[~np.eye(len(nodes), dtype=bool)].mean())


def _hand_of_arm(mesh: Mesh, figure: Figure, side: str) -> Hand | None:
    arm = figure.arms[SIDES.index(side)]
    nodes = np.zeros(len(figure.graph.points), dtype=bool)
    nodes[arm.cut.before(arm.narrow + 1)] = True
    ring = np.zeros_like(nodes)
    ring[arm.cut.nodes(arm.narrow)] = True
    ring &= np.isfinite(arm.cut.along)
    of_node = figure.graph.node_of
    known = of_node >= 0
    inside, wrist = (known & mask[np.maximum(of_node, 0)] for mask in (nodes | ring, ring))
    return hand_of(mesh, inside, wrist)


def _hand_places(hand: Hand, suffix: str, sure: float) -> dict[str, Place]:
    names = hand.names
    out = {}
    for name, node in zip(names, hand.tips):  # noqa: B905
        out[f"{name}_tip{suffix}"] = Place(int(hand.at(node)), sure)
    for name, node in zip(names, hand.webs):  # noqa: B905
        out[f"{name}_web{suffix}"] = Place(int(hand.at(node)), sure)
    for name, node in zip(("thumb", "little"), hand.wrist):  # noqa: B905
        out[f"wrist_{name}{suffix}"] = Place(int(hand.at(node)), 0.5 * sure)
    return {name: Place(at.vertex, at.sure * hand.sure) for name, at in out.items()}


def match(read: Reading, other_read: Reading, kind: str) -> Matched:
    """The places of `kind` found on a base and on a target that stands where the base does."""
    base, target = read.mesh, other_read.mesh
    if kind == "face":
        return _faces(read, other_read)
    here, there = read.find(kind), other_read.find(kind)
    if kind == "body":
        names = [name for name in here.places if name in there.places]
        both = {name: (here.places[name], there.places[name]) for name in names}
        both = {
            name: (at, _same_side(read, other_read, name, at, to))
            for name, (at, to) in both.items()
        }
        pairs = _checked(read, other_read, both, None, None)
        none = np.empty(0, dtype=np.int64)
        return Matched(pairs, [], none, none)

    pairs = {}
    fused: list[str] = []
    alone: list[str] = []
    between = [np.empty(0, dtype=np.int64)]
    lumped = [np.empty(0, dtype=np.int64)]
    normals = read.normals
    for side, hand in here.hands.items():
        other_side = _same_hand(base, hand, target, there.hands, side)
        if other_side is None:
            continue
        other = there.hands[other_side]
        suffix, other_suffix = (f"_{s}" if s else "" for s in (side, other_side))
        fewer = len(other.tips) < len(hand.tips)
        groups = _groups(hand, other) if fewer else _groups(other, hand)
        single = [len(group) == 1 for group in groups]
        both = {}
        skin = {}
        for k, group in enumerate(groups):
            if not single[k]:
                if fewer:
                    fused += [f"{hand.names[i]}{suffix}" for i in group]
                    between += [
                        _facing(base, normals, hand.finger(a), hand.finger(b))
                        for a, b in zip(group, group[1:])  # noqa: B905
                    ]
                    between += [_valley(base, normals, hand, a) for a in group[:-1]]
                    lumped += [hand.finger(i) for i in group]
                continue
            mine, theirs = (
                hand.names[group[0] if fewer else k],
                other.names[k if fewer else group[0]],
            )
            parts = ["tip"]
            if k + 1 < len(groups) and single[k + 1]:
                parts.append("web")
            i = group[0] if fewer else k
            for part in parts:
                name = f"{mine}_{part}{suffix}"
                both[name] = here.places[name], there.places[f"{theirs}_{part}{other_suffix}"]
                node = hand.tips[i] if part == "tip" else hand.webs[i]
                skin[name] = read.patch(hand, node, hand.end(i) if part == "tip" else hand.cap(i))
        for name in ("wrist_thumb", "wrist_little"):
            both[f"{name}{suffix}"] = (
                here.places[f"{name}{suffix}"],
                there.places[f"{name}{other_suffix}"],
            )
        alone += [
            name for name in _hand_places(hand, suffix, 1.0) if name not in both and not all(single)
        ]
        found = _checked(read, other_read, both, side, other_side)
        for name, patch in skin.items():
            found[name] = _settled(read, other_read, found[name], both[name][1], patch)
        even = 1.0 if all(single) else UNEVEN
        pairs |= {
            name: Pair(pair.base, pair.target, even * pair.sure) for name, pair in found.items()
        }
    free, whole = (np.unique(np.concatenate(some)) for some in (between, lumped))
    return Matched(pairs, fused, free, whole, alone)


def _same_side(read: Reading, other: Reading, name: str, at: Place, to: Place) -> Place:
    """The place of the target, for a joint of an arm on the side of it where the base has it."""
    if name.rsplit("_", 1)[0] not in RINGS:
        return to
    here, there = read.figure, other.figure
    assert here is not None and there is not None
    node = around_like(here, int(here.graph.node_of[at.vertex]), there, name)
    return replace(to, vertex=int(there.graph.vertices[node]))


def _faces(read: Reading, other_read: Reading) -> Matched:
    """The places both faces show. The face of the target is looked for where the base's is, then
    anywhere. The places the target does not show come back as `alone`."""
    here = read.seen_face
    pairs = _face_pairs(read, other_read, _face_like(here, other_read.mesh))
    alone = [name for name in here.places if name not in pairs]
    none = np.empty(0, dtype=np.int64)
    return Matched(pairs, [], none, none, alone)


def _face_pairs(read: Reading, other: Reading, there: Face) -> dict[str, Pair]:
    """The places both faces show. The corner of an eye lies behind a lash, and a dense mesh has no
    rows of edges to tell it by: when the eye of the base is on the target as it is, in a face that
    changed elsewhere, its skin laid there tells the corner. A nose without any other place of a
    face may be anything that stands out, a knuckle too."""
    base = read.mesh
    here = with_corners_of(read.seen_face, base)
    found = paired(here, there, base.points)
    pairs = {name: Pair(vertex, at, sure) for name, (vertex, at, sure) in found.items()}
    one, two = (np.stack([face.left, face.up, face.front]) for face in (here.frame, there.frame))
    grown, turn = there.frame.unit / here.frame.unit, one.T @ two
    for name, pair in pairs.items():
        if not name.startswith("eye_"):
            continue
        beside = base.points - base.points[pair.base]
        away = np.linalg.norm(beside, axis=1)
        near = np.flatnonzero(away < EYE * here.frame.unit)
        near = near[np.argsort(away[near])]
        normals = read.normals[near] @ turn
        patch = Patch(grown * beside[near] @ turn, normals, EYE * there.frame.unit)
        laid = lay_patch(patch, other.surface, pair.target, normals[0])
        if laid.off < SAME:
            pairs[name] = replace(pair, target=laid.at)
    if list(pairs) == ["nose_tip"]:
        pairs["nose_tip"] = replace(pairs["nose_tip"], sure=min(DOUBTED, pairs["nose_tip"].sure))
    return pairs


def _face_like(here: Face, target: Mesh) -> Face:
    """The face of a target, looked for where the face of the base is, then anywhere."""
    there = None
    with contextlib.suppress(ValueError):
        there = read_face(target, like=here.frame)
    if there is None or "nose_tip" not in there.places:
        there = read_face(target)
    return there


def _checked(
    read: Reading,
    other: Reading,
    both: dict[str, tuple[Place, Place]],
    side: str | None,
    other_side: str | None,
) -> dict[str, Pair]:
    """Pairs of the places found under one name on both meshes, each as sure as its weaker end,
    and less when the two ends are not the same place seen from the other places: how far along
    the skin a place lies from the others does not change with the pose."""
    here = read.apart([at.vertex for at, _ in both.values()], side)
    there = other.apart([to.vertex for _, to in both.values()], other_side)
    off = np.nanmedian(np.abs(here - there) + np.diag(np.full(len(both), np.nan)), axis=1)
    same = np.clip(2.0 - off / AGREE, 0.0, 1.0)
    return {
        name: Pair(at.vertex, other.mesh.points[to.vertex], float(same[k]) * min(at.sure, to.sure))
        for k, (name, (at, to)) in enumerate(both.items())
    }


def _settled(read: Reading, other: Reading, pair: Pair, to: Place, patch: Patch) -> Pair:
    """The pair with its landing where the skin around the place of the base, laid on the target,
    puts it: each mesh shows the place within a link or two of its own net, and the skin says
    where one vertex lies on the other mesh."""
    start = other.mesh.points[to.vertex]
    there = lay_patch(patch, other.surface, start, other.normals[to.vertex])
    return Pair(pair.base, there.at, pair.sure)


def _facing(base: Mesh, normals: Points, one: Index, other: Index) -> Index:
    """The vertices of two neighbouring fingers that look at the other finger."""
    out = []
    for mine, theirs in ((one, other), (other, one)):
        _, near = cKDTree(base.points[theirs]).query(base.points[mine])
        toward = base.points[theirs[near]] - base.points[mine]
        toward /= np.maximum(np.linalg.norm(toward, axis=1, keepdims=True), 1e-30)
        out.append(mine[np.einsum("ij,ij->i", normals[mine], toward) > FACING])
    return np.concatenate(out)


def _valley(base: Mesh, normals: Points, hand: Hand, k: int) -> Index:
    """The skin between the finger `k` and the next one: what does not look along the way of the
    palm or of the back of the hand."""
    web, one, other = base.points[hand.at([hand.webs[k], hand.tips[k], hand.tips[k + 1]])]
    flat = np.cross(one - web, other - web)
    around = hand.around(hand.webs[k], max(hand.cap(k), hand.cap(k + 1)))
    return around[np.abs(normals[around] @ flat) < FLAT * np.linalg.norm(flat)]


def _same_hand(
    base: Mesh, hand: Hand, target: Mesh, others: dict[str, Hand], side: str
) -> str | None:
    """The side of the target's hand that this hand of the base goes onto: its own side, or for
    a hand alone the one that lies nearest."""
    if side in others:
        return side
    if side or not others:
        return None
    middle = base.points[hand.at(hand.tips)].mean(axis=0)

    def away(other: Hand) -> float:
        return float(np.linalg.norm(target.points[other.at(other.tips)].mean(axis=0) - middle))

    return min(others, key=lambda name: away(others[name]))


def _groups(hand: Hand, other: Hand) -> list[list[int]]:
    """For every finger of the other hand, which has no more of them, the fingers of this hand
    that it stands for: one each when both have as many, else the thumbs pair and each lump takes
    the neighbours that together are about as thick as it is."""
    mine, theirs = len(hand.tips), len(other.tips)
    if theirs == mine:
        return [[k] for k in range(mine)]
    assert 2 <= theirs < mine, "a hand has a thumb and something else"
    lumps = other.thick[1:] / other.thick[1:].sum()
    share = hand.thick[1:] / hand.thick[1:].sum()
    best, least = None, np.inf
    for cuts in combinations(range(1, mine - 1), theirs - 2):
        ends = [0, *cuts, mine - 1]
        parts = [list(range(a + 1, b + 1)) for a, b in zip(ends, ends[1:])]  # noqa: B905
        off = sum(
            (lumps[k] - share[[i - 1 for i in part]].sum()) ** 2 for k, part in enumerate(parts)
        )
        if off < least:
            best, least = parts, off
    assert best is not None
    return [[0], *best]


def shows(mesh: Mesh) -> str:
    """The kind of places a mesh has as a whole: `body`, `hands` for a hand alone, `face` for a
    head, or "" for anything else."""
    if figure_of(graph_of(mesh, ROUGH)) is not None:
        return "body"
    if lone_hand(mesh) is not None:
        return "hands"
    try:
        read_face(mesh)
    except ValueError:
        return ""
    return "face"


@dataclass(frozen=True)
class Hints:
    """What a wrap without points may lean on."""

    marks: Marks | None
    names: list[str]
    fused: list[str]
    between: Index
    lumped: Index
    rims: Rows | None
    """Lids and lips of the base with the rims of the target they are led onto."""
    unseen: Index
    """Vertices on the rims of the eyes and the mouth of the base that the target does not show:
    the corners and the middles of the lids or lips."""
    pocket: float = 0.0
    """How deep the pocket behind such a rim may be, in diagonals of the base."""


def hints(base: Mesh, target: Mesh) -> Hints:
    """What a base and a target both show and a wrap is led by: the pairs that need no check of
    two hands alone, or of two faces, and with those the lids and lips that lie rim on rim.

    A body is not led: on the stand a wrap led by the ends of a body or by the fingertips of its
    hands was no better on any body (the nearest skin is the right one there already), and reading
    two bodies takes seconds. A hand alone is: a rolled finger lies nearer to the palm than to
    where its own tip was. A hand that goes onto a hand with its arm and body is not led either:
    there it was no better (err95 24 to 27 on the stand) and reading the body takes seconds.

    A face is led, alone or on its body: the nearest skin of another face is not the same place
    of it, an eye of the base lay 4 mm above the eye of the target on the stand."""
    none = np.empty(0, dtype=np.int64)
    nothing = Hints(None, [], [], none, none, None, none)
    if face_areas(base).sum() < ALONE * face_areas(target).sum():
        return nothing
    read = Reading(base)
    if figure_of(graph_of(base, ROUGH)) is None:
        with contextlib.suppress(ValueError):
            hands = match(read, Reading(target), "hands")
            pairs = _sure(hands.pairs)
            fused = hands.fused, hands.between, hands.lumped
            return Hints(_marks(pairs), list(pairs), *fused, None, none)
    try:
        here = read.seen_face
    except ValueError:
        return nothing
    try:
        there = _face_like(here, target)
    except ValueError:
        return _with_unseen(nothing, here, base, set())
    pairs = _sure(_face_pairs(read, Reading(target), there))
    landings = {name: pair.target for name, pair in pairs.items()}
    led = rows_onto(here, there, base, landings)
    rims = Rows(list(led.values())) if led else None
    led_by = replace(nothing, marks=_marks(pairs), names=[*pairs, *led], rims=rims)
    return _with_unseen(led_by, here, base, set(there.places))


def _with_unseen(found: Hints, here: Face, base: Mesh, shown: set[str]) -> Hints:
    """`found` with the openings of the face of the base that none of the `shown` places lies at."""
    openings = {opening_of(name) for name in shown} | {""}
    lone = {at.vertex for name, at in here.places.items() if opening_of(name) not in openings}
    if not lone:
        return found
    deep = MOUTH_BAG * here.frame.unit / base.diagonal
    return replace(found, unseen=np.array(sorted(lone), dtype=np.int64), pocket=deep)


def _sure(pairs: dict[str, Pair]) -> dict[str, Pair]:
    return {name: pair for name, pair in pairs.items() if pair.sure >= CHECK_BELOW}


def _marks(pairs: dict[str, Pair]) -> Marks | None:
    if not pairs:
        return None
    at = [pair.base for pair in pairs.values()]
    return Marks.at_vertices(at, [pair.target for pair in pairs.values()])
