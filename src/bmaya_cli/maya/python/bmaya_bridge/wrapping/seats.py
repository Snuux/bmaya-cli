"""Where the skin around the eye holes of the base belongs once every vertex is free.

An opening keeps the form it has on the base: pulled vertex by vertex, lids open wide and show
their inner side. Lengths are in units of the base's bounding-box diagonal.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.align import umeyama
from bmaya_bridge.wrapping.borders import lengths, middle, pairs, rims
from bmaya_bridge.wrapping.mesh import Index, Points
from bmaya_bridge.wrapping.surface import Surface

Mask = NDArray[np.bool_]

STEPS = 8
SLOPE = 0.2
MET = 0.01
"""The place where a line meets the target is looked for in so many steps, each to the plane of
the closest place; a plane that runs along the line within 12 degrees is not stepped to. The
line has met the target when the place found lies within a hundredth of the way gone."""


@dataclass(frozen=True)
class Seats:
    """Vertices with the place each is held to."""

    vertices: Index
    places: Points
    firm: Mask
    """Held also where the target has nothing for it to look at."""


@dataclass(frozen=True)
class Opening:
    """A hole in the skin of the base: its border as edges (m, 3), and the vertices of its rim,
    the edge of the lid and its thickness."""

    border: Index
    rim: Index


def joined(first: Seats | None, second: Seats | None) -> Seats | None:
    if first is None or second is None:
        return first or second
    return Seats(
        np.concatenate([first.vertices, second.vertices]),
        np.concatenate([first.places, second.places]),
        np.concatenate([first.firm, second.firm]),
    )


def on_unseen(x: Points, holes: list[tuple[Index, Index]], target: Surface) -> Seats | None:
    """Where the skin around each of these holes, eyes the target does not show, comes to lie:
    where the line through the vertex along the axis of its hole meets the target. Seen along
    that axis the lids keep the form the control nodes gave them. Each hole is its border and
    the skin.

    Left to the closest places, lids that lie in a socket spread over the bulge of a shut eye and
    slid into the hollows around it: an eye stood 10 degrees aslant, its inner corner beside the
    nose. A vertex whose line misses the target is left to its closest place.
    """
    vertices, places = [np.empty(0, dtype=np.int64)], [np.empty((0, 3))]
    for border, skin in holes:
        corners = np.unique(border[:, :2])
        axis = np.linalg.svd(x[corners] - x[corners].mean(axis=0), full_matrices=False)[2][2]
        at = x[skin].copy()
        for _ in range(STEPS):
            hits = target.closest(at)
            normals = target.normals[hits.triangles]
            off = np.einsum("ij,ij->i", hits.points - at, normals)
            slope = normals @ axis
            steep = np.abs(slope) > SLOPE
            at[steep] += (off[steep] / slope[steep])[:, None] * axis
        met = target.closest(at).distances <= MET * np.linalg.norm(at - x[skin], axis=1)
        vertices.append(skin[met])
        places.append(at[met])
    if len(vertices) == 1:
        return None
    held = np.concatenate(vertices)
    return Seats(held, np.concatenate(places), np.zeros(len(held), dtype=bool))


def on_holes(
    rest: Points, x: Points, holes: list[Opening], target: Surface
) -> tuple[Seats, Mask] | None:
    """The openings of the base that have a hole of the target to go to, each put over it as a
    whole, in the form it has at `rest` and as big as that hole. Also marks the skin of their rims
    that is not held so.

    A lid may end in several borders, a strip of lashes beside the eye itself: what hangs on the
    rim of the hole goes along with it.
    """
    borders = [target.mesh.points[rim] for rim in rims(target)]
    vertices, places = [], []
    beside = np.zeros(len(x), dtype=bool)
    for a, b in pairs([x[hole.border] for hole in holes], borders):
        held = holes[a].rim
        for other in holes:
            if np.isin(other.rim, holes[a].rim).any():
                beside[other.rim] = True
                held = np.union1d(held, other.border[:, :2])
        mine, theirs = x[holes[a].border], borders[b]
        size = lengths([theirs])[0] / lengths([mine])[0]
        stands = umeyama(rest[held], x[held]).apply(rest[held])
        vertices.append(held)
        places.append(middle(theirs) + size * (stands - middle(mine)))
    if not vertices:
        return None
    together = np.concatenate(vertices)
    seats = Seats(together, np.concatenate(places), np.ones(len(together), dtype=bool))
    beside[seats.vertices] = False
    return seats, beside
