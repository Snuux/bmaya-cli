"""Whether the straight way from a vertex to a bone leaves the body: across a gap the nearest
bone may be another limb's. No maya import."""

from __future__ import annotations

import numpy as np

CHUNK = 48
SHORTEST = 1e-6


def leaves_body(
    points: np.ndarray,
    triangles: np.ndarray,
    outward: np.ndarray,
    verts: np.ndarray,
    ends: np.ndarray,
) -> np.ndarray:
    """For every vertex, whether the way from it to its end goes out through the skin.
    `outward` holds the normals of the triangles; the ones at the vertex itself do not count."""
    out = np.zeros(len(verts), bool)
    if not len(verts):
        return out
    corners = points[triangles]
    low, high = corners.min(axis=1), corners.max(axis=1)
    starts = points[verts]
    middles = (starts + ends) / 2

    # ways that lie close together meet few triangles, and half of a group only some of its own
    groups = [(np.arange(len(verts)), np.arange(len(triangles)))]
    while groups:
        some, near = groups.pop()
        start, end = starts[some], ends[some]
        close = (high[near] >= np.minimum(start, end).min(axis=0)).all(axis=1)
        close &= (low[near] <= np.maximum(start, end).max(axis=0)).all(axis=1)
        near = near[close]
        if len(some) > CHUNK:
            axis = int(np.ptp(middles[some], axis=0).argmax())
            order = some[np.argsort(middles[some, axis], kind="stable")]
            groups += [(half, near) for half in np.array_split(order, 2)]
            continue
        ways = end - start
        gone = met(start, ways, corners[near], outward[near], triangles[near], verts[some])
        out[some] = under_zero(len(some), *gone)
    return out


def met(
    starts: np.ndarray,
    ways: np.ndarray,
    corners: np.ndarray,
    outward: np.ndarray,
    triangles: np.ndarray,
    verts: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Where the ways go through the skin: the way, how far along it, 1 for in and -1 for out.
    Only ways that go out somewhere are looked at in full."""
    slopes = ways @ outward.T
    one, along = hits(starts, ways, corners, triangles, verts, *np.nonzero(slopes > 0))
    left = np.zeros(len(starts), bool)
    left[one] = True
    entering = np.nonzero((slopes < 0) & left[:, None])
    two, further = hits(starts, ways, corners, triangles, verts, *entering)
    signs = np.r_[np.full(len(one), -1), np.ones(len(two), int)]
    return np.r_[one, two], np.r_[along, further], signs


def under_zero(count: int, one: np.ndarray, along: np.ndarray, signs: np.ndarray) -> np.ndarray:
    """Whether a way was out more often than in: going out of a leg that stands in the hips, it
    is still in the hips."""
    out = np.zeros(count, bool)
    order = np.lexsort((along, one))
    one, depth = one[order], np.cumsum(signs[order])
    if len(one):
        first = np.flatnonzero(np.r_[True, one[1:] != one[:-1]])
        before = np.repeat(np.r_[0, depth[first[1:] - 1]], np.diff(np.r_[first, len(one)]))
        out[one[depth < before]] = True
    return out


def hits(
    starts: np.ndarray,
    ways: np.ndarray,
    corners: np.ndarray,
    triangles: np.ndarray,
    verts: np.ndarray,
    one: np.ndarray,
    two: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """The pairs of a way and a triangle that meet, and how far along the way."""
    keep = (triangles[two] != verts[one, None]).all(axis=1)
    one, two = one[keep], two[keep]
    first = corners[two, 0]
    side, other, way = corners[two, 1] - first, corners[two, 2] - first, ways[one]
    offset = starts[one] - first
    over = np.cross(way, other)
    size = np.einsum("ni,ni->n", side, over)
    size[abs(size) < 1e-12] = np.inf
    turn = np.cross(offset, side)
    u = np.einsum("ni,ni->n", offset, over) / size
    v = np.einsum("ni,ni->n", way, turn) / size
    along = np.einsum("ni,ni->n", other, turn) / size
    hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (along > SHORTEST) & (along < 1)
    return one[hit], along[hit]
