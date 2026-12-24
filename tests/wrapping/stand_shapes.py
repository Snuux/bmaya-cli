"""Jobs for the wrap built by code, each with the right place of every base vertex.

A target is the same shape as the base, meshed finer and split the other way, and bent by a
known map; the same map on the base vertices is the answer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from bmaya_bridge.wrapping.mesh import Mesh, Points

from wrapping.stand_score import Case

Quads = list[list[int]]


def split(points: Points, quads: Quads, seed: int = 0) -> Mesh:
    """Triangles with a random diagonal in every quad, in random order."""
    rng = np.random.default_rng(seed)
    q = np.asarray(quads)
    one = rng.random(len(q)) < 0.5
    tris = np.concatenate(
        [
            q[one][:, [0, 1, 2]],
            q[one][:, [0, 2, 3]],
            q[~one][:, [0, 1, 3]],
            q[~one][:, [1, 2, 3]],
        ]
    )
    return Mesh.of(points, tris[rng.permutation(len(tris))])


def _case(
    name: str,
    job: str,
    points: Points,
    quads: Quads,
    target: Mesh,
    answer: Points,
    **options: object,
) -> Case:
    q = np.asarray(quads)
    counts = np.full(len(q), 4)
    return Case(name, job, points, counts, q.ravel(), target, answer, **options)  # type: ignore[arg-type]


def tube(across: int, up: int, close: bool = True, shift: float = 0.0) -> tuple[Points, Quads]:
    """A grid of quads on the unit cylinder, open at both ends: x and z on the circle, y in 0..1.

    x = 0 is a line of vertices and the grid is the same on both sides of it. Without `close` it is
    a sheet that stops at the back. `shift` turns the grid by a share of a cell.
    """
    columns = across if close else across + 1
    turn = 2 * np.pi * (np.arange(columns) - across / 2 + shift) / across
    high, turn = np.meshgrid(np.linspace(0.0, 1.0, up + 1), turn, indexing="ij")
    points = np.stack([np.sin(turn), high, np.cos(turn)], axis=-1).reshape(-1, 3)
    quads = []
    for row in range(up):
        for column in range(across):
            left, right = row * columns + column, row * columns + (column + 1) % columns
            quads.append([left, right, right + columns, left + columns])
    return points, quads


TORSO = np.array([0.17, 0.6, 0.11])
"""Half the width, the height and half the depth, in meters."""


@dataclass(frozen=True)
class Sac:
    """A ball on a neck, hanging from the front of the torso; lengths in meters."""

    x: float
    y: float
    patch: float
    """Radius of the piece of skin the sac is made of."""
    neck: float
    ball: float
    lift: float
    """How far the neck stands off the skin."""
    sag: float
    aside: float = 0.0

    round_off: float = 0.02
    """The crease round the neck is averaged over this much of the curve on either side."""

    def _curve(self, along: Points) -> tuple[Points, Points]:
        """Distance from the axis and height over the skin, by the length from the tip."""
        back = np.pi - np.arcsin(self.neck / self.ball)
        foot = np.hypot(self.patch - self.neck, self.lift)
        angle = np.clip(along / self.ball, -back, back)
        rest = np.clip((along - self.ball * back) / foot, 0.0, 1.0)
        radius = self.ball * np.sin(angle) + rest * (self.patch - self.neck)
        height = self.ball * (np.cos(angle) - np.cos(back)) + (1 - rest) * self.lift
        return radius, height

    def __call__(self, p: Points) -> Points:
        """Equal steps on the skin from the middle of the patch are equal steps along the sac."""
        u, v = p[:, 0] - self.x, p[:, 1] - self.y
        reach = np.hypot(u, v)
        inside = (reach < self.patch) & (p[:, 2] > 0)
        u, v, reach = u[inside], v[inside], np.maximum(reach[inside], 1e-9)

        back = np.pi - np.arcsin(self.neck / self.ball)
        length = self.ball * back + np.hypot(self.patch - self.neck, self.lift)
        along = reach / self.patch * length
        window = np.minimum(self.round_off, length - along)
        near = [self._curve(along + step * window) for step in np.linspace(-1, 1, 15)]
        radius, height = np.mean(near, axis=0)
        share = height / self._curve(np.zeros(1))[1]

        foot = np.where(along > self.ball * back, radius, np.minimum(radius, self.neck))
        skin = TORSO[2] * np.sqrt(1.0 - ((self.x + u / reach * foot) / TORSO[0]) ** 2)
        out = p.copy()
        out[inside, 0] = self.x + u / reach * radius + self.aside * share
        out[inside, 1] = self.y + v / reach * radius - self.sag * share**1.5
        out[inside, 2] = skin * (1 - share) + skin.max() * share + height
        return out


def _on_a_torso(name: str, sac: Sac) -> Case:
    """The sac may change, the rest of the torso is held."""

    def bend(p: Points) -> Points:
        if sac.x == 0:
            return sac(p)
        other = np.array([-1.0, 1.0, 1.0])
        return np.where(p[:, :1] >= 0, sac(p), sac(p * other) * other)

    points, quads = tube(80, 54)
    fine, fine_quads = tube(200, 140, shift=0.3)
    points, fine = points * TORSO, fine * TORSO
    answer = bend(points)
    keep = (answer == points).all(axis=1)
    target = split(bend(fine), fine_quads)
    return _case(name, "volume", points, quads, target, answer, keep=keep, symmetric=True)


def belly() -> Case:
    sac = Sac(x=0.0, y=0.3, patch=0.13, neck=0.1, ball=0.15, lift=0.015, sag=0.07)
    return _on_a_torso("belly", sac)


def bulges() -> Case:
    sac = Sac(x=0.08, y=0.36, patch=0.077, neck=0.06, ball=0.1, lift=0.012, sag=0.06, aside=0.03)
    return _on_a_torso("bulges", sac)


CASES: dict[str, Callable[[], Case]] = {"belly": belly, "bulges": bulges}
