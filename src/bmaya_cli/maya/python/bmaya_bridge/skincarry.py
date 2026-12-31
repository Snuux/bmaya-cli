"""Hand work on a skin taken to a mesh with other vertices, by its place on the surface, and the
skin beside hand work brought to it without a step. No maya import.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.nearest import Surface
from bmaya_bridge.surfacegap import Mesh, longest_edges, point_normals

MOSTLY = 0.5
FACING = 0.2
"""The cosine between a vertex and the surface it takes weights from: fingers that touch, an
upper lip on the lower one."""
REACH = 0.005
"""How far off the old surface a vertex may lie, as a share of its size, however fine it is."""
STEP = 0.1
"""How much of the weight may change hands along one edge beside hand work."""
RINGS = 8
ROUNDS = 100
UNLIKE = 0.002


class Carried(NamedTuple):
    """Per new vertex: the share of hand work at its place, the weights there, those bmaya had
    given there, and what the hand had added. `missed` are the old vertices that no new one
    took anything from."""

    share: np.ndarray
    rows: np.ndarray
    remembered: np.ndarray
    added: np.ndarray
    missed: np.ndarray


def carried(
    old: Mesh, held: np.ndarray, rows: np.ndarray, remembered: np.ndarray, new: Mesh
) -> Carried:
    count, width = len(new.points), rows.shape[1]
    share = np.zeros(count)
    out = Carried(
        share,
        np.zeros((count, width)),
        np.zeros((count, width)),
        np.zeros((count, width)),
        held.copy(),
    )
    asked = near_box(old.points[held], new.points, longest_edges(old).max(initial=0.0))
    if not len(asked):
        return out
    triangles, shares = same_way(old, new, asked)
    found = triangles >= 0
    asked, corners, shares = asked[found], old.triangles[triangles[found]], shares[found]
    by_hand = shares * held[corners]
    share[asked] = by_hand.sum(axis=1)
    out.rows[asked] = np.einsum("nk,nkj->nj", shares, rows[corners])
    out.remembered[asked] = np.einsum("nk,nkj->nj", shares, remembered[corners])
    out.added[asked] = np.einsum("nk,nkj->nj", by_hand, (rows - remembered)[corners])
    out.missed[corners[by_hand > 0.0]] = False
    return out


def near_box(spots: np.ndarray, points: np.ndarray, reach: float) -> np.ndarray:
    if not len(spots):
        return np.empty(0, dtype=np.int64)
    low, high = spots.min(axis=0) - reach, spots.max(axis=0) + reach
    return np.flatnonzero(((points >= low) & (points <= high)).all(axis=1))


def same_way(old: Mesh, new: Mesh, asked: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The triangle of the old mesh at each vertex asked about, or -1, and the shares of its
    corners. The surface there has to face the way the vertex does."""
    ways = point_normals(new)[asked]
    corners = old.points[old.triangles]
    across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals = across / np.linalg.norm(across, axis=1).clip(1e-30)[:, None]
    limit = np.maximum(longest_edges(old), REACH * float(np.ptp(old.points, axis=0).max()))

    triangles = np.full(len(asked), -1)
    shares = np.zeros((len(asked), 3))
    left = np.arange(len(asked))
    # What faces wrong at the closest place is looked for again among the faces that look
    # roughly its way.
    axis = np.abs(ways).argmax(axis=1)
    main = 2 * axis + (ways[np.arange(len(ways)), axis] < 0.0)
    for way in range(-1, 6):
        if way < 0:
            picked, pool = left, np.arange(len(old.triangles))
        else:
            picked = left[(triangles[left] < 0) & (main[left] == way)]
            sign = -1.0 if way % 2 else 1.0
            pool = np.flatnonzero(sign * normals[:, way // 2] > FACING)
        if not len(picked) or not len(pool):
            continue
        hits = Surface(old.points, old.triangles[pool]).closest(new.points[asked[picked]])
        there = pool[hits.triangles]
        fits = (normals[there] * ways[picked]).sum(axis=1) > FACING
        fits &= hits.distances <= limit[there]
        triangles[picked[fits]] = there[fits]
        shares[picked[fits]] = hits.shares[fits]
    return triangles, shares


def eased(
    rows: np.ndarray,
    held: np.ndarray,
    moved: np.ndarray,
    a: np.ndarray,
    b: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """`rows` with the vertices beside the held ones brought to them, and which those are.
    `moved` is by how much each held vertex stayed behind: the weights bmaya gave it before
    without the ones it would give now. The skin beside stays behind too, less with every edge.
    Where bmaya gives what it gave before nothing changes, so an edge the artist left sharp
    stays sharp."""
    size = 0.5 * np.abs(moved).sum(axis=1) * held
    size[size < UNLIKE] = 0.0
    reach = np.where(size > 0.0, np.ceil(size / STEP).clip(1, RINGS), 0.0)
    for _ in range(RINGS):
        spread = reach.copy()
        np.maximum.at(spread, a, reach[b] - 1.0)
        np.maximum.at(spread, b, reach[a] - 1.0)
        spread[held] = reach[held]
        if (spread == reach).all():
            break
        reach = spread
    band = ~held & (reach > 0.0)
    touched = band[a] | band[b]
    if not band.any():
        return rows, band
    a, b = a[touched], b[touched]
    columns = np.flatnonzero(np.abs(moved[held]).max(axis=0) > 0.0)
    field = np.where(held[:, None], moved[:, columns], 0.0)
    count = (np.bincount(a, minlength=len(rows)) + np.bincount(b, minlength=len(rows))).clip(1)
    for _ in range(ROUNDS):
        around = np.zeros_like(field)
        np.add.at(around, a, field[b])
        np.add.at(around, b, field[a])
        field[band] = (around / count[:, None])[band]
    out = rows.copy()
    out[np.ix_(band, columns)] += field[band]
    return out, band


def across(old: Mesh, mask: np.ndarray, new: Mesh) -> np.ndarray:
    """The vertices of the new mesh that lie where those in the mask lie on the old one."""
    found = np.zeros(len(new.points), bool)
    asked = near_box(old.points[mask], new.points, longest_edges(old).max(initial=0.0))
    if len(asked):
        triangles, shares = same_way(old, new, asked)
        inside = (shares * mask[old.triangles[triangles]]).sum(axis=1)
        found[asked] = (triangles >= 0) & (inside >= MOSTLY)
    return found
