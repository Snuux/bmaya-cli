"""Which joints hold flesh, and which blocks of the volume each of them carries stiffly."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from bmaya_bridge.skinning.volume import Index, Mask, Points, Values, Volume

SAME_PLACE = 0.002
"""Joints closer than this share of the body stand in one place."""
ON_BONE = 0.1
"""A joint this close to a bone, as a share of its length, lies on it."""
CORE = 0.42
"""How far a bone holds the flesh stiffly, as a share of the limb's radius."""
JOINT_ROOM = 0.55
"""How far from a joint the stiff part starts, as a share of the limb's radius."""
MOST_TRIM = 0.42
INSIDE_SHARE = 1 / 3
"""A bone with less of its length in the body holds nothing."""
STUB_LENGTH = 0.35
"""A last joint with less flesh ahead of it, in radii, only marks the end of its chain."""
PAST_LENGTH = 1.5
"""Flesh this many radii past a joint that turns away is its own: a skull, a heel. Past a
collarbone it is not: the neck goes there from the same chest."""
RUNS_ON = 7.0
"""Flesh that goes on for more of its own radii than this is another part of the body: the trunk
over a pelvis whose root stands on the floor, the chest under a tongue."""
STRAIGHT_ON = 0.7
ROUND_TIP = 5.0
"""How far from a last joint, in radii, the flesh tells which way it goes on: an ankle points a
toe joint into the floor."""
SAMPLES = 24


@dataclass(frozen=True)
class Skeleton:
    names: list[str]
    parents: Index
    """-1 for a root."""
    at: Points
    skipped: frozenset[int] = frozenset()
    """Joints that shape the bones but hold nothing: their flesh goes to the joint above."""
    riding: frozenset[int] = frozenset()
    """Joints that other joints of the skeleton drive."""
    up: int = 1
    """The axis that points up."""


@dataclass(frozen=True)
class Bone:
    start: Points
    stop: Points
    open_end: bool
    """No joint at the far end, so the flesh is held to the tip."""


@dataclass
class Holding:
    owner: Index
    """The joint that carries each block, -1 for free flesh."""
    radius: Values
    """How thick the body is round each joint's bones."""
    outside: list[str] = field(default_factory=list)
    helpers: list[str] = field(default_factory=list)
    ends: list[str] = field(default_factory=list)
    passed_on: dict[int, int] = field(default_factory=dict)
    """Skipped joints a chain runs through, and who holds their flesh instead: -1 for nobody,
    named only when there is flesh."""


def vacancies(skeleton: Skeleton, size: float) -> dict[int, list[int]]:
    """The skipped joints a chain runs through, each with the other joints in its place, when
    none of those carries the chain on. `size` is that of the body."""
    tree = _Tree(skeleton, size)
    found = {}
    for joint in sorted(skeleton.skipped):
        doubles = [
            other
            for other in range(len(skeleton.names))
            if other not in skeleton.skipped and not tree.apart(joint, other)
        ]
        above = set(tree.up(joint))
        if doubles and not above.intersection(doubles) and tree.own_way(joint, doubles):
            found[joint] = doubles
    return found


def stood_in(skeleton: Skeleton, doubles: Mapping[int, int]) -> Skeleton:
    """The skeleton with each of these skipped joints replaced in its chain by its double."""
    tree = _Tree(skeleton, 0.0)
    parents = np.array([doubles.get(int(up), up) for up in skeleton.parents])
    for joint, double in doubles.items():
        over = tree.up(joint)
        held = any(up in doubles or up not in skeleton.skipped for up in over)
        if joint in tree.up(double) or (held and not tree.children[double]):
            parents[double] = doubles.get(over[0], over[0]) if over else -1
        parents[joint] = double
    return replace(skeleton, parents=parents)


def hold(skeleton: Skeleton, volume: Volume) -> Holding:
    build = _Builder(skeleton, volume)
    helpers = build.helpers()
    holding = Holding(
        np.full(len(volume.at), -1, np.int64),
        np.zeros(len(skeleton.names)),
        helpers=[skeleton.names[j] for j in sorted(helpers - skeleton.skipped)],
    )
    nearest = np.full(len(volume.at), np.inf)
    laid: list[Bone] = []
    tips: list[tuple[int, Bone]] = []
    for joint in range(len(skeleton.names)):
        if joint in helpers:
            continue
        skipped = joint in skeleton.skipped
        bones, ends = build.bones(joint, helpers)
        if ends:
            if not skipped:
                holding.ends.append(skeleton.names[joint])
            continue
        keeper = build.keeper(joint, helpers)
        if skipped and build.goes_on(joint):
            fleshy = any(build.radius_along(bone.start, bone.stop) for bone in bones)
            if fleshy or keeper >= 0:
                holding.passed_on[joint] = keeper
        if keeper < 0:
            continue
        thickest = max(build.carry(bone, keeper, holding.owner, nearest) for bone in bones)
        if thickest:
            holding.radius[keeper] = max(holding.radius[keeper], thickest)
            laid += bones
            if build.ends_limb(joint, helpers):
                tips += [(keeper, bone) for bone in bones if bone.open_end]
        elif not skipped:
            holding.outside.append(skeleton.names[joint])
    for keeper, tip in tips:
        others = [bone for bone in laid if bone is not tip]
        holding.owner[build.past(tip, others) & (holding.owner < 0)] = keeper
    return holding


def gap_to(bone: Bone, points: Points) -> Values:
    line = bone.stop - bone.start
    share = np.clip((points - bone.start) @ line / max(float(line @ line), 1e-18), 0, 1)
    return np.linalg.norm(points - bone.start - share[:, None] * line, axis=1)


class _Tree:
    def __init__(self, skeleton: Skeleton, size: float) -> None:
        self.skeleton = skeleton
        self.same = SAME_PLACE * size
        self.children: list[list[int]] = [[] for _ in skeleton.names]
        for joint, parent in enumerate(skeleton.parents):
            if parent >= 0:
                self.children[parent].append(joint)

    def apart(self, one: int, two: int) -> bool:
        return bool(np.linalg.norm(self.skeleton.at[one] - self.skeleton.at[two]) > self.same)

    def goes_on(self, joint: int) -> bool:
        """Whether the chain leaves this place below the joint."""
        return any(self.apart(joint, kid) or self.goes_on(kid) for kid in self.children[joint])

    def up(self, joint: int) -> list[int]:
        """The joints above, nearest first."""
        found = []
        while (joint := int(self.skeleton.parents[joint])) >= 0:
            found.append(joint)
        return found

    def own_way(self, joint: int, others: list[int]) -> bool:
        """Whether the joint starts a bone that none of the others in its place has."""
        at = self.skeleton.at
        twins = [other for other in others if not self.apart(joint, other)]
        ends = [at[kid] for twin in twins for kid in self.children[twin]]
        for kid in self.children[joint]:
            if not self.apart(joint, kid):
                continue
            if all(np.linalg.norm(at[kid] - end) > self.same for end in ends):
                return True
        return False


class _Builder(_Tree):
    def __init__(self, skeleton: Skeleton, volume: Volume) -> None:
        super().__init__(skeleton, float(np.ptp(volume.skin.points, axis=0).max()))
        self.volume = volume
        self.rim = cKDTree(volume.grid.centre(volume.cells[volume.rim]))
        self.side = volume.size ** (1 / 3) * volume.grid.size

    def keeper(self, joint: int, helpers: set[int]) -> int:
        """The joint that holds this one's flesh: itself, or the nearest one above, or -1."""
        for one in (joint, *self.up(joint)):
            if one not in self.skeleton.skipped and one not in helpers:
                return one
        return -1

    def below(self, joint: int) -> list[int]:
        found = []
        waiting = list(self.children[joint])
        while waiting:
            found.append(waiting.pop())
            waiting += self.children[found[-1]]
        return found

    def riding_along(self) -> set[int]:
        """Half joints with joints of their own, a fold or a kneecap, and all those: they ride on
        others in the place of a joint that carries the chain on. A driven copy of that chain is
        not one of them."""
        riding = self.skeleton.riding
        found: set[int] = set()
        for joint in sorted(riding):
            under = self.below(joint)
            for twin in range(len(self.children)):
                if twin in riding or twin in under or self.apart(joint, twin):
                    continue
                chain = [one for one in self.below(twin) if self.apart(twin, one)]
                copies = any(not self.apart(one, own) for one in chain for own in under)
                if chain and not copies:
                    found.update((joint, *under))
        return found

    def ends_limb(self, joint: int, helpers: set[int]) -> bool:
        """Whether it is the last of a limb with nothing beside it: a toe joint, not a breast."""
        above = self.above(joint)
        beside = [
            other
            for other in range(len(self.children))
            if other not in helpers and self.above(other) == above and self.apart(joint, other)
        ]
        return above >= 0 and not beside and not self.goes_on(joint)

    def leads_on(self, joint: int, helpers: set[int]) -> bool:
        """Whether the joint, or one below it in the same place, is not a helper."""
        return joint not in helpers or any(
            not self.apart(joint, kid) and self.leads_on(kid, helpers)
            for kid in self.children[joint]
        )

    def helpers(self) -> set[int]:
        """Joints that stand where another joint stands, or along another joint's bone."""
        at, parents = self.skeleton.at, self.skeleton.parents
        away = [any(self.apart(j, kid) for kid in self.children[j]) for j in range(len(at))]
        skipped, riding = self.skeleton.skipped, self.skeleton.riding
        main = [
            (
                not away[j],
                not self.goes_on(j),
                not self.children[j],
                j in skipped,
                j in riding,
                j,
            )
            for j in range(len(at))
        ]
        found = self.riding_along()
        order = [entry[-1] for entry in sorted(main) if entry[-1] not in found]
        taken: list[int] = []
        for joint in order:
            twin = any(not self.apart(joint, other) for other in taken)
            if twin and not (away[joint] and self.own_way(joint, taken)):
                found.add(joint)
            else:
                taken.append(joint)

        for joint in taken:
            parent = parents[joint]
            if away[joint] or parent < 0:
                continue
            others = [k for k in self.children[parent] if k != joint and k not in found]
            for other in others:
                line = at[other] - at[parent]
                length = np.linalg.norm(line)
                if length <= self.same:
                    continue
                share = (at[joint] - at[parent]) @ line / length**2
                gap = np.linalg.norm(at[joint] - at[parent] - share * line)
                if 0 < share < 1 and gap < ON_BONE * length:
                    found.add(joint)
                    break
        return found

    def radius_at(self, points: Points) -> Values:
        return self.rim.query(points)[0] + 0.5 * self.volume.grid.size

    def flesh_ahead(self, start: Points, way: Points) -> float:
        """How far the body goes on from a point."""
        step = self.volume.grid.size
        steps = np.arange(1, int(np.ceil(np.max(self.volume.grid.shape) * 1.8)))
        inside = self.volume.cube_at(start + steps[:, None] * step * way) >= 0
        return step * float(len(steps) if inside.all() else np.argmin(inside))

    def grown_from(self, start: Points, among: Mask) -> Mask:
        """The blocks that hang together with the one nearest to a place, all of them `among`."""
        volume = self.volume
        if not among.any():
            return among
        inside = among[volume.a] & among[volume.b]
        ends = (volume.a[inside], volume.b[inside])
        size = len(volume.at)
        graph = coo_matrix((np.ones(inside.sum(), bool), ends), (size, size))
        part = connected_components(graph, directed=False)[1]
        away = np.where(among, np.linalg.norm(volume.at - start, axis=1), np.inf)
        return among & (part == part[away.argmin()])

    def onward(self, start: Points, way: Points) -> Points:
        """Which way the flesh goes on from a last joint, when that is not where its bone points."""
        reach = ROUND_TIP * float(self.radius_at(start[None])[0])
        apart = self.volume.at - start
        ahead = (apart @ way > 0) & (np.linalg.norm(apart, axis=1) < reach)
        flesh = self.grown_from(start, ahead)
        if not flesh.any():
            return way
        middle = np.average(apart[flesh], axis=0, weights=self.volume.size[flesh])
        middle /= np.linalg.norm(middle)
        longer = self.flesh_ahead(start, middle) > self.flesh_ahead(start, way)
        return middle if longer else way

    def past(self, tip: Bone, others: list[Bone]) -> Mask:
        """All flesh that hangs on the tip of a chain and is nearer to it than to any other bone:
        five toes go with one joint."""
        at = self.volume.at
        line = tip.stop - tip.start
        length = float(np.linalg.norm(line))
        room = JOINT_ROOM * float(self.radius_at(tip.start[None])[0])
        mine = (at - tip.start) @ line / max(length, 1e-9) > room
        own = gap_to(tip, at)
        for other in others:
            mine[mine] = own[mine] < gap_to(other, at[mine])
        return self.grown_from((tip.start + tip.stop) / 2, mine)

    def above(self, joint: int) -> int:
        """The nearest joint up the chain that stands in another place, or -1."""
        return next((up for up in self.up(joint) if self.apart(joint, up)), -1)

    def radius_along(self, start: Points, stop: Points) -> float:
        """How thick the body is round a line, 0 for a line that runs mostly outside."""
        along = start + np.linspace(0.1, 0.9, SAMPLES)[:, None] * (stop - start)
        inside = self.volume.cube_at(along) >= 0
        if inside.mean() < INSIDE_SHARE:
            return 0.0
        return float(np.median(self.radius_at(along[inside])))

    def bones(self, joint: int, helpers: set[int]) -> tuple[list[Bone], bool]:
        """The joint's bones, and whether it only marks the end of its chain."""
        at = self.skeleton.at
        start = at[joint]
        kids = [
            k for k in self.children[joint] if self.apart(joint, k) and self.leads_on(k, helpers)
        ]
        bones = [Bone(start, at[kid], False) for kid in kids]
        above = self.above(joint)
        if above < 0:
            return bones or [Bone(start, start, True)], False

        way = start - at[above]
        way /= np.linalg.norm(way)
        ahead = self.flesh_ahead(start, way)
        only_marks = not kids and ahead < STUB_LENGTH * self.radius_along(at[above], start)
        if self.ends_limb(joint, helpers) and not only_marks:
            way = self.onward(start, way)
            ahead = self.flesh_ahead(start, way)
        tip = Bone(start, start + ahead * way, True)
        if not kids:
            return [tip], only_marks
        turns = [(at[kid] - start) @ way / np.linalg.norm(at[kid] - start) for kid in kids]
        ends_here = max(turns) < STRAIGHT_ON and not self.passed_by(joint, above, way, helpers)
        radius = float(self.radius_at(start[None])[0])
        thick = max(radius, self.radius_along(tip.start, tip.stop))
        if ends_here and ahead > PAST_LENGTH * radius and ahead < RUNS_ON * thick:
            bones.append(tip)
        return bones, False

    def passed_by(self, joint: int, above: int, way: Points, helpers: set[int]) -> bool:
        """Whether another chain goes the same way from the joint above."""
        at = self.skeleton.at
        for other in range(len(at)):
            if other in helpers or not self.apart(joint, other) or self.above(other) != above:
                continue
            line = at[other] - at[above]
            if self.goes_on(other) and line @ way > STRAIGHT_ON * np.linalg.norm(line):
                return True
        return False

    def carry(self, bone: Bone, keeper: int, owner: Index, nearest: Values) -> float:
        """Gives the keeper the blocks round the bone that no other bone is nearer to. The
        radius of the body there, 0 for a bone outside."""
        radius = self.radius_along(bone.start, bone.stop)
        if not radius:
            return 0.0
        volume = self.volume
        line = bone.stop - bone.start
        length = float(np.linalg.norm(line))
        share = np.clip((volume.at - bone.start) @ line / max(length, 1e-9) ** 2, 0, 1)
        gap = gap_to(bone, volume.at)
        trim = min(JOINT_ROOM * radius / max(length, 1e-9), MOST_TRIM)
        # a bone shorter than a block still gets the block round its middle
        half = 0.5 * self.side / max(length, 1e-9)
        low, high = trim, 1.0 if bone.open_end else 1 - trim
        middle = (low + high) / 2
        fits = abs(share - middle) <= np.maximum((high - low) / 2, half)
        mine = fits & (gap < np.maximum(CORE * radius, 0.9 * self.side)) & (gap < nearest)
        nearest[mine] = gap[mine]
        owner[mine] = keeper
        return radius


def held_values(owner: Index, joints: int) -> tuple[Mask, NDArray[np.float64]]:
    held = owner >= 0
    values = np.zeros((int(held.sum()), joints))
    values[np.arange(len(values)), owner[held]] = 1.0
    return held, values
