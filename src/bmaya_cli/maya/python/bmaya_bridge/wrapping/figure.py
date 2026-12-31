"""A whole body read from its shape alone: head, hands and feet, which side is left, the joints.

Nothing here looks at the axes of the scene. The five ends are told apart by their distances along
the skin: the legs meet far from where the arms and the head meet, and the head is as far from one
hand as from the other. Up runs from the feet to the head, forward the way the feet point.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from bmaya_bridge.wrapping.limbs import BANDS, Bands, Graph, Values, above, apex, bands, tips
from bmaya_bridge.wrapping.mesh import Points
from bmaya_bridge.wrapping.settle import turn_onto

LIMB = 0.1
"""An end is a limb when it stands out by this share of the way from the middle of the body to its
farthest end: the head of a heavy scan has 0.12, the longest finger 0.08."""
TORSO = 0.15
"""The legs meet at least this share of that way from where the arms meet the head; on a hand the
same measure between two fingers is under 0.1."""
ALIKE = 0.25
"""Two arms, or two legs, differ in length by less than this share."""
NARROW = 0.9
"""A wrist or an ankle is found by its shape when the cut there is this much shorter than on both
sides of it."""
WRIST = 0.33
"""Else the wrist is taken at this share of the arm from the fingertips: 19 cm of the 58 cm up to
the level of the armpit."""
ANKLE = 0.27
"""And the ankle at this share of the leg: the bands are as far from the crown, and the toes are
23 cm farther from it than the ankle is, of the 85 cm from the crotch to the toes."""
PLATEAU = 1.05
"""A shin stays about as narrow for a long way: the ankle is where, coming from the foot, the cut
first gets within this of its shortest."""
SEEK = (0.05, 0.5)
"""The narrow place is looked for in this part of the limb."""
MIDDLE = 0.53
"""An elbow is taken at this share of the way from the wrist to the armpit: a forearm of 26 cm and
23 cm more to the armpit; the shin and the thigh up to the crotch give 0.52."""
JOINT_NEAR = 0.15
JOINT_NARROW = 0.95
"""Unless the limb has a narrow place within this share of that way, shorter around by this than
on both sides of it: the hollow of a knee above the calf."""
BROAD = 0.5
"""The end of a foot is five toes wide and a heel is round: on the stand they were found one to
two centimetres off, twice their limit, so they wait for a check as well."""
RING = 0.5
"""A joint is a ring around a limb with nothing sharp on it: its shape alone never makes it surer
than this, so it waits for a check."""
SKULL = 0.1
"""The crown is the top of the cap of the head that reaches this share of the body's height from
its farthest place: the skull without the face."""
TOES = 0.25
"""The end of a foot is read from this share of its length, as the end of a finger is."""
AXIS = 4
"""The way of a limb at a joint is read over so many bands to each side of it."""
SAME = 0.05
"""The joints of the left and the right limb lie at the same share of its length; when they differ
by more than this, neither is sure."""


RINGS = ("wrist", "elbow", "shoulder")
"""The joints of an arm, from the hand on: rings with no sign of where around them a place lies."""


@dataclass(frozen=True)
class Found:
    """A named place: a node of the graph and how sure the shape is about it, 0 to 1."""

    node: int
    sure: float


@dataclass(frozen=True)
class Limb:
    """An arm from the fingertips to the level of the armpit, a leg from the sole to the crotch,
    cut across into bands that are all as far from the crown."""

    tip: int
    joins: int
    """The armpit or the crotch."""
    cut: Bands
    narrow: int
    """The band of the wrist or the ankle."""
    narrow_sure: float
    joint: int
    """The band of the elbow or the knee."""
    joint_sure: float
    from_tip: Values


@dataclass(frozen=True)
class Figure:
    graph: Graph
    crown: int
    from_crown: Values
    arms: tuple[Limb, Limb]
    """Left, right."""
    legs: tuple[Limb, Limb]
    up: Points
    front: Points
    left: Points
    sure: float
    """How clearly the ends read as a body, 0 to 1."""


def _ends(graph: Graph) -> tuple[int, list[int], list[int], float] | None:
    """The crown, the two hands and the two feet as seen from the middle, and how clearly."""
    height = graph.away(graph.middle)
    reach = float(height.max())
    ends = [tip.node for tip in tips(graph, height, LIMB * reach)]
    if len(ends) != 5:
        return None
    apart = np.array([graph.away(end)[ends] for end in ends])

    def inner(pair: tuple[int, int]) -> float:
        """How far the place where these two meet is from where the other three do."""
        a, b = pair
        rest = [k for k in range(5) if k not in pair]
        ways = [
            0.5 * (apart[a, x] + apart[b, y] + apart[a, y] + apart[b, x])
            - apart[a, b]
            - apart[x, y]
            for x, y in combinations(rest, 2)
        ]
        return 0.5 * float(min(ways))

    legs = max(combinations(range(5), 2), key=inner)
    trunk = inner(legs)
    upper = [k for k in range(5) if k not in legs]

    def lopsided(k: int) -> float:
        others = [x for x in upper if x != k]
        return float(
            abs(apart[k, others[0]] - apart[k, others[1]])
            + abs(apart[k, legs[0]] - apart[k, legs[1]])
        )

    head, *arms = sorted(upper, key=lopsided)
    lengths = [_branch(apart, k, [x for x in range(5) if x != k]) for k in range(5)]
    arm_gap = _gap(lengths[arms[0]], lengths[arms[1]])
    leg_gap = _gap(lengths[legs[0]], lengths[legs[1]])
    if trunk < TORSO * reach or max(arm_gap, leg_gap) > ALIKE:
        return None
    clear = (lopsided(arms[0]) - lopsided(head)) / reach
    sure = float(np.clip(clear / 0.2, 0.0, 1.0) * np.clip(trunk / (2 * TORSO * reach), 0.0, 1.0))
    return ends[head], [ends[k] for k in arms], [ends[k] for k in legs], sure


def figure_of(graph: Graph) -> Figure | None:
    """The body this graph is, or None when its ends do not read as one."""
    ends = _ends(graph)
    if ends is None:
        return None
    top, hands, feet, sure = ends
    points = graph.points
    tall = float(np.linalg.norm(points[top] - 0.5 * (points[feet[0]] + points[feet[1]])))
    crown = apex(graph, top, SKULL * tall)
    from_crown = graph.away(crown)
    found = tips(graph, from_crown, LIMB * float(from_crown.max()))
    if len(found) != 4:
        return None
    nodes = [tip.node for tip in found]
    mine = [int(np.argmin(graph.away(old)[nodes])) for old in (*hands, *feet)]
    if sorted(mine) != [0, 1, 2, 3]:
        return None

    arm_tips, leg_tips = [found[k] for k in mine[:2]], [found[k] for k in mine[2:]]
    crotch = max((tip.saddle for tip in leg_tips if tip.parent >= 0), key=lambda n: from_crown[n])
    arms = [_limb(graph, from_crown, tip.node, tip.saddle, WRIST) for tip in arm_tips]
    legs = [_limb(graph, from_crown, tip.node, crotch, ANKLE) for tip in leg_tips]

    up = _unit(points[crown] - 0.5 * (points[legs[0].tip] + points[legs[1].tip]))
    toes = [_foot(graph, leg) for leg in legs]
    level = [toe - (toe @ up) * up for toe in toes]
    front = level[0] + level[1]
    agree = float(np.linalg.norm(front) / max(sum(np.linalg.norm(v) for v in level), 1e-30))
    front = _unit(front)
    left = np.cross(up, front)
    middle = points.mean(axis=0)
    arms.sort(key=lambda limb: -float((points[limb.tip] - middle) @ left))
    legs.sort(key=lambda limb: -float((points[limb.tip] - middle) @ left))
    sure *= float(np.clip(2.0 * agree - 0.5, 0.0, 1.0))
    return Figure(
        graph, crown, from_crown, (arms[0], arms[1]), (legs[0], legs[1]), up, front, left, sure
    )


def _branch(apart: Values, k: int, others: list[int]) -> float:
    """How long the limb `k` is before it meets the way between two other ends."""
    return min(
        0.5 * float(apart[k, x] + apart[k, y] - apart[x, y]) for x, y in combinations(others, 2)
    )


def _gap(one: float, other: float) -> float:
    return abs(one - other) / max(one, other, 1e-30)


def _unit(vector: Points) -> Points:
    return np.asarray(vector / max(float(np.linalg.norm(vector)), 1e-30))


def _limb(graph: Graph, from_crown: Values, tip: int, joins: int, guess: float) -> Limb:
    level = float(from_crown[joins])
    inside = above(graph, from_crown, tip, level)
    along = np.where(inside, from_crown[tip] - from_crown, np.inf)
    cut = bands(graph, along, float(from_crown[tip]) - level)
    girth = cut.girth

    low, high = (int(share * BANDS) for share in SEEK)
    narrow, depth = int(guess * BANDS), 1.0
    for k in range(low + 1, high - 1):
        sides = min(float(girth[low:k].max()), float(girth[k + 1 : high].max()))
        if girth[k] / sides < depth:
            narrow, depth = k, float(girth[k] / sides)
    narrow_sure = 0.9
    if depth > NARROW:
        narrow, narrow_sure = int(guess * BANDS), 0.4
    else:
        least = girth[narrow]
        while narrow > low and girth[narrow - 1] <= PLATEAU * least:
            narrow -= 1

    span = BANDS - narrow
    joint, joint_sure = narrow + int(MIDDLE * span), 0.3
    low, high = (narrow + int((MIDDLE + sign * JOINT_NEAR) * span) for sign in (-1, 1))
    least = low + int(np.argmin(girth[low:high]))
    sides = min(float(girth[low:high][: least - low + 1].max()), float(girth[least:high].max()))
    if low < least < high - 1 and girth[least] < JOINT_NARROW * sides:
        joint, joint_sure = least, 0.5
    return Limb(tip, joins, cut, narrow, narrow_sure, joint, joint_sure, graph.away(tip))


def _foot(graph: Graph, leg: Limb) -> Points:
    """From the shin to the middle of the foot: the way the foot points."""
    sole = leg.cut.before(leg.narrow)
    middle = graph.area[sole] @ graph.points[sole] / graph.area[sole].sum()
    return np.asarray(middle - leg.cut.middles[min(leg.narrow + 2, BANDS - 1)])


def _most(graph: Graph, nodes: object, along: Points) -> int:
    """The node of `nodes` that lies farthest in the direction `along`."""
    ids = np.asarray(nodes, dtype=np.int64)
    return int(ids[np.argmax(graph.points[ids] @ along)])


def _on_way(figure: Figure, limb: Limb, band: int) -> int:
    """The node of a band that the shortest way from the crown to the tip passes."""
    nodes = limb.cut.nodes(band)
    return int(nodes[np.argmin(figure.from_crown[nodes] + limb.from_tip[nodes])])


def around_like(here: Figure, node: int, there: Figure, name: str) -> int:
    """The node on the ring `name` of an arm of `there` that lies on the same side of the arm as
    `node` lies on the arm of `here`: in the axes of the two bodies, with the arm swung from one
    pose to the other and not twisted. The ring alone gives the outer side on one mesh and the
    inner on the next."""
    joint, side = name.rsplit("_", 1)
    one, other = (figure.arms["lr".index(side)] for figure in (here, there))
    bands_of = {"wrist": "narrow", "elbow": "joint"}
    first, second = (
        getattr(arm, bands_of[joint]) if joint in bands_of else BANDS - 1 for arm in (one, other)
    )
    turn = np.stack([there.left, there.up, there.front]).T @ np.stack(
        [here.left, here.up, here.front]
    )
    before, now = turn @ _axis(one, first), _axis(other, second)
    aside = turn @ (here.graph.points[node] - one.cut.middles[first])
    aside = turn_onto(before, now) @ (aside - (aside @ before) * before)
    ring = other.cut.nodes(second)
    out = there.graph.points[ring] - other.cut.middles[second]
    out -= (out @ now)[:, None] * now
    return int(ring[np.argmax(out @ aside / np.maximum(np.linalg.norm(out, axis=1), 1e-30))])


def _axis(limb: Limb, band: int) -> Points:
    """The way of a limb at a band, toward its tip."""
    middles = limb.cut.middles
    return _unit(middles[max(band - AXIS, 0)] - middles[min(band + AXIS, BANDS - 1)])


def _same(one: int, other: int) -> float:
    """1 when the two bands are the same share of their limbs, 0 when they are far apart."""
    return float(np.clip(1.5 - abs(one - other) / (SAME * BANDS), 0.0, 1.0))


def body_marks(figure: Figure) -> dict[str, Found]:
    """The named places of a body, a node of the graph each."""
    graph = figure.graph
    out = {"crown": Found(figure.crown, figure.sure)}
    arms, legs = figure.arms, figure.legs
    wrists = _same(arms[0].narrow, arms[1].narrow)
    elbows = _same(arms[0].joint, arms[1].joint)
    ankles = _same(legs[0].narrow, legs[1].narrow)
    knees = _same(legs[0].joint, legs[1].joint)
    for side, arm, leg, aside in zip("lr", arms, legs, (1.0, -1.0)):  # noqa: B905
        foot = leg.cut.before(leg.narrow)
        along = _foot(graph, leg)
        along = _unit(along - (along @ figure.up) * figure.up)
        found = {
            "wrist": (_on_way(figure, arm, arm.narrow), RING * arm.narrow_sure * wrists),
            "elbow": (_on_way(figure, arm, arm.joint), arm.joint_sure * wrists * elbows),
            "shoulder": (_on_way(figure, arm, BANDS - 1), RING),
            "toe": (apex(graph, leg.tip, TOES * leg.narrow * leg.cut.step), BROAD),
            "heel": (_most(graph, foot, -along), BROAD * ankles),
            "ankle": (
                _most(graph, leg.cut.nodes(leg.narrow), along),
                RING * leg.narrow_sure * ankles,
            ),
            "knee": (_most(graph, leg.cut.nodes(leg.joint), figure.front), leg.joint_sure * knees),
            "hip": (_most(graph, leg.cut.nodes(BANDS - 1), aside * figure.left), RING),
        }
        for name, (node, sure) in found.items():
            out[f"{name}_{side}"] = Found(node, sure * figure.sure)
    return out
