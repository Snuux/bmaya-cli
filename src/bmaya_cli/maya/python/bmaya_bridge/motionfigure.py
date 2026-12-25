"""The character in the middle of the sheet of `bmaya motion`: which bones of its skeleton are
worth drawing, from which side to look at it, and which frame to show. Pure Python: no maya
import.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import NamedTuple

from bmaya_bridge.jointmotion import (
    Rest,
    Skeleton,
    add,
    bone,
    chains_of,
    read_rig,
    rotate,
    shortest,
    times,
    unit,
    yaw_of,
)
from bmaya_bridge.motioncheck import Vec, conjugate, multiply, reference_size
from bmaya_bridge.motionlayout import issue_spans
from bmaya_bridge.motionreport import Report
from bmaya_bridge.skeleton import dot, length, sub

# Shares of the skeleton's size.
SMALL_LIMB = 0.15
SMALL_TIP = 0.03
SAME_PLACE = 0.01
SAME_HEIGHT = 0.03

TURNED = math.radians(24.0)
"""How far the camera goes round from the side of the character to its front."""
RAISED = math.radians(7.0)
FACING = 0.3


class Bone(NamedTuple):
    """`lit` marks a bone of the measured joints."""

    start: str
    end: str
    lit: bool


def drawn_bones(
    skeleton: Skeleton,
    rest: Rest,
    measured: list[str],
    feet: list[str],
    weighted: set[str],
    up: int,
) -> list[Bone]:
    """The bones that show how the character stands, parents first: no fingers or other short
    branches but the head, no helpers that lie on other bones or, with a skin, move none of it,
    and nothing above the body. A measured joint is there whatever it is."""
    head = max(skeleton, key=lambda path: rest[path].position[up])
    chains = kept_chains(skeleton, rest, set(measured), weighted, head)
    follows = {start: end for chain in chains for start, end in zip(chain, chain[1:], strict=False)}
    lit = {path for path in measured if path in follows}
    for chain in chains:
        standing = [index for index, path in enumerate(chain) if path in feet and path in measured]
        if standing:
            lit.update(chain[standing[0] :])

    order = {path: index for index, path in enumerate(skeleton)}
    ends = sorted((path for chain in chains for path in chain), key=lambda path: order[path])
    bones = [
        Bone(start, end, start in lit and follows.get(start) == end)
        for end in ends
        if (start := skeleton[end].parent) in skeleton
    ]
    return without_top(bones, set(measured))


def kept_chains(
    skeleton: Skeleton, rest: Rest, measured: set[str], weighted: set[str], head: str
) -> list[list[str]]:
    size = reference_size([place.position for place in rest.values()])
    below = {path: {path} for path in skeleton}
    reach = dict.fromkeys(skeleton, 0.0)
    for path in reversed(list(skeleton)):
        parent = skeleton[path].parent
        if parent in below:
            below[parent] |= below[path]
            reach[path] += length(bone(rest, parent, path))
            reach[parent] = max(reach[parent], reach[path])

    kept: list[list[str]] = []
    bones: dict[str, str] = {}
    for chain in sorted(chains_of(skeleton, rest), key=lambda chain: -len(below[chain[0]])):
        first = chain[0]
        above = skeleton[first].parent
        up_to_head = head in below[first]
        if above in skeleton and not measured.intersection(chain):
            moves_skin = not weighted or weighted & below[first]
            short = reach[first] < SMALL_LIMB * size and not up_to_head
            if above not in bones or not moves_skin or short:
                continue
            if all(lies_on(rest, path, bones, SAME_PLACE * size) for path in chain):
                continue
        if not up_to_head:
            chain = without_tip(chain, rest, measured, SMALL_TIP * size)
        kept.append(chain)
        bones.update((path, skeleton[path].parent) for path in chain)
    return kept


def lies_on(rest: Rest, path: str, bones: dict[str, str], near: float) -> bool:
    """Whether a joint is on one of the bones, each given as its end and its start."""
    at = rest[path].position
    return any(
        distance(at, rest[end].position, rest[start if start in bones else end].position) <= near
        for end, start in bones.items()
    )


def distance(point: Vec, start: Vec, end: Vec) -> float:
    """From a point to a line between two others."""
    along = sub(end, start)
    square = dot(along, along)
    share = dot(sub(point, start), along) / square if square else 0.0
    return length(sub(point, add(start, times(along, min(max(share, 0.0), 1.0)))))


def without_tip(chain: list[str], rest: Rest, measured: set[str], small: float) -> list[str]:
    end = len(chain)
    while end > 1:
        before, tip = chain[end - 2 : end]
        if measured.intersection((before, tip)) or length(bone(rest, before, tip)) >= small:
            break
        end -= 1
    return chain[:end]


def without_top(bones: list[Bone], measured: set[str]) -> list[Bone]:
    """Leaves out what is above the pelvis: a joint at the origin that carries the whole body."""
    children = Counter(bone.start for bone in bones)
    first = 0
    if children and max(children.values()) > 1:
        while children[bones[first].start] == 1 and bones[first].start not in measured:
            first += 1
    return bones[first:]


def tilted_part(bones: list[Bone], contact: str) -> str:
    """The far end of the foot bone, or the contact itself when nothing goes on from it."""
    return next((bone.end for bone in bones if bone.start == contact and bone.lit), contact)


def top_down(rest: Rest, paths: list[str], up: int) -> list[int]:
    """The places of the paths in the list, the highest on the body first. Those of a pair stand
    beside each other and keep their order."""
    size = reference_size([place.position for place in rest.values()])
    return sorted(
        range(len(paths)),
        key=lambda index: -round(rest[paths[index]].position[up] / (SAME_HEIGHT * size)),
    )


def look_from(
    skeleton: Skeleton,
    rest: Rest,
    contacts: list[str],
    trunk: str,
    sides: set[str],
    up: int,
    indices: list[int],
) -> Vec:
    """The direction from the character to the camera, the same for all these frames: from the
    right, so that it goes the way the leg trail does, or from the left when only that side is
    measured; turned to the front a little and raised."""
    rig = read_rig(skeleton, rest, up, contacts)
    faced = []
    for index in indices:
        turned = multiply(skeleton[trunk].rotations[index], conjugate(rest[trunk].rotation))
        faced.append(rotate(yaw_of(turned, up), rig.forward))
    x, y, z = (sum(axis) / len(faced) for axis in zip(*faced, strict=True))
    # One that turns right round faces no way on the whole; the first frame decides then.
    forward = unit((x, y, z)) if length((x, y, z)) > FACING else faced[0]
    left = rotate(shortest(rig.forward, forward, rig.up), rig.left)

    side = left if sides - {""} == {"l"} else times(left, -1.0)
    level = add(times(side, math.cos(TURNED)), times(forward, math.sin(TURNED)))
    return unit(add(times(level, math.cos(RAISED)), times(rig.up, math.sin(RAISED))))


def default_frame(report: Report) -> int:
    """The index of the frame to show: where the first issue begins that is inside the clip,
    else the first frame."""
    frames = report.frames
    for issue in report.issues:
        at = issue_spans(issue)[0][0]
        if frames[0] <= at <= frames[-1]:
            return min(range(len(frames)), key=lambda index: abs(frames[index] - at))
    return 0
