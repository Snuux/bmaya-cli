"""What a pose does to the skin at each place of a body: volume, bulging, creases, stretching.

Volume alone hides a swollen knee or a wing under the arm: what is lost on one side of the
joint is gained on the other. So bulging is measured on its own, as skin that stands farther
off the bones than it did in the bind pose. No maya import.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.bodyroles import SIDES, Body, unit
from bmaya_bridge.skinways import leaves_body

# Limbs first: an edge between a limb and the trunk belongs to the limb.
PLACES = (
    *(f"{place}_{side}" for place in ("fingers", "wrist", "elbow", "shoulder") for side in SIDES),
    *(f"{place}_{side}" for place in ("ankle", "knee", "hip") for side in SIDES),
    "neck",
    "spine",
)
JOINT_OF = {
    "shoulder": "arm",
    "elbow": "forearm",
    "wrist": "hand",
    "hip": "thigh",
    "knee": "shin",
    "ankle": "foot",
}
FEWEST = 12
# A bone holds the skin that faces away from it. The side of a hip faces the hand that hangs
# next to it, so the hand counts as this many times farther.
FACING = 0.15
WRONG_SIDE = 4.0
# The back of a thick waist faces away from a hanging arm too, and may be nearer to it than to
# the spine. Where another limb's bone is less than this many times farther, the way to the
# bone must stay in the body.
RIVAL = 2.5
CHOICES = 4
# Skin on the middle line is as near to one leg as to the other: it goes to the first of them.
TIE = 1e-4
BALL = {"shoulder": 2.0}
USUAL_BALL = 1.9
LEAST_FULL = 0.045
"""The skin in the ball holds this share of it at least, or its volume tells nothing: a patch on
one side of a joint is a flat bowl that any bend empties. Limbs hold 0.06 and more."""
NEAREST = 12
# Shares of a place's skin or edges taken as its worst part.
WORST_SKIN = 0.03
WORST_EDGES = 0.02
SHORT_EDGE = 0.25
# Shares of the size of the mesh: joints this near stand in one place, and the skull is at least
# this high over its joint.
SAME_PLACE = 1e-5
LEAST_SKULL = 0.005
SHOWN = 8


class Segment(NamedTuple):
    """A bone from a joint to a point, the joint `end` or a tip that goes with `start`. The
    half near each end belongs to a place."""

    start: int
    end: int
    tip: np.ndarray
    places: tuple[str, str]


class Cell(NamedTuple):
    """One place in one pose. `volume` is the percent that is left, None in a pose of another
    joint and where too little skin stands round the joint to tell; `bulge` how far the worst
    skin moved off its bones, in percent of the limb's radius; `crease` by how many degrees the
    sharpest edges folded; `stretch` how many times the worst edges grew. `worst` holds the
    vertices behind each measure, the worst first."""

    place: str
    pose: str
    volume: float | None
    bulge: float
    crease: float
    stretch: float
    worst: dict[str, list[int]]


def size_of(points: np.ndarray) -> float:
    """The diagonal of the box round the points."""
    return float(np.linalg.norm(np.ptp(points, axis=0)))


class Damage(NamedTuple):
    """A pose element by element: how much farther each vertex is from its bones, in scene units,
    by how many degrees each fold closed, how many times each edge grew."""

    off: np.ndarray
    folded: np.ndarray
    grown: np.ndarray


def segments_of(body: Body, points: np.ndarray) -> list[Segment]:
    at = np.array([joint.at for joint in body.joints])
    roles = body.roles
    size = size_of(points)
    found: list[Segment] = []

    def link(start: int, end: int, near: str, far: str) -> None:
        if np.linalg.norm(at[end] - at[start]) > SAME_PLACE * size:
            found.append(Segment(start, end, at[end], (near, far)))

    def tip(start: int, before: int, place: str) -> None:
        found.append(Segment(start, -1, 2.0 * at[start] - at[before], (place, place)))

    for side in SIDES:
        chain = ("clavicle", "arm", "forearm", "hand")
        places = ("shoulder", "shoulder", "elbow", "wrist")
        for index in range(3):
            start, end = (roles.get(f"{role}_{side}") for role in chain[index : index + 2])
            if start is not None and end is not None:
                link(start, end, *(f"{place}_{side}" for place in places[index : index + 2]))
        digits = [*body.fingers.get(side, []), body.thumbs.get(side, [])]
        for digit in filter(None, digits):
            link(roles[f"hand_{side}"], digit[0], f"wrist_{side}", f"wrist_{side}")
            for start, end in zip(digit, digit[1:], strict=False):
                link(start, end, f"fingers_{side}", f"fingers_{side}")
            tip(digit[-1], digit[-2], f"fingers_{side}")

        chain = ("pelvis", "thigh", "shin", "foot", "toe")
        places = ("hip", "hip", "knee", "ankle", "ankle")
        for index in range(4):
            start, end = (
                roles.get(f"{role}_{side}", roles.get(role)) for role in chain[index : index + 2]
            )
            if start is not None and end is not None:
                link(start, end, *(f"{place}_{side}" for place in places[index : index + 2]))
        toe, foot, shin = (roles.get(f"{role}_{side}") for role in ("toe", "foot", "shin"))
        if toe is not None and foot is not None:
            tip(toe, foot, f"ankle_{side}")
        elif foot is not None and shin is not None:
            reach = 0.5 * np.linalg.norm(at[foot] - at[shin]) * body.front
            found.append(Segment(foot, -1, at[foot] + reach, (f"ankle_{side}",) * 2))

    trunk = [roles["pelvis"]] if "pelvis" in roles else []
    trunk += [index for index in body.spine if index not in trunk]
    for start, end in zip(trunk, trunk[1:], strict=False):
        link(start, end, "spine", "spine")
    if body.spine:
        for role in ("neck", "clavicle_l", "clavicle_r"):
            if role in roles:
                link(body.spine[-1], roles[role], "spine", "spine")
    for start, end in zip(body.neck, body.neck[1:], strict=False):
        link(start, end, "neck", "neck")
    if body.neck:
        head = body.neck[-1]
        over = float((points @ body.up).max() - at[head] @ body.up)
        top = max(over, LEAST_SKULL * size)
        found.append(Segment(head, -1, at[head] + 0.8 * top * body.up, ("neck", "neck")))
    return found


def triangles_of(counts: np.ndarray, corners: np.ndarray) -> np.ndarray:
    """Every polygon as a fan."""
    starts = np.cumsum(counts) - counts
    out = []
    for size in np.unique(counts):
        first = starts[counts == size]
        for step in range(1, int(size) - 1):
            out.append(
                np.stack([corners[first], corners[first + step], corners[first + step + 1]], 1)
            )
    return np.concatenate(out)


def normals_of(points: np.ndarray, triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Unit normals and areas of the triangles."""
    a, b, c = (points[triangles[:, corner]] for corner in range(3))
    normals = np.cross(b - a, c - a)
    size = np.linalg.norm(normals, axis=1)
    return normals / size.clip(1e-12)[:, None], size / 2.0


def off_line(
    points: np.ndarray, start: np.ndarray, end: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """From the nearest point of a line's piece to each point, and how far along that is."""
    line = end - start
    along = ((points - start) @ line / max(float(line @ line), 1e-12)).clip(0.0, 1.0)
    return points - start - along[:, None] * line, along


def worst_level(values: np.ndarray, weights: np.ndarray, share: float) -> float:
    """The value that the worst `share` of the weight lies above."""
    order = np.argsort(values)
    summed = np.cumsum(weights[order])
    at = np.searchsorted(summed, (1.0 - share) * summed[-1])
    return float(values[order[min(at, len(order) - 1)]])


class Rims:
    """The volume of a piece of skin whose open rims are closed with fans."""

    def __init__(self, triangles: np.ndarray, count: int) -> None:
        self.triangles = triangles
        self.verts = np.unique(triangles)
        ways = np.concatenate([triangles[:, [k, (k + 1) % 3]] for k in range(3)])
        forth = ways[:, 0] * count + ways[:, 1]
        back = ways[:, 1] * count + ways[:, 0]
        open_edges = ways[~np.isin(forth, back)]

        owner: dict[int, int] = {}

        def top(vertex: int) -> int:
            while owner.setdefault(vertex, vertex) != vertex:
                vertex = owner[vertex]
            return vertex

        for start, end in open_edges.tolist():
            owner[top(start)] = top(end)
        labels = np.array([top(int(start)) for start in open_edges[:, 0]], dtype=int)
        self.rims = [open_edges[labels == label] for label in np.unique(labels)]

    def volume(self, points: np.ndarray) -> float:
        around = points - points[self.verts].mean(axis=0)
        a, b, c = (around[self.triangles[:, corner]] for corner in range(3))
        total = float(np.einsum("ni,ni->", a, np.cross(b, c)))
        for rim in self.rims:
            middle = around[rim[:, 0]].mean(axis=0)
            total += float(np.cross(around[rim[:, 1]], around[rim[:, 0]]).sum(axis=0) @ middle)
        return total / 6.0


class Homes:
    """A mesh in its bind pose with the bones of the body, and which bone each vertex is on."""

    def __init__(
        self, body: Body, points: np.ndarray, counts: np.ndarray, corners: np.ndarray
    ) -> None:
        self.body = body
        self.points = points
        self.same = SAME_PLACE * size_of(points)
        self.triangles = triangles_of(counts, corners)
        self.normals, self.areas = normals_of(points, self.triangles)
        whole = Rims(self.triangles, len(points)).volume(points)
        self.facing = -1.0 if whole < 0 else 1.0
        self.segments = segments_of(body, points)
        self.reach()

    def reach(self) -> None:
        """How far every vertex is from every bone, where along it, and whether the bone lies on
        the inner side of the skin; `behind` counts the others as farther."""
        outward = np.zeros_like(self.points)
        for corner in range(3):
            np.add.at(outward, self.triangles[:, corner], self.normals * self.areas[:, None])
        outward *= self.facing / np.linalg.norm(outward, axis=1).clip(1e-12)[:, None]

        self.gaps = np.empty((len(self.points), len(self.segments)))
        self.along = np.empty_like(self.gaps)
        self.inside = np.empty(self.gaps.shape, bool)
        for index, segment in enumerate(self.segments):
            start = np.array(self.body.joints[segment.start].at)
            offsets, self.along[:, index] = off_line(self.points, start, segment.tip)
            self.gaps[:, index] = np.linalg.norm(offsets, axis=1)
            least = FACING * self.gaps[:, index]
            self.inside[:, index] = (offsets * outward).sum(axis=1) > least
        behind = np.where(self.inside, self.gaps, WRONG_SIDE * self.gaps)
        self.behind = behind * (1.0 + TIE * np.arange(len(self.segments)))

    def rivals(self) -> np.ndarray:
        """(vertices, bones): the bones that are about as near as the nearest."""
        return self.inside & (self.behind < RIVAL * self.behind.min(axis=1, keepdims=True))

    def nearest(self, asked: np.ndarray | None = None) -> np.ndarray:
        """The nearest bone of every vertex, or the next one the skin is joined to when the way
        to that bone leaves the body. Between toes every way does: there the nearest stays.
        Looking along the ways is slow: of the vertices that are not `asked` the nearest one is
        taken as it is."""
        behind, inside = self.behind, self.inside
        home = behind.argmin(axis=1)
        near = behind[np.arange(len(home)), home]
        joined = np.eye(len(self.segments), dtype=bool)
        for index, others in enumerate(self.neighbours()):
            joined[index, others] = True
        rivals = (self.rivals() & ~joined[home]).any(axis=1)
        verts = np.flatnonzero(rivals if asked is None else rivals & asked)
        verts = verts[self.across(verts, home[verts])]

        order = np.argsort(behind[verts], axis=1, kind="stable")
        for place in range(1, min(CHOICES, len(self.segments))):
            bones = order[:, place]
            fine = inside[verts, bones] & (behind[verts, bones] < RIVAL * near[verts])
            fine[fine] = ~self.across(verts[fine], bones[fine])
            home[verts[fine]] = bones[fine]
            verts, order = verts[~fine], order[~fine]
        return home

    def across(self, verts: np.ndarray, bones: np.ndarray) -> np.ndarray:
        """Whether the way from each vertex to its bone leaves the body."""
        ends = np.empty((len(verts), 3))
        for index in np.unique(bones):
            own = bones == index
            segment = self.segments[index]
            points = self.points[verts[own]]
            start = np.array(self.body.joints[segment.start].at)
            ends[own] = points - off_line(points, start, segment.tip)[0]
        return leaves_body(self.points, self.triangles, self.facing * self.normals, verts, ends)

    def neighbours(self) -> list[list[int]]:
        """For every bone the bones it touches, itself first."""
        starts = [np.array(self.body.joints[segment.start].at) for segment in self.segments]
        found = []
        for index, segment in enumerate(self.segments):
            near = [index]
            for other, there in enumerate(self.segments):
                ends = [
                    (a, b) for a in (starts[index], segment.tip) for b in (starts[other], there.tip)
                ]
                if other != index and any(np.linalg.norm(a - b) < self.same for a, b in ends):
                    near.append(other)
            found.append(near)
        return found


class Skin(Homes):
    """A mesh in its bind pose, split into places, ready to be measured in poses."""

    def __init__(
        self, body: Body, points: np.ndarray, counts: np.ndarray, corners: np.ndarray
    ) -> None:
        super().__init__(body, points, counts, corners)
        self.areas_at = np.bincount(
            self.triangles.ravel(), np.repeat(self.areas / 3.0, 3), minlength=len(points)
        )
        self.split()
        self.find_edges()
        self.radius = {}
        self.rims: dict[str, Rims] = {}
        for place in self.places:
            self.cut(place)
        self.touching = self.neighbours()

    def split(self) -> None:
        """Gives every vertex its bone and the half of it, which belongs to a place."""
        rows = np.arange(len(self.points))
        self.home = self.nearest()
        self.depth = self.gaps[rows, self.home]
        far = self.along[rows, self.home] > 0.5
        order = {place: index for index, place in enumerate(PLACES)}
        halves = np.array([[order[place] for place in segment.places] for segment in self.segments])
        self.place_at = halves[self.home, far.astype(int)]
        self.places = {}
        for index, place in enumerate(PLACES):
            verts = np.flatnonzero(self.place_at == index)
            if len(verts) >= FEWEST:
                self.places[place] = verts

    def find_edges(self) -> None:
        """Edges with their rest lengths, and for those between two triangles the angle there."""
        count = len(self.points)
        ways = np.sort(
            np.concatenate([self.triangles[:, [k, (k + 1) % 3]] for k in range(3)]), axis=1
        )
        owners = np.tile(np.arange(len(self.triangles)), 3)
        keys = ways[:, 0] * count + ways[:, 1]
        order = np.argsort(keys, kind="stable")
        keys, owners, ways = keys[order], owners[order], ways[order]
        first = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]])
        shared = np.diff(np.r_[first, len(keys)])
        self.edges = ways[first]
        lengths = np.linalg.norm(
            self.points[self.edges[:, 0]] - self.points[self.edges[:, 1]], axis=1
        )
        self.lengths = np.maximum(lengths, SHORT_EDGE * np.median(lengths))
        self.edge_place = self.place_at[self.edges].min(axis=1)
        pairs = first[shared == 2]
        self.folds = self.edges[shared == 2]
        self.fold_place = self.edge_place[shared == 2]
        self.fold_length = lengths[shared == 2]
        self.pairs = np.stack([owners[pairs], owners[pairs + 1]], axis=1)
        self.angles = self.fold_angles(self.normals)

    def fold_angles(self, normals: np.ndarray) -> np.ndarray:
        cosines = (normals[self.pairs[:, 0]] * normals[self.pairs[:, 1]]).sum(axis=1)
        return np.degrees(np.arccos(cosines.clip(-1.0, 1.0)))

    def joint(self, place: str) -> int | None:
        """The joint a place bends at; the spine and the fingers have several."""
        part, _, side = place.partition("_")
        role = f"{JOINT_OF[part]}_{side}" if part in JOINT_OF else place
        return self.body.roles.get(role)

    def centre(self, place: str) -> np.ndarray | None:
        joint = self.joint(place)
        return None if joint is None else np.array(self.body.joints[joint].at)

    def cut(self, place: str) -> None:
        """The ball of skin round the joint whose volume is taken, and the limb's radius."""
        verts = self.places[place]
        self.radius[place] = float(np.median(self.depth[verts]))
        centre = self.centre(place)
        inside = np.zeros(len(self.points), bool)
        inside[verts] = True
        if centre is not None:
            ends = {
                index
                for index, segment in enumerate(self.segments)
                if place in segment.places
                or np.linalg.norm(segment.tip - centre) < self.same
                or np.linalg.norm(self.body.joints[segment.start].at - centre) < self.same
            }
            own = np.isin(self.home, list(ends))
            gaps = np.linalg.norm(self.points - centre, axis=1)
            near = float(np.sort(gaps[own])[:NEAREST].mean())
            self.radius[place] = max(near, 1e-6)
            reach = BALL.get(place.partition("_")[0], USUAL_BALL) * near
            inside = own & (gaps < reach)
            ball = 4.0 / 3.0 * np.pi * reach**3
        kept = self.triangles[inside[self.triangles].all(axis=1)]
        if len(kept) < FEWEST:
            return
        rims = Rims(kept, len(self.points))
        if centre is None or abs(rims.volume(self.points)) > LEAST_FULL * ball:
            self.rims[place] = rims

    def standing_off(self, posed: np.ndarray, moves: np.ndarray) -> np.ndarray:
        """How much farther each vertex is from the nearest bone round it, in scene units."""
        ends = []
        for segment in self.segments:
            carrier = segment.end if segment.end >= 0 else segment.start
            start = np.append(self.body.joints[segment.start].at, 1.0) @ moves[segment.start]
            ends.append((start[:3], (np.append(segment.tip, 1.0) @ moves[carrier])[:3]))
        out = np.zeros(len(posed))
        for index, near in enumerate(self.touching):
            own = np.flatnonzero(self.home == index)
            if not len(own):
                continue
            gaps = [np.linalg.norm(off_line(posed[own], *ends[other])[0], axis=1) for other in near]
            out[own] = np.min(gaps, axis=0) - self.depth[own]
        return out

    def damage(self, posed: np.ndarray, moves: np.ndarray) -> Damage:
        """`posed` are the vertices in a pose, `moves` what it did to the space round each joint,
        as `bodyposes.carried` gives it."""
        normals, _ = normals_of(posed, self.triangles)
        lengths = np.linalg.norm(posed[self.edges[:, 0]] - posed[self.edges[:, 1]], axis=1)
        return Damage(
            self.standing_off(posed, moves),
            self.fold_angles(normals) - self.angles,
            lengths / self.lengths,
        )

    def swelling(self, off: np.ndarray, place: str, verts: np.ndarray) -> np.ndarray:
        """How far the vertices moved off their bones, in percent of the limb's radius."""
        return 100.0 * off[verts] / np.maximum(self.depth[verts], self.radius[place])

    def measure(self, pose: Pose, posed: np.ndarray, moves: np.ndarray) -> list[Cell]:
        """The arguments are those of `damage`."""
        off, folded, grown = self.damage(posed, moves)
        cells = []
        for place, verts in self.places.items():
            bulge = self.swelling(off, place, verts)
            edges, folds = self.edges_of(place)
            worst = {
                "bulge": verts[np.argsort(-bulge)[:SHOWN]].tolist(),
                "stretch": first_of(self.edges[edges[np.argsort(-grown[edges])[:SHOWN]]]),
                "crease": first_of(self.folds[folds[np.argsort(-folded[folds])[:SHOWN]]]),
            }
            volume = None
            if place in pose.places and place in self.rims:
                rims = self.rims[place]
                volume = 100.0 * rims.volume(posed) / rims.volume(self.points)
                thin = self.swelling(off, place, rims.verts)
                worst["volume"] = rims.verts[np.argsort(thin)[:SHOWN]].tolist()
            cells.append(
                Cell(
                    place,
                    pose.name,
                    volume,
                    max(0.0, worst_level(bulge, self.areas_at[verts], WORST_SKIN)),
                    max(0.0, worst_level(folded[folds], self.fold_length[folds], WORST_EDGES)),
                    worst_level(grown[edges], self.lengths[edges], WORST_EDGES),
                    worst,
                )
            )
        return cells

    def edges_of(self, place: str) -> tuple[np.ndarray, np.ndarray]:
        """The edges of a place and its folds, as indices."""
        index = PLACES.index(place)
        return np.flatnonzero(self.edge_place == index), np.flatnonzero(self.fold_place == index)


def first_of(edges: np.ndarray) -> list[int]:
    return list(dict.fromkeys(edges.ravel().tolist()))[:SHOWN]


def pulls(
    skin: Skin, verts: list[int], weights: np.ndarray, moves: np.ndarray
) -> list[tuple[int, float]]:
    """The influences on these vertices with their mean weight, first the one that carries them
    farthest from where their own bone would."""
    rest = np.c_[skin.points[verts], np.ones(len(verts))]
    homes = np.array([skin.segments[index].start for index in skin.home[verts]])
    own = np.einsum("ni,nij->nj", rest, moves[homes])[:, :3]
    share = weights[verts]
    used = np.flatnonzero(share.max(axis=0) > 0.005)
    away = {}
    for index in used.tolist():
        there = (rest @ moves[index])[:, :3]
        away[index] = float((share[:, index] * np.linalg.norm(there - own, axis=1)).mean())
    order = sorted(used.tolist(), key=lambda index: (-away[index], -share[:, index].mean()))
    return [(index, float(share[:, index].mean())) for index in order]


def ways_from(skin: Skin, place: str) -> dict[str, np.ndarray]:
    """The sides of the joint a place bends at, each with the way it lies."""
    body = skin.body
    if skin.centre(place) is None:
        return {}
    ways = {"over": body.up, "under": -body.up, "front": body.front, "back": -body.front}
    side = place.rpartition("_")[2]
    if side in body.out:
        ways |= {"outer": body.out[side], "inner": -body.out[side]}
    return ways


def spot(skin: Skin, place: str, verts: list[int]) -> str:
    """Which side of the joint the vertices are on: under the shoulder is the armpit."""
    ways = ways_from(skin, place)
    if not ways:
        return ""
    offset = unit(skin.points[verts].mean(axis=0) - skin.centre(place))
    return max(ways, key=lambda name: float(ways[name] @ offset))


def verts_at(skin: Skin, place: str, side: str) -> np.ndarray:
    """The vertices of a place on one side of its joint."""
    ways = ways_from(skin, place)
    verts = skin.places[place]
    offsets = skin.points[verts] - skin.centre(place)
    nearest = np.argmax(offsets @ np.stack(list(ways.values()), axis=1), axis=1)
    return verts[nearest == list(ways).index(side)]
