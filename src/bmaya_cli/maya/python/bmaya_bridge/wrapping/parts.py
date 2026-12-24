"""Which vertices of the base may move, and the pieces of skin they form."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra

from bmaya_bridge.wrapping.cutting import border_loops, euler, split_fans
from bmaya_bridge.wrapping.mesh import Faces, Index, Mesh, Points, adjacency, face_areas

MARGIN = 0.35
"""How far around a changed patch the skin may slide, as a share of the patch's radius."""
SMALLEST = 12
"""A changed patch with fewer vertices is no part of its own."""


class ChartError(Exception):
    """The part cannot be laid this way; `advice` says what to change."""

    def __init__(self, reason: str, advice: str) -> None:
        super().__init__(reason)
        self.advice = advice


@dataclass(frozen=True)
class Part:
    """One connected piece of the base that is laid again, over its own vertex numbers."""

    source: Index
    """The base vertex behind each of the part's vertices."""
    mesh: Mesh
    normals: Points
    loop: Index
    """Its border, the part on the left. These vertices stay where they are."""
    still: Index
    """Single vertices inside the border that stay too."""


def moving(
    base: Mesh,
    changed: NDArray[np.bool_],
    allowed: NDArray[np.bool_],
    mirror: Index | None = None,
) -> NDArray[np.bool_]:
    """The changed patches with some skin around them and the still islands inside them.

    `allowed` are the vertices that may move at all; patches of a few vertices are left out.
    With `mirror`, each vertex's twin, both twins move or none.
    """
    links = adjacency(base)
    lengths = adjacency(base, weighted=True)
    corner_areas = np.repeat(face_areas(base) / 3, 3)
    area = np.bincount(base.triangles.ravel(), corner_areas, len(base.points))

    out = np.zeros(len(base.points), dtype=bool)
    for patch in _patches(links, changed & allowed):
        if len(patch) < SMALLEST:
            continue
        reach = MARGIN * float(np.sqrt(area[patch].sum() / np.pi))
        away = dijkstra(lengths, directed=False, indices=patch, min_only=True, limit=reach)
        out |= np.isfinite(away)
    out &= allowed

    _, shell = connected_components(links, directed=False)
    still = _patches(links, ~out)
    largest: dict[int, int] = {}
    for patch in still:
        whole = int(shell[patch[0]])
        largest[whole] = max(largest.get(whole, 0), len(patch))
    for patch in still:
        around = links[patch].indices
        island = len(patch) < largest[int(shell[patch[0]])] and out[around].any()
        if island and allowed[patch].all():
            out[patch] = True
    return _with_enclosed(base.triangles, out, allowed, mirror)


def _with_enclosed(
    triangles: Faces,
    movable: NDArray[np.bool_],
    allowed: NDArray[np.bool_],
    mirror: Index | None,
) -> NDArray[np.bool_]:
    """The movable vertices, their twins, and those among them with no still triangle: these
    are not on the edge of the part, so nothing but the part could hold them."""
    out = movable
    while True:
        if mirror is not None:
            out = out | out[mirror]
        still = triangles[~out[triangles].any(axis=1)]
        beside = np.zeros(len(out), dtype=bool)
        beside[triangles[out[triangles].any(axis=1)]] = True
        beside[still] = False
        more = beside & allowed & ~out
        if not more.any():
            return out
        out = out | more


def _patches(links: sp.csr_matrix, chosen: NDArray[np.bool_]) -> list[Index]:
    """The connected groups among the chosen vertices."""
    ids = np.flatnonzero(chosen)
    if not len(ids):
        return []
    count, label = connected_components(links[ids][:, ids], directed=False)
    order = np.argsort(label, kind="stable")
    ends = np.cumsum(np.bincount(label, minlength=count))[:-1]
    return np.split(ids[order], ends)


def parts_of(base: Mesh, normals: Points, movable: NDArray[np.bool_]) -> list[Part]:
    """The connected pieces around the movable vertices, each a disc with a still border."""
    touched = base.triangles[movable[base.triangles].any(axis=1)]
    if not len(touched):
        return []
    local, source = split_fans(touched)
    links = np.concatenate([local[:, [0, 1]], local[:, [1, 2]]])
    graph = sp.coo_matrix(
        (np.ones(len(links)), (links[:, 0], links[:, 1])), shape=(len(source), len(source))
    )
    count, label = connected_components(graph, directed=False)
    parts = []
    for one in range(count):
        used, triangles = np.unique(local[label[local[:, 0]] == one], return_inverse=True)
        mesh = Mesh(base.points[source[used]], triangles.reshape(-1, 3).astype(np.int64))
        moves = movable[source[used]]
        loop = _only_loop(mesh.triangles, moves)
        still = np.setdiff1d(np.flatnonzero(~moves), loop)
        parts.append(Part(source[used], mesh, normals[source[used]], loop, still))
    return parts


def _only_loop(triangles: Faces, movable: NDArray[np.bool_]) -> Index:
    loops = border_loops(triangles)
    if not loops:
        raise ChartError(
            "a whole closed piece of the base may move, so nothing holds its edge",
            "Name only the part that grows in --region.",
        )
    if any(movable[loop].any() for loop in loops):
        raise ChartError(
            "the part reaches an open edge of the base",
            "Leave the vertices along that edge out of --region.",
        )
    if len(loops) > 1:
        raise ChartError(
            f"the part has {len(loops)} edges instead of one: it runs around a limb or has a "
            "held area inside",
            "Name a part with one outline in --region, and hold no area inside it.",
        )
    if euler(triangles) != 1:
        raise ChartError(
            "the part of the base is no simple patch of skin, it has a tunnel",
            "Name a part without tunnels in --region.",
        )
    return loops[0]
