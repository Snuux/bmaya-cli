"""Where a body comes through its clothes in a pose, though it did not at rest.

Two things are watched: the skin that lies under the cloth against the cloth over it, and the
cloth against the skin under it, because between two far vertices of the one the other can pass.
Each vertex is held against the patch of the other surface it lay by at rest, so a hand that
goes through a trouser leg is not taken for the leg.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from scipy.spatial import cKDTree

from bmaya_bridge.crossing import pierced
from bmaya_bridge.nearest import Hits, Surface, on_triangles
from bmaya_bridge.skinning import worn
from bmaya_bridge.skinning.sight import Sight
from bmaya_bridge.skinning.volume import facing_out
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    face_normals,
    on_open_edges,
    vertex_normals,
)

SEEN = 5e-4
"""Less deep than this share of the body's size is not told: 1 mm on a grown person."""
PATCH = 24
CLOSE = 6
"""Of a patch, the triangles whose middles are nearest are measured."""
TURNED = 3.0
"""A triangle that looks the other way is this many edges farther."""
STRAIGHT = 0.5
"""The other surface has to be along the normal, not off to the side past a hem."""

BEHIND = 3.0
"""By a hem, cloth is right behind the skin that came through it, within this many depths: skin that
slid out past a thick collar has none there."""


class Watched(NamedTuple):
    """Vertices of one surface, the triangles of the other one round the place each lay by, and
    how deep each was through at rest."""

    verts: Index
    patches: Index
    rest: worn.Values


class Seen(NamedTuple):
    """The vertices that came through in a pose, how deep, and whether nobody can see it: in a
    fold, or under another garment."""

    verts: Index
    depths: worn.Values
    hidden: worn.Mask


class Pose(NamedTuple):
    skin: Seen
    cloth: Seen


def crossed(mesh: Mesh, points: Points, ways: Points) -> worn.Mask:
    """Whether the mesh is met on the way from each point."""
    out = np.zeros(len(points), bool)
    starts = len(mesh.points) + np.arange(len(points))
    probes = Surface(np.concatenate([mesh.points, points, points + ways]), mesh.triangles)
    out[pierced(probes, np.stack([starts, starts + len(points)], axis=1)).edges] = True
    return out


class Clothes:
    """A body and what it wears at rest; `look` takes both in a pose."""

    def __init__(self, body: Mesh, cloth: Mesh) -> None:
        self.size = body.diagonal
        self.least = SEEN * self.size
        self.body = facing_out(body)
        self.surface = Surface(self.body.points, self.body.triangles)
        self.facing = worn.Facing(self.body)
        under = self.surface.closest(cloth.points)
        whole = worn.facing_away(cloth, under)
        lining = worn.inner_side(whole, under, self.size)
        self.cloth = Mesh(whole.points, whole.triangles[~lining[whole.triangles].any(axis=1)])
        self.whole = cloth.triangles + len(body.points)
        self.hem = on_open_edges(self.cloth)
        self.rim = on_open_edges(self.body)
        self.by_hem = np.zeros(len(self.cloth.points), bool)
        if self.hem.any():
            to_hem = cKDTree(self.cloth.points[self.hem]).query(self.cloth.points)[0]
            self.by_hem = to_hem < worn.THICK * self.size

        self.under = under
        self.skin_under = self.watch_skin()
        self.cloth_over = self.watch_cloth(~lining)
        self.at_rest = tuple(
            part.verts[~part.hidden] for part in self.look(body.points, cloth.points, news=False)
        )

    def watch_skin(self) -> Watched:
        points, normals = self.body.points, vertex_normals(self.body)
        nearest = Surface(self.cloth.points, self.cloth.triangles).closest(points)
        asked = np.flatnonzero(nearest.distances < worn.REACH * self.size)
        near = Hits(*(part[asked] for part in nearest))
        cloth = worn.Facing(self.cloth)
        hits = cloth.alike(points[asked], normals[asked], near)
        found = self.over(hits.points - points[asked], normals[asked], hits.distances)
        # A wide collar beside the jaw lies over the shoulder, not over the jaw.
        found &= worn.dot(cloth.normals_at(hits), normals[asked]) > worn.ALIKE
        places = points.copy()
        places[asked] = hits.points
        return self.watched(asked[found], points, normals, places, self.cloth, 1.0)

    def watch_cloth(self, outer: worn.Mask) -> Watched:
        points, normals = self.cloth.points, vertex_normals(self.cloth)
        hits = self.facing.alike(points, normals, self.under)
        found = self.over(points - hits.points, normals, hits.distances)
        used = np.zeros(len(points), bool)
        used[self.cloth.triangles.ravel()] = True
        verts = np.flatnonzero(found & outer & used)
        return self.watched(verts, points, normals, hits.points, self.body, -1.0)

    def over(self, apart: Points, normals: Points, distances: worn.Values) -> worn.Mask:
        """The cloth lies over the skin here, or has sunk a little into it."""
        near = distances < worn.REACH * self.size
        height = worn.dot(np.where(near[:, None], apart, 0.0), normals)
        sunk = distances < worn.THICK * self.size
        return near & ((height >= STRAIGHT * distances) | (sunk & (height < 0.0)))

    def watched(
        self,
        verts: Index,
        points: Points,
        normals: Points,
        places: Points,
        other: Mesh,
        way: float,
    ) -> Watched:
        ends = other.points[other.triangles]
        far = TURNED * float(np.median(np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1)))
        tree = cKDTree(np.c_[ends.mean(axis=1), far * face_normals(other)])
        asked = np.c_[places[verts], far * normals[verts]]
        count = min(PATCH, len(ends))
        patches = tree.query(asked, k=count)[1].reshape(len(verts), count)
        rest, _ = self.depths(points[verts], patches, other, way)
        over = np.isfinite(rest)
        return Watched(verts[over], patches[over], rest[over])

    def depths(
        self, points: Points, patches: Index, other: Mesh, way: float
    ) -> tuple[worn.Values, Index]:
        """How far each point is on the wrong side of its patch, less than 0 on the right one, and
        the vertex of the patch nearest to it."""
        if not len(patches):
            return np.zeros(0), np.zeros(0, np.int64)
        apart = other.points[other.triangles].mean(axis=1)[patches] - points[:, None]
        wide = min(CLOSE, patches.shape[1])
        order = np.einsum("nkx,nkx->nk", apart, apart).argpartition(wide - 1, axis=1)
        patches = np.take_along_axis(patches, order[:, :wide], axis=1)
        count = len(patches)
        triangles = other.triangles[patches.ravel()]
        places, shares = on_triangles(np.repeat(points, wide, axis=0), other.points[triangles])
        gaps = np.linalg.norm(np.repeat(points, wide, axis=0) - places, axis=1)
        nearest = gaps.reshape(count, wide).argmin(axis=1) + wide * np.arange(count)
        normals = np.einsum(
            "nk,nkx->nx", shares[nearest], vertex_normals(other)[triangles[nearest]]
        )
        normals /= np.linalg.norm(normals, axis=1, keepdims=True).clip(1e-12)
        height = way * worn.dot(points - places[nearest], normals)

        edge = self.hem if way > 0.0 else self.rim
        past = (shares[nearest] * edge[triangles[nearest]]).sum(axis=1) > 0.99
        aside = np.abs(height) < STRAIGHT * gaps[nearest]
        vertex = triangles[nearest, shares[nearest].argmax(axis=1)]
        return np.where(past | aside, -np.inf, height), vertex

    def look(self, skin: Points, cloth: Points, news: bool = True) -> Pose:
        """What comes through in a pose; without `news` what was through at rest counts too."""
        body = Mesh(skin, self.body.triangles)
        over = Mesh(cloth, self.cloth.triangles)
        # The lining and a second garment hide what is behind them too.
        every = Sight(
            np.concatenate([skin, cloth]), np.concatenate([self.body.triangles, self.whole])
        )
        return Pose(
            self.seen(self.skin_under, (body, over), 1.0, news, every),
            self.seen(self.cloth_over, (over, body), -1.0, news, every),
        )

    def seen(
        self, watched: Watched, pair: tuple[Mesh, Mesh], way: float, news: bool, every: Sight
    ) -> Seen:
        own, other = pair
        deep, nearest = self.depths(own.points[watched.verts], watched.patches, other, way)
        came = deep > self.least
        if news:
            came &= watched.rest <= self.least
        verts, deep = watched.verts[came], deep[came]
        normals = vertex_normals(own)[verts]
        if way > 0.0:
            behind = crossed(other, own.points[verts], -BEHIND * deep[:, None] * normals)
            behind |= ~self.by_hem[nearest[came]]
            verts, deep, normals = verts[behind], deep[behind], normals[behind]
        if not len(verts):
            return Seen(verts, deep, np.zeros(0, bool))
        # Over sunk cloth it is the skin that shows.
        lift = self.least + (deep if way < 0.0 else 0.0)
        places = own.points[verts] + normals * np.reshape(lift, (-1, 1))
        return Seen(verts, deep, ~every.of(places, normals))

    def skin_by(self, verts: Index) -> Index:
        """The vertex of the body nearest to each of these of the cloth at rest."""
        corners = self.body.triangles[self.under.triangles[verts]]
        gaps = np.linalg.norm(self.body.points[corners] - self.cloth.points[verts][:, None], axis=2)
        return corners[np.arange(len(verts)), gaps.argmin(axis=1)]

    def cloth_by(self, verts: list[int]) -> list[int]:
        """The vertices of the cloth that lay over these of the skin at rest."""
        rows = np.searchsorted(self.skin_under.verts, verts)
        triangles = self.skin_under.patches[rows, 0]
        return np.unique(self.cloth.triangles[triangles]).tolist()
