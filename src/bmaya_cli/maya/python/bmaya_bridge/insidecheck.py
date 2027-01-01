"""Which parts of one mesh have gone into each other, where and how deep.

A vertex is under another part when the surface goes round it once more than its own corner
does. Under which one, and how deep, comes from the edges that go through triangles there: they
are where the surface went in. Parts that only touch are crossed by edges too, but nothing of
them is deep. In numpy, no scipy, no maya import.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.crossing import Pierced, Rounds, dot, pierced
from bmaya_bridge.nearest import Hits, Surface, on_triangles
from bmaya_bridge.sections import joined

SEEN = 5e-4
"""Less deep than this share of the mesh's size is a touch: 1 mm on a grown person."""
OPEN = 0.3
"""A piece whose holes are a bigger share of its surface than this has no inside."""
FACING = -0.3
"""The two sides of a crease look at each other: the cosine between them is under this."""
SAME_SPOT = 1e-6
"""Open edges this share of the mesh's size apart are one seam."""
INSIDE_TWO = 1.5
"""How many times the surface goes round a place in the flesh of two parts is over this."""
INTO_OWN = 0.15
"""In depths: this far under the skin the flesh of a part is looked for."""
ALONE = -1
SHEETS = 1 << 40
"""Added to the names of what went through sheets, which are counted apart from the patches."""
CROSSING = 1 << 41
"""Added to the names of edges through a sheet that cuts nothing off."""


class Deep(NamedTuple):
    """One row per place that is under another part: the vertex nearest to it, how deep, the place,
    where it came in, and the triangle there. `patch` joins the places that hang together, `under`
    names the patch on the other side; they are the same in a crease, and `under` is ALONE where
    nothing of the other side is inside. `whole` marks a piece that is inside all over."""

    verts: np.ndarray
    depths: np.ndarray
    spots: np.ndarray
    ways_out: np.ndarray
    triangles: np.ndarray
    patch: np.ndarray
    under: np.ndarray
    whole: np.ndarray


NOTHING = Deep(
    np.zeros(0, np.int64),
    np.zeros(0),
    np.zeros((0, 3)),
    np.zeros((0, 3)),
    np.zeros(0, np.int64),
    np.zeros(0, np.int64),
    np.zeros(0, np.int64),
    np.zeros(0, bool),
)


class Pairs(NamedTuple):
    """Rows of a patch and a triangle it went in through, which may be one of its own."""

    patches: np.ndarray
    triangles: np.ndarray


class Surfaces:
    """A mesh at rest: its pieces, which of them have an inside. `look` takes it in a pose."""

    def __init__(self, points: np.ndarray, triangles: np.ndarray) -> None:
        self.rest = np.asarray(points, dtype=np.float64)
        self.size = float(np.linalg.norm(np.ptp(self.rest, axis=0))) if len(self.rest) else 0.0
        self.least = SEEN * self.size
        self.seams = self._sewn(np.asarray(triangles, dtype=np.int64).reshape(-1, 3))
        welded = self.seams[triangles]
        real = (welded != np.roll(welded, 1, axis=1)).all(axis=1)
        self.numbers = np.flatnonzero(real)
        self.triangles = welded[real]
        self.shell_at = joined(self.triangles[:, [0, 1, 1, 2]].reshape(-1, 2), len(self.rest))
        self.shells = self.shell_at[self.triangles[:, 0]]

        self.edges, self.edge_of = edges_of(self.triangles)
        self.beside = faces_beside(self.edge_of, len(self.edges))
        self._cover_holes()

    def _sewn(self, triangles: np.ndarray) -> np.ndarray:
        """The first of the vertices that lie on one spot of a seam, for every vertex."""
        out = np.arange(len(self.rest))
        edges, edge_of = edges_of(triangles)
        single = np.bincount(edge_of.ravel(), minlength=len(edges)) == 1
        rim = np.unique(edges[single])
        if len(rim):
            cells = np.round(self.rest[rim] / max(SAME_SPOT * self.size, 1e-300))
            _, first, which = np.unique(cells, axis=0, return_index=True, return_inverse=True)
            out[rim] = rim[first][which.ravel()]
        return out

    def _cover_holes(self) -> None:
        """Lids over the holes, turned as the surface round them, so a neck cut off still has an
        inside. A piece that is mostly hole has none, nor one that another piece goes into
        through a hole: cloth."""
        count = len(self.rest)
        open_ones = np.bincount(self.edge_of.ravel(), minlength=len(self.edges)) == 1
        corner, face = np.nonzero(open_ones[self.edge_of].T)
        rim = np.stack(
            [self.triangles[face, (corner + 1) % 3], self.triangles[face, corner]], axis=1
        )
        label = joined(rim, count)[rim[:, 0]] if len(rim) else np.zeros(0, np.int64)
        names, self.hole_of = np.unique(label, return_inverse=True)
        self.rim = rim
        self.lids = np.column_stack([rim, count + self.hole_of]).astype(np.int64)
        self.holes = len(names)
        lid_shells = self.shell_at[rim[:, 0]] if len(rim) else np.zeros(0, np.int64)

        points = self._with_middles(self.rest)
        own = np.concatenate([self.triangles, self.lids])
        shells = np.concatenate([self.shells, lid_shells])
        corners = points[own] - points.mean(axis=0)
        areas = np.linalg.norm(
            np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1
        )
        volumes = dot(corners[:, 0], np.cross(corners[:, 1], corners[:, 2]))
        whole = np.bincount(shells, volumes, minlength=count)
        skin = np.bincount(self.shells, areas[: len(self.shells)], minlength=count)
        bare = np.bincount(lid_shells, areas[len(self.shells) :], minlength=count)

        solid = bare <= OPEN * skin
        if len(self.lids):
            met = pierced(Surface(points, self.lids), self.edges)
            through = lid_shells[met.triangles]
            other = self.shell_at[self.edges[met.edges, 0]] != through
            solid[through[other]] = False
        self.solid = solid[self.shells]
        self.solid_at = solid[self.shell_at]
        self.sheets = np.setdiff1d(self.shells, np.flatnonzero(solid))

        closing = np.concatenate([self.triangles[self.solid], self.lids[solid[lid_shells]]])
        inward = whole[np.concatenate([self.shells[self.solid], lid_shells[solid[lid_shells]]])] < 0
        closing[inward] = closing[inward][:, ::-1]
        self.closing = closing
        self.outward = np.where(whole[self.shells] < 0.0, -1.0, 1.0)

    def _with_middles(self, points: np.ndarray) -> np.ndarray:
        """The points and the middle of every hole."""
        if not self.holes:
            return points
        sizes = np.bincount(self.hole_of, minlength=self.holes)[:, None]
        sums = np.stack(
            [
                np.bincount(self.hole_of, points[self.rim[:, 0], axis], minlength=self.holes)
                for axis in range(3)
            ],
            axis=1,
        )
        return np.concatenate([points, sums / sizes])

    def look(self, points: np.ndarray) -> Deep:
        """Everything that is under another part, deeper than a touch."""
        points = np.asarray(points, dtype=np.float64)[self.seams]
        if not len(self.triangles):
            return NOTHING
        met = pierced(Surface(points, self.triangles), self.edges)
        return Look(self, points, met).found()


class Look:
    """One pose of `Surfaces`."""

    def __init__(self, mesh: Surfaces, points: np.ndarray, met: Pierced) -> None:
        self.mesh = mesh
        self.points = points
        self.met = met
        corners = points[mesh.triangles]
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        sizes = np.linalg.norm(normals, axis=1, keepdims=True)
        self.normals = mesh.outward[:, None] * normals / np.where(sizes > 0.0, sizes, 1.0)
        self.crossed = np.zeros(len(mesh.edges), bool)
        self.crossed[met.edges] = True
        self.rounds = None
        if len(mesh.closing):
            self.rounds = Rounds(Surface(mesh._with_middles(points), mesh.closing))

    def found(self) -> Deep:
        under = self.buried()
        parts = [self.pieces_inside(under)]
        if len(self.met.edges):
            patch = self.patches(under)
            pairs = self.pairs(patch)
            parts += self.depths(patch, pairs)
            parts.append(self.between())
            parts += self.through_sheets(under)
        whole = stacked(parts)
        kept = whole.depths > self.mesh.least
        kept[kept] = self.through_flesh(Deep._make(column[kept] for column in whole))
        return Deep._make(column[kept] for column in whole)

    def through_flesh(self, told: Deep) -> np.ndarray:
        """Whether the way out goes through the flesh of both parts. Where two sides lie on each
        other it does not: they are in each other by a hair, and the way goes along them. A piece
        of its own may be as thin as cloth, so it is not asked."""
        mesh = self.mesh
        out = np.ones(len(told.verts), bool)
        own = mesh.shell_at[told.verts] == mesh.shells[told.triangles]
        asked = np.flatnonzero(own & mesh.solid_at[told.verts])
        if len(asked):
            halfway = (told.spots[asked] + told.ways_out[asked]) / 2.0
            # The way out of a fingertip runs along its own skin: a little under it is flesh.
            deeper = INTO_OWN * told.depths[asked, None] * self.facing()[told.verts[asked]]
            out[asked] = self.rounds.of(halfway - deeper) > INSIDE_TWO
        return out

    def facing(self) -> np.ndarray:
        """The way the skin looks at every vertex."""
        corners = self.mesh.triangles.ravel()
        sums = np.stack(
            [
                np.bincount(corners, np.repeat(side, 3), minlength=len(self.points))
                for side in self.normals.T
            ],
            axis=1,
        )
        sizes = np.linalg.norm(sums, axis=1, keepdims=True)
        return sums / np.where(sizes > 0.0, sizes, 1.0)

    def covered(self, spots: np.ndarray, solid: np.ndarray) -> np.ndarray:
        """Which places lie in the flesh of another part. Those on a piece with an inside have
        their own corner of it round them already."""
        if self.rounds is None:
            return np.zeros(len(spots), bool)
        return self.rounds.of(spots) >= np.where(solid, 1.0, 0.5)

    def buried(self) -> np.ndarray:
        """Goes from the crossed edges on, as long as it finds vertices under something; of a piece
        that nothing crosses one vertex tells."""
        mesh = self.mesh
        under = np.zeros(len(self.points), bool)
        known = np.zeros(len(self.points), bool)
        free = mesh.edges[~self.crossed]
        cut = np.zeros(len(self.points), bool)
        cut[mesh.shell_at[mesh.edges[self.met.edges].ravel()]] = True
        cut[mesh.shells[self.met.triangles]] = True
        shells = np.unique(mesh.shells)
        asked = np.concatenate(
            [
                mesh.edges[self.met.edges].ravel(),
                mesh.triangles[self.met.triangles].ravel(),
                shells[~cut[shells]] if len(shells) > 1 else shells[:0],
            ]
        )
        while len(asked):
            asked = np.unique(asked)
            known[asked] = True
            under[asked] = self.covered(self.points[asked], mesh.solid_at[asked])
            reached = under[free]
            asked = np.concatenate([free[reached[:, 0], 1], free[reached[:, 1], 0]])
            asked = asked[~known[asked]]
        return under

    def patches(self, under: np.ndarray) -> np.ndarray:
        """A name for every vertex under something, the same for those that hang together."""
        edges = self.mesh.edges[~self.crossed]
        label = joined(edges[under[edges].all(axis=1)], len(under))
        return np.where(under, label, ALONE)

    def pairs(self, patch: np.ndarray) -> Pairs:
        """Every patch with the triangles it went in through, seen from the edges of the patch
        and from the edges of the other part."""
        mesh, met = self.mesh, self.met
        solid = np.flatnonzero(mesh.solid[met.triangles])
        edges, triangles, spots = met.edges[solid], met.triangles[solid], met.spots[solid]
        patches, others = [], []

        # Rows go along every edge, so the first and the last of an edge are nearest to its ends.
        first = np.r_[True, edges[1:] != edges[:-1]] if len(edges) else np.zeros(0, bool)
        last = np.r_[first[1:], True] if len(edges) else first
        for end, rows in ((0, np.flatnonzero(first)), (1, np.flatnonzero(last))):
            verts = mesh.edges[edges[rows], end]
            behind = self.behind(verts, spots[rows], triangles[rows])
            kept = behind & (patch[verts] != ALONE)
            patches.append(patch[verts[kept]])
            others.append(triangles[rows[kept]])

        for side in range(2):
            beside = mesh.beside[met.edges, side]
            fits = (beside != ALONE) & mesh.solid[beside]
            for corner in range(3):
                verts = mesh.triangles[met.triangles, corner]
                rows = np.flatnonzero(fits & (patch[verts] != ALONE))
                behind = self.behind(verts[rows], met.spots[rows], beside[rows])
                patches.append(patch[verts[rows[behind]]])
                others.append(beside[rows[behind]])
        both = np.unique(
            np.stack([np.concatenate(patches), np.concatenate(others)], axis=1), axis=0
        )
        return Pairs(both[:, 0], both[:, 1])

    def behind(self, verts: np.ndarray, spots: np.ndarray, triangles: np.ndarray) -> np.ndarray:
        return dot(self.points[verts] - spots, self.normals[triangles]) < 0.0

    def depths(self, patch: np.ndarray, pairs: Pairs) -> list[Deep]:
        """How far every vertex of a patch is from the surface it went under."""
        mesh = self.mesh
        corner_patch = patch[mesh.triangles]
        order = np.argsort(patch, kind="stable")
        names = patch[order]
        out = []
        for name in np.unique(pairs.patches).tolist():
            verts = order[np.searchsorted(names, name) : np.searchsorted(names, name, "right")]
            entry = pairs.triangles[pairs.patches == name]
            met = np.setdiff1d(corner_patch[entry], [ALONE])
            own = (corner_patch == name).any(axis=1)
            others = np.setdiff1d(met, [name])
            far = np.isin(corner_patch, others).any(axis=1) & ~own & mesh.solid
            hits = self.closest(self.points[verts], np.union1d(entry, np.flatnonzero(far)))
            if name in met:
                self.past_own(verts, entry, hits)
                folded = np.flatnonzero(own & mesh.solid)
                hits = self.across(verts, folded, hits)
            out.append(
                Deep(
                    verts,
                    hits.distances,
                    self.points[verts],
                    hits.points,
                    hits.triangles,
                    np.full(len(verts), name),
                    corner_patch[hits.triangles].max(axis=1),
                    np.zeros(len(verts), bool),
                )
            )
        return out

    def closest(self, spots: np.ndarray, triangles: np.ndarray) -> Hits:
        hits = Surface(self.points, self.mesh.triangles[triangles]).closest(spots)
        return hits._replace(triangles=triangles[hits.triangles])

    def past_own(self, verts: np.ndarray, entry: np.ndarray, hits: Hits) -> None:
        """A crease may go in through a triangle of the vertex itself, which is no way out of the
        other side: takes the next one."""
        corners = self.mesh.triangles
        for row in np.flatnonzero((corners[hits.triangles] == verts[:, None]).any(axis=1)):
            others = entry[(corners[entry] != verts[row]).all(axis=1)]
            if not len(others):
                continue
            spots = np.repeat(self.points[verts[row]][None], len(others), axis=0)
            places, shares = on_triangles(spots, self.points[corners[others]])
            gaps = np.linalg.norm(places - spots, axis=1)
            best = int(gaps.argmin())
            found = gaps[best], places[best], others[best], shares[best]
            for column in range(len(hits)):
                hits[column][row] = found[column]

    def across(self, verts: np.ndarray, folded: np.ndarray, hits: Hits) -> Hits:
        """In a crease the other side belongs to the same patch: it is the one that looks the
        other way. The triangles are searched by the axis they face most."""
        normals = self.facing()[verts]
        main = np.abs(self.normals[folded]).argmax(axis=1)
        sign = np.take_along_axis(self.normals[folded], main[:, None], axis=1)[:, 0] > 0.0
        for way in range(6):
            some = folded[(main == way // 2) & (sign == bool(way % 2))]
            if not len(some):
                continue
            found = self.closest(self.points[verts], some)
            closer = dot(self.normals[found.triangles], normals) < FACING
            closer &= found.distances < hits.distances
            for column in range(len(hits)):
                hits[column][closer] = found[column][closer]
        return hits

    def between(self) -> Deep:
        """Edges that go into a part and out again with no vertex inside it."""
        mesh, met = self.mesh, self.met
        kept = np.flatnonzero(mesh.solid[met.triangles])
        edges = met.edges[kept]
        rows = np.flatnonzero(edges[1:] == edges[:-1])
        if not len(rows):
            return NOTHING
        one, two = kept[rows], kept[rows + 1]
        spots = (met.spots[one] + met.spots[two]) / 2.0
        ends = mesh.edges[met.edges[one]]
        under = self.covered(spots, mesh.solid_at[ends[:, 0]])
        one, two, spots, ends = one[under], two[under], spots[under], ends[under]
        if not len(one):
            return NOTHING

        gaps, ways, triangles = [], [], []
        for rows in (one, two):
            normals, apart = self.normals[met.triangles[rows]], met.spots[rows] - spots
            high = dot(apart, normals)
            gaps.append(np.abs(high))
            ways.append(spots + high[:, None] * normals)
            triangles.append(met.triangles[rows])
        nearer = gaps[1] < gaps[0]
        shares = (met.shares[one] + met.shares[two]) / 2.0
        verts = np.where(shares > 0.5, ends[:, 1], ends[:, 0])
        # No patch has these names: every edge stands for itself.
        names = len(self.points) + met.edges[one]
        return Deep(
            verts,
            np.where(nearer, gaps[1], gaps[0]),
            spots,
            np.where(nearer[:, None], ways[1], ways[0]),
            np.where(nearer, triangles[1], triangles[0]),
            names,
            np.full(len(one), ALONE),
            np.zeros(len(one), bool),
        )

    def pieces_inside(self, under: np.ndarray) -> Deep:
        """Pieces that are inside another one all over, and nothing crosses them."""
        mesh = self.mesh
        cut = np.zeros(len(self.points), bool)
        cut[mesh.shell_at[mesh.edges[self.met.edges].ravel()]] = True
        cut[mesh.shells[self.met.triangles]] = True
        used = np.unique(mesh.triangles)
        verts = used[under[used] & ~cut[mesh.shell_at[used]]]
        out = [NOTHING]
        for shell in np.unique(mesh.shell_at[verts]).tolist():
            own = verts[mesh.shell_at[verts] == shell]
            others = np.flatnonzero(mesh.solid & (mesh.shells != shell))
            hits = self.closest(self.points[own], others)
            out.append(
                Deep(
                    own,
                    hits.distances,
                    self.points[own],
                    hits.points,
                    hits.triangles,
                    np.full(len(own), shell),
                    np.full(len(own), ALONE),
                    np.ones(len(own), bool),
                )
            )
        return stacked(out)

    def through_sheets(self, under: np.ndarray) -> list[Deep]:
        """A sheet has no inside, so of what it cuts in two the smaller side counts as gone
        through. Where the sheet itself is under the skin, that has told it already."""
        mesh, met = self.mesh, self.met
        rows = np.flatnonzero(~mesh.solid[met.triangles])
        told = under[mesh.triangles[met.triangles[rows]]].any(axis=1)
        told |= under[mesh.edges[met.edges[rows]]].any(axis=1)
        rows = rows[~told]
        if not len(rows):
            return []
        cut = np.zeros(len(mesh.edges), bool)
        cut[met.edges[rows]] = True
        label = joined(mesh.edges[~cut], len(self.points))
        sizes = np.bincount(label)
        sides = label[mesh.edges[met.edges[rows]]]
        other = sides[:, ::-1]
        lesser = np.unique(sides[(sides != other) & (sizes[sides] <= sizes[other])])
        corner_label = np.where(np.isin(label, lesser), label, ALONE)[mesh.triangles]

        out = [self.crossing(rows[~np.isin(sides, lesser).any(axis=1)])]
        for name in lesser.tolist():
            verts = np.flatnonzero(label == name)
            entry = np.unique(met.triangles[rows[(sides == name).any(axis=1)]])
            across = np.setdiff1d(corner_label[entry], [ALONE, name])
            far = np.flatnonzero(np.isin(corner_label, across).any(axis=1))
            hits = self.closest(self.points[verts], np.union1d(entry, far))
            under = corner_label[hits.triangles].max(axis=1)
            out.append(
                Deep(
                    verts,
                    hits.distances,
                    self.points[verts],
                    hits.points,
                    hits.triangles,
                    np.full(len(verts), SHEETS + name),
                    np.where(under == ALONE, ALONE, SHEETS + under),
                    np.zeros(len(verts), bool),
                )
            )
        return out

    def crossing(self, rows: np.ndarray) -> Deep:
        """Edges through a sheet that does not cut anything off: how far the nearer end is past
        it."""
        mesh, met = self.mesh, self.met
        triangles = met.triangles[rows]
        ends = mesh.edges[met.edges[rows]]
        heights = np.abs(
            np.stack(
                [
                    dot(self.points[ends[:, end]] - met.spots[rows], self.normals[triangles])
                    for end in range(2)
                ],
                axis=1,
            )
        )
        nearer = heights.argmin(axis=1)
        verts = ends[np.arange(len(rows)), nearer]
        return Deep(
            verts,
            heights.min(axis=1, initial=np.inf),
            self.points[verts],
            met.spots[rows],
            triangles,
            CROSSING + mesh.shell_at[verts],
            np.full(len(rows), ALONE),
            np.zeros(len(rows), bool),
        )


def stacked(parts: list[Deep]) -> Deep:
    columns = range(len(Deep._fields))
    return Deep._make(np.concatenate([part[column] for part in parts]) for column in columns)


def edges_of(triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The edges, each once, and for every triangle the three that start at its corners."""
    sides = np.sort(np.stack([triangles, np.roll(triangles, -1, axis=1)], axis=2), axis=2)
    edges, which = np.unique(sides.reshape(-1, 2), axis=0, return_inverse=True)
    return edges, which.reshape(-1, 3)


def faces_beside(edge_of: np.ndarray, count: int) -> np.ndarray:
    """Two of the triangles at every edge, ALONE where there is no second."""
    out = np.full((count, 2), ALONE)
    faces = np.arange(len(edge_of))
    for corner in range(3):
        edges = edge_of[:, corner]
        out[edges, 0] = np.maximum(out[edges, 0], faces)
    for corner in range(3):
        edges = edge_of[:, corner]
        second = out[edges, 0] != faces
        out[edges[second], 1] = faces[second]
    return out
