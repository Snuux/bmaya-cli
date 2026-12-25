"""The profile of a head, the line its plane of symmetry cuts out of it, and the nose on it.

A nose is the one place of a profile that stands out of the face both along the profile and
across it, and has a ridge running away from it on one side: the bridge. That side is up. The
way from the tip over the skull to the farthest place gives the size of the head.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bmaya_bridge.wrapping.halves import Chain, Plane, section
from bmaya_bridge.wrapping.mesh import Index, Points
from bmaya_bridge.wrapping.surface import Surface

COUNT = 3000
"""A profile is measured at so many places; the bridge of the nose of a whole body gets 20."""
ROUGH = (0.005, 0.01, 0.02, 0.04)
"""Candidates for the tip stand out at one of these shares of the profile's length: a nose of
2 cm is 0.02 of the profile of a head with its neck and 0.005 of that of a body."""
EVERY = 4
"""The candidates are looked for at every so many places."""
STANDS = 0.15
"""A candidate stands out by this share of the length it is measured over."""
MOST = 8
"""So many candidates are weighed: nose, lips, chin and the corners a cut leaves."""
FALLEN = 0.8
"""The skull ends where the way along the profile has come back to this share of its farthest
distance from the tip: the nape, a fifth nearer than the back of the head."""
NOSE = 0.1
"""The nose is measured over this share of the head's length: 2 cm of 21."""
BRIDGE = (0.4, 0.8, 1.2, 1.6)
"""The ridge is looked for at these multiples of that length up from the tip: from the middle of
the tip to the root. Seen from the lip the first of them lies in the groove under the nose."""
RIDGE = 0.5
"""A ridge falls away on both sides within half of that length."""
FACE = 0.25
AHEAD = 0.03
"""Nothing of the profile within the first share of the head's length stands in front of the tip
of the nose, seen the way the tip looks; a lip has the nose there. What stands ahead by the
second share, 6 mm, takes the whole score away."""
STEPS = 16


@dataclass(frozen=True)
class Tip:
    """A candidate for the tip of the nose, with the way up from it."""

    chain: int
    at: int
    upward: int
    """1 or -1: the direction along the chain in which the bridge runs."""
    unit: float
    """The length of the head: how far the back of the skull lies from the tip."""
    score: float
    """How much of a nose it is: 0.3 and more on the heads of the stand, under 0.15 for a chin."""


class Profile:
    """The lines a plane cuts out of a surface, resampled evenly."""

    def __init__(self, surface: Surface, plane: Plane) -> None:
        self.surface = surface
        self.plane = plane
        cut = section(surface.mesh, plane)
        lengths = [_length(chain) for chain in cut]
        self.total = float(sum(lengths))
        self.step = self.total / COUNT
        self.chains = [
            _resampled(chain, self.step)
            for chain, length in zip(cut, lengths)  # noqa: B905
            if length > 8 * self.step
        ]

    def out(self, points: Points) -> Points:
        """The way out of the surface at these points of the profile, within the plane."""
        hits = self.surface.closest(points, candidates=6)
        normals = self.surface.normals[hits.triangles]
        normals = normals - (normals @ self.plane.normal)[:, None] * self.plane.normal
        return _unit(normals)

    def drop(self, points: Points, out: Points, aside: float) -> Points:
        """How far the surface lies below each point, seen along `out`, at `aside` to either side
        of the plane: the lesser of the two. Nothing where the surface rises instead."""
        drops = []
        for sign in (1.0, -1.0):
            beside = points + sign * aside * self.plane.normal
            near = self.surface.closest(beside, candidates=6)
            above = _dot(beside - near.points, self.surface.normals[near.triangles]) > 0
            found, hit, _ = self.surface.along(beside, -out, 2.0 * aside, STEPS, both_ways=False)
            deep = np.where(found, _dot(points - hit, out), 2.0 * aside)
            drops.append(np.where(above, deep, 0.0))
        return np.minimum(*drops)

    def ahead(self, chain: int, at: Index, by: int) -> tuple[Points, Points]:
        """The points `by` places further along the chain, and whether the chain reaches there."""
        points, closed = self.chains[chain].points, self.chains[chain].closed
        there = at + by
        if closed:
            return points[there % len(points)], np.ones(len(at), dtype=bool)
        inside = (there >= 0) & (there < len(points))
        return points[np.clip(there, 0, len(points) - 1)], inside

    def stands_out(self, chain: int, at: Index, over: float) -> tuple[Points, Points]:
        """How far each place stands out of the surface `over` away from it, along the profile
        and across it, the lesser of the two, as a share of `over`; and the way it stands out."""
        reach = max(int(round(over / self.step)), 1)
        here, _ = self.ahead(chain, at, 0)
        before, has_before = self.ahead(chain, at, -reach)
        after, has_after = self.ahead(chain, at, reach)
        out = np.cross(_unit(after - before), self.plane.normal)
        out[_dot(out, self.out(here)) < 0] *= -1.0
        along = _dot(here - before, out)
        stands = np.minimum(along, self.drop(here, out, over)) / over
        return np.where(has_before & has_after, stands, 0.0), out

    def candidates(self) -> list[tuple[int, int]]:
        """The places that stand out most, as (chain, place), the best first."""
        found = []
        for which, chain in enumerate(self.chains):
            at = np.arange(0, len(chain.points), EVERY)
            stands = np.zeros(len(at))
            for share in ROUGH:
                stands = np.maximum(stands, self.stands_out(which, at, share * self.total)[0])
            taken = np.zeros(len(at), dtype=bool)
            apart = ROUGH[-2] * self.total / (EVERY * self.step)
            for k in np.argsort(-stands):
                if stands[k] < STANDS:
                    break
                if taken[k]:
                    continue
                away = np.abs(np.arange(len(at)) - k)
                if chain.closed:
                    away = np.minimum(away, len(at) - away)
                taken |= away <= apart
                found.append((float(stands[k]), which, int(at[k])))
        return [(which, at) for _, which, at in sorted(found, reverse=True)[:MOST]]

    def way(self, chain: int, at: int, direction: int) -> Index:
        """The places from `at` on in one direction, to the end of the chain or once around."""
        count = len(self.chains[chain].points)
        if self.chains[chain].closed:
            return np.asarray((at + direction * np.arange(count)) % count)
        return np.arange(at, count) if direction > 0 else np.arange(at, -1, -1)

    def skull(self, chain: int, at: int, direction: int) -> float | None:
        """How far from `at` the farthest place of the first bulge in this direction lies."""
        points = self.chains[chain].points
        far = np.linalg.norm(points[self.way(chain, at, direction)] - points[at], axis=1)
        most = np.maximum.accumulate(far)
        back = np.flatnonzero(far < FALLEN * most)
        return float(most[back[0]]) if len(back) else None

    def weigh(self, chain: int, at: int, direction: int, unit: float) -> Tip:
        """The place within a nose's length of `at` that is most of a tip, as a nose whose bridge
        runs in `direction` on a head of the length `unit`."""
        over = NOSE * unit
        reach = int(round(over / self.step))
        count = len(self.chains[chain].points)
        around = np.arange(at - reach, at + reach + 1)
        if self.chains[chain].closed:
            around %= count
        else:
            around = around[(around >= 0) & (around < count)]
        stands, _ = self.stands_out(chain, around, over)
        best = int(np.argmax(stands))
        twice, out = self.stands_out(chain, around[best : best + 1], 2.0 * over)
        here = self.chains[chain].points[around[best]]
        rest = np.concatenate([each.points for each in self.chains]) - here
        face = rest[np.linalg.norm(rest, axis=1) < FACE * unit]
        ahead = float((face @ out[0]).max()) / (AHEAD * unit)
        tip = float(
            np.sqrt(max(stands[best], 0.0) * max(twice[0], 0.0)) * np.clip(1.0 - ahead, 0.0, 1.0)
        )

        way = self.way(chain, int(around[best]), direction)
        steps = np.round(np.array(BRIDGE) * over / self.step).astype(np.int64)
        if steps[-1] >= len(way):
            return Tip(chain, int(around[best]), direction, unit, 0.0)
        bridge = self.chains[chain].points[way[steps]]
        aside = RIDGE * over
        ridge = float(np.clip(self.drop(bridge, self.out(bridge), aside) / aside, 0.0, 1.0).min())
        return Tip(chain, int(around[best]), direction, unit, tip * ridge)

    def tips(self) -> list[Tip]:
        """Every candidate as a nose, both ways up, the most nose-like first."""
        found = []
        for chain, at in self.candidates():
            for direction in (1, -1):
                unit = self.skull(chain, at, direction)
                if unit is not None:
                    found.append(self.weigh(chain, at, direction, unit))
        return sorted(found, key=lambda tip: -tip.score)

    def point(self, tip: Tip) -> Points:
        return np.asarray(self.chains[tip.chain].points[tip.at])


def _length(chain: Chain) -> float:
    points = np.concatenate([chain.points, chain.points[:1]]) if chain.closed else chain.points
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())


def _resampled(chain: Chain, step: float) -> Chain:
    points = np.concatenate([chain.points, chain.points[:1]]) if chain.closed else chain.points
    gone = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
    count = max(int(gone[-1] / step), 2)
    at = np.linspace(0.0, gone[-1], count + 1)
    if chain.closed:
        at = at[:-1]
    even = np.stack([np.interp(at, gone, points[:, axis]) for axis in range(3)], axis=1)
    nearest = np.clip(np.searchsorted(gone, at), 0, len(chain.points) - 1)
    return Chain(even, chain.closed, chain.edges[nearest])


def _unit(vectors: Points) -> Points:
    return np.asarray(vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-30))


def _dot(one: Points, other: Points) -> Points:
    return np.asarray(np.einsum("ij,ij->i", one, other))
