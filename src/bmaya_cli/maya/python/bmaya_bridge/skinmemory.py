"""What bmaya remembers of a skin it made: the weights it gave last, the vertices that are the
artist's, and the steps. Whatever differs from those weights now was done by hand. It travels
with the scene as one string. No maya import.
"""

from __future__ import annotations

import base64
import binascii
import itertools
import json
import zlib
from typing import Any, NamedTuple

import numpy as np

VERSION = 1
AUTO = "auto"
"""The root of a bind on the joints a skin has already."""
UNITS = 1000
"""A weight is kept to a thousandth."""
PLACES = 65535
BY_HAND = 0.002
"""Less than this is not a stroke of a brush: what is kept is rounded, and Maya itself moves
weights by a few hundred-thousandths when it takes a new loop into a skin."""
SAME_SPOT = 1e-4
"""Vertices this near, as a share of the mesh's size, are the same one."""
ALIKE = 0.5
"""A mesh with fewer of its old vertices left is another one."""

OPTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "bind_skin": (("root", "--bind"), ("skip", "--skip"), ("max", "--max")),
    "fix_skin": (
        ("zone", "--fix"),
        ("grow", "--grow"),
        ("pin", "--pin"),
        ("bones", "--bones"),
        ("mirror", "--mirror"),
        ("max", "--max"),
        ("role", "--role"),
    ),
    "fold_skin": (
        ("joint", "--fold"),
        ("width", "--width"),
        ("inside", "--inside"),
        ("shift", "--shift"),
        ("mirror", "--mirror"),
        ("max", "--max"),
        ("role", "--role"),
    ),
    "helper_joints": (("kinds", "--helpers"), ("role", "--role"), ("max", "--max")),
    "shape_skin": (("shape", "--shape"), ("mirror", "--mirror"), ("role", "--role")),
    "edit_skin": (
        ("load", "--load"),
        ("copy_from", "--copy-from"),
        ("hard", "--hard"),
        ("mirror", "--mirror"),
        ("rename", "--rename"),
        ("prune", "--prune"),
        ("normalize", "--normalize"),
        ("max", "--max"),
    ),
}
"""The steps that can be done again: the wire command, and the option each parameter came from."""


class Step(NamedTuple):
    command: str
    params: dict[str, Any]

    @classmethod
    def of(cls, command: str, params: dict[str, Any]) -> Step:
        kept = {key: params[key] for key, _ in OPTIONS[command] if params.get(key)}
        return cls(command, kept)

    def line(self) -> str:
        parts = []
        for key, option in OPTIONS[self.command]:
            value = self.params.get(key)
            if value is True or (key, value) == ("root", AUTO):
                parts.append(option)
            elif value:
                # With a space argparse would read a value that begins with a minus as an option.
                mark = "=" if str(value).startswith("-") else " "
                parts.append(f"{option}{mark}{quoted(value)}")
        return " ".join(parts)


class Memory(NamedTuple):
    """`joints` are the influences by their number in the skin cluster, which a new name does not
    change; `rows` has a column for each. `hand` are vertices known to be the artist's whatever
    their weights. `points` is the mesh when it was bound. `whole` is false when bmaya changed
    only a part of a skin that came from elsewhere."""

    joints: list[tuple[int, str]]
    rows: np.ndarray
    hand: np.ndarray
    points: np.ndarray
    steps: list[Step]
    whole: bool


def quoted(value: object) -> str:
    text = str(value)
    return f'"{text}"' if any(mark in text for mark in " |{}+") else text


def packed(memory: Memory) -> str:
    units = np.round(memory.rows * UNITS).astype(np.uint16)
    verts, columns = np.nonzero(units)
    counts = np.bincount(verts, minlength=len(units))
    low = memory.points.min(axis=0) if len(units) else np.zeros(3)
    size = float(np.ptp(memory.points, axis=0).max()) if len(units) else 0.0
    places = np.round((memory.points - low) / (size or 1.0) * PLACES)
    head = {
        "version": VERSION,
        "verts": len(units),
        "joints": memory.joints,
        "low": low.tolist(),
        "size": size,
        "whole": memory.whole,
        "steps": memory.steps,
        "counts": text_of(counts),
        "columns": text_of(columns),
        "weights": text_of(units[verts, columns]),
        "hand": text_of(np.flatnonzero(memory.hand), np.uint32),
        "points": text_of(places.T),
    }
    return json.dumps(head, separators=(",", ":"))


def unpacked(text: str) -> Memory | None:
    """None when there is nothing, or something this version cannot read."""
    try:
        head = json.loads(text)
        if head["version"] != VERSION:
            return None
        count, joints = head["verts"], [(int(index), name) for index, name in head["joints"]]
        verts = np.repeat(np.arange(count), numbers_of(head["counts"]))
        rows = np.zeros((count, len(joints)), dtype=np.float32)
        rows[verts, numbers_of(head["columns"])] = numbers_of(head["weights"]) / UNITS
        hand = np.zeros(count, bool)
        hand[numbers_of(head["hand"], np.uint32)] = True
        places = numbers_of(head["points"]).reshape(3, count).T
        points = np.array(head["low"]) + places / PLACES * head["size"]
        steps = [Step(command, params) for command, params in head["steps"] if command in OPTIONS]
    except (KeyError, IndexError, TypeError, ValueError, binascii.Error, zlib.error):
        return None
    return Memory(joints, rows, hand, points, steps, bool(head["whole"]))


def text_of(numbers: np.ndarray, kind: type = np.uint16) -> str:
    """The high bytes of all numbers, then the low ones: that way they press much smaller."""
    flat = np.ascontiguousarray(numbers, dtype=np.dtype(kind).newbyteorder(">")).ravel()
    planes = flat.view(np.uint8).reshape(len(flat), flat.itemsize).T
    return base64.b64encode(zlib.compress(planes.tobytes(), 9)).decode("ascii")


def numbers_of(text: str, kind: type = np.uint16) -> np.ndarray:
    wide = np.dtype(kind).newbyteorder(">")
    planes = np.frombuffer(zlib.decompress(base64.b64decode(text)), dtype=np.uint8)
    flat = np.ascontiguousarray(planes.reshape(wide.itemsize, len(planes) // wide.itemsize).T)
    return flat.ravel().view(wide).astype(np.int64)


def changed_by_hand(remembered: np.ndarray, now: np.ndarray) -> np.ndarray:
    if not now.size:
        return np.zeros(len(now), bool)
    return np.abs(now - remembered).max(axis=1) > BY_HAND


def same_vertices(old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """For every new vertex the old one at its place, or -1. Of several at one place the first
    goes with the first."""
    found = np.full(len(new), -1)
    if not len(old) or not len(new):
        return found
    gap = SAME_SPOT * max(float(np.ptp(old, axis=0).max()), 1e-12)
    low = np.minimum(old.min(axis=0), new.min(axis=0)) - gap
    # A cell twice as wide as the gap, laid eight ways: in one of them the two share a cell.
    for shift in itertools.product((0.0, 0.5), repeat=3):
        left = np.flatnonzero(found < 0)
        if not len(left):
            break
        spots = np.concatenate([old, new[left]])
        cells = np.floor((spots - low) / (2.0 * gap) + shift)
        number = np.unique(cells, axis=0, return_inverse=True)[1].ravel()
        was, now = number[: len(old)], number[len(old) :]
        order = np.argsort(was, kind="stable")
        first = np.searchsorted(was[order], now, "left")
        count = np.searchsorted(was[order], now, "right") - first
        pick = order[np.minimum(first + np.minimum(rank_of(now), count - 1), len(old) - 1)]
        near = np.linalg.norm(old[pick] - new[left], axis=1) <= gap
        good = (count > 0) & near
        found[left[good]] = pick[good]
    return found


def rank_of(numbers: np.ndarray) -> np.ndarray:
    """Which one of those with the same number each is."""
    order = np.argsort(numbers, kind="stable")
    sorted_ones = numbers[order]
    rank = np.empty(len(numbers), dtype=np.int64)
    rank[order] = np.arange(len(numbers)) - np.searchsorted(sorted_ones, sorted_ones, "left")
    return rank


def between(known: np.ndarray, held: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """`held` for the vertices that are new too: one between held ones is held."""
    known, held = known.copy(), held.copy()
    while not known.all():
        beside = np.zeros(len(known))
        holding = np.zeros(len(known))
        for one, other in ((a, b), (b, a)):
            np.add.at(beside, one, known[other])
            np.add.at(holding, one, known[other] & held[other])
        reached = ~known & (beside > 0)
        if not reached.any():
            break
        held[reached] = holding[reached] >= 0.5 * beside[reached]
        known |= reached
    return held


def pieces(mask: np.ndarray, a: np.ndarray, b: np.ndarray) -> list[np.ndarray]:
    """The connected patches of the vertices in the mask, the biggest first."""
    label = np.arange(len(mask))
    inside = mask[a] & mask[b]
    a, b = a[inside], b[inside]
    while len(a):
        low = np.minimum(label[a], label[b])
        if (label[a] == label[b]).all():
            break
        np.minimum.at(label, label[a], low)
        np.minimum.at(label, label[b], low)
        label = label[label]
    verts = np.flatnonzero(mask)
    if not len(verts):
        return []
    order = np.argsort(label[verts], kind="stable")
    cuts = np.flatnonzero(np.diff(label[verts][order])) + 1
    return sorted(np.split(verts[order], cuts), key=lambda patch: (-len(patch), patch[0]))
