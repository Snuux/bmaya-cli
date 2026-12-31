"""Bones that change their length in a clip: a joint that slides on its parent. No maya import.

Hips over a root, twist joints, props and faces slide by design and are left out, and so is a limb
that stretches: there the bone before or after grows by the same share.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from statistics import median
from typing import Any, NamedTuple

from bmaya_bridge.bodyroles import FAN, HELPER, words
from bmaya_bridge.motioncheck import Setup, Track, in_scene, label, rnd

SLID = 0.02
"""How much of its usual length a bone may gain or lose."""
LEAST = 0.002
"""The same as a share of the size of the character, for bones as short as those of fingers."""
ALIKE = 0.25
"""How far a neighbour's growth may be from the bone's own, as a share of it, in a stretch."""
PROP = re.compile(r"\b(weapon|prop|gun|sword|item|attach|socket|slot|holster)\b")
HEAD = re.compile(r"\bhead\b")


class Bone(NamedTuple):
    joint: str
    parent: str


class Slide(NamedTuple):
    bone: Bone
    lengths: list[float]


def name_words(path: str) -> str:
    return words(path.rsplit("|", 1)[-1])


def limb_bones(parents: dict[str, str], length: Callable[[Bone], float]) -> list[Bone]:
    """The bones of a skeleton that should keep their length: those from the hips on, or from the
    second joint on where nothing branches. `parents` maps joints to theirs, "" for the top."""
    kids: dict[str, list[str]] = {path: [] for path in parents}
    tops = []
    for path in sorted(parents, key=lambda each: each.count("|")):
        named = name_words(path)
        if parents[path] not in kids:
            tops.append(path)
        elif not (HELPER.search(named) or PROP.search(named)):
            kids[parents[path]].append(path)

    found = []
    for top in tops:
        hips = hips_of(top, kids)
        waiting = [hips] if hips else kids[top]
        while waiting:
            over = waiting.pop()
            if HEAD.search(name_words(over)):
                continue
            waiting += kids[over]
            limbs = [Bone(kid, over) for kid in kids[over] if kids[kid]]
            tips = [Bone(kid, over) for kid in kids[over] if not kids[kid]]
            if limbs or not 0 < len(tips) < FAN:
                found += limbs
            else:
                found.append(max(tips, key=length))
    return found


def hips_of(top: str, kids: dict[str, list[str]]) -> str:
    """The first joint two limbs leave from; "" for a chain."""
    while kids[top]:
        limbs = [kid for kid in kids[top] if kids[kid]]
        if len(limbs) > 1:
            return top
        if not limbs:
            break
        top = limbs[0]
    return ""


def lengths_of(bone: Bone, tracks: dict[str, Track]) -> list[float]:
    ends = zip(tracks[bone.joint].positions, tracks[bone.parent].positions, strict=True)
    return [math.dist(end, start) for end, start in ends]


def slides(parents: dict[str, str], tracks: dict[str, Track], size: float) -> list[Slide]:
    """The bones whose length changes while their neighbours keep theirs or change otherwise."""

    def first_length(bone: Bone) -> float:
        return math.dist(tracks[bone.joint].positions[0], tracks[bone.parent].positions[0])

    bones = limb_bones(parents, first_length)
    lengths = {bone: lengths_of(bone, tracks) for bone in bones}
    found = []
    for bone, own in lengths.items():
        if not slid(own, size):
            continue
        near = [each for each in bones if bone.parent == each.joint or bone.joint == each.parent]
        if not any(grows_alike(own, lengths[each]) for each in near):
            found.append(Slide(bone, own))
    return found


def slid(lengths: list[float], size: float) -> bool:
    return max(lengths) - min(lengths) > max(SLID * median(lengths), LEAST * size)


def grows_alike(one: list[float], other: list[float]) -> bool:
    low = one.index(min(one))
    high = one.index(max(one))
    if min(one[low], other[low]) <= 0.0:
        return False
    growth = one[high] / one[low] - 1.0
    return abs(other[high] / other[low] - 1.0 - growth) <= ALIKE * growth


def issue_of(slide: Slide, tracks: dict[str, Track], setup: Setup, why: str) -> dict[str, Any]:
    lengths = slide.lengths
    usual = median(lengths)
    least = max(SLID * usual, LEAST * setup.size) / 2.0
    off = [index for index, each in enumerate(lengths) if abs(each - usual) > least]
    issue: dict[str, Any] = {
        "type": "bone_length",
        "node": tracks[slide.bone.joint].name,
        "parent": tracks[slide.bone.parent].name,
        "frames": [label(setup.frames[off[0]]), label(setup.frames[off[-1]])],
        "min": in_scene(min(lengths), setup.unit),
        "max": in_scene(max(lengths), setup.unit),
    }
    if usual > 0.0:
        issue["share"] = rnd((max(lengths) - min(lengths)) / usual, 2)
    if why:
        issue["why"] = why
    return issue
