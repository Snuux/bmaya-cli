"""Which faces of a wrapped mesh are inside out, and small folds laid flat again."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components

from bmaya_bridge.wrapping.cells import Cells
from bmaya_bridge.wrapping.evenness import neighbours
from bmaya_bridge.wrapping.mesh import Mesh, Points, adjacency, face_areas, face_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

ON_TARGET = 0.3
"""A face lies on the target when its middle is this close, as a share of its own edges."""
FACING_CANDIDATES = 64
BENT = 0.5
"""Two faces meet as they did while the cosine between them changed by less than this."""
SLIVER = 0.03
"""A face lower than this share of its longest side has no side to see. The triangles of a polygon
with a corner in the middle of a side are such, and any bend turns them over."""


def inside_out(
    base: Mesh, wrapped: Mesh, surface: Surface, pulled: NDArray[np.bool_]
) -> NDArray[np.bool_]:
    """The faces that are inside out.

    A face lying on the target faces the way the target does there: the side of a big bulge
    rightly looks elsewhere than the flat skin it grew from. Every other face is compared with
    its own direction on the base: the edge of a lid turns into the eye socket beside the target.
    So does one that came to lie close to it, and nothing about it changed: it looks where it
    looked and meets the faces next to it as it did.
    """
    rest, after = face_normals(base), face_normals(wrapped)
    out = np.asarray(np.einsum("ij,ij->i", rest, after) < 0)
    first, second = neighbours(np.full(len(rest), 3), base.triangles.ravel()).T
    met = np.einsum("ij,ij->i", rest[first], rest[second])
    meet = np.einsum("ij,ij->i", after[first], after[second])
    bent = np.abs(meet - met) > BENT
    changed = out.copy()
    changed[first[bent]] = changed[second[bent]] = True

    corners = wrapped.points[wrapped.triangles]
    middles = corners.mean(axis=1)
    sides = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2)
    size, longest = sides.mean(axis=1), sides.max(axis=1)
    near = ON_TARGET * size
    ask = np.flatnonzero(pulled[base.triangles].all(axis=1) & (size > 0))
    away = surface.closest(middles[ask]).distances
    ask, away = ask[away <= near[ask]], away[away <= near[ask]]
    same = surface.closest(middles[ask], FACING_CANDIDATES, facing=after[ask]).distances
    out[ask] = changed[ask] & (same > np.maximum(2 * away, near[ask]))
    return out & (2.0 * face_areas(wrapped) > SLIVER * longest**2)


UNFOLD_RINGS = 3
"""A fold is let go with so many rings of vertices around it at most, one more at each try."""
UNFOLD_STEPS = 12
UNFOLD_OFF = 0.005
"""A fold laid flat may leave the target by this much, in base diagonals: half of what shows as a
dent."""


def unfold(
    net: Net,
    cells: Cells,
    x: Points,
    target: Surface,
    aside: Points,
    pulled: NDArray[np.bool_],
    held: NDArray[np.bool_],
) -> Points:
    """`x` with its small folds laid flat: their vertices let go of the target and take the shape
    the skin had there on the base. A fold that does not open this way stays as it was. All in
    units of the base's diagonal, `net` may be a piece of it."""
    triangles, joined = net.mesh.triangles, adjacency(net.mesh)
    matrix = cells.matrix.tocsr()

    def folded(places: Points) -> NDArray[np.bool_]:
        return inside_out(net.mesh, net.mesh.moved(places), target, pulled)

    wrong = folded(x)
    for rings in range(UNFOLD_RINGS + 1):
        loose = np.zeros(len(x), dtype=bool)
        loose[triangles[wrong]] = True
        for _ in range(rings):
            loose |= joined @ loose > 0
        free = np.flatnonzero(loose & ~held)
        if not len(free):
            break

        part = matrix[free][:, free] + 1e-10 * sp.identity(len(free))
        factor = spla.splu(sp.csc_matrix(part))
        flat = x.copy()
        for _ in range(UNFOLD_STEPS):
            gap = cells.pull(cells.maps(flat)) - matrix @ flat
            flat[free] += factor.solve(gap[free])

        count, spot = connected_components(joined[free][:, free], directed=False)
        spot_of = np.full(len(x), -1)
        spot_of[free] = spot
        off = np.zeros(count)
        np.maximum.at(off, spot, target.closest((flat - aside)[free]).distances)
        fewer = _per_spot(folded(flat), triangles, spot_of) < _per_spot(wrong, triangles, spot_of)
        take = free[(fewer & (off < UNFOLD_OFF))[spot]]
        x = x.copy()
        x[take] = flat[take]
        wrong = folded(x)
    return x


def _per_spot(
    faces: NDArray[np.bool_], triangles: NDArray[np.int64], spot_of: NDArray[np.int64]
) -> NDArray[np.int64]:
    """How many of the marked `faces` touch each spot."""
    spots = spot_of[triangles[faces]].max(axis=1)
    return np.bincount(spots[spots >= 0], minlength=spot_of.max() + 1)
