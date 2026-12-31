"""What the target asks of the base, both ways, and which of it to believe.

From the base: every pulled vertex to the closest place of the target. From the target: samples
of it to the closest place of the base, which is what makes the base grow into a volume that sticks
out of its reach. Every pull is a wish to lie on a plane, so a vertex may slide along the target and
the shape of the net alone decides where on it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.borders import Borders, Led
from bmaya_bridge.wrapping.facing import Facing
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    components,
    face_areas,
    sample_surface,
    vertex_normals,
)
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

Mask = NDArray[np.bool_]
Values = NDArray[np.float64]

SIDEWAYS = 0.05
"""Share of a pull that also works along the target. At 1 every vertex is pinned to its closest
point and the net crumples; at 0 nothing holds it from drifting."""
REACH_FIRST = 0.15
REACH_LAST = 0.02
"""How far a vertex looks for the target, in base diagonals, at the first level and at least."""
OUTLIER = 3.0
"""Vertices farther than this many median distances are not believed, unless within the reach."""
REACH_BACK = 4.0
"""A sample may pull from so many times farther: a vertex has its neighbours to go by, a volume
the base does not reach has nothing else."""
RIM_EDGES = 2.0
"""Past an open border of the target its pull fades over this many edges of the base."""
COVERED = 0.5
"""A sample nearer to the base than this share of an edge does not pull, at twice that it does in
full. A flat polygon cannot lie closer on a round target, it can only be pushed sideways."""
FARTHER = 1.5
"""A sample does not pull a place of the base that finds the target so many times nearer."""
IN_LINE = 0.5
"""And on the same line, as the cosine between the way to the sample and the facing of the nearer
place: the far wall of a cuff seen from inside, the cloth under a flap. A sample off that line is
where the base has to grow along itself."""
SAMPLES_PER_VERTEX = 2.0
SAMPLES_LEAST = 500
"""With 2000 thirty locks of a hundred vertices each took 75 s, and 20 s with this."""
SAMPLES_MOST = 40000


@dataclass(frozen=True)
class Wishes:
    """Rows of the solve and where they want to be: `rows` @ x at `to`, pulled with the share
    `along` in the direction of `axes` and with the share `across` in the other two. A plane is
    its normal pulled in full, a line is its direction hardly pulled at all."""

    rows: sp.csr_matrix
    to: Points
    axes: Points
    along: Values
    across: Values

    def goal(self, x: Points) -> Points:
        """Where the rows want to be, seen from where they are."""
        at = self.rows @ x
        off = at - self.to
        along = np.einsum("ij,ij->i", off, self.axes)[:, None] * self.axes
        return np.asarray(at - self.along[:, None] * along - self.across[:, None] * (off - along))


class Pulls:
    """The target around `net`. `still` is the part of the base that is not solved, `free` the
    vertices the skin of the target beside them says nothing about."""

    def __init__(
        self,
        net: Net,
        target: Surface,
        pulled: Mask,
        movable: Mask,
        still: Surface | None = None,
        borders: Borders | None = None,
        free: Mask | None = None,
    ) -> None:
        self._net = net
        self._target = target
        self.pulled = pulled
        self._movable = movable
        self._over = Surface(net.mesh)
        self._beside_free = _touching(net, free)
        self._borders = borders or Borders([], target)
        self._facing: Facing | None = None
        self._reach = 0.0

        middles = target.corner_a + (target.edge_ab + target.edge_ac) / 3.0
        limit = REACH_BACK * REACH_FIRST
        away, _ = cKDTree(net.points[pulled]).query(middles, distance_upper_bound=limit)
        close = np.flatnonzero(np.isfinite(away))
        near = Mesh(target.mesh.points, target.mesh.triangles[close])
        asked = face_areas(near).sum()
        self.area = float(face_areas(net.mesh)[movable[net.mesh.triangles].any(axis=1)].sum())
        wanted = SAMPLES_PER_VERTEX * pulled.sum() * asked / max(self.area, 1e-30)
        count = int(np.clip(wanted, SAMPLES_LEAST, SAMPLES_MOST))
        self._samples, self._normals, owner = sample_surface(near, count)
        self._shell = components(target.mesh)[target.mesh.triangles[:, 0]]
        self._shells = self._shell[close[owner]]
        self._many_shells = bool(self._shell.min() != self._shell.max())
        self.sample_share = float(asked / count / max(self.area, 1e-30))
        self._others = np.full(count, np.inf)
        if still is not None:
            # a sample nearer to the part of the base that stays belongs to that part
            self._others = still.closest(self._samples).distances
            mine = self._others > 1e-4
            self._samples, self._normals = self._samples[mine], self._normals[mine]
            self._others, self._shells = self._others[mine], self._shells[mine]

    def find(self, x: Points, reach: float) -> tuple[Values, Wishes, Wishes]:
        """How surely each vertex is pulled (0-1), its wish, and the wishes of the samples."""
        if self._facing is None or reach != self._reach:
            self._facing, self._reach = Facing(self._target, reach), reach
        led = self._borders.find(x)
        sure, front, cut = self._from_base(x, reach, led)
        return sure, front, self._from_target(x, reach, cut, led)

    def _from_base(self, x: Points, reach: float, led: Led) -> tuple[Values, Wishes, float]:
        n = len(x)
        hits = self._facing.closest(x, vertex_normals(self._net.mesh.moved(x)))
        believed = np.isfinite(hits.distances) & self.pulled
        cut = reach
        if believed.any():
            cut = max(reach, OUTLIER * float(np.median(hits.distances[believed])))
        believed &= hits.distances <= cut

        # past a rim of the target only its plane is known, and a few edges out not even that
        normals = self._target.normals[hits.triangles]
        rim = self._target.on_open_border(hits) & believed
        off = x - hits.points
        aside = off - np.einsum("ij,ij->i", off, normals)[:, None] * normals
        edges_out = np.linalg.norm(aside[rim], axis=1) / (RIM_EDGES * self._net.shortest[rim])
        sure = believed.astype(np.float64)
        sure[rim] = np.exp(-(edges_out**2))
        along, across = np.ones(n), np.where(rim, 0.0, SIDEWAYS)

        to, axes = hits.points.copy(), normals.copy()
        beside = np.flatnonzero(rim)
        corners = self._target.mesh.triangles[hits.triangles[beside]]
        for lead in (self._borders.past(x, beside, corners), led):
            sure[lead.vertices] = 1.0
            to[lead.vertices], axes[lead.vertices] = lead.places, lead.along
            along[lead.vertices], across[lead.vertices] = SIDEWAYS, 1.0
        return sure, Wishes(sp.identity(n, format="csr"), to, axes, along, across), cut

    def _from_target(self, x: Points, reach: float, cut: float, led: Led) -> Wishes:
        over = self._over.moved(x)
        hits = Facing(over, reach).closest(self._samples, self._normals, REACH_BACK * cut)
        corners = over.mesh.triangles[hits.triangles]
        use = self._movable[corners].any(axis=1) & self.pulled[corners].all(axis=1)
        use &= hits.distances <= np.minimum(REACH_BACK * cut, self._others)
        # a sample the base already covers does not pull, whatever layer it is of
        covered = COVERED * self._net.shortest[corners].mean(axis=1)
        use &= hits.distances > covered
        use[use] = self._own_layer(
            hits.points[use], np.flatnonzero(use), over.normals[hits.triangles[use]]
        )
        # past a border the base grows only where the target ends too
        ends = np.zeros(len(x), dtype=bool)
        ends[led.vertices] = True
        use &= ~over.on_open_border(hits) | ends[corners].any(axis=1)
        # nor into what is left free: a finger beside a gap of the target would lean into it
        use &= ~self._beside_free[corners].any(axis=1)

        corners, distances = corners[use], hits.distances[use]
        weights = barycentric(hits.points[use], x[corners])
        share = np.sqrt(np.clip(distances / covered[use] - 1.0, 0.0, 1.0))
        row = np.repeat(np.arange(len(corners)), 3)
        entries = ((weights * share[:, None]).ravel(), (row, corners.ravel()))
        rows = sp.csr_matrix(entries, (len(corners), len(x)))
        to = self._samples[use] * share[:, None]
        # straight at the sample: in a crease its own plane would only slide the net past it
        toward = (self._samples[use] - hits.points[use]) / np.maximum(distances, 1e-12)[:, None]
        one = np.ones(len(corners))
        return Wishes(rows, to, toward, one, SIDEWAYS * one)

    def _own_layer(self, places: Points, samples: Index, normals: Points) -> Mask:
        """Whether each of `samples` is of the layer its place on the base, which looks along
        `normals`, would choose itself.

        It is not when that place finds the target much nearer on the same line and the sample
        lies behind it, or belongs to another shell. A sample before the place on the same shell is
        a volume that hangs over the skin it grew from.
        """
        way = self._samples[samples] - places
        behind = np.einsum("ij,ij->i", way, normals) < 0
        asked = np.flatnonzero(behind | self._many_shells)
        nearest = self._facing.closest(places[asked], normals[asked])
        way, behind = way[asked], behind[asked]
        far = np.linalg.norm(way, axis=1)
        across = self._target.normals[nearest.triangles]
        in_line = np.abs(np.einsum("ij,ij->i", way, across)) > IN_LINE * far
        apart = self._shell[nearest.triangles] != self._shells[samples[asked]]
        other = in_line & (far > FARTHER * nearest.distances) & (behind | apart)
        own = np.ones(len(samples), dtype=bool)
        own[asked[other]] = False
        return own


def _touching(net: Net, free: Mask | None) -> Mask:
    """The vertices with a side that ends in a `free` one."""
    out = np.zeros(len(net.points), dtype=bool)
    if free is not None:
        out[net.sides[free[net.sides].any(axis=1)]] = True
    return out


def barycentric(points: Points, corners: Points) -> Points:
    """Weights (n, 3) of the triangle corners (n, 3, 3) that give the points on them."""
    first = corners[:, 1] - corners[:, 0]
    second = corners[:, 2] - corners[:, 0]
    off = points - corners[:, 0]
    aa = np.einsum("ij,ij->i", first, first)
    ab = np.einsum("ij,ij->i", first, second)
    bb = np.einsum("ij,ij->i", second, second)
    a = np.einsum("ij,ij->i", off, first)
    b = np.einsum("ij,ij->i", off, second)
    area = aa * bb - ab * ab
    area = np.where(area < 1e-30, 1.0, area)
    v = (bb * a - ab * b) / area
    w = (aa * b - ab * a) / area
    out = np.clip(np.stack([1.0 - v - w, v, w], axis=1), 0.0, 1.0)
    return np.asarray(out / out.sum(axis=1, keepdims=True))
