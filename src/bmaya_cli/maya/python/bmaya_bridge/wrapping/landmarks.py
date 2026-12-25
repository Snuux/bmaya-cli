"""Named places of a body and of a hand, found on a mesh by its shape, and paired between two.

`find` reads one mesh; `match` pairs what was found on a base with what was found on a target and
says how far each pair can be trusted. A pair is only as sure as its weaker end.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np

from bmaya_bridge.wrapping.figure import Figure, body_marks, figure_of
from bmaya_bridge.wrapping.fingers import Hand, hand_of, lone_hand
from bmaya_bridge.wrapping.limbs import graph_of
from bmaya_bridge.wrapping.mesh import Mesh, Points

KINDS = ("body", "hands")
SIDES = ("l", "r")
UNEVEN = 0.7
"""A finger paired with a hand that has fewer fingers is this much less sure."""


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


def find(mesh: Mesh, kind: str) -> Found:
    """The places of `kind` on a mesh. A ValueError says what the mesh does not read as."""
    assert kind in KINDS, kind
    graph = graph_of(mesh)
    figure = figure_of(graph)
    if kind == "body":
        if figure is None:
            raise ValueError(
                "it does not read as a whole body: a head, two arms and two legs that stand clear "
                "of each other"
            )
        marks = body_marks(figure)
        places = {name: Place(int(graph.vertices[at.node]), at.sure) for name, at in marks.items()}
        return Found(places)

    if figure is None:
        hand = lone_hand(mesh)
        if hand is None:
            raise ValueError("it reads neither as a whole body nor as one hand with its fingers")
        return Found(_hand_places(hand, "", 1.0), {"": hand})
    places, hands = {}, {}
    for side in SIDES:
        hand = _hand_of_arm(mesh, figure, side)
        if hand is None:
            continue
        hands[side] = hand
        places.update(_hand_places(hand, f"_{side}", figure.sure))
    if not hands:
        raise ValueError("the hands of this body have no fingers that stand clear")
    return Found(places, hands)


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
        out[f"{name}_tip{suffix}"] = Place(int(hand.vertices[hand.graph.vertices[node]]), sure)
    for name, node in zip(names, hand.webs):  # noqa: B905
        out[f"{name}_web{suffix}"] = Place(int(hand.vertices[hand.graph.vertices[node]]), sure)
    for name, node in zip(("thumb", "little"), hand.wrist):  # noqa: B905
        at = int(hand.vertices[hand.graph.vertices[node]])
        out[f"wrist_{name}{suffix}"] = Place(at, 0.5 * sure)
    return {name: Place(at.vertex, at.sure * hand.sure) for name, at in out.items()}


def match(base: Mesh, target: Mesh, kind: str) -> Matched:
    """The places of `kind` found on both meshes, the target standing where the base does."""
    here, there = find(base, kind), find(target, kind)
    pairs, fused = {}, []
    if kind == "body":
        for name, at in here.places.items():
            if name in there.places:
                other = there.places[name]
                pairs[name] = Pair(at.vertex, target.points[other.vertex], min(at.sure, other.sure))
        return Matched(pairs, fused)

    for side, hand in here.hands.items():
        other_side = _same_hand(base, hand, target, there.hands, side)
        if other_side is None:
            continue
        other = there.hands[other_side]
        suffix, other_suffix = (f"_{s}" if s else "" for s in (side, other_side))
        groups = _groups(hand, other)
        even = 1.0 if len(hand.tips) == len(other.tips) else UNEVEN
        single = [len(group) == 1 for group in groups]
        for k, group in enumerate(groups):
            if not single[k]:
                fused += [f"{hand.names[i]}{suffix}" for i in group]
                continue
            mine, theirs = hand.names[group[0]], other.names[k]
            parts = ["tip"]
            if k + 1 < len(groups) and single[k + 1]:
                parts.append("web")
            for part in parts:
                at = here.places[f"{mine}_{part}{suffix}"]
                to = there.places[f"{theirs}_{part}{other_suffix}"]
                sure = even * min(at.sure, to.sure)
                pairs[f"{mine}_{part}{suffix}"] = Pair(at.vertex, target.points[to.vertex], sure)
        for name in ("wrist_thumb", "wrist_little"):
            at, to = here.places[f"{name}{suffix}"], there.places[f"{name}{other_suffix}"]
            pairs[f"{name}{suffix}"] = Pair(
                at.vertex, target.points[to.vertex], even * min(at.sure, to.sure)
            )
    return Matched(pairs, fused)


def _same_hand(
    base: Mesh, hand: Hand, target: Mesh, others: dict[str, Hand], side: str
) -> str | None:
    """The side of the target's hand that this hand of the base goes onto: its own side, or for
    a hand alone the one that lies nearest."""
    if side in others:
        return side
    if side or not others:
        return None
    middle = base.points[hand.vertices[hand.graph.vertices[list(hand.tips)]]].mean(axis=0)

    def away(other: Hand) -> float:
        tips = target.points[other.vertices[other.graph.vertices[list(other.tips)]]]
        return float(np.linalg.norm(tips.mean(axis=0) - middle))

    return min(others, key=lambda name: away(others[name]))


def _groups(hand: Hand, other: Hand) -> list[list[int]]:
    """For every finger of the other hand, the fingers of this hand that it stands for: one each
    when both have as many, else the thumbs pair and each lump takes the neighbours that together
    are about as thick as it is."""
    mine, theirs = len(hand.tips), len(other.tips)
    if theirs >= mine:
        return [[k] for k in range(mine)]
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
