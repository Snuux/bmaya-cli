"""The finish of a drawn tile, read from its depth: hollows darken and outlines are inked, so a
shape reads before its edges do. In numpy, no maya import."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from bmaya_bridge import softrender
from bmaya_bridge.projection import View

INK = np.array((34, 38, 48), dtype=np.float32)
OUTLINE = 0.62
# The depth every other share is taken of, as a share of the width of what the tile shows. It
# must not be read from the tile's depths: what stands behind would set how dark a dent is.
SHOWN = 0.4
# A step in depth over this share of it is an outline inside the model.
STEP = 0.035
# Hollows: how far around a pixel they are looked for, as shares of the tile, in how many
# directions, and how deep one is, as a share of SHOWN, when it is at its darkest.
REACHES = (0.008, 0.02, 0.04)
DIRECTIONS = 5
DEEP = 0.035
# What stands further in front than this is another part, not the wall of a hollow.
FAR = 0.12
DARKEST = 0.42
# Hollows have soft edges, so they are found on a picture about this wide and stretched.
COARSE = 320


def finish(
    canvas: softrender.Canvas,
    view: View,
    scale: int,
    hollows: bool = True,
    keep: Sequence[softrender.Color] = (),
) -> None:
    """`scale` is how many canvas pixels make one of the picture; pixels in a color of `keep`,
    drawn over the meshes, stay as they are."""
    shape = (canvas.height, canvas.width)
    nearness = np.frombuffer(canvas.depth, dtype=np.float64).reshape(shape)
    covered = nearness != softrender.NOWHERE
    if not covered.any():
        return

    # A ring of background stays around the model, for its outline.
    window = tuple(
        slice(max(int(found[0]) - scale, 0), int(found[-1]) + scale + 1)
        for found in (np.flatnonzero(covered.any(axis=1)), np.flatnonzero(covered.any(axis=0)))
    )
    covered = covered[window]
    seen = nearness[window][covered]
    # A perspective camera keeps 1 / distance, whose logarithm steps by the step in depth
    # over the distance: in widths of the tile there, as left and right are at distance 1.
    seen = seen if view.ortho else np.log(seen)
    depth = np.zeros(covered.shape, dtype=np.float32)
    depth[covered] = (seen - seen.min()) / ((view.right - view.left) * SHOWN)

    packed = np.frombuffer(canvas.pixels, dtype=np.uint32).reshape(shape)[window]
    light = np.ones(covered.shape, dtype=np.float32)
    if hollows:
        light -= hollow(depth, covered, canvas.width)
    ink = np.where(outline(depth, covered, scale), np.float32(OUTLINE), np.float32(0.0))
    done = np.full(covered.shape, 0xFF000000, dtype=np.uint32)
    for channel, shift in enumerate((16, 8, 0)):
        tone = (packed >> shift & 255).astype(np.float32) * light
        tone += (INK[channel] - tone) * ink
        done |= (tone + 0.5).astype(np.uint32) << shift

    changed = covered
    for color in keep:
        changed = changed & (packed != softrender.pack(color))
    packed[changed] = done[changed]


def hollow(depth: np.ndarray, covered: np.ndarray, width: int) -> np.ndarray:
    """How much darker each pixel is for lying in a hollow, from 0 to DARKEST. `width` is the
    width of the whole tile."""
    step = max(1, round(width / COARSE))
    small = depth[::step, ::step]
    room = int(width / step * max(REACHES)) + 1
    around = np.pad(small, room, mode="edge")
    solid = np.pad(covered[::step, ::step], room, mode="edge")
    found = np.zeros_like(small)
    for reach in REACHES:
        for number in range(DIRECTIONS):
            angle = np.pi * (number + 0.5) / DIRECTIONS
            across = round(width / step * reach * float(np.cos(angle)))
            down = round(width / step * reach * float(np.sin(angle)))
            one = beside(around, room, across, down)
            two = beside(around, room, -across, -down)
            both = beside(solid, room, across, down) & beside(solid, room, -across, -down)
            # Both sides together: on a slope one side rises as much as the other falls.
            rise = near_rise(one - small) + near_rise(two - small)
            found += np.where(both, np.maximum(rise, 0.0), 0.0)

    found /= 2.0 * len(REACHES) * DIRECTIONS * DEEP
    dark = np.pad(DARKEST * (1.0 - np.exp(-2.0 * found)), 1, mode="edge")
    dark = (dark[:-2] + 2.0 * dark[1:-1] + dark[2:]) / 4.0
    dark = (dark[:, :-2] + 2.0 * dark[:, 1:-1] + dark[:, 2:]) / 4.0
    return stretched(stretched(dark, step, depth.shape[0]).T, step, depth.shape[1]).T


def near_rise(rise: np.ndarray) -> np.ndarray:
    """The rise towards the eye, less and less of it past FAR and none at twice that."""
    return np.clip(rise, -FAR, FAR) * np.clip(2.0 - rise / FAR, 0.0, 1.0)


def beside(padded: np.ndarray, room: int, across: int, down: int) -> np.ndarray:
    """The picture inside a border `room` wide, moved; past its edge the last pixels go on."""
    rows, columns = padded.shape
    return padded[room + down : rows - room + down, room + across : columns - room + across]


def stretched(values: np.ndarray, step: int, rows: int) -> np.ndarray:
    """`rows` rows from every `step`-th one, blended in between."""
    at = np.arange(rows, dtype=np.float32) / step
    low = at.astype(int)
    high = np.minimum(low + 1, len(values) - 1)
    share = (at - low)[:, None]
    return values[low] * (1.0 - share) + values[high] * share


def outline(depth: np.ndarray, covered: np.ndarray, thickness: int) -> np.ndarray:
    """Covered pixels next to the background or in front of a step in depth."""
    around = np.pad(depth, thickness, mode="edge")
    solid = np.pad(covered, thickness, mode="edge")
    found = np.zeros_like(covered)
    for across, down in ((thickness, 0), (0, thickness)):
        one = depth - beside(around, thickness, across, down)
        two = depth - beside(around, thickness, -across, -down)
        # Against the slope of the surface, so a steep side is not a step.
        found |= (one - np.abs(two) > STEP) | (two - np.abs(one) > STEP)
        found |= ~beside(solid, thickness, across, down)
        found |= ~beside(solid, thickness, -across, -down)
    return found & covered
