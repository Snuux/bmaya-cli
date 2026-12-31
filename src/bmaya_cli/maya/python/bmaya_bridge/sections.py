"""A mesh cut by planes: the outline of the skin round a point, its middle, and what lies
inside the skin. Holes, open rims and reversed faces do not stop any of it. No maya import."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

WAYS_OUT = 8
"""Rays in the plane that vote whether a point is inside an outline."""
FIRST_TURN = 0.1
"""Radians, so that no ray runs along an axis, where the edges of a model often lie."""
TINY = 1e-9


class Outline(NamedTuple):
    """One line of skin on a plane as pieces from `starts` to `ends`, in no order. `edges` are
    the pairs of vertices whose edges the plane crosses there."""

    starts: np.ndarray
    ends: np.ndarray
    normal: np.ndarray
    middle: np.ndarray
    radius: float
    edges: np.ndarray


def unit(vector: np.ndarray) -> np.ndarray:
    return vector / max(float(np.linalg.norm(vector)), TINY)


def across(normal: np.ndarray) -> np.ndarray:
    """Any direction in the plane."""
    return unit(np.cross(normal, np.eye(3)[int(np.argmin(np.abs(normal)))]))


def outlines(
    points: np.ndarray, triangles: np.ndarray, spot: np.ndarray, normal: np.ndarray
) -> list[Outline]:
    """What the plane through `spot` cuts out of the skin, one item for each separate line."""
    height = (points - spot) @ normal
    height = np.where(height == 0.0, TINY, height)
    over = height > 0.0
    first, second, third = (over[triangles[:, corner]] for corner in range(3))
    met = triangles[(first != second) | (second != third)]
    if not len(met):
        return []

    ways = np.stack([met, np.roll(met, -1, axis=1)], axis=2)
    crossed = over[ways[:, :, 0]] != over[ways[:, :, 1]]
    pairs = np.sort(ways[crossed], axis=1)
    keys, number = np.unique(pairs[:, 0] * len(points) + pairs[:, 1], return_inverse=True)
    low, high = keys // len(points), keys % len(points)
    share = height[low] / (height[low] - height[high])
    places = points[low] + share[:, None] * (points[high] - points[low])

    pieces = number.reshape(-1, 2)
    label = joined(pieces, len(keys))[pieces[:, 0]]
    found = []
    for one in np.unique(label):
        mine = pieces[label == one]
        starts, ends = places[mine[:, 0]], places[mine[:, 1]]
        long = np.linalg.norm(ends - starts, axis=1)
        if long.sum() < TINY:
            continue
        middle = (long[:, None] * (starts + ends) / 2.0).sum(axis=0) / long.sum()
        radius = float(long.sum() / (2.0 * np.pi))
        used = np.unique(mine)
        edges = np.stack([low[used], high[used]], axis=1)
        found.append(Outline(starts, ends, normal, middle, radius, edges))
    return found


def joined(pairs: np.ndarray, count: int) -> np.ndarray:
    """A label for each of `count` things, the same for those that pairs tie together."""
    label = np.arange(count)
    while True:
        least = label.copy()
        np.minimum.at(least, pairs[:, 0], label[pairs[:, 1]])
        np.minimum.at(least, pairs[:, 1], label[pairs[:, 0]])
        least = least[least]
        if (least == label).all():
            return label
        label = least


def crossings(outline: Outline, spot: np.ndarray, way: np.ndarray) -> np.ndarray:
    """How far from the spot along `way` its line meets the outline, behind it as minus."""
    aside = np.cross(outline.normal, way)
    first, last = (outline.starts - spot) @ aside, (outline.ends - spot) @ aside
    met = (first > 0.0) != (last > 0.0)
    share = first[met] / (first[met] - last[met])
    along = (outline.starts[met] - spot) @ way
    return along + share * ((outline.ends[met] - spot) @ way - along)


def reach(outline: Outline, way: np.ndarray) -> float:
    """From the middle of an outline to its skin."""
    found = crossings(outline, outline.middle, way)
    ahead = found[found > 0.0]
    return float(ahead.max()) if len(ahead) else outline.radius


def seen(outline: Outline, spot: np.ndarray) -> np.ndarray:
    """How often each ray from the spot, `WAYS_OUT` of them all round, meets the outline."""
    one = across(outline.normal)
    flat = np.stack([one, np.cross(outline.normal, one)], axis=1)
    turns = FIRST_TURN + 2.0 * np.pi * np.arange(WAYS_OUT) / WAYS_OUT
    ways = np.stack([np.cos(turns), np.sin(turns)])
    asides = np.stack([-ways[1], ways[0]])

    first, last = (outline.starts - spot) @ flat, (outline.ends - spot) @ flat
    left, right = first @ asides, last @ asides
    met = (left > 0.0) != (right > 0.0)
    share = np.where(met, left / np.where(met, left - right, 1.0), 0.0)
    ahead = first @ ways + share * ((last - first) @ ways)
    return (met & (ahead > 0.0)).sum(axis=0)


def holds(outline: Outline, spot: np.ndarray) -> bool:
    around = outline.starts - spot
    if (around.min(axis=0) > 0.0).any() or (around.max(axis=0) < 0.0).any():
        return False
    return int((seen(outline, spot) % 2).sum()) > WAYS_OUT / 2


def walled(cut: list[Outline], spot: np.ndarray) -> bool:
    """Whether skin closes the plane all round: a hollow in the body, like the mouth. One ray
    may find the way out."""
    met = [seen(one, spot) > 0 for one in cut]
    return bool(met) and int(np.any(met, axis=0).sum()) >= WAYS_OUT - 1


def gap(outline: Outline, spot: np.ndarray) -> float:
    """From a point of the plane to the nearest skin of the outline."""
    line = outline.ends - outline.starts
    size = (line * line).sum(axis=1).clip(TINY**2)
    along = (((spot - outline.starts) * line).sum(axis=1) / size).clip(0.0, 1.0)
    near = outline.starts + along[:, None] * line
    return float(np.linalg.norm(near - spot, axis=1).min())


def turns_round(points: np.ndarray, triangles: np.ndarray, spots: np.ndarray) -> np.ndarray:
    """How many times the skin goes round each point: about 1 inside, 0 outside, 2 where one
    piece lies in another, minus for skin that is inside out."""
    out = np.empty(len(spots))
    for number, spot in enumerate(spots):
        a, b, c = (points[triangles[:, corner]] - spot for corner in range(3))
        long_a, long_b, long_c = (np.linalg.norm(side, axis=1) for side in (a, b, c))
        volume = np.einsum("ni,ni->n", a, np.cross(b, c))
        spread = long_a * long_b * long_c
        spread += np.einsum("ni,ni->n", a, b) * long_c
        spread += np.einsum("ni,ni->n", b, c) * long_a
        spread += np.einsum("ni,ni->n", c, a) * long_b
        out[number] = np.arctan2(volume, spread).sum() / (2.0 * np.pi)
    return out
