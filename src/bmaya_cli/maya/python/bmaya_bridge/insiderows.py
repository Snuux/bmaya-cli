"""What `insidecheck` found, as pairs of parts, the deepest first, and what of it a pose brought in.
No maya import."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.insidecheck import CROSSING, Deep, Surfaces

GROWN = 1.5
"""What was inside at rest is news when it is this many times deeper."""
SET_IN = 0.3
"""A piece with this share of its vertices inside another at rest is set into it, like an eye, and
may turn there."""


class Entry(NamedTuple):
    """Two parts that went into each other. `vertex` is the deepest one, of the first part, and
    `at` its place or the middle of its edge; at `out`, near the vertex `under`, it would be out
    of the second part. `verts` has the vertices of both that are inside, the deepest first. A
    `whole` first part is a piece of its own, inside all over. Where a sheet cuts nothing off, the
    depth is `at_least` so much. `shells` are the pieces of the mesh the two belong to."""

    parts: tuple[str, str]
    depth: float
    vertex: int
    under: int
    at: np.ndarray
    out: np.ndarray
    verts: np.ndarray
    whole: bool
    at_least: bool
    shells: tuple[int, int]


def entries(
    mesh: Surfaces, found: Deep, points: np.ndarray, names: list[str] | None = None
) -> list[Entry]:
    """One entry per pair of parts, for the pose with these `points`. `names` has the part of
    every vertex, like its joint; without them the pieces of the mesh are the parts."""
    low, high = np.minimum(found.patch, found.under), np.maximum(found.patch, found.under)
    keys = np.stack([low, high], axis=1)
    others = far_ends(mesh, found, points)
    out: dict[tuple[str, str], Entry] = {}
    for key in np.unique(keys, axis=0):
        rows = np.flatnonzero((keys == key).all(axis=1))
        rows = rows[np.argsort(-found.depths[rows], kind="stable")]
        one = entry_of(mesh, found, others, rows, names)
        pair = min(one.parts), max(one.parts)
        other = out.get(pair)
        if other is not None:
            one, other = sorted((one, other), key=lambda entry: -entry.depth)
            both = np.concatenate([one.verts, other.verts])
            one = one._replace(verts=both[np.sort(np.unique(both, return_index=True)[1])])
        out[pair] = one
    return sorted(out.values(), key=lambda entry: -entry.depth)


def entry_of(
    mesh: Surfaces, found: Deep, others: np.ndarray, rows: np.ndarray, names: list[str] | None
) -> Entry:
    first = rows[0]
    vertex, under = int(found.verts[first]), int(others[first])
    verts = found.verts[rows]
    shells = int(mesh.shell_at[vertex]), int(mesh.shell_at[under])
    ours = (names[vertex], names[under]) if names else ("", "")
    return Entry(
        told_apart(ours, vertex, under, shells),
        float(found.depths[first]),
        vertex,
        under,
        found.spots[first],
        found.ways_out[first],
        verts[np.sort(np.unique(verts, return_index=True)[1])],
        bool(found.whole[first]),
        bool(found.patch[first] >= CROSSING),
        shells,
    )


def far_ends(mesh: Surfaces, found: Deep, points: np.ndarray) -> np.ndarray:
    """For every row the vertex of the other side nearest to where it came in."""
    corners = mesh.triangles[found.triangles]
    gaps = np.linalg.norm(points[corners] - found.ways_out[:, None], axis=2)
    return np.take_along_axis(corners, gaps.argmin(axis=1)[:, None], axis=1)[:, 0]


def told_apart(
    ours: tuple[str, str], vertex: int, under: int, shells: tuple[int, int]
) -> tuple[str, str]:
    if ours[0] != ours[1]:
        return ours
    where = f"{ours[0]}, " if ours[0] else ""
    if shells[0] != shells[1]:
        return f"{where}piece with vtx {shells[0]}", f"{where}piece with vtx {shells[1]}"
    return f"{where}round vtx {vertex}", f"{where}round vtx {under}"


def news(mesh: Surfaces, rest: Deep, posed: Deep) -> Deep:
    """What is inside in the pose and was not at rest, or is much deeper now."""
    was = np.zeros(len(mesh.rest))
    np.maximum.at(was, rest.verts, rest.depths)
    # Sides that lie on each other at rest count as in or out by chance: the vertex beside knows.
    near = was.copy()
    np.maximum.at(near, mesh.edges.ravel(), was[mesh.edges[:, ::-1]].ravel())
    allowed = near[posed.verts]

    counts = np.bincount(mesh.shell_at)
    before, now = shell_pairs(mesh, rest), shell_pairs(mesh, posed)
    for pair in np.unique(before, axis=0):
        rows = (before == pair).all(axis=1)
        if pair[0] == pair[1]:
            continue
        if len(np.unique(rest.verts[rows])) < SET_IN * counts[pair[0]]:
            continue
        # Of an eye and a head either may be told as the one inside the other.
        same = (now == pair).all(axis=1) | (now == pair[::-1]).all(axis=1)
        deepest = rest.depths[(before == pair).all(axis=1)].max()
        allowed[same] = np.maximum(allowed[same], deepest)
    kept = posed.depths > mesh.least + GROWN * allowed
    return Deep._make(column[kept] for column in posed)


def shell_pairs(mesh: Surfaces, found: Deep) -> np.ndarray:
    return np.stack([mesh.shell_at[found.verts], mesh.shells[found.triangles]], axis=1)
