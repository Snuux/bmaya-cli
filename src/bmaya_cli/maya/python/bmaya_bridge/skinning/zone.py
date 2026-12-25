"""Parts of a skin picked by distance: along the surface, across the body, to the bones."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from bmaya_bridge.bendcheck import off_line
from bmaya_bridge.skinning.fill import SAME_POINT
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, weld

Values = NDArray[np.float64]
Mask = NDArray[np.bool_]

TWIN_REACH = 0.02
"""How far the other side's vertex may stand from a mirror image, as a share of the mesh's size."""
PAST_THE_LAST = 0.5


def grown(mesh: Mesh, zone: Mask, reach: float) -> Mask:
    """The zone and what lies within `reach` of it along the surface."""
    welded, spot = weld(mesh, SAME_POINT * mesh.diagonal)
    ways = adjacency(welded, weighted=True)
    gaps = dijkstra(ways, indices=np.unique(spot[zone]), min_only=True, limit=reach)
    return np.isfinite(gaps)[spot]


def across(mesh: Mesh, zone: Mask, axis: int, at: float) -> Mask:
    """The vertices whose mirror image is nearest to a vertex of the zone."""
    images = mesh.points.copy()
    images[:, axis] = 2.0 * at - images[:, axis]
    gaps, twins = cKDTree(mesh.points).query(images)
    return zone[twins] & (gaps < TWIN_REACH * mesh.diagonal)


def touching(zone: Mask, other: Mask, a: Index, b: Index) -> bool:
    meeting = (zone[a] & other[b]) | (other[a] & zone[b])
    return bool((zone & other).any() or meeting.any())


def bone_gaps(points: Points, at: Points, parents: list[int], bones: list[int]) -> Values:
    """How far every point is from each bone: from its joint to the joints under it, and past
    the last joint of a limb half as far again."""
    out = np.empty((len(points), len(bones)))
    for column, bone in enumerate(bones):
        ends = [at[index] for index, parent in enumerate(parents) if parent == bone]
        if not ends:
            before = at[parents[bone]] if parents[bone] >= 0 else at[bone]
            ends = [at[bone] + PAST_THE_LAST * (at[bone] - before)]
        gaps = [np.linalg.norm(off_line(points, at[bone], end)[0], axis=1) for end in ends]
        out[:, column] = np.min(gaps, axis=0)
    return out
