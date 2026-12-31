"""Lines: a row of edges of the base and the curve of the target it has to lie on.

A line goes through point pairs. On the base it is the shortest way along the edges from one point
to the next. On the target it is a smooth curve through their landings, set onto the surface; the
vertices between two points stand on it in the same proportions as on the base.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from scipy.interpolate import CubicSpline
from scipy.sparse.csgraph import dijkstra

from bmaya_bridge.wrapping.mesh import Index, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

SAMPLES = 64
"""Places at which the curve is measured between two of its points."""
ON_BORDER = 0.5
"""An edge of an open border counts as so much shorter: a line drawn at a lid or a hem is meant to
follow it, not to cut its corners."""


@dataclass(frozen=True)
class Line:
    """`stops` are the base vertices of its points in order, the same one first and last when it
    is closed; `marks` says which of the marks of the wrap they are."""

    name: str
    stops: tuple[int, ...]
    marks: tuple[int, ...] = ()

    def spans(self, net: Net) -> list[Index]:
        """The vertices from every stop to the next one, both included, along the edges."""
        first, second = net.sides.T
        long = np.linalg.norm(net.points[first] - net.points[second], axis=1)
        border = Surface(net.mesh).open_vertices
        long[border[first] & border[second]] *= ON_BORDER
        half = sp.coo_matrix((np.maximum(long, 1e-12), (first, second)), (len(net.points),) * 2)
        _, before = dijkstra(half.tocsr(), False, self.stops[:-1], return_predecessors=True)

        out = []
        for came, start, end in zip(before, self.stops, self.stops[1:]):  # noqa: B905
            way = [end]
            while way[-1] != start:
                if came[way[-1]] < 0:
                    raise self._wrong(f"no edges lead from vertex {start} to vertex {end}")
                way.append(int(came[way[-1]]))
            out.append(np.array(way[::-1], dtype=np.int64))

        closed = self.stops[0] == self.stops[-1]
        passed = np.concatenate([*(span[:-1] for span in out), [] if closed else self.stops[-1:]])
        seen, times = np.unique(passed, return_counts=True)
        if (times > 1).any():
            twice = int(seen[times.argmax()])
            raise self._wrong(f"it passes vertex {twice} twice; name its points in order along it")
        return out

    def around_corners(self, net: Net) -> int:
        """At how many vertices between its points the row goes round a corner of a polygon and not
        straight on: where BASE has no loop of edges from one point to the next, the shortest way
        is a zigzag."""
        inside = [np.stack([span[:-2], span[2:]], axis=1) for span in self.spans(net)]
        polygon = np.repeat(np.arange(len(net.counts)), net.counts)
        shape = (len(net.points), len(net.counts))
        around = sp.csr_matrix((np.ones(len(polygon)), (net.indices, polygon)), shape)
        first, second = np.concatenate(inside).T
        return int((around[first].multiply(around[second]).sum(axis=1) > 0).sum())

    def places(
        self, net: Net, spans: list[Index], landings: Points, surface: Surface
    ) -> list[Points]:
        """Where the vertices of every span land. `landings` has the place of every stop."""
        chords = np.linalg.norm(np.diff(landings, axis=0), axis=1)
        if (chords <= 0).any():
            raise self._wrong("two of its points in a row land on one place")
        knots = np.concatenate([[0.0], np.cumsum(chords)])
        closed = self.stops[0] == self.stops[-1]
        curve = CubicSpline(knots, landings, bc_type="periodic" if closed else "natural")
        out = []
        for k, span in enumerate(spans):
            at = surface.closest(curve(np.linspace(knots[k], knots[k + 1], SAMPLES + 1))).points
            share, gone = _gone(net.points[span]), _gone(at)
            between = [np.interp(share, gone, at[:, axis]) for axis in range(3)]
            spots = surface.closest(np.stack(between, axis=1)).points
            spots[0], spots[-1] = landings[k], landings[k + 1]
            out.append(spots)
        return out

    def between(self, net: Net, targets: Points, surface: Surface) -> tuple[Index, Points]:
        """The vertices between its points and where they land; `targets` are those of the marks."""
        spans = self.spans(net)
        spots = self.places(net, spans, targets[list(self.marks)], surface)
        vertices = np.concatenate([span[1:-1] for span in spans])
        return vertices, np.concatenate([spot[1:-1] for spot in spots])

    def _wrong(self, what: str) -> ValueError:
        return ValueError(f"Line '{self.name}': {what}.")


def _gone(points: Points) -> Points:
    """How far along the way through `points` each of them lies, from 0 to 1."""
    gone = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
    return np.asarray(gone / max(float(gone[-1]), 1e-30))
