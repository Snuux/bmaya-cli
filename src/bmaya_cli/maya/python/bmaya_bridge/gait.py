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
from typing import NamedTuple

from bmaya_bridge import motioncheck
from bmaya_bridge.jointmotion import Rest, Skeleton, add, limb, rotate, side, times
from bmaya_bridge.motioncheck import Setup, Vec
from bmaya_bridge.motionreport import Contact, Cycle, Leg
from bmaya_bridge.skeleton import dot, length, sub

HEEL_SHARE = 0.4
SWING_SHARE = 0.5
TRAVEL_SHARE = 0.5
GAP_SECONDS = 0.05
REPEAT_SHARE = 0.05
STILL = (0.0, 0.0, 0.0)


class Walk(NamedTuple):
    """What the contacts say together: the ground's own speed per frame, and where the
    character goes over it from the first frame to the last."""

    belt: Vec
    travel: Vec
    along: Vec


def mean(vectors: list[Vec]) -> Vec:
    return times(
        (sum(v[0] for v in vectors), sum(v[1] for v in vectors), sum(v[2] for v in vectors)),
        1.0 / len(vectors),
    )


def lies(bone: Vec, up: int) -> bool:
    """A bone that runs along the ground more than it stands on it."""
    return abs(bone[up]) < length(motioncheck.horizontal(bone, up))


def sole(skeleton: Skeleton, rest: Rest, chain: list[str], up: int) -> list[list[Vec]]:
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


def step_velocity(points: list[Vec], setup: Setup, index: int) -> Vec:
    moved = sub(points[index + 1], points[index])
    return times(moved, 1.0 / motioncheck.per_frame(setup, index))


def standing_steps(points: list[list[Vec]], walk: Walk, setup: Setup) -> dict[int, Vec]:
    """The steps the sole stands in, each with how the point it stands on slips per frame."""
    up = setup.up
    lowest = min(point[up] for path in points for point in path)
    near = lowest + motioncheck.PLANT_HEIGHT * setup.size
    pace = length(walk.travel) / (setup.frames[-1] - setup.frames[0])
    walking = pace > motioncheck.SLIDE_SPEED * setup.size

    def stands(slip: Vec, rise: float) -> bool:
        # A toe that skims the ground as the leg swings through is not standing on it.
        if walking:
            return math.hypot(*slip, rise) < SWING_SHARE * pace
        return abs(rise) < motioncheck.PLANT_RISE * setup.size

    found = {}
    for index, following in motioncheck.steps_of(setup):
        for path in sorted(points, key=lambda path: path[index][up] + path[following][up]):
            if max(path[index][up], path[following][up]) > near:
                break
            velocity = step_velocity(path, setup, index)
            slip = sub(motioncheck.horizontal(velocity, up), walk.belt)
            if stands(slip, velocity[up]):
                found[index] = slip
                break
    return found


def without_gaps(standing: dict[int, Vec], setup: Setup, loop: bool) -> dict[int, Vec]:
    """A foot does not leave the ground for a frame or two in the middle of a stance."""
    longest = GAP_SECONDS * setup.fps
    filled = dict(standing)
    runs = motioncheck.index_runs(sorted(standing))
    last = len(setup.frames) - 1
    for before, after in zip(runs, runs[1:], strict=False):
        if setup.frames[after[0]] - setup.frames[before[-1] + 1] <= longest:
            for index in range(before[-1] + 1, after[0]):
                filled[index] = STILL
    if loop and runs:
        gap = setup.frames[last] - setup.frames[runs[-1][-1] + 1]
        gap += setup.frames[runs[0][0]] - setup.frames[0]
        if 0.0 < gap <= longest:
            for index in [*range(runs[-1][-1] + 1, last), *range(runs[0][0])]:
                filled[index] = STILL
    return filled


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


def through_seam(standing: Collection[int], steps: int) -> bool:
    """In a loop a stance at the end of the clip goes on at its start."""
    return 0 in standing and steps - 1 in standing and len(standing) < steps


def landings(standing: Collection[int], steps: int, loop: bool) -> list[int]:
    """The steps a stance begins with; one that only goes on through the seam is no landing."""
    starts = [run[0] for run in motioncheck.index_runs(sorted(standing))]
    return starts[1:] if loop and through_seam(standing, steps) else starts


def read_walk(skeleton: Skeleton, rest: Rest, chains: dict[str, list[str]], setup: Setup) -> Walk:
    tracks = [motioncheck.Track(path, skeleton[path].name, *skeleton[path][3:5]) for path in chains]
    planted = {track.path: motioncheck.planted_steps(track, setup) for track in tracks}
    belt = motioncheck.treadmill(tracks, setup, planted)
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
    contacts are back in the same place under the body after each."""
    most = math.gcd(*counts) if counts else 0
    whole = setup.frames[-1] - setup.frames[0]
    reaches = []
    for path, chain in chains.items():
        node, top = skeleton[path].positions, skeleton[chain[0]].positions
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
) -> tuple[list[Contact], Cycle | None]:
    whole = setup.frames[-1] - setup.frames[0]
    if not contacts:
        if not loop:
            return [], None
        # Whatever repeats its pose has moved on with the body; a root left behind has not.
        moved = [sub(node.positions[-1], node.positions[0]) for node in skeleton.values()]
        travel = [median(part) for part in zip(*moved, strict=True)] or [0.0, 0.0, 0.0]
        travel[setup.up] = 0.0
        stride = math.hypot(*travel) * setup.unit
        return [], Cycle(
            whole, whole / setup.fps, stride, 0.0, phases(setup, setup.frames[0], whole)
        )

    chains = {path: limb(skeleton, rest, path) for path in contacts}
    walk = read_walk(skeleton, rest, chains, setup)
    origin = skeleton[chains[contacts[0]][0]].positions[0]
    steps = len(setup.frames) - 1

    found = []
    landed = {}
    for path, chain in chains.items():
        down = chain.index(path)
        points = sole(skeleton, rest, chain[down:], setup.up)
        standing = without_gaps(standing_steps(points, walk, setup), setup, loop)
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
                side(skeleton, rest, path, setup.up),
                [place[setup.up] * setup.unit for place in skeleton[path].positions],
                [
                    (setup.frames[run[0]], setup.frames[run[-1] + 1])
                    for run in motioncheck.index_runs(sorted(standing))
                ],
                time_down / whole,
                [gone * setup.unit for gone in slide_of(standing, setup, loop)],
                leg,
            )
        )
    if not loop:
        return found, None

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
    return found, cycle
