"""Joint angles of a clip: how far each joint is turned from its rest pose, about the axis it
flexes on. Pure Python: no maya import.

The axis comes from the rest pose alone, so one rig reads the same in every clip, and the
turn is taken with the parent held at rest, so it does not matter how joints are oriented.
Flexion is positive. Quaternions are (x, y, z, w) and turn column vectors.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from statistics import median
from typing import NamedTuple

from bmaya_bridge.lodcheck import cross
from bmaya_bridge.motioncheck import (
    Quat,
    Setup,
    Vec,
    conjugate,
    horizontal,
    level_steps,
    multiply,
    reference_size,
    turn,
)
from bmaya_bridge.motionreport import Joint, Zero
from bmaya_bridge.skeleton import dot, largest_eigenvector, length, sub
from bmaya_bridge.skinweights import other_side

STILL: Quat = (0.0, 0.0, 0.0, 1.0)
NOWHERE: Vec = (0.0, 0.0, 0.0)
ESCAPED = re.compile(r"FBXASC(\d{3})")
# Shares of the skeleton's size.
SMALL_BRANCH = 0.15
LOW = 0.12
SIDE_GAP = 0.02
FOOT = 0.01

SHORT_LINK = 0.7
ASIDE = 0.5
SAME_PLACE = 0.05
IN_LINE = 5.0
CLEAR_BEND = 15.0
FAINT_BEND = 1.0
LIVELY = 1.0
MOST = 8
FOLDED = 0.5
STEEP = 0.7
SAMPLES = 8
RIGID = 0.02
UPRIGHT = math.cos(math.radians(45.0))


class Place(NamedTuple):
    position: Vec
    rotation: Quat


class Node(NamedTuple):
    path: str
    name: str
    parent: str
    positions: list[Vec]
    rotations: list[Quat]


Skeleton = dict[str, Node]
Rest = dict[str, Place]


class Rig(NamedTuple):
    """What a rest pose says about a skeleton. `chains` are its limbs and its trunk, each from
    the top down, `where` the chain and the place in it of every node, `joints` the places in
    each chain of what `limb_joints` counts, `legs` the chains that are legs; `known` is false
    when nothing shows which way the body faces."""

    chains: list[list[str]]
    where: dict[str, tuple[int, int]]
    joints: list[list[int]]
    legs: set[int]
    sides: dict[str, str]
    twins: dict[str, str]
    up: Vec
    forward: Vec
    left: Vec
    known: bool


def unit(vector: Vec) -> Vec:
    size = length(vector)
    if size < 1e-9:
        return NOWHERE
    return (vector[0] / size, vector[1] / size, vector[2] / size)


def add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def times(vector: Vec, factor: float) -> Vec:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def rotate(spin: Quat, vector: Vec) -> Vec:
    around = (spin[0], spin[1], spin[2])
    twice = times(cross(around, vector), 2.0)
    return add(add(vector, times(twice, spin[3])), cross(around, twice))


def angle_between(a: Vec, b: Vec) -> float:
    return math.degrees(math.atan2(length(cross(a, b)), dot(a, b)))


def shortest(start: Vec, end: Vec, spare: Vec) -> Quat:
    """The smallest turn that takes one direction onto another; about `spare` when they are
    opposite and every axis is as short."""
    cosine = dot(start, end)
    if cosine < -1.0 + 1e-9:
        return (*spare, 0.0)
    x, y, z = cross(start, end)
    size = math.sqrt(x * x + y * y + z * z + (1.0 + cosine) ** 2)
    return (x / size, y / size, z / size, (1.0 + cosine) / size)


def about(spin: Quat, axis: Vec) -> float:
    """Degrees of the part of a turn that goes about `axis`."""
    return math.degrees(2.0 * math.atan2(dot((spin[0], spin[1], spin[2]), axis), spin[3]))


def yaw_of(spin: Quat, up: int) -> Quat:
    size = math.hypot(spin[up], spin[3])
    if size < 1e-9:
        return STILL
    around = [0.0, 0.0, 0.0]
    around[up] = spin[up] / size
    return (around[0], around[1], around[2], spin[3] / size)


def tilt_of(spin: Quat, up: int) -> Quat:
    """A turn without its heading: spin = yaw * tilt."""
    return multiply(conjugate(yaw_of(spin, up)), spin)


def bone(rest: Rest, start: str, end: str) -> Vec:
    return sub(rest[end].position, rest[start].position)


def chains_of(skeleton: Skeleton, rest: Rest) -> list[list[str]]:
    """Each chain follows the child that carries a limb on, through a hand or a foot to the
    tip of a finger, and stops at a node of the trunk, where two or more long branches part. A
    node with a twin on the other side is no trunk. Twist helpers, the other fingers and what is
    strapped to a limb are chains of their own."""
    kids: dict[str, list[str]] = {path: [] for path in skeleton}
    for path, node in skeleton.items():
        if node.parent in kids:
            kids[node.parent].append(path)

    reach: dict[str, float] = {}
    for path in reversed(list(skeleton)):
        spans = [length(bone(rest, path, kid)) + reach[kid] for kid in kids[path]]
        reach[path] = max(spans, default=0.0)

    small = SMALL_BRANCH * reference_size([place.position for place in rest.values()])
    sides, _ = named_sides(skeleton)
    onward: dict[str, str] = {}
    for path, below in kids.items():
        spans = {kid: length(bone(rest, path, kid)) + reach[kid] for kid in below}
        branches = sorted(spans[kid] for kid in below if kids[kid])
        parts = path not in sides and len(branches) > 1 and branches[-2] >= small
        if below and not parts:
            onward[path] = max(below, key=lambda kid: spans[kid])

    chains: list[list[str]] = []
    ends: dict[str, list[str]] = {}
    for path, node in skeleton.items():
        if onward.get(node.parent) == path:
            chain = ends.pop(node.parent)
        else:
            chain = []
            chains.append(chain)
        chain.append(path)
        ends[path] = chain
    return chains


def middle_joint(chain: list[str], start: int, end: int, rest: Rest) -> int | None:
    """The place of the elbow or the knee between two places of a chain: the joint nearest to
    half of the length."""
    along = [0.0]
    for index in range(start, end):
        along.append(along[-1] + length(bone(rest, chain[index], chain[index + 1])))
    half = along[-1] / 2.0
    between = range(start + 1, end)
    return min(between, key=lambda index: abs(along[index - start] - half), default=None)


def limb_joints(chain: list[str], end: int, rest: Rest, left: Vec) -> list[int]:
    """The places in a chain of the joints of a limb, from the shoulder or the hip on: without
    the clavicle above it, and without a roll joint, which lies on a straight bone between two
    others. `end` is the place of the wrist or the ankle."""
    top = 0
    middle = middle_joint(chain, 1, end, rest)
    if middle is not None:
        link = bone(rest, chain[0], chain[1])
        upper = length(bone(rest, chain[1], chain[middle]))
        # A thigh can be as short, but it goes down or forward.
        aside = abs(dot(link, left)) >= ASIDE * length(link)
        if length(link) < (SHORT_LINK if aside else SAME_PLACE) * upper:
            top = 1

    kept = {top, middle_joint(chain, top, end, rest), *range(end, len(chain))}
    for index in range(top + 1, end):
        inward = bone(rest, chain[index - 1], chain[index])
        outward = bone(rest, chain[index], chain[index + 1])
        if angle_between(inward, outward) >= IN_LINE:
            kept.add(index)
    return [index for index in range(top, len(chain)) if index in kept]


def unescaped(name: str) -> str:
    """The name a node had before an FBX wrote its dots and spaces as FBXASC046."""
    return ESCAPED.sub(lambda found: chr(int(found[1])), name)


def named_sides(skeleton: Skeleton) -> tuple[dict[str, str], dict[str, str]]:
    """Sides and twins of the nodes whose names come in a left and right pair."""
    names = {path: unescaped(node.name) for path, node in skeleton.items()}
    paths = {name: path for path, name in names.items()}
    sides: dict[str, str] = {}
    twins: dict[str, str] = {}
    for path, name in names.items():
        other = other_side(name)
        if other == name or other not in paths:
            continue
        differs = next(index for index in range(len(name)) if name[index] != other[index])
        sides[path] = "l" if name[differs] in "lL" else "r"
        twins[path] = paths[other]
    return sides, twins


def read_rig(skeleton: Skeleton, rest: Rest, up: int, contacts: list[str]) -> Rig:
    """Forward comes from the feet as they lie on the ground, else from left and right twins,
    else it is the way Maya's front view faces and the body is not known. A leg is a chain
    that comes down to the ground, or whose twin does; when none does, one with a contact. Feet
    come in pairs: a tail on the floor is none."""
    chains = chains_of(skeleton, rest)
    where = {
        path: (number, index)
        for number, chain in enumerate(chains)
        for index, path in enumerate(chain)
    }
    heights = [place.position[up] for place in rest.values()]
    size = reference_size([place.position for place in rest.values()])
    low = min(heights) + LOW * (max(heights) - min(heights))

    held = {where[contact][0] for contact in contacts}
    ankles = {}
    for number, chain in enumerate(chains):
        down = [index for index, path in enumerate(chain) if rest[path].position[up] < low]
        if down and down[-1] == len(chain) - 1 and down[0] > 0:
            ankles[number] = down[0]

    sides, twins = named_sides(skeleton)
    legs = {*ankles, *(where[twins[path]][0] for path in twins if where[path][0] in ankles)}
    if sides:
        paired = {number for number in ankles if chains[number][0] in sides}
    else:
        paired = ankles.keys() & held or set(ankles)
    feet = NOWHERE
    for number in paired:
        chain = chains[number]
        feet = add(feet, horizontal(bone(rest, chain[ankles[number]], chain[-1]), up))

    across = NOWHERE
    for path, twin in twins.items():
        if sides[path] == "l":
            across = add(across, horizontal(bone(rest, twin, path), up))

    up_axis = (0.0, 1.0, 0.0) if up == 1 else (0.0, 0.0, 1.0)
    forward = (0.0, 0.0, 1.0) if up == 1 else (0.0, -1.0, 0.0)
    known = True
    if length(feet) > FOOT * size:
        forward = unit(feet)
    elif length(across) > FOOT * size:
        forward = cross(unit(across), up_axis)
    else:
        known = False
    left = cross(up_axis, forward)

    if known and not sides:
        middle = median(dot(place.position, left) for place in rest.values())
        for path, place in rest.items():
            offset = dot(place.position, left) - middle
            if abs(offset) > SIDE_GAP * size:
                sides[path] = "l" if offset > 0.0 else "r"
    whole = {path: sides.get(path, "") for path in skeleton}

    # A hand is where fingers part.
    fingers = Counter(skeleton[chain[0]].parent for chain in chains if len(chain) > 1)
    joints = []
    for number, chain in enumerate(chains):
        ends = [index for index, path in enumerate(chain) if path in contacts]
        if number in ankles:
            ends.append(ankles[number])
        ends += [index for index, path in enumerate(chain) if fingers[path] > 1][-1:]
        ends.append(len(chain) - 1)
        joints.append(limb_joints(chain, ends[0], rest, left))
    return Rig(chains, where, joints, legs or held, whole, twins, up_axis, forward, left, known)


def limb(rig: Rig, contact: str) -> list[str]:
    """The chain a contact is part of, from the top of the limb to its tip."""
    number, index = rig.where[contact]
    top = rig.joints[number][0]
    return rig.chains[number][top if index >= top else 0 :]


def local_turns(skeleton: Skeleton, path: str) -> list[Quat]:
    node = skeleton[path]
    if node.parent not in skeleton:
        return node.rotations
    above = skeleton[node.parent].rotations
    return [multiply(conjugate(above[at]), own) for at, own in enumerate(node.rotations)]


def default_joints(
    skeleton: Skeleton, rig: Rig, contacts: list[str], candidates: list[str]
) -> list[str]:
    """The joints worth a curve: the legs down to their contacts, or without contacts the
    candidates that turn most in the clip."""
    if contacts:
        found: list[str] = []
        for contact in contacts:
            chain = limb(rig, contact)
            found += [path for path in chain[: chain.index(contact) + 1] if path not in found]
        return found

    swings = {}
    for path in candidates:
        turns = local_turns(skeleton, path)
        swings[path] = max(turn(turns[0], other) for other in turns)
    lively = sorted(
        (path for path in candidates if swings[path] >= LIVELY), key=lambda path: -swings[path]
    )
    return [path for path in skeleton if path in lively[:MOST]]


def unlikeness(rest: Rest, skeleton: Skeleton, up: int, index: int) -> float:
    """How far the bones that stand upright in a frame are from upright in the rest pose: 0
    when they stand the same way, 1 when they lie flat, 2 when they are upside down."""
    total = 0.0
    apart = 0.0
    for path, node in skeleton.items():
        if node.parent not in skeleton:
            continue
        resting = bone(rest, node.parent, path)
        rise = unit(sub(node.positions[index], skeleton[node.parent].positions[index]))[up]
        if abs(rise) > STEEP:
            total += length(resting)
            apart += length(resting) * abs(unit(resting)[up] - rise)
    return apart / total if total else 0.0


def stands(rest: Rest, skeleton: Skeleton, up: int) -> bool:
    """False for a rig folded up: one with no joint orients, whose zero pose strings the bones
    along a line no frame of the clip comes near."""
    turns = [place.rotation for place in rest.values()]
    if any(turn(turns[0], other) > 1.0 for other in turns):
        return True
    last = len(next(iter(skeleton.values())).positions) - 1
    picked = sorted({round(last * step / (SAMPLES - 1)) for step in range(SAMPLES)})
    return any(unlikeness(rest, skeleton, up, index) < FOLDED for index in picked)


def trunk_line(skeleton: Skeleton, rig: Rig) -> tuple[str, str] | None:
    """The two nodes of the trunk that limbs hang from: the pelvis and the chest."""
    anchors = []
    for chain in rig.chains:
        above = skeleton[chain[0]].parent
        if rig.sides[chain[0]] and rig.sides.get(above) == "" and above not in anchors:
            anchors.append(above)
    order = list(skeleton)
    anchors.sort(key=order.index)
    return (anchors[0], anchors[-1]) if len(anchors) > 1 else None


def planted_flat(node: Node, setup: Setup) -> tuple[Quat, int] | None:
    """How a foot or a toe lies when it stands: the middle tilt of its planted frames, with
    the heading of the first of them, and which frame that is."""
    steps = level_steps(node.positions, setup)
    if not steps:
        return None
    first = node.rotations[steps[0]]
    tilts = steady(
        [tilt_of(multiply(node.rotations[index], conjugate(first)), setup.up) for index in steps]
    )
    middle = [median(tilt[part] for tilt in tilts) for part in range(4)]
    size = math.sqrt(sum(value * value for value in middle))
    flat = (middle[0] / size, middle[1] / size, middle[2] / size, middle[3] / size)
    return multiply(flat, first), steps[0]


def built_rest(skeleton: Skeleton, contacts: list[str], setup: Setup) -> Rest:
    """A neutral pose for a rig that has none: the trunk of its most upright frame set
    upright, the two long bones of each arm and leg straight down, feet as they lie when
    planted, facing forward."""
    count = len(next(iter(skeleton.values())).positions)
    first = {path: Place(node.positions[0], node.rotations[0]) for path, node in skeleton.items()}
    rig = read_rig(skeleton, first, setup.up, contacts)
    down = times(rig.up, -1.0)

    at = 0
    upright = STILL
    line = trunk_line(skeleton, rig)
    if line:
        low, high = (skeleton[path].positions for path in line)
        leans = [unit(sub(high[index], low[index])) for index in range(count)]
        at = max(range(count), key=lambda index: leans[index][setup.up])
        if leans[at][setup.up] > UPRIGHT:
            upright = shortest(leans[at], rig.up, rig.forward)
    pose = {path: Place(node.positions[at], node.rotations[at]) for path, node in skeleton.items()}

    straight: dict[str, str] = {}
    flat: dict[str, Quat] = {}
    for chain, joints in zip(rig.chains, rig.joints, strict=True):
        above = skeleton[chain[0]].parent
        if not rig.sides[chain[0]] or rig.sides.get(above) != "":
            continue
        top = joints[0]
        ends = [index for index in range(top, len(chain)) if chain[index] in contacts]
        stop = joints[:3][-1]
        if ends:
            stop = min(ends[0], stop)
        for index in range(top, stop):
            straight[chain[index]] = chain[index + 1]

        turns = skeleton[above].rotations
        for path in chain[stop:] if ends else []:
            found = planted_flat(skeleton[path], setup)
            if found:
                heading = yaw_of(multiply(turns[at], conjugate(turns[found[1]])), setup.up)
                flat[path] = multiply(heading, found[0])

    rest: Rest = {}
    for path, node in skeleton.items():
        was = pose[path]
        if node.parent not in skeleton:
            rest[path] = Place(was.position, multiply(upright, was.rotation))
            continue
        carried = multiply(rest[node.parent].rotation, conjugate(pose[node.parent].rotation))
        offset = rotate(carried, bone(pose, node.parent, path))
        rotation = multiply(carried, was.rotation)
        if path in straight:
            hanging = unit(rotate(carried, bone(pose, path, straight[path])))
            rotation = multiply(shortest(hanging, down, rig.forward), rotation)
        rest[path] = Place(add(rest[node.parent].position, offset), flat.get(path, rotation))
    return facing_forward(skeleton, rest, setup.up, contacts)


def facing_forward(skeleton: Skeleton, rest: Rest, up: int, contacts: list[str]) -> Rest:
    """The pose turned about the up axis to face the way a rest pose in Maya does, so the
    axes read from it do not depend on where the clip was heading."""
    rig = read_rig(skeleton, rest, up, contacts)
    if not rig.known:
        return rest
    usual = (0.0, 0.0, 1.0) if up == 1 else (0.0, -1.0, 0.0)
    spin = shortest(rig.forward, usual, rig.up)
    return {
        path: Place(rotate(spin, place.position), multiply(spin, place.rotation))
        for path, place in rest.items()
    }


def rest_bend(rig: Rig, skeleton: Skeleton, rest: Rest, path: str) -> tuple[Vec, float]:
    """The axis a joint is bent about at rest, and by how many degrees."""
    number, index = rig.where[path]
    chain = rig.chains[number]
    above = skeleton[path].parent
    while above in skeleton and length(bone(rest, above, path)) < 1e-6:
        above = skeleton[above].parent
    if above not in skeleton or index + 1 == len(chain):
        return NOWHERE, 0.0
    inward = unit(bone(rest, above, path))
    outward = unit(bone(rest, path, chain[index + 1]))
    return unit(cross(inward, outward)), angle_between(inward, outward)


def shared_axis(turns: list[Quat]) -> Vec:
    """The axis the turns of a clip mostly go about, its largest part positive."""
    spread = [[sum(q[row] * q[column] for q in turns) for column in range(3)] for row in range(3)]
    x, y, z = largest_eigenvector(spread)
    lead = max((x, y, z), key=abs)
    return unit(times((x, y, z), math.copysign(1.0, lead)))


def flexion(
    rig: Rig, skeleton: Skeleton, rest: Rest, path: str, turns: list[Quat]
) -> tuple[Vec, Quat]:
    """The axis a joint flexes about, and for a hip or a shoulder the turn that lays a limb
    hanging down where it is at rest, so that it is read as if it hung.

    The trunk bends about the body's left. A limb hanging straight down flexes about its
    right, a knee about its left, and that axis goes with the bone to where it lies at rest:
    a forearm in a T-pose flexes about the vertical. A joint clearly bent at rest flexes the
    way it is bent. With no body to go by, any bend at rest decides, else the clip does."""
    number, index = rig.where[path]
    chain = rig.chains[number]
    axis, bend = rest_bend(rig, skeleton, rest, path)
    twin = rig.twins.get(path)
    if twin:
        bend = (bend + rest_bend(rig, skeleton, rest, twin)[1]) / 2.0

    if not rig.known:
        return (axis if bend >= FAINT_BEND else shared_axis(turns)), STILL
    if not rig.sides[path]:
        return rig.left, STILL

    right = times(rig.left, -1.0)
    if index + 1 == len(chain):
        return right, STILL
    hung = shortest(times(rig.up, -1.0), unit(bone(rest, path, chain[index + 1])), rig.forward)
    joints = rig.joints[number]
    if index == joints[0] and not rig.sides.get(skeleton[chain[0]].parent, ""):
        return right, hung
    if bend >= CLEAR_BEND and index > joints[0]:
        return axis, STILL
    knee = number in rig.legs and joints[1:2] == [index]
    return rotate(hung, rig.left if knee else right), STILL


def unwrapped(angles: list[float]) -> list[float]:
    out: list[float] = []
    before = 0.0
    for angle in angles:
        before = angle + 360.0 * round((before - angle) / 360.0)
        out.append(before)
    return out


def steady(turns: list[Quat]) -> list[Quat]:
    """The same turns with no sign flip from one frame to the next."""
    out: list[Quat] = []
    before = STILL
    for q in turns:
        if q[0] * before[0] + q[1] * before[1] + q[2] * before[2] + q[3] * before[3] < 0.0:
            q = (-q[0], -q[1], -q[2], -q[3])
        out.append(q)
        before = q
    return out


def speeds(angles: list[float], setup: Setup, loop: bool) -> list[float]:
    """Degrees per second. In a loop the last frame of a span is its first pose again."""
    frames = setup.frames
    out = [0.0] * len(angles)
    for first, last in setup.spans:
        for index in range(first, last + 1):
            before = max(index - 1, first)
            after = min(index + 1, last)
            turned = angles[after] - angles[before]
            took = frames[after] - frames[before]
            if loop and index in (first, last):
                turned = angles[first + 1] - angles[first] + angles[last] - angles[last - 1]
                took = frames[first + 1] - frames[first] + frames[last] - frames[last - 1]
            out[index] = turned / took * setup.fps
    return out


def flexed(turns: list[Quat], axis: Vec, hung: Quat = STILL) -> list[float]:
    """Degrees of each turn about the axis, for a limb that hangs down at 0."""
    zero = about(hung, axis)
    return unwrapped([about(multiply(spin, hung), axis) - zero for spin in turns])


def limb_place(rig: Rig, skeleton: Skeleton, path: str) -> str:
    """Which joint of an arm or a leg this is, counted from the shoulder or the hip; "" for a
    roll joint too."""
    number, index = rig.where[path]
    chain = rig.chains[number]
    above = skeleton[chain[0]].parent
    if len(chain) < 3 or not rig.sides[path] or rig.sides.get(above):
        return ""
    joints = rig.joints[number]
    if index > joints[0] and index not in joints:
        return ""
    limb_name = "leg" if number in rig.legs else "arm"
    at = joints.index(index) if index in joints else index - joints[0]
    return f"{limb_name} {at}"


def fixed_bone(skeleton: Skeleton, rest: Rest, start: str, end: str) -> Vec | None:
    """From one node to the next in the axes of the first; None when that changes in the clip."""
    first, second = skeleton[start], skeleton[end]
    last = len(first.positions) - 1
    ways = []
    for index in sorted({round(last * step / (SAMPLES - 1)) for step in range(SAMPLES)}):
        way = sub(second.positions[index], first.positions[index])
        ways.append(rotate(conjugate(first.rotations[index]), way))
    span = max(length(way) for way in ways)
    if any(length(sub(way, ways[0])) > RIGID * span for way in ways):
        return None
    return rotate(conjugate(rest[start].rotation), bone(rest, start, end))


def joint_angles(
    skeleton: Skeleton,
    rest: Rest,
    picked: list[str],
    contacts: list[str],
    setup: Setup,
    loop: bool,
) -> list[Joint]:
    """A "joint" angle for each picked node, and after it a "ground" one when the node is a
    contact: its tilt against the ground, heel up positive, whatever way it is heading."""
    rig = read_rig(skeleton, rest, setup.up, contacts)
    joints = []
    for path in picked:
        node = skeleton[path]
        number, index = rig.where[path]
        chain = rig.chains[number]
        below = None
        if index + 1 < len(chain):
            below = fixed_bone(skeleton, rest, path, chain[index + 1])
        own = conjugate(rest[path].rotation)
        turns = [multiply(spin, own) for spin in local_turns(skeleton, path)]
        zero = Zero(rest[path].rotation, STILL, STILL, None, below)
        above = ""
        if node.parent in skeleton:
            held = rest[node.parent].rotation
            turns = [multiply(held, spin) for spin in turns]
            above = skeleton[node.parent].name
            zero = zero._replace(parent=held, above=fixed_bone(skeleton, rest, node.parent, path))
        turns = steady(turns)

        side_of = rig.sides[path]
        place = limb_place(rig, skeleton, path)
        axis, hung = flexion(rig, skeleton, rest, path, turns)
        zero = zero._replace(hung=hung)
        angles = flexed(turns, axis, hung)
        swing = speeds(angles, setup, loop)
        joints.append(
            Joint(node.name, above, side_of, "joint", axis, angles, swing, turns, place, zero)
        )
        if path not in contacts:
            continue

        foot = unit(horizontal(bone(rest, path, chain[-1]), setup.up))
        pitch = cross(rig.up, foot if foot != NOWHERE else rig.forward)
        tilts = steady([tilt_of(multiply(spin, own), setup.up) for spin in node.rotations])
        angles = flexed(tilts, pitch)
        swing = speeds(angles, setup, loop)
        zero = zero._replace(hung=STILL)
        joints.append(
            Joint(node.name, "", side_of, "ground", pitch, angles, swing, tilts, place, zero)
        )
    return joints
