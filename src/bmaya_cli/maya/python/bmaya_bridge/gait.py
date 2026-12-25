"""When each contact stands, how far it slips, and the stride of a cycle. Pure Python: no maya
import.

A foot stands from its heel to its toe, so a contact is judged by its sole: the points under
the contact and under the joints below it. Distances come in cm and go out in scene units.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Collection
from statistics import median
from typing import Any, NamedTuple

from bmaya_bridge import motioncheck
from bmaya_bridge.jointmotion import Rest, Rig, Skeleton, add, limb, read_rig, rotate, times
from bmaya_bridge.motioncheck import Setup, Vec
from bmaya_bridge.motionreport import Contact, Cycle, Leg
from bmaya_bridge.skeleton import dot, length, sub

HEEL_SHARE = 0.4
SWING_SHARE = 0.5
TRAVEL_SHARE = 0.5
GAP_SECONDS = 0.05
STILL_SPEED = 0.001
STILL_SHARE = 1.0 / 3.0
REPEAT_SHARE = 0.05
LIFTED = 0.05
STILL = (0.0, 0.0, 0.0)


class Walk(NamedTuple):
    """What the contacts say together: the ground's own speed per frame, and where the
    character goes over it from the first frame to the last."""

    belt: Vec
    travel: Vec
    along: Vec


class Sole(NamedTuple):
    """The points a contact stands on, frame by frame, how high the lowest of them is, and how
    high the lowest foot beside it: another leg that hangs from the same hips."""

    points: list[list[Vec]]
    height: list[float]
    beside: list[float]

    def hangs(self, size: float) -> bool:
        """Whether the foot is over the others from the first frame to the last."""
        over = min(self.height) - min(self.beside) > LIFTED * size
        return over and all(
            own > other for own, other in zip(self.height, self.beside, strict=True)
        )


class Ground(NamedTuple):
    """`belt` is the speed of the ground in scene units per frame; `slides` are the issues of
    contacts that move along it while they stand."""

    contacts: list[Contact]
    cycle: Cycle | None
    belt: float
    slides: list[dict[str, Any]]


def mean(vectors: list[Vec]) -> Vec:
    return times(
        (sum(v[0] for v in vectors), sum(v[1] for v in vectors), sum(v[2] for v in vectors)),
        1.0 / len(vectors),
    )


def lies(bone: Vec, up: int) -> bool:
    """A bone that runs along the ground more than it stands on it."""
    return abs(bone[up]) < length(motioncheck.horizontal(bone, up))


def sole_points(skeleton: Skeleton, rest: Rest, chain: list[str], up: int) -> list[list[Vec]]:
    """The paths of the points a contact stands on: the ground under each node of the chain at
    rest, and the heel behind the first one."""
    floor = min(rest[path].position[up] for path in chain)
    under = []
    for path in chain:
        point = list(rest[path].position)
        point[up] = floor
        under.append((path, (point[0], point[1], point[2])))
    if len(under) > 1 and under[0][1] != rest[chain[0]].position:
        (foot, ankle), (_, toe) = under[:2]
        under.append((foot, add(ankle, times(sub(ankle, toe), HEEL_SHARE))))

    paths = []
    for path, point in under:
        node, place = skeleton[path], rest[path]
        offset = rotate(motioncheck.conjugate(place.rotation), sub(point, place.position))
        paths.append(
            [
                add(position, rotate(rotation, offset))
                for position, rotation in zip(node.positions, node.rotations, strict=True)
            ]
        )
    return paths


def soles(
    skeleton: Skeleton, rest: Rest, rig: Rig, chains: dict[str, list[str]], up: int
) -> dict[str, Sole]:
    points = {}
    hips = {}
    for path, chain in chains.items():
        points[path] = sole_points(skeleton, rest, chain[chain.index(path) :], up)
        number, index = rig.where[path]
        if number in rig.legs and index:
            hips[path] = skeleton[rig.chains[number][0]].parent
    height = {
        path: [min(place[up] for place in at) for at in zip(*paths, strict=True)]
        for path, paths in points.items()
    }

    found = {}
    for path, paths in points.items():
        others = [
            height[other]
            for other in hips
            if hips[other] == hips.get(path) and rig.where[other][0] != rig.where[path][0]
        ]
        beside = [min(at) for at in zip(*others, strict=True)] if others else height[path]
        found[path] = Sole(paths, height[path], beside)
    return found


def step_over(path: list[Vec], belt: Vec, setup: Setup, index: int) -> tuple[Vec, float]:
    """How a point slips over the ground in a step and how it rises, per frame."""
    moved = sub(path[index + 1], path[index])
    velocity = times(moved, 1.0 / motioncheck.per_frame(setup, index))
    return sub(motioncheck.horizontal(velocity, setup.up), belt), velocity[setup.up]


def climbed(sole: Sole, pace: float, setup: Setup) -> dict[int, float]:
    """The height of the ground in the steps where a foot stands on stairs or on a slope, away
    from the lowest place it comes to. There it is still, for a time it is the lowest foot, and
    it has not come up only to go down again, as in a jump. The clip can begin and end in the
    middle of a step, before the other foot is up."""
    height = sole.height
    level = motioncheck.PLANT_RISE * setup.size
    last = len(height) - 1
    still = []
    for index, _ in motioncheck.steps_of(setup):
        steps = [step_over(path, STILL, setup, index) for path in sole.points]
        if any(math.hypot(*slip, rise) < SWING_SHARE * pace for slip, rise in steps):
            still.append(index)

    found: dict[int, float] = {}
    for run in motioncheck.index_runs(still):
        flat = [
            index
            for index in run
            if abs(height[index + 1] - height[index]) < level * motioncheck.per_frame(setup, index)
        ]
        before, after = max(run[0] - 1, 0), min(run[-1] + 2, last)
        cut_off = before == run[0] or after == run[-1] + 1
        if not flat or not (cut_off or any(height[at] <= sole.beside[at] for at in flat)):
            continue
        usual = median(height[index] for index in flat)
        if max(height[before], height[after]) >= usual - level:
            found.update(dict.fromkeys(run, min(height[index] for index in flat)))
    return found


def standing_steps(sole: Sole, walk: Walk, setup: Setup, loop: bool) -> dict[int, Vec]:
    """The steps the sole stands in, each with how the point it stands on slips per frame."""
    if sole.hangs(setup.size):
        return {}
    up = setup.up
    points = sole.points
    lowest = min(sole.height)
    reach = motioncheck.PLANT_HEIGHT * setup.size
    level = motioncheck.PLANT_RISE * setup.size
    pace = length(walk.travel) / (setup.frames[-1] - setup.frames[0])
    walking = pace > motioncheck.SLIDE_SPEED * setup.size
    ground = climbed(sole, pace, setup) if walking and walk.belt == STILL else {}

    found: dict[int, Vec] = {}
    fast = []
    flat: dict[int, Vec] = {}
    for index, following in motioncheck.steps_of(setup):
        near = ground.get(index, lowest) + reach
        low = [path for path in points if max(path[index][up], path[following][up]) <= near]
        low.sort(key=lambda path: path[index][up] + path[following][up])
        steps = [step_over(path, walk.belt, setup, index) for path in low]
        # A toe that skims the ground as the leg swings through is not standing on it.
        slow = [
            slip
            for slip, rise in steps
            if (math.hypot(*slip, rise) < SWING_SHARE * pace if walking else abs(rise) < level)
        ]
        if slow:
            found[index] = slow[0]
            continue
        fast.append(index)
        if len(low) == len(points) and all(abs(rise) < level for _, rise in steps):
            flat[index] = steps[0][0]

    # A foot that moves fast and never leaves the ground on the way slides, it does not step.
    runs = motioncheck.index_runs(fast)
    if loop and len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == len(setup.frames) - 2:
        runs[0] += runs.pop()
    for run in runs:
        if flat.keys() >= set(run):
            found.update((index, flat[index]) for index in run)
    return found


def without_gaps(
    standing: dict[int, Vec], points: list[list[Vec]], belt: Vec, setup: Setup, loop: bool
) -> dict[int, Vec]:
    """A foot does not leave the ground for a frame or two in the middle of a stance: it slips
    there by as much as the stillest point of its sole."""
    longest = GAP_SECONDS * setup.fps
    inside = {index for index, _ in motioncheck.steps_of(setup)}
    runs = motioncheck.index_runs(sorted(standing))
    last = len(setup.frames) - 1
    missing: list[int] = []
    for before, after in zip(runs, runs[1:], strict=False):
        between = range(before[-1] + 1, after[0])
        gap = setup.frames[after[0]] - setup.frames[between[0]]
        if gap <= longest and inside.issuperset(between):
            missing += between
    if loop and runs:
        gap = setup.frames[last] - setup.frames[runs[-1][-1] + 1]
        gap += setup.frames[runs[0][0]] - setup.frames[0]
        if 0.0 < gap <= longest:
            missing += [*range(runs[-1][-1] + 1, last), *range(runs[0][0])]

    filled = dict(standing)
    for index in missing:
        slips = [step_over(path, belt, setup, index)[0] for path in points]
        filled[index] = min(slips, key=length)
    return filled


def held_steps(standing: dict[int, Vec], steps: int, loop: bool) -> dict[int, Vec]:
    """The steps a stance can slip in: all but the one the foot lands in, where it still comes
    down for a part of the time."""
    before_first = steps - 1 in standing if loop else True
    return {
        index: slip
        for index, slip in standing.items()
        if (index - 1 in standing if index else before_first)
    }


def slide_of(standing: dict[int, Vec], setup: Setup, loop: bool) -> list[float]:
    """Per frame, how far the contact has slipped since its stance began, in cm."""
    steps = len(setup.frames) - 1

    def followed(gone: Vec) -> list[Vec]:
        path = [gone]
        for index in range(steps):
            if index in standing:
                gone = add(gone, times(standing[index], motioncheck.per_frame(setup, index)))
            else:
                gone = STILL
            path.append(gone)
        return path

    path = followed(STILL)
    if loop and through_seam(standing, steps):
        path = followed(path[-1])
    return [length(gone) for gone in path]


def slide_issues(name: str, standing: dict[int, Vec], setup: Setup) -> list[dict[str, Any]]:
    """Where a contact moves along the ground while it stands. `slide` of an issue is how far
    it gets in those frames."""
    fast = [
        index
        for index in sorted(standing)
        if length(standing[index]) > motioncheck.SLIDE_SPEED * setup.size
    ]
    issues = []
    for run in motioncheck.index_runs(fast):
        if len(run) < motioncheck.SLIDE_STEPS:
            continue
        gone = STILL
        furthest = 0.0
        for index in run:
            gone = add(gone, times(standing[index], motioncheck.per_frame(setup, index)))
            furthest = max(furthest, length(gone))
        if furthest < motioncheck.SLIDE_LEAST * setup.size:
            continue
        first, last = run[0], run[-1] + 1
        speed = max(length(standing[index]) for index in run)
        issues.append(
            {
                "type": "foot_slide",
                "node": name,
                "frames": [
                    motioncheck.label(setup.frames[first]),
                    motioncheck.label(setup.frames[last]),
                ],
                "slide": motioncheck.in_scene(furthest, setup.unit),
                "speed": motioncheck.in_scene(speed, setup.unit),
            }
        )
    return issues


def through_seam(standing: Collection[int], steps: int) -> bool:
    """In a loop a stance at the end of the clip goes on at its start."""
    return 0 in standing and steps - 1 in standing and len(standing) < steps


def landings(standing: Collection[int], steps: int, loop: bool) -> list[int]:
    """The steps a stance begins with; one that only goes on through the seam is no landing, and
    a foot that never leaves the ground of a loop has none."""
    if loop and len(standing) == steps:
        return []
    starts = [run[0] for run in motioncheck.index_runs(sorted(standing))]
    return starts[1:] if loop and through_seam(standing, steps) else starts


def treadmill(skeleton: Skeleton, under: dict[str, Sole], setup: Setup) -> Vec:
    """The ground's own speed for a cycle in place: the median velocity of the feet on it.

    One contact alone cannot tell a treadmill from a slide, so it gets none. Neither does a
    character with feet that stand still in the world: there one foot that slides must not
    pass half of its slide to the other. Beside a leg held up the other foot tells it when it
    also steps.
    """
    if len(under) < 2:
        return STILL
    level = {
        path: motioncheck.level_steps(skeleton[path].positions, setup)
        for path, sole in under.items()
        if not sole.hangs(setup.size)
    }
    if len(level) == 1 and [*level.values()] == [[at for at, _ in motioncheck.steps_of(setup)]]:
        return STILL
    speeds = [
        step_over(skeleton[path].positions, STILL, setup, index)[0]
        for path, steps in level.items()
        for index in steps
    ]
    still = sum(length(speed) < STILL_SPEED * setup.size for speed in speeds)
    if still >= STILL_SHARE * len(speeds):
        return STILL
    x, y, z = (median(part) for part in zip(*speeds, strict=True))
    return (x, y, z)


def read_walk(
    skeleton: Skeleton,
    rest: Rest,
    chains: dict[str, list[str]],
    under: dict[str, Sole],
    setup: Setup,
) -> Walk:
    belt = treadmill(skeleton, under, setup)
    tops = [skeleton[chain[0]].positions for chain in chains.values()]
    moved = motioncheck.horizontal(mean([sub(top[-1], top[0]) for top in tops]), setup.up)
    travel = sub(moved, times(belt, setup.frames[-1] - setup.frames[0]))

    heading = travel
    if length(travel) < TRAVEL_SHARE * setup.size:
        heading = facing(skeleton, rest, chains, setup.up) or travel
    if length(heading) < 1e-6:
        heading = (0.0, -1.0, 0.0) if setup.up == 2 else (0.0, 0.0, 1.0)
    return Walk(belt, travel, times(heading, 1.0 / length(heading)))


def facing(skeleton: Skeleton, rest: Rest, chains: dict[str, list[str]], up: int) -> Vec | None:
    """Where the feet point on average; None when no contact has a foot on the ground."""
    toes = []
    for chain in chains.values():
        if len(chain) < 2:
            continue
        foot, toe = chain[-2:]
        if lies(sub(rest[toe].position, rest[foot].position), up):
            ends = zip(skeleton[foot].positions, skeleton[toe].positions, strict=True)
            toes.append(motioncheck.horizontal(mean([sub(b, a) for a, b in ends]), up))
    return mean(toes) if toes else None


def leg_length(rest: Rest, bones: list[str], up: int) -> float:
    """The bones down to the contact at rest, without a foot that lies on the ground."""
    parts = [
        sub(rest[b].position, rest[a].position) for a, b in zip(bones, bones[1:], strict=False)
    ]
    upright = list(parts)
    while upright and lies(upright[-1], up):
        upright.pop()
    return sum(length(part) for part in upright or parts)


def side_view(
    skeleton: Skeleton, chain: list[str], walk: Walk, origin: Vec, setup: Setup
) -> list[list[tuple[float, float]]]:
    pace = -dot(walk.belt, walk.along)
    points = []
    for index, at in enumerate(setup.frames):
        gone = pace * (at - setup.frames[0])
        places = [skeleton[path].positions[index] for path in chain]
        points.append(
            [
                (
                    (dot(sub(place, origin), walk.along) + gone) * setup.unit,
                    place[setup.up] * setup.unit,
                )
                for place in places
            ]
        )
    return points


def place_at(points: list[Vec], frames: list[float], at: float) -> Vec:
    index = min(max(bisect_right(frames, at) - 1, 0), len(frames) - 2)
    share = (at - frames[index]) / (frames[index + 1] - frames[index])
    return add(points[index], times(sub(points[index + 1], points[index]), share))


def strides(
    skeleton: Skeleton, chains: dict[str, list[str]], counts: list[int], setup: Setup
) -> int:
    """How many equal cycles the clip holds: every contact lands that many times, and the
    contacts are back in the same place under the body after each. One with no limb above it
    is held against its own way from the first frame to the last."""
    most = math.gcd(*counts) if counts else 0
    whole = setup.frames[-1] - setup.frames[0]
    reaches = []
    for path, chain in chains.items():
        node, top = skeleton[path].positions, skeleton[chain[0]].positions
        if chain[0] == path:
            gone = times(sub(node[-1], node[0]), 1.0 / whole)
            top = [times(gone, at - setup.frames[0]) for at in setup.frames]
        reaches.append([sub(a, b) for a, b in zip(node, top, strict=True)])

    def repeats(count: int) -> bool:
        period = whole / count
        return all(
            math.dist(reach[index], place_at(reach, setup.frames, at + period))
            < REPEAT_SHARE * setup.size
            for reach in reaches
            for index, at in enumerate(setup.frames)
            if at + period <= setup.frames[-1]
        )

    for count in range(most, 1, -1):
        if most % count == 0 and repeats(count):
            return count
    return 1


def phases(setup: Setup, landed: float, period: float) -> list[float]:
    """0 to 1 from landing to landing; a cycle that lands on the first frame ends on 1."""
    out = [round((at - landed) / period, 9) % 1.0 for at in setup.frames]
    if out[-1] == 0.0:
        out[-1] = 1.0
    return out


def measure(
    skeleton: Skeleton, rest: Rest, contacts: list[str], setup: Setup, loop: bool
) -> Ground:
    whole = setup.frames[-1] - setup.frames[0]
    if not contacts:
        if not loop:
            return Ground([], None, 0.0, [])
        # Whatever repeats its pose has moved on with the body; a root left behind has not.
        moved = [sub(node.positions[-1], node.positions[0]) for node in skeleton.values()]
        travel = [median(part) for part in zip(*moved, strict=True)] or [0.0, 0.0, 0.0]
        travel[setup.up] = 0.0
        stride = math.hypot(*travel) * setup.unit
        phase = phases(setup, setup.frames[0], whole)
        return Ground([], Cycle(whole, whole / setup.fps, stride, 0.0, phase), 0.0, [])

    rig = read_rig(skeleton, rest, setup.up, contacts)
    chains = {path: limb(rig, path) for path in contacts}
    under = soles(skeleton, rest, rig, chains, setup.up)
    walk = read_walk(skeleton, rest, chains, under, setup)
    origin = skeleton[chains[contacts[0]][0]].positions[0]
    steps = len(setup.frames) - 1
    compared = sum(motioncheck.per_frame(setup, index) for index, _ in motioncheck.steps_of(setup))

    found = []
    slides = []
    landed = {}
    for path, chain in chains.items():
        down = chain.index(path)
        standing = standing_steps(under[path], walk, setup, loop)
        standing = without_gaps(standing, under[path].points, walk.belt, setup, loop)
        held = held_steps(standing, steps, loop)
        slide = [gone * setup.unit for gone in slide_of(held, setup, loop)]
        slides += slide_issues(skeleton[path].name, held, setup)
        landed[path] = landings(standing, steps, loop)
        time_down = sum(motioncheck.per_frame(setup, index) for index in standing)
        leg = None
        if down:
            leg = Leg(
                [skeleton[node].name for node in chain],
                leg_length(rest, chain[: down + 1], setup.up) * setup.unit,
                side_view(skeleton, chain, walk, origin, setup),
            )
        found.append(
            Contact(
                skeleton[path].name,
                rig.sides[path],
                [place[setup.up] * setup.unit for place in skeleton[path].positions],
                [
                    (setup.frames[run[0]], setup.frames[run[-1] + 1])
                    for run in motioncheck.index_runs(sorted(standing))
                ],
                time_down / compared,
                slide,
                leg,
            )
        )
    belt = length(walk.belt) * setup.unit
    if not loop:
        return Ground(found, None, belt, slides)

    counts = [len(starts) for starts in landed.values() if starts]
    count = strides(skeleton, chains, counts, setup)
    first = landed[contacts[0]]
    lengths = [contact.leg.length for contact in found if contact.leg]
    cycle = Cycle(
        whole / count,
        whole / count / setup.fps,
        length(walk.travel) / count * setup.unit,
        sum(lengths) / len(lengths) if lengths else 0.0,
        phases(setup, setup.frames[first[0]] if first else setup.frames[0], whole / count),
    )
    return Ground(found, cycle, belt, slides)
