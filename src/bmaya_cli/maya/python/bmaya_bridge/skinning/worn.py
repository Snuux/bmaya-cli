"""Weights for clothes from the body they are worn on.

After Abdrashitov et al., "Robust Skin Weights Transfer via Weight Inpainting", 2023: a vertex
of the cloth takes the weights of the skin only where the skin is near and looks the same way.
Between the legs or under an arm the nearest skin may be another limb's; there, and where the
cloth stands off, the weights go on along the cloth from the vertices that were sure.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from itertools import product
from typing import NamedTuple

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from bmaya_bridge.crossing import pierced
from bmaya_bridge.helperjoints import limited
from bmaya_bridge.nearest import Hits, Surface
from bmaya_bridge.skinning.fill import CRUMB, SAME_POINT, Layers, fill, steps
from bmaya_bridge.skinning.volume import facing_out, signed_volume
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    adjacency,
    components,
    edges,
    face_areas,
    face_normals,
    on_open_edges,
    vertex_normals,
    weld,
)
from bmaya_bridge.wrapping.pulls import barycentric

Values = NDArray[np.float64]
Mask = NDArray[np.bool_]

REACH = 0.05
"""How far from the skin the cloth may be to take its weights, as a share of the body's size."""
ALIKE = 0.5
"""And how alike the two must look: the cosine between their normals."""
LOOK = 0.25
"""The same for the skin that is searched for each of the 26 ways a vertex may face."""
SUNK = 2.0
"""Cloth under the skin takes its weights only when no other skin is this many times nearer."""
HAIR = 1e-3
ON_IT = 2e-4
"""A vertex this near lies on the skin itself, as those of a remeshed copy do, unless it looks the
other way: a sleeve may touch the ribs."""
JUMP = 3.0
"""Neighbours on the cloth whose places on the skin are this many edges apart span a gap: the
cloth goes straight over an armpit that the skin runs into."""
SPLIT = 0.5
"""So do neighbours that differ by more than this share of their weights,"""
ALL_AT_ONCE = 0.8
"""if this much of it changes on one half of the way between them."""
BRIDGE = 1.4
"""How wide the cloth beside such an edge is solved anew, as a share of the gap."""
WIDEST = 0.08
THICK = 0.012
"""Two layers of cloth nearer than this share of the body's size are the sides of one,"""
MOSTLY = 0.6
"""if this much of the piece has another layer behind it: two trouser legs only touch."""
LOOKING = 0.2
"""And a piece with less than this of its area turned to the skin has one side."""
INSIDE_OUT = -0.3
"""An open piece is turned when more of it than this looks at the skin."""
HARD = 0.05
"""A closed shell no bigger than this share of the body is hard: a buckle, a button."""
CRUMBS = 0.015
"""And an open one no bigger than this: a button without its back."""
TOUCHING = 1.5e-3


class Dressed(NamedTuple):
    """`weights` (vertices, joints) of the clothes. `taken` came from the skin under them,
    `lining` from the outer side of the same cloth, the rest was solved along it."""

    weights: Values
    taken: Mask
    lining: Mask
    hard: list[Index]


class Below(NamedTuple):
    """The skin each vertex of the cloth lies over, `sure` where it can be trusted."""

    sure: Mask
    places: Points
    rows: Values


class Facing:
    """The nearest place of a surface among those that look the same way as the asker."""

    def __init__(self, mesh: Mesh) -> None:
        self.mesh = mesh
        self.sides = face_normals(mesh)
        self.normals = vertex_normals(mesh)
        ways = np.array([way for way in product((-1.0, 0.0, 1.0), repeat=3) if any(way)])
        self.ways = ways / np.linalg.norm(ways, axis=1, keepdims=True)

    def closest(self, points: Points, normals: Points) -> Hits:
        """The distance is infinite where nothing looks that way."""
        count = len(points)
        out = Hits(
            np.full(count, np.inf), points.copy(), np.zeros(count, np.int64), np.zeros((count, 3))
        )
        for number, own in parts_of((normals @ self.ways.T).argmax(axis=1)):
            near = np.flatnonzero(self.sides @ self.ways[number] > LOOK)
            if not len(near):
                continue
            found = Surface(self.mesh.points, self.mesh.triangles[near]).closest(points[own])
            out.distances[own], out.points[own] = found.distances, found.points
            out.triangles[own], out.shares[own] = near[found.triangles], found.shares
        return out

    def alike(self, points: Points, normals: Points, nearest: Hits) -> Hits:
        """`nearest`, with another place for the points whose nearest one looks elsewhere."""
        hits = Hits(*(part.copy() for part in nearest))
        looks = dot(self.normals_at(hits), normals)
        on_it = (hits.distances < ON_IT * self.mesh.diagonal) & (looks > 0.0)
        other = np.flatnonzero((looks <= ALIKE) & ~on_it)
        for whole, part in zip(hits, self.closest(points[other], normals[other]), strict=True):
            whole[other] = part
        return hits

    def normals_at(self, hits: Hits) -> Points:
        rows = blended(self.normals, self.mesh, hits)
        return rows / np.linalg.norm(rows, axis=1, keepdims=True).clip(1e-12)


def parts_of(labels: Index) -> Iterator[tuple[int, Index]]:
    for label in np.unique(labels).tolist():
        yield label, np.flatnonzero(labels == label)


def blended(values: Values, mesh: Mesh, hits: Hits) -> Values:
    """Values of the vertices at places of the surface."""
    return np.einsum("nk,nkj->nj", hits.shares, values[mesh.triangles[hits.triangles]])


def dot(one: Points, other: Points) -> Values:
    return np.einsum("nx,nx->n", one, other)


def dress(
    body: Mesh, weights: Values, cloth: Mesh, most: int, hard: list[Index] | None = None
) -> Dressed:
    """Weights for `cloth` from those of `body`, with at most so many joints a vertex. `hard`
    are the pieces that move as one, by default the small shells."""
    body = facing_out(body)
    skin = Surface(body.points, body.triangles)
    size = body.diagonal
    under = skin.closest(cloth.points)
    if hard is None:
        # An eye of a remeshed body lies on the eye it was made from, and copies it.
        pieces = [
            verts
            for verts in small_shells(cloth, size)
            if np.median(under.distances[verts]) > HAIR * size
        ]
    else:
        pieces = hard
    stiff = np.zeros(len(cloth.points), bool)
    stiff[np.concatenate(pieces) if pieces else []] = True
    soft = Mesh(cloth.points, cloth.triangles[~stiff[cloth.triangles].any(axis=1)])

    soft = facing_away(soft, under)
    lining = inner_side(soft, under, size) & ~stiff
    outer = Mesh(soft.points, soft.triangles[~lining[soft.triangles].any(axis=1)])
    shown = ~stiff & ~lining

    out = np.zeros((len(cloth.points), weights.shape[1]))
    taken = np.zeros(len(out), bool)
    if shown.any():
        below = skin_below(Facing(body), weights, outer, under)
        taken = below.sure & shown
        off = taken & (under.distances > HAIR * size)
        split = split_edges(outer, below, off, lambda at: blended(weights, body, skin.closest(at)))
        taken &= ~spanning(outer, below.places, taken, split, WIDEST * size)
        if not taken.any():
            taken = shown.copy()
            below = below._replace(rows=blended(weights, body, under))
        out[shown] = along_cloth(outer, below.rows, taken, shown, THICK * size)[shown]
        out[shown] = limited(out[shown], most)
        out[(out < CRUMB) & ~taken[:, None]] = 0.0
        out[shown] /= out[shown].sum(axis=1, keepdims=True)
    cover = Surface(outer.points, outer.triangles) if len(outer.triangles) else None
    if lining.any():
        behind = Facing(outer).closest(soft.points[lining], -vertex_normals(soft)[lining])
        out[lining] = limited(blended(out, outer, behind), most)

    for verts in pieces:
        row = limited(row_under(verts, cloth, (outer, cover, out), (body, under, weights)), most)
        out[verts] = row
    return Dressed(out, taken, lining, pieces)


def skin_below(body: Facing, weights: Values, cloth: Mesh, under: Hits) -> Below:
    """The skin that looks the way the cloth over it does. Cloth may lie a little under the skin,
    but not on the far side of a limb."""
    points, normals = cloth.points, vertex_normals(cloth)
    hits = body.alike(points, normals, under)
    there = body.normals_at(hits)
    on_it = (hits.distances < ON_IT * body.mesh.diagonal) & (dot(there, normals) > 0.0)
    size = body.mesh.diagonal
    ahead = dot(points - hits.points, there) >= 0.0
    sure = (hits.distances < REACH * size) & (dot(there, normals) > ALIKE)
    sure &= ahead | (hits.distances <= SUNK * under.distances + HAIR * size)
    return Below(sure | on_it, hits.points, blended(weights, body.mesh, hits))


def split_edges(cloth: Mesh, below: Below, off: Mask, skin_at: Callable[[Points], Values]) -> Mask:
    """The edges that go from one limb to another, as in a skirt over two legs. The weights change
    a lot over a knee too, if the cloth is coarse, but there the skin halfway has some of both."""
    one, two = edges(cloth).T
    out = off[one] & off[two] & (steps(below.rows, one, two) > SPLIT)
    picked = np.flatnonzero(out)
    if len(picked):
        a, b = below.rows[one[picked]], below.rows[two[picked]]
        middle = skin_at((below.places[one[picked]] + below.places[two[picked]]) / 2.0)
        whole = np.abs(a - b).sum(axis=1)
        jump = np.maximum(np.abs(a - middle).sum(axis=1), np.abs(b - middle).sum(axis=1))
        out[picked] = jump > ALL_AT_ONCE * whole
    return out


def spanning(cloth: Mesh, places: Points, sure: Mask, split: Mask, widest: float) -> Mask:
    """The cloth round the split edges and those that go straight over a gap in the skin."""
    count = len(cloth.points)
    one, two = edges(cloth).T
    long = np.linalg.norm(cloth.points[one] - cloth.points[two], axis=1)
    gaps = np.linalg.norm(places[one] - places[two], axis=1)
    over = split | (gaps > JUMP * np.maximum(long, 0.5 * np.median(long)))
    over &= sure[one] & sure[two]
    gaps = np.maximum(gaps, long)
    if not over.any():
        return np.zeros(count, bool)

    reach = np.zeros(count)
    for ends in (one[over], two[over]):
        np.maximum.at(reach, ends, np.minimum(BRIDGE * gaps[over], widest))
    starts = np.flatnonzero(reach)
    # One more vertex, joined to every start by what its reach lacks of the longest one.
    late = sp.csr_matrix(
        (reach.max() - reach[starts] + 1e-9, (np.zeros(len(starts), int), starts)), (1, count)
    )
    ways = sp.bmat([[adjacency(cloth, weighted=True), None], [late, sp.csr_matrix((1, 1))]])
    away = dijkstra(ways.tocsr(), indices=count, limit=reach.max() + 1e-6)
    return np.isfinite(away[:count])


def along_cloth(cloth: Mesh, rows: Values, taken: Mask, shown: Mask, thickest: float) -> Values:
    free = shown & ~taken
    if not free.any():
        return rows
    used = np.flatnonzero(rows[taken].any(axis=0))
    known = np.where(taken[:, None], rows[:, used], 0.0)
    out = np.zeros_like(rows)
    nowhere = np.full(known.shape, np.inf)
    layers = overlaps(cloth, np.flatnonzero(free), thickest)
    out[:, used] = fill(cloth, known, free, np.arange(len(used)), nowhere, layers).weights
    return out


def overlaps(cloth: Mesh, verts: Index, thickest: float) -> Layers:
    """Where another layer of the cloth, looking the same way, lies over or under these vertices:
    the flap of a wrapped skirt, the front of a coat. Along the cloth it may be far off."""
    points, normals = cloth.points[verts], vertex_normals(cloth)[verts]
    count, asked = len(cloth.points), len(verts)
    ends = [
        points + way * normals for way in (HAIR * thickest, thickest, -HAIR * thickest, -thickest)
    ]
    probes = Surface(np.concatenate([cloth.points, *ends]), cloth.triangles)
    starts = count + np.r_[np.arange(asked), 2 * asked + np.arange(asked)]
    found = pierced(probes, np.stack([starts, starts + asked], axis=1))

    owner = found.edges % asked
    alike = dot(face_normals(cloth)[found.triangles], normals[owner]) > ALIKE
    order = np.flatnonzero(alike)[np.argsort(found.shares[alike], kind="stable")]
    owner, first = np.unique(owner[order], return_index=True)
    hit = order[first]
    corners = cloth.triangles[found.triangles[hit]]
    return Layers(verts[owner], corners, barycentric(found.spots[hit], cloth.points[corners]))


def facing_away(cloth: Mesh, under: Hits) -> Mesh:
    """The cloth with every piece turned to look away from the skin."""
    if not len(cloth.triangles):
        return cloth
    welded, spot = weld(cloth, SAME_POINT * cloth.diagonal)
    piece = components(welded)[spot]
    rims = np.unique(piece[on_open_edges(welded)[spot]])
    away = dot(cloth.points - under.points, vertex_normals(cloth))
    area = np.bincount(cloth.triangles.ravel(), np.repeat(face_areas(cloth), 3), len(cloth.points))
    triangles = cloth.triangles.copy()
    for number, own in parts_of(piece[triangles[:, 0]]):
        if number in rims:
            verts = np.unique(triangles[own])
            lean = float(np.sign(away[verts]) @ area[verts]) / area[verts].sum()
            turned = lean < INSIDE_OUT
        else:
            turned = signed_volume(cloth.points, triangles[own]) < 0.0
        if turned:
            triangles[own] = triangles[own][:, ::-1]
    return Mesh(cloth.points, triangles)


def inner_side(cloth: Mesh, under: Hits, size: float) -> Mask:
    """The side of thick cloth that looks at the skin. A side is judged as a whole: between two
    legs a part of the outer one is nearer to the other leg."""
    count = len(cloth.points)
    if not len(cloth.triangles):
        return np.zeros(count, bool)
    normals = vertex_normals(cloth)
    area = np.bincount(cloth.triangles.ravel(), np.repeat(face_areas(cloth), 3), count)
    at_skin = np.sign(dot(under.points - cloth.points, normals)) * area
    welded, spot = weld(cloth, SAME_POINT * cloth.diagonal)
    piece = components(welded)[spot]
    whole_area = np.bincount(piece, area).clip(1e-12)
    looking = np.bincount(piece, at_skin.clip(0.0)) / whole_area
    asked = np.flatnonzero((looking[piece] > LOOKING) & (area > 0.0))
    thin = np.zeros(count, bool)
    if len(asked):
        thin[asked] = layered(cloth, asked, normals[asked], THICK * size)
    thin &= (np.bincount(piece, thin * area) / whole_area)[piece] > MOSTLY
    if not thin.any():
        return thin

    n = len(welded.points)
    whole = np.zeros(n, bool)
    whole[spot] = thin
    looks = vertex_normals(welded)
    one, two = edges(welded).T
    alike = dot(looks[one], looks[two]) > ALIKE
    side = patches(whole, one[alike], two[alike])
    votes = np.bincount(side[spot][thin], at_skin[thin], n)
    lining = whole & (votes > 0.0)[side]

    # Where two trouser legs cross, the layer behind belongs to the other leg and nothing looks
    # thin. Such a gap goes with the side around it.
    gap = patches(~whole, one[alike], two[alike])
    around = np.zeros(n)
    for here, there in ((one[alike], two[alike]), (two[alike], one[alike])):
        rim = ~whole[here] & whole[there]
        around += np.bincount(gap[here[rim]], np.where(lining[there[rim]], 1.0, -1.0), n)
    asked_of = np.zeros(n, bool)
    asked_of[spot[looking[piece] > LOOKING]] = True
    return (lining | (~whole & asked_of & (around > 0.0)[gap]))[spot]


def patches(among: Mask, one: Index, two: Index) -> Index:
    """The number of the connected patch of every vertex, by the edges with both ends `among`."""
    kept = among[one] & among[two]
    count = len(among)
    ties = sp.coo_matrix((np.ones(kept.sum()), (one[kept], two[kept])), (count, count))
    return connected_components(ties, directed=False)[1]


def layered(cloth: Mesh, verts: Index, normals: Points, thickest: float) -> Mask:
    """Whether another layer of the cloth lies right behind, looking the other way."""
    back = Facing(cloth)
    points = cloth.points[verts]
    hits = back.closest(points, -normals)
    behind = dot(points - hits.points, normals) > ALIKE * hits.distances
    opposite = dot(back.normals_at(hits), normals) < -ALIKE
    return behind & opposite & (hits.distances > 0.0) & (hits.distances < thickest)


def small_shells(cloth: Mesh, size: float) -> list[Index]:
    """The vertices of each small piece. Small pieces that touch, like the frame of a buckle and
    its pin, are one, unless they make up something big like a mail shirt."""
    shells = shells_of(cloth)
    welded, spot = weld(cloth, SAME_POINT * cloth.diagonal)
    rim = on_open_edges(welded)[spot]
    small = [
        verts
        for verts in shells
        if extent(cloth.points[verts]) < (CRUMBS if rim[verts].any() else HARD) * size
    ]
    if len(small) in (0, len(shells)):
        return []
    owner = np.repeat(np.arange(len(small)), [len(verts) for verts in small])
    points = cloth.points[np.concatenate(small)]
    near = cKDTree(points).query_pairs(TOUCHING * size, output_type="ndarray")
    ties = sp.coo_matrix(
        (np.ones(len(near)), (owner[near[:, 0]], owner[near[:, 1]])), (len(small),) * 2
    )
    out = []
    for _, own in parts_of(connected_components(ties, directed=False)[1]):
        together = np.sort(np.concatenate([small[each] for each in own]))
        if extent(cloth.points[together]) < HARD * size:
            out.append(together)
        else:
            out += [small[each] for each in own]
    return out


def shells_of(mesh: Mesh) -> list[Index]:
    """The vertices of every separate piece."""
    welded, spot = weld(mesh, SAME_POINT * mesh.diagonal)
    return [own for _, own in parts_of(components(welded)[spot])]


def extent(points: Points) -> float:
    return float(np.linalg.norm(np.ptp(points, axis=0)))


def row_under(
    verts: Index,
    cloth: Mesh,
    over: tuple[Mesh, Surface | None, Values],
    skin: tuple[Mesh, Hits, Values],
) -> Values:
    """The weights a hard piece takes where it is fastened: from the cloth it lies on, or from
    the skin when that is clearly nearer."""
    body, under, weights = skin
    hits = Hits(*(part[verts] for part in under))
    mesh, values = body, weights
    outer, cover, dressed = over
    if cover is not None:
        on_cloth = cover.closest(cloth.points[verts])
        if on_cloth.distances.min() <= SUNK * hits.distances.min() + HAIR * body.diagonal:
            hits, mesh, values = on_cloth, outer, dressed
    near = 1.0 / (hits.distances - hits.distances.min() + HAIR * body.diagonal) ** 2
    return (near @ blended(values, mesh, hits) / near.sum())[None]
