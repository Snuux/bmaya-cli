"""How the camera of a film of `bmaya motion` goes along with the character. Pure Python: no maya
import. Lengths are cm.

It never follows the feet, so a foot that slips on the ground is seen to slip.
"""

from __future__ import annotations

import math

from bmaya_bridge.gait import STILL
from bmaya_bridge.jointmotion import add, times
from bmaya_bridge.motioncheck import Vec, horizontal
from bmaya_bridge.skeleton import length, sub

# Shares of the character's size.
STRAYS = 0.4
"""A character that stays this near its place is watched by a camera that stands still."""
CLIMBS = 1.0
"""Up and down it has to go further: a jump or a fall is seen against a still ground."""

CALM_SECONDS = 0.5
"""The camera takes no notice of what lasts about this long, such as the sway of a step."""


def follow(
    trunk: list[Vec], size: float, up: int, frames_per_second: float, loop: bool
) -> list[Vec]:
    """How far the camera has gone at each frame from where it stands at the first one. `trunk`
    is the path of the body it goes along with."""
    path = glide(trunk, CALM_SECONDS * frames_per_second, loop)
    level = [horizontal(sub(at, path[0]), up) for at in path]
    rise = [sub(sub(at, path[0]), flat) for at, flat in zip(path, level, strict=True)]
    if reach(level) < STRAYS * size:
        level = [STILL] * len(path)
    if reach(rise) < CLIMBS * size:
        rise = [STILL] * len(path)
    return [add(flat, high) for flat, high in zip(level, rise, strict=True)]


def glide(path: list[Vec], calm: float, loop: bool) -> list[Vec]:
    """The path without what is shorter than about `calm` frames. It begins and ends where the
    path does; that of a cycle goes on through the seam at the same speed."""
    last = len(path) - 1
    if last < 1:
        return list(path)
    whole = sub(path[-1], path[0])
    line = [add(path[0], times(whole, at / last)) for at in range(last + 1)]
    off = [sub(place, straight) for place, straight in zip(path, line, strict=True)]

    def beyond(at: int) -> Vec:
        if loop:
            return off[at % last]
        if at < 0:
            return times(off[min(-at, last)], -1.0)
        if at > last:
            return times(off[max(2 * last - at, 0)], -1.0)
        return off[at]

    wide = math.ceil(3.0 * calm)
    weights = [math.exp(-0.5 * (step / calm) ** 2) for step in range(-wide, wide + 1)]
    total = sum(weights)
    calmed = []
    for at, straight in enumerate(line):
        around = [beyond(at + step) for step in range(-wide, wide + 1)]
        x, y, z = (
            sum(weight * place[axis] for weight, place in zip(weights, around, strict=True))
            for axis in range(3)
        )
        calmed.append(add(straight, times((x, y, z), 1.0 / total)))
    return calmed


def reach(path: list[Vec]) -> float:
    """The diagonal of the box around a path."""
    x, y, z = (max(axis) - min(axis) for axis in zip(*path, strict=True))
    return length((x, y, z))
