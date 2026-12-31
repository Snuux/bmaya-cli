"""A hand read from its shape: its fingers in order from the thumb, the skin between, the wrist.

Lengths are measured along the skin from the wrist, so a fist reads like an open hand. The fingers
stand in a row; the thumb is the end of the row that leaves the hand nearer to the wrist.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

import numpy as np

from bmaya_bridge.wrapping.limbs import (
    Graph,
    Mask,
    Values,
    apex,
    bands,
    graph_of,
    piece_of,
    tips,
)
from bmaya_bridge.wrapping.mesh import Index, Mesh

FINGER = 0.15
"""A finger stands out by this share of the hand's length or more: a short thumb has 0.3, the bump
of a knuckle or of the ball of the thumb under 0.1."""
NAMES = {
    5: ("thumb", "index", "middle", "ring", "little"),
    4: ("thumb", "index", "middle", "little"),
    3: ("thumb", "index", "little"),
    2: ("thumb", "fingers"),
}
ALIKE = 0.75
"""Seen from the arm, three fingertips or more are at least this share as far as the farthest."""
LEAST_HAND = 0.4
"""A hand is at least this share of a mesh that holds a hand and a piece of what it is on."""
PALM = 2.6
"""The wrist lies about this many finger lengths from the tip of the longest finger: 19 cm, with
7 cm of a forefinger standing out of the hand."""
NARROW = 0.9
"""The wrist is found by its shape when the cut there is this much shorter than on both sides."""
AROUND = 0.3
"""The narrowest place within this share of that length is the wrist."""
LOWER = 0.1
"""The skin between thumb and forefinger lies nearer to the wrist than the skin at the other end of
the row by this share of the hand or more; else nothing says which end the thumb is."""
SLIM = 0.75
ALIKE_THICK = 2.5
"""A finger stands out past the skin between it and its neighbours by at least this share of the
cut around it (a thumb by 0.95), and of four or more the thickest is not this many times thicker
than the thinnest (1.7 on real hands). The stumps of a torso are neither."""
CAP = 2.5
"""The end of a finger is the farthest place along its own line; the line is read from the cap of
this many radii of the finger and the ring of as many behind it: the last joint of a bent finger
is straight for about that long."""
END = 4.0
"""Two fingertips are laid on each other by this many radii of the finger: a shorter end is a ball
that turns freely on a ball, a longer one bends another way in another pose. Of 100 fingertips of
built hands 18 landed more than 4 mm off by 2.5 radii, 2 by 3 and none by 4 or 4.5."""
WIDER = 0.3
"""And it lies farther from the next gap between two fingers than the last gap of the row does from
the one before it, by this share: 5 cm against 2.5."""
THICKER = 0.15
"""And the thumb is thicker than the little finger by this share, 6.5 cm around against 5; on a
mitten it is the thinner of the two, so there this sign is read the other way."""
SPLIT = 0.6
"""When one of these signs says the other end is the thumb, the hand is this much less sure."""


@dataclass(frozen=True)
class Hand:
    graph: Graph
    vertices: Index
    """The vertex of the whole mesh under every node of the hand's own graph."""
    tips: tuple[int, ...]
    """The fingertips, the thumb first."""
    webs: tuple[int, ...]
    """The lowest place of the skin between each finger and the next."""
    wrist: tuple[int, int]
    """The wrist on the side of the thumb and on the side of the little finger."""
    long: Values
    """How far each finger stands out past the skin between it and its neighbours, as a share of
    the hand's length."""
    thick: Values
    """The cut around the outer half of each finger, the same share."""
    sure: float
    """How clearly the thumb is told from the little finger, 0 to 1."""
    owner: Index
    """For every node the finger it is a part of, -1 on the palm."""
    length: float
    """From the wrist to the farthest fingertip, along the skin."""

    @property
    def names(self) -> tuple[str, ...]:
        return NAMES[len(self.tips)]

    def at(self, nodes: object) -> Index:
        """The vertices of the whole mesh under these nodes."""
        return np.asarray(self.vertices[self.graph.vertices[np.asarray(nodes, dtype=np.int64)]])

    def around(self, node: int, reach: float) -> Index:
        """The vertices of the whole mesh within `reach` of a node along the skin, it first."""
        away = self.graph.away(node)
        near = np.flatnonzero(away < reach)
        return self.at(near[np.argsort(away[near])])

    def cap(self, k: int) -> float:
        """How far the end of the finger `k` reaches back from its tip."""
        return float(CAP * self.thick[k] * self.length / (2 * np.pi))

    def end(self, k: int) -> float:
        """How much of the finger `k`, back from its tip, says where the tip lies on another. A
        lump of four fingers is as wide as it is long and has no more than its cap."""
        return self.cap(k) if self.names[k] == "fingers" else self.cap(k) * END / CAP

    def finger(self, k: int) -> Index:
        """The vertices of the whole mesh that make up the finger `k`."""
        own = self.owner[np.maximum(self.graph.node_of, 0)] == k
        return np.asarray(self.vertices[own & (self.graph.node_of >= 0)])


def hand_of(mesh: Mesh, inside: Mask, wrist: Mask) -> Hand | None:
    """The hand made of the vertices `inside`; those of `wrist` are where it leaves the arm."""
    part, vertices = piece_of(mesh, inside)
    graph = graph_of(part)
    root = np.unique(graph.node_of[np.flatnonzero(wrist[vertices])])
    root = root[root >= 0]
    if not len(root):
        return None
    up = graph.away(root)
    reach = float(up.max())
    found = tips(graph, up, FINGER * reach)
    if not 2 <= len(found) <= 5:
        return None

    ends = [tip.node for tip in found]
    apart = np.array([graph.away(end)[ends] for end in ends])
    count = len(ends)
    row = min(
        (order for order in permutations(range(count)) if order[0] < order[-1]),
        key=lambda order: sum(apart[a, b] for a, b in zip(order, order[1:])),  # noqa: B905
    )
    ordered = [ends[k] for k in row]
    webs = []
    for a, b in zip(ordered, ordered[1:]):  # noqa: B905
        way = graph.way(a, b)
        webs.append(int(way[np.argmin(up[way])]))
    level = [float(up[web]) for web in webs]
    floor = [max(level[max(k - 1, 0) : k + 1]) for k in range(count)]
    long = np.array([up[node] - low for node, low in zip(ordered, floor)])  # noqa: B905
    half = [graph.away(node) < 0.5 * far for node, far in zip(ordered, long)]  # noqa: B905
    thick = np.array([graph.area[near].sum() for near in half]) / (0.5 * long)

    if (long / thick).min() < SLIM or (count > 3 and thick.max() > ALIKE_THICK * thick.min()):
        return None

    mitten = -1.0 if count == 2 else 1.0
    signs = [mitten * (thick[0] - thick[-1]) / max(thick) / THICKER]
    if count > 2:
        signs.append((level[-1] - level[0]) / reach / LOWER)
    if count > 3:
        first, last = graph.away(webs[0])[webs[1]], graph.away(webs[-1])[webs[-2]]
        signs.append((first - last) / max(first, last) / WIDER)
    thumb_first = sum(np.sign(signs)) >= 0
    agree = [abs(sign) for sign in signs if (sign >= 0) == thumb_first]
    sure = float(np.clip(np.mean(agree), 0.0, 1.0))
    if len(agree) < len(signs):
        sure *= SPLIT
    if not thumb_first:
        ordered, webs, long, thick = ordered[::-1], webs[::-1], long[::-1], thick[::-1]

    band = np.flatnonzero(up <= max(0.02 * reach, 1.5 * float(np.median(graph.links.data))))
    nearer = (graph.away(ordered[0]) - graph.away(ordered[-1]))[band]
    sides = int(band[np.argmin(nearer)]), int(band[np.argmax(nearer)])
    nearest = np.argmin([graph.away(node) for node in ordered], axis=0)
    floor = floor[::-1] if not thumb_first else floor
    owner = np.where(up > np.asarray(floor)[nearest], nearest, -1)
    least = 2.5 * float(np.median(graph.links.data))
    caps = np.maximum(CAP * thick / (2 * np.pi), least)
    ends = [apex(graph, node, cap) for node, cap in zip(ordered, caps)]  # noqa: B905
    return Hand(
        graph,
        vertices,
        tuple(ends),
        tuple(webs),
        sides,
        long / reach,
        thick / reach,
        sure,
        owner,
        reach,
    )


def lone_hand(mesh: Mesh) -> Hand | None:
    """The hand a mesh is that holds nothing else but a piece of its arm, or of the body.

    The two ends of the mesh that lie farthest apart are a fingertip and the end of the arm: the
    one on an open border when only one is, else the one from which three fingertips or more are
    about as far. Seen from a fingertip only the arm is far.
    """
    graph = graph_of(mesh)
    one = int(np.argmax(graph.away(graph.middle)))
    other = int(np.argmax(graph.away(one)))
    seen = []
    for end in (one, other):
        height = graph.away(end)
        found = tips(graph, height, FINGER * LEAST_HAND * float(height.max()))
        alike = sum(1 for tip in found if tip.height >= ALIKE * found[0].height)
        seen.append((alike, height, found))
    cut = [bool(graph.open[end]) for end in (one, other)]
    if cut[0] != cut[1]:
        _, from_arm, found = seen[cut.index(True)]
    elif seen[0][0] == seen[1][0] or max(seen[0][0], seen[1][0]) < 3:
        return None
    else:
        _, from_arm, found = max(seen, key=lambda row: row[0])
    if len(found) < 2:
        return None

    far = found[0].node
    reach = float(from_arm[far])
    longest = max(tip.drop for tip in found[1:])
    guess = min(PALM * longest, 0.95 * reach)
    cut = bands(graph, graph.away(far), reach)
    low, high = (int((1 + sign * AROUND) * guess / cut.step) for sign in (-1, 1))
    low, high = max(low, 1), min(high, len(cut.girth) - 1)
    at = int(guess / cut.step)
    if high - low > 2:
        narrow = low + 1 + int(np.argmin(cut.girth[low + 1 : high - 1]))
        sides = min(float(cut.girth[low:narrow].max()), float(cut.girth[narrow + 1 : high].max()))
        if cut.girth[narrow] < NARROW * sides:
            at = narrow

    ring = cut.nodes(at)
    level = float(np.median(from_arm[ring[from_arm[ring] <= np.median(from_arm[ring])]]))
    wrist = np.abs(from_arm - level) <= cut.wide
    inside = from_arm >= level - cut.wide
    return hand_of(mesh, inside[graph.node_of], wrist[graph.node_of])
