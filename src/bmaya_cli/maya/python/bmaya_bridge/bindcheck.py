"""What will spoil a skin before it is made: joints beside their limbs, bends with too few edge
loops, joints in one place, sides that differ. No maya import."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, NamedTuple

import numpy as np

from bmaya_bridge import meshcheck, sections, skeleton, topology
from bmaya_bridge.bodyroles import HELPER, Body, words
from bmaya_bridge.limbcheck import Limbs, Stand, rows_across

ASIDE = 0.6
"""How far to the side a joint may stand, as a share of the way to the skin. Three finished
bodies and the built ones stay under 0.4, and their spines keep to the middle."""
ASIDE_TRUNK = 0.3
TRUNK = ("spine", "neck")
OFF = {"shoulder": 0.6, "elbow": 0.6, "wrist": 0.6, "knee": 0.75, "ankle": 0.6, "finger": 0.8}
"""The same in any direction. A knee may stand to the front and a finger joint to the back of the
hand; hips, knuckles, the spine and the neck have no middle to keep to but that of their sides."""
INSIDE = 0.5
"""A point round which the skin turns less than this is outside."""
LOOPS_NEEDED = 3
BENDS = {"elbow": 140, "knee": 140, "finger": 90}
"""How far each bends in `bmaya skin --bend`, in degrees."""
IN_LOOPS = 0.75
ALONG = 0.5
TIGHT = 1.5
"""Three loops this close together, in radii of the limb, were made for a bend."""
SAME_PLACE = 0.002
"""Joints closer than this share of the body stand in one place."""
RIM = 2.0
"""An open rim closer to a joint than this many radii of the limb, or than half its shorter bone,
is the end of the mesh."""
TWIN = 0.005
"""How far a joint or a vertex may be from the mirror image of its twin, as a share of the body."""
MOSTLY = 0.8
"""With fewer vertices that have a twin the body is uneven on purpose."""
THICKER = 1.25
STRAIGHT = 0.98
"""The body faces along an axis of the world when its left does by this cosine."""


class Finding(NamedTuple):
    """`score` puts the findings in order, 1 is where they start to matter. `data` is told as it
    is; lengths and places in it are in the unit of the mesh. `ring` holds the vertex pairs of
    the edges that a missing loop would cut. Normals belong to no joint: -1."""

    issue: str
    joint: int
    score: float
    data: dict[str, Any]
    ring: np.ndarray | None = None


class Mirror(NamedTuple):
    """The plane between the two sides of a body and the twin of each joint. `even` says that
    the mesh has the same shape on both."""

    axis: int
    at: float
    even: bool
    twins: dict[int, int]

    def image(self, spot: np.ndarray) -> np.ndarray:
        out = spot.copy()
        out[self.axis] = 2.0 * self.at - spot[self.axis]
        return out


class Bench:
    """A body on its skeleton, with everything the checks ask more than once."""

    def __init__(self, body: Body, points: np.ndarray, faces: Sequence[Sequence[int]]) -> None:
        self.body = body
        self.points = points
        self.faces = faces
        self.triangles = np.array(
            [(face[0], face[k], face[k + 1]) for face in faces for k in range(1, len(face) - 1)]
        )
        self.size = float(np.ptp(points, axis=0).max())
        self.limbs = Limbs(body, points, self.triangles)
        self.at = self.limbs.at
        self.notes: list[str] = []
        owners = topology.edge_faces(faces)
        rim = {vertex for edge, near in owners.items() if len(near) == 1 for vertex in edge}
        self.rim = np.array(sorted(rim), int)
        self.stands: dict[int, Stand] = {}
        self.bare: set[int] = set()
        """Joints of limbs that the mesh does not cover far enough to judge them."""
        for place in self.limbs.places:
            stand = self.limbs.stand(place)
            if stand is None or self.cut_off(stand):
                self.bare.add(place.joint)
            else:
                self.stands[place.joint] = stand

    def cut_off(self, stand: Stand) -> bool:
        """Whether the mesh ends by the joint, like the sleeve of a shirt or a body without
        hands: there is no telling where the middle of the limb would be."""
        place, here = stand.place, self.at[stand.place.joint]
        gone = float(np.linalg.norm(stand.middle - here))
        ends = [place.before, *([place.after] if place.after >= 0 else [])]
        bone = min(float(np.linalg.norm(self.at[end] - here)) for end in ends)
        return self.to_rim(place.joint) < max(RIM * stand.radius, RIM * gone, bone / 2.0)

    def to_rim(self, joint: int) -> float:
        if not len(self.rim):
            return math.inf
        gaps = np.linalg.norm(self.points[self.rim] - self.at[joint], axis=1)
        return float(gaps.min())

    def name(self, joint: int) -> str:
        return self.body.joints[joint].name

    def findings(self) -> list[Finding]:
        """The worst first. A joint that has to move is not judged for anything else yet."""
        mirror = self.mirror()
        moving = self.misplaced(mirror)
        gone = {one.joint for one in moving}
        found = [self.like_twin(one, gone, mirror) for one in moving] if mirror else moving
        doubled = self.in_one_place()
        rest = [*self.stiff_bends(gone), *doubled, *self.reversed_normals()]
        gone |= {one.joint for one in doubled}
        if mirror:
            twins = {joint for joint in gone if mirror.twins.get(joint) in gone}
            spoken = gone | {mirror.twins.get(joint, -1) for joint in gone - twins}
            rest += [one for one in self.uneven(mirror) if one.joint not in spoken]
        return sorted([*found, *rest], key=lambda one: -one.score)

    def known(self) -> list[int]:
        """The joints that must stand in flesh. The last one of a finger may only mark its tip."""
        body = self.body
        tubes = {place.joint for place in self.limbs.places}
        fingers = {joint for chains in body.fingers.values() for chain in chains for joint in chain}
        fingers |= {joint for chain in body.thumbs.values() for joint in chain}
        rest = {*body.roles.values(), *body.spine, *body.neck}
        return sorted(tubes | (rest - fingers))

    def misplaced(self, mirror: Mirror | None) -> list[Finding]:
        known = self.known()
        turns = np.abs(sections.turns_round(self.points, self.triangles, self.at[known]))
        found = []
        for joint, inside in zip(known, turns >= INSIDE, strict=True):
            stand = self.stands.get(joint)
            if stand is None:
                if not inside:
                    found += self.out_alone(joint)
                continue
            to, aside = stand.middle, stand.aside / ASIDE
            if stand.place.kind in TRUNK:
                to = self.between_sides(stand, mirror)
                aside = float(np.linalg.norm(self.at[joint] - to)) / (stand.radius * ASIDE_TRUNK)
            gone = float(np.linalg.norm(self.at[joint] - to))
            data = {"off": gone, "to": to}
            if not inside and not self.walled(joint, stand.way):
                found.append(Finding("outside", joint, 3.0 + min(gone / stand.radius, 3.0), data))
            elif self.in_other_finger(stand):
                found.append(Finding("wrong finger", joint, 3.0, data))
            else:
                over = max(aside, stand.off / OFF.get(stand.place.kind, math.inf))
                if stand.place.kind == "knuckle" and self.beside(stand):
                    over = max(over, 2.9)
                if over > 1.0:
                    found.append(Finding("aside", joint, min(over, 2.9), data))
        return found

    def between_sides(self, stand: Stand, mirror: Mirror | None) -> np.ndarray:
        """Where a joint of the trunk goes: only sideways, since a spine runs along the back."""
        here = self.at[stand.place.joint]
        if mirror and mirror.even:
            return (here + mirror.image(here)) / 2.0
        left = sections.unit(stand.place.side)
        return here + ((stand.middle - here) @ left) * left

    def walled(self, joint: int, way: np.ndarray) -> bool:
        cut = sections.outlines(self.points, self.triangles, self.at[joint], way)
        return sections.walled(cut, self.at[joint])

    def beside(self, stand: Stand) -> bool:
        """A chain of finger joints that stands a finger's radius from its finger and more."""
        return float(np.linalg.norm(stand.place.shift)) >= stand.radius

    def in_other_finger(self, stand: Stand) -> bool:
        if stand.place.kind != "finger" or not self.beside(stand):
            return False
        here = self.at[stand.place.joint]
        cut = sections.outlines(self.points, self.triangles, here, stand.way)
        return any(sections.holds(one, here) for one in cut)

    def out_alone(self, joint: int) -> list[Finding]:
        """A joint in no limb: how far the skin is, and the middle of the flesh behind it. Past
        an open rim the mesh just ends, like the arms of a pair of hands."""
        over = self.body.joints[joint].parent
        here = self.at[joint]
        if over < 0 or joint in self.bare or self.walled(joint, here - self.at[over]):
            return []
        bone = float(np.linalg.norm(here - self.at[over]))
        nearest = int(np.linalg.norm(self.points - here, axis=1).argmin())
        near = self.points[nearest]
        gap = float(np.linalg.norm(near - here))
        if gap > bone or gap < 1e-6 or self.to_rim(joint) < RIM * gap:
            return []
        way = (near - here) / gap
        cut = sections.outlines(self.points, self.triangles, here, sections.across(way))
        ahead = np.sort(np.concatenate([sections.crossings(one, here, way) for one in cut] or [[]]))
        ahead = ahead[ahead > 0.0]
        if len(ahead) < 2:
            return []
        deep = float(ahead[0] + min(ahead[1] - ahead[0], bone) / 2.0)
        data = {"off": deep, "to": here + deep * way}
        return [Finding("outside", joint, 3.0 + min(gap / bone, 1.0), data)]

    def stiff_bends(self, gone: set[int]) -> list[Finding]:
        neighbours: dict[int, set[int]] = defaultdict(set)
        for face in self.faces:
            for here, after in zip(face, [*face[1:], face[0]], strict=True):
                neighbours[here].add(after)
                neighbours[after].add(here)
        few = []
        for stand in self.stands.values():
            if stand.place.kind in BENDS and stand.place.joint not in gone:
                rows = rows_across(self.points, neighbours, stand)
                if rows is not None and rows < LOOPS_NEEDED:
                    few.append((stand, rows))
        if not few:
            return []

        points = [(float(x), float(y), float(z)) for x, y, z in self.points]
        loops = topology.loops(points, self.faces)
        found, bare = [], []
        for stand, rows in few:
            along = self.loops_along(stand, loops)
            if not self.in_loops(stand, along):
                bare.append((stand, rows))
                continue
            joint = stand.place.joint
            data: dict[str, Any] = {
                "loops": int(rows),
                "bend": BENDS[stand.place.kind],
                "at": stand.middle,
            }
            made = made_for_bend(stand, [np.array(loop.center) for loop in along])
            if made is not None:
                data["loops_at"] = made
            found.append(Finding("loops", joint, 2.5 - rows / 2.0, data, self.edges_along(stand)))
        if bare:
            names = [self.name(stand.place.joint) for stand, _ in bare]
            self.notes.append(self.coarse(names, min(rows for _, rows in bare)))
        return found

    def coarse(self, names: list[str], least: float) -> str:
        """What is said of bends with few vertices where no edge loop could be added."""
        quads = sum(len(face) == 4 for face in self.faces) >= MOSTLY * len(self.faces)
        why = "its edges do not run in rings round the limb" if quads else "it is made of triangles"
        return (
            f"the mesh is too coarse to bend round at {skeleton.some(names)}: only {least:g} "
            f"row{'' if least == 1 else 's'} of vertices at the joint, {LOOPS_NEEDED} are needed. "
            "Such a joint bends at a corner, and no weights change that. One cut does not add a "
            f"row there, for {why}: it takes a new mesh, so tell the user and go on"
        )

    def edges_along(self, stand: Stand) -> np.ndarray:
        """The cut edges that run along the limb; when a loop lies in the plane, not its own."""
        ends = stand.outline.edges
        lines = self.points[ends[:, 1]] - self.points[ends[:, 0]]
        lean = np.abs(lines @ stand.way) / np.maximum(np.linalg.norm(lines, axis=1), 1e-9)
        return ends[lean > ALONG]

    def in_loops(self, stand: Stand, along: list[topology.Loop]) -> bool:
        """Whether the skin at a joint is built of loops; a scan may have one by accident."""
        if stand.outline is None:
            return False
        held = {vertex for loop in along for vertex in loop.ids}
        verts = {int(vertex) for vertex in np.unique(stand.outline.edges)}
        return len(verts & held) >= IN_LOOPS * len(verts)

    def loops_along(self, stand: Stand, loops: list[topology.Loop]) -> list[topology.Loop]:
        """The loops round the two bones of a joint."""
        place, here = stand.place, self.at[stand.place.joint]
        ends = [self.at[place.before]]
        if place.after >= 0:
            ends.append(self.at[place.after])
        low = 0.0 if place.after >= 0 else -1.0  # past the last joint the finger goes on
        found = []
        for loop in loops:
            for end in ends:
                line = end - here
                share = float((np.array(loop.center) - here) @ line / (line @ line))
                aside = np.linalg.norm(np.array(loop.center) - here - share * line)
                even = abs(np.array(loop.normal) @ sections.unit(line)) > topology.STACKED
                close = aside < stand.radius and loop.radius < 2.0 * stand.radius
                if low <= share <= 1.0 and close and even:
                    found.append(loop)
                    break
        return found

    def in_one_place(self) -> list[Finding]:
        """Two joints that share a place share the flesh, unless one only helps the other."""
        joints = self.body.joints
        known = {*self.known(), *(place.joint for place in self.limbs.places)}
        real = [
            index
            for index, joint in enumerate(joints)
            if joint.skins and not joint.rides and not HELPER.search(words(joint.name))
        ]
        found = []
        for number, one in enumerate(real):
            for other in real[number + 1 :]:
                if one not in known and other not in known:
                    continue
                if joints[one].parent < 0 or joints[other].parent < 0:
                    continue
                if np.linalg.norm(self.at[one] - self.at[other]) < SAME_PLACE * self.size:
                    data = {"with": self.name(one), "at": self.at[other]}
                    found.append(Finding("one place", other, 1.4, data))
        return found

    def reversed_normals(self) -> list[Finding]:
        points = [(float(x), float(y), float(z)) for x, y, z in self.points]
        wound = meshcheck.winding(points, [list(face) for face in self.faces])
        data = {"faces": wound.flipped, "shells": wound.inward}
        told = {key: count for key, count in data.items() if count}
        return [Finding("normals", -1, 2.0, told)] if told else []

    def mirror(self) -> Mirror | None:
        """The plane between the sides, by the joints that have a twin by name."""
        names = [joint.name for joint in self.body.joints]
        number = {name: index for index, name in enumerate(names)}
        pairs = skeleton.pairs(names)[0]
        if not pairs or len(number) < len(names):
            return None
        left = np.cross(self.body.up, self.body.front)
        axis = int(np.abs(left).argmax())
        if abs(left[axis]) < STRAIGHT:
            self.notes.append("the body faces between two axes, so its sides were not compared")
            return None

        ends = [(number[one], number[other]) for one, other in pairs]
        at = float(np.median([(self.at[a][axis] + self.at[b][axis]) / 2.0 for a, b in ends]))
        points = [(float(x), float(y), float(z)) for x, y, z in self.points]
        lonely = meshcheck.symmetry(points, axis, at, TWIN * self.size).unmatched
        even = lonely <= (1.0 - MOSTLY) * len(points)
        if lonely:
            told = f"{lonely} of {len(points)} vertices have no twin on the other side, so "
            told += "weights mirrored there are a guess"
            if not even:
                told += "; the joints of the sides were not compared"
            self.notes.append(told)
        return Mirror(axis, at, even, dict(ends) | {b: a for a, b in ends})

    def like_twin(self, one: Finding, gone: set[int], mirror: Mirror) -> Finding:
        """Beside a twin that stands well the place to go to is the mirror image of the twin."""
        twin = mirror.twins.get(one.joint)
        if not mirror.even or twin is None or twin in gone:
            return one
        to = mirror.image(self.at[twin])
        off = float(np.linalg.norm(to - self.at[one.joint]))
        if off < TWIN * self.size:
            return one
        return one._replace(data={**one.data, "off": off, "to": to, "like": self.name(twin)})

    def uneven(self, mirror: Mirror) -> list[Finding]:
        joints = self.uneven_joints(mirror) if mirror.even else []
        told = {one.joint for one in joints}
        return [*joints, *(one for one in self.uneven_limbs(mirror) if one.joint not in told)]

    def uneven_limbs(self, mirror: Mirror) -> list[Finding]:
        """A limb thicker than the other one."""
        found = []
        for joint, stand in self.stands.items():
            other = self.stands.get(mirror.twins.get(joint, -1))
            if other is None or joint > other.place.joint:
                continue
            thick = max(stand.radius, other.radius) / min(stand.radius, other.radius)
            both = stand.outline is not None and other.outline is not None
            if both and thick > THICKER:
                twin = self.name(other.place.joint)
                data = {"twin": twin, "radius": [stand.radius, other.radius]}
                found.append(Finding("sides", joint, min(thick / THICKER, 2.0), data))
        return found

    def away(self, joint: int) -> float:
        return self.stands[joint].off if joint in self.stands else 0.0

    def uneven_joints(self, mirror: Mirror) -> list[Finding]:
        """Joints off the mirror image of their twins. Those below one that is off by as much are
        only carried along by it."""
        off = {
            joint: float(np.linalg.norm(self.at[joint] - mirror.image(self.at[twin])))
            for joint, twin in mirror.twins.items()
        }
        found = []
        for joint, gap in off.items():
            twin, over = mirror.twins[joint], self.body.joints[joint].parent
            carried = gap < 1.2 * off.get(over, 0.0)
            if gap <= TWIN * self.size or carried or joint > twin:
                continue
            if self.away(twin) > self.away(joint):
                joint, twin = twin, joint
            score = 1.0 + min(gap / (0.1 * self.size), 1.0)
            data = {"twin": self.name(twin), "off": gap, "to": mirror.image(self.at[twin])}
            found.append(Finding("sides", joint, score, data))
        return found


def made_for_bend(stand: Stand, along: list[np.ndarray]) -> np.ndarray | None:
    """The middle of three close loops away from the joint: the bend they were made for."""
    spots = sorted(along, key=lambda spot: float((spot - stand.middle) @ stand.way))
    best = None
    for first, middle, last in zip(spots, spots[1:], spots[2:], strict=False):
        wide = float(np.linalg.norm(last - first))
        if wide < TIGHT * stand.radius and (best is None or wide < best[0]):
            best = (wide, middle)
    return best[1] if best else None
