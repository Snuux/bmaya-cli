"""Openings of a face: where a cut through it dives in between two rims, or stops at a hole.

A lid and a lip end at a rim. Seen in a cut across the opening, the way along the surface from one
rim to the other is long, through the socket or the pocket of the mouth, or there is none, while
the two rims lie close. Cuts side by side show how far the opening runs and where its corners are.
A closed eye without a slit and a shut mouth without one have no such place, and none is found.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bmaya_bridge.wrapping.halves import Chain, Plane, section
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points

WORTH = 1.5
"""The way round an opening is at least this many times longer than the way across, and runs
behind it: through a socket that is an open bowl it is 1.57 times longer. Round the nose it is
1.4 times longer but in front, through the hollow of an eye that has no opening 1.15."""
DEEP = 0.06
"""And at least this long, in head lengths: 1.3 cm, a pocket 6 mm deep. The crease of shut lips
on a scan and a nostril are less."""
ROOM = 0.25
"""It holds room: this share of the square of DEEP at least. Two sheets of skin that lie on each
other, as in the fold above a lid, hold none."""
TOUCH = 0.003
"""The rims are the two places with the longest way round for the way across. Rims nearer than
this, 0.6 mm, touch: of those the outermost pair is taken, where lips that lie on each other for
a stretch begin to."""
MOST = 3
"""One line of a cut shows no more openings than this."""
WIDE = 0.3
"""Rims are never farther apart than this: a mouth opened as far as it goes."""
STEP = 0.01
"""Cuts are made this far apart, in head lengths: 2 mm."""
JUMP = 4.0
"""From one cut to the next a rim moves by less than this many gaps between them, or it is the
rim of something else."""
REACH = 0.36
"""Cuts are made out to this far from the middle of the face: past the outer corner of an eye."""
HALVINGS = 7
"""The end of an opening is then looked for between two cuts, to a hundredth of their gap."""


@dataclass(frozen=True)
class Rim:
    point: Points
    edge: Index
    """The two vertices of the edge of the mesh the point lies on."""


@dataclass(frozen=True)
class Fold:
    """An opening in one cut: its upper and its lower rim."""

    top: Rim
    bottom: Rim


@dataclass(frozen=True)
class Zone:
    """The part of a cut an opening is looked for in: between two heights and in front of a
    depth, measured from `origin` in `unit`s."""

    origin: Points
    up: Points
    front: Points
    unit: float
    low: float
    high: float
    behind: float

    def holds(self, points: Points) -> Points:
        rel = (points - self.origin) / self.unit
        high = rel @ self.up
        return np.asarray((high > self.low) & (high < self.high) & (rel @ self.front > self.behind))


def folds(chains: list[Chain], zone: Zone) -> list[Fold]:
    """The openings the lines of one cut show inside the zone: holes first, each between the two
    ends of lines that lie nearest to each other, then the places where a line dives in."""
    ends = []
    for which, chain in enumerate(chains):
        if chain.closed:
            continue
        for place in (0, len(chain.points) - 1):
            if zone.holds(chain.points[place][None])[0]:
                ends.append((which, place))

    out = []
    while len(ends) >= 2:
        at = np.array([chains[which].points[place] for which, place in ends])
        across = np.linalg.norm(at[:, None] - at[None], axis=2)
        across += np.diag(np.full(len(at), np.inf))
        one, other = divmod(int(np.argmin(across)), len(at))
        if across[one, other] > WIDE * zone.unit:
            break
        rims = [Rim(at[k], chains[ends[k][0]].edges[ends[k][1]]) for k in (one, other)]
        out.append(_fold(rims[0], rims[1], zone))
        ends = [each for k, each in enumerate(ends) if k not in (one, other)]

    for chain in chains:
        out += _dives(chain, zone)
    return out


def _fold(one: Rim, other: Rim, zone: Zone) -> Fold:
    return Fold(one, other) if (one.point - other.point) @ zone.up > 0 else Fold(other, one)


def _dives(chain: Chain, zone: Zone) -> list[Fold]:
    """The places where one line of a cut dives in between two rims inside the zone."""
    inside = np.flatnonzero(zone.holds(chain.points))
    if len(inside) < 2:
        return []
    steps = np.linalg.norm(np.diff(chain.points, axis=0), axis=1)
    gone = np.concatenate([[0.0], np.cumsum(steps)])
    whole = gone[-1] + float(np.linalg.norm(chain.points[0] - chain.points[-1]))
    depth = (chain.points - zone.origin) @ zone.front
    at, far = chain.points[inside], gone[inside]
    count = np.arange(len(at))

    across = np.linalg.norm(at[:, None] - at[None], axis=2)
    around = np.abs(far[:, None] - far[None])
    wraps = np.zeros(around.shape, dtype=bool)
    if chain.closed:
        wraps = around > 0.5 * whole
        around = np.minimum(around, whole - around)
    worth = around / (across + TOUCH * zone.unit)
    worth[(around < DEEP * zone.unit) | (across > WIDE * zone.unit)] = 0.0
    worth[around < WORTH * across] = 0.0
    worth[np.tril_indices(len(at))] = 0.0

    flat = np.stack([depth, (chain.points - zone.origin) @ zone.up], axis=1)
    out: list[Fold] = []
    for _ in range(4 * MOST):
        one, other = divmod(int(np.argmax(worth)), len(at))
        if not worth[one, other] > 0 or len(out) == MOST:
            break
        low, high = int(inside[one]), int(inside[other])
        if wraps[one, other]:
            way = np.concatenate([flat[high:], flat[: low + 1]])
        else:
            way = flat[low : high + 1]
        later = np.roll(way, -1, axis=0)
        room = 0.5 * abs(float(np.sum(way[:, 0] * later[:, 1] - later[:, 0] * way[:, 1])))
        pocket = room > ROOM * (DEEP * zone.unit) ** 2
        pocket &= bool(np.median(way[:, 0]) < min(way[0, 0], way[-1, 0]))
        within = (count[:, None] >= one) & (count[None] <= other)
        if not pocket:
            worth[within ^ wraps if wraps[one, other] else within] = 0.0
            continue

        rims = [Rim(at[k], chain.edges[inside[k]]) for k in (one, other)]
        out.append(_fold(rims[0], rims[1], zone))
        worth[(count[:, None] <= other) & (count[None] >= one)] = 0.0
    return out


@dataclass(frozen=True)
class Opening:
    """An opening followed through the cuts beside each other, from its end nearer the middle of
    the face to its farther end."""

    aside: Points
    """How far each cut lies from the middle, in head lengths, growing."""
    folds: list[Fold]

    @property
    def tops(self) -> Points:
        return np.array([found.top.point for found in self.folds])

    @property
    def bottoms(self) -> Points:
        return np.array([found.bottom.point for found in self.folds])


class Cuts:
    """Cuts through a mesh, all parallel to the plane through `zone.origin` across `left`."""

    def __init__(self, mesh: Mesh, left: Points, zone: Zone) -> None:
        self.mesh = mesh
        self.left = left
        self.zone = zone

    def at(self, aside: float) -> list[Fold]:
        offset = float(self.left @ self.zone.origin) + aside * self.zone.unit
        return folds(section(self.mesh, Plane(self.left, offset)), self.zone)

    def openings(self, side: float) -> list[Opening]:
        """Every opening on one side of the middle of the face (1 left, -1 right) and through
        it: runs of cuts whose folds continue each other."""
        steps = np.arange(0.0, REACH, STEP)
        done: list[tuple[int, list[Fold]]] = []
        running: list[tuple[int, list[Fold]]] = []
        for k, step in enumerate(steps):
            still = []
            for found in self.at(side * float(step)):
                onto = [track for track in running if self._joined(track[1][-1], found, STEP)]
                if onto:
                    onto[0][1].append(found)
                    running.remove(onto[0])
                    still.append(onto[0])
                else:
                    still.append((k, [found]))
            done += running
            running = still
        done += running

        out = []
        for first, row in done:
            last = first + len(row) - 1
            aside = [float(step) for step in steps[first : last + 1]]
            if first > 0:
                start = self._end(side, steps[first], steps[first - 1], row[0])
                aside.insert(0, start[0])
                row = [start[1], *row]
            if last + 1 < len(steps):
                stop = self._end(side, steps[last], steps[last + 1], row[-1])
                aside.append(stop[0])
                row = [*row, stop[1]]
            out.append(Opening(np.array(aside), row))
        return out

    def _joined(self, one: Fold, other: Fold, apart: float) -> bool:
        """Whether two cuts `apart` from each other show the same opening."""
        most = JUMP * max(apart, 0.1 * STEP) * self.zone.unit
        tops = np.linalg.norm(one.top.point - other.top.point)
        bottoms = np.linalg.norm(one.bottom.point - other.bottom.point)
        return bool(max(tops, bottoms) < most)

    def _end(self, side: float, inside: float, outside: float, last: Fold) -> tuple[float, Fold]:
        """The last cut that still shows the opening, between one that does and one that does
        not."""
        for _ in range(HALVINGS):
            middle = 0.5 * (inside + outside)
            onto = [
                found
                for found in self.at(side * middle)
                if self._joined(last, found, abs(middle - inside))
            ]
            if onto:
                inside, last = middle, onto[0]
            else:
                outside = middle
        return float(inside), last
