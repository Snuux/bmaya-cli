"""Bring a target into the base's frame: turn it upright, size it, stand it on the base's floor.

The base never moves. The default size rule matches heights and puts the feet
on the same floor, so a heavy body stays heavy and long legs stay long; a
best-fit scale would shrink the first and lift the second off the floor.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.mesh import Mesh, Points, sample_surface
from bmaya_bridge.wrapping.surface import threads

Matrix = NDArray[np.float64]


@dataclass(frozen=True)
class Similarity:
    """p -> scale * R p + offset, applied to row vectors."""

    scale: float
    rotation: Matrix
    offset: NDArray[np.float64]

    @classmethod
    def identity(cls) -> Similarity:
        return cls(1.0, np.eye(3), np.zeros(3))

    def apply(self, points: Points) -> Points:
        return self.scale * points @ self.rotation.T + self.offset

    def apply_vectors(self, vectors: Points) -> Points:
        return vectors @ self.rotation.T

    def inverse(self) -> Similarity:
        r = self.rotation.T
        return Similarity(1.0 / self.scale, r, -(r @ self.offset) / self.scale)

    def after(self, first: Similarity) -> Similarity:
        """`first`, and then this one."""
        return Similarity(
            self.scale * first.scale,
            self.rotation @ first.rotation,
            self.apply(first.offset[None])[0],
        )


@dataclass(frozen=True)
class Other:
    """One more place on the target where the base fits about as well: its middle there, in the
    frame the target came in, how big the base is there and how badly it fits (0 to 1)."""

    centre: NDArray[np.float64]
    scale: float
    misfit: float


@dataclass(frozen=True)
class Fit:
    """How the target was placed, how well it sits, and whether its place is in doubt."""

    transform: Similarity
    score: float
    ambiguous_facing: bool
    flipped: Similarity
    how: str = "standing"
    """standing: sized to the base's height and stood on its floor; part: found by its shape, the
    size free; points: by the set points; given: left where it was; aside: only moved, its size and
    turn are the base's."""
    misfit: float | None = None
    """How far base and target are off each other as placed, 0 to 1 (`partplace.Measured`)."""
    clear: float | None = None
    """How many times worse the next best place for a part fits."""
    others: tuple[Other, ...] = ()


def axis_rotations() -> list[Matrix]:
    """The 24 rotations that map coordinate axes onto coordinate axes."""
    out = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1.0, -1.0), repeat=3):
            m = np.zeros((3, 3))
            m[np.arange(3), perm] = signs
            if np.linalg.det(m) > 0:
                out.append(m)
    return out


def umeyama(
    source: Points,
    target: Points,
    with_scale: bool = True,
    weights: NDArray[np.float64] | None = None,
) -> Similarity:
    """Least-squares similarity taking `source` points onto `target` points; `weights` say how
    much each pair counts."""
    if len(source) < 3:
        raise ValueError("at least three point pairs are needed")
    share = np.full(len(source), 1.0) if weights is None else weights
    share = share / share.sum()
    # einsum, never @: placing calls this from a thread pool, see `partplace.Finder.seats`
    mu_s = np.einsum("i,ij->j", share, source)
    mu_t = np.einsum("i,ij->j", share, target)
    s = source - mu_s
    t = target - mu_t
    u, sigma, vt = np.linalg.svd(np.einsum("i,ij,ik->jk", share, t, s))
    side = np.ones(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        side[2] = -1.0
    rotation = np.einsum("ij,j,jk->ik", u, side, vt)
    spread = float(np.einsum("i,ij,ij->", share, s, s))
    scale = float((sigma * side).sum() / spread) if with_scale else 1.0
    return Similarity(scale, rotation, mu_t - scale * np.einsum("ij,j->i", rotation, mu_s))


class AsideTarget(ValueError):
    """A target taken where it stands, and it stands beside the base."""


class FlatTarget(ValueError):
    """A target with no height cannot be sized to the base."""


def stand(points: Points, base: Points, up: int, scale: float) -> Similarity:
    """Size `points` to `scale` times the base height, feet on the base floor, centered sideways."""
    height = float(np.ptp(points[:, up]))
    if height <= 0:
        raise FlatTarget("the target has no height along the up axis")
    s = scale * float(np.ptp(base[:, up])) / height
    lo = points.min(axis=0)
    hi = points.max(axis=0)
    base_lo = base.min(axis=0)
    base_hi = base.max(axis=0)
    offset = (base_lo + base_hi) / 2 - s * (lo + hi) / 2
    offset[up] = base_lo[up] - s * lo[up]
    return Similarity(s, np.eye(3), offset)


def aside(base: Mesh, target: Mesh, up: int, samples: int = 4000) -> Similarity:
    """The target only moved, neither turned nor sized: onto the base's floor, then across it until
    the surfaces sit on each other."""
    bp, bn, _ = sample_surface(base, samples, seed=1)
    tp, tn, _ = sample_surface(target, samples, seed=2)
    middle = 0.5 * (base.points.min(axis=0) + base.points.max(axis=0))
    middle -= 0.5 * (target.points.min(axis=0) + target.points.max(axis=0))
    middle[up] = base.points[:, up].min() - target.points[:, up].min()
    return _slide(Similarity(1.0, np.eye(3), middle), bp, bn, tp, tn, cKDTree(bp), up)


SPREAD = 0.05
"""Marks decide the rotation only when they spread this far in two directions (RMS, in base
diagonals)."""


def spread_out(marks: Points, base: Mesh) -> bool:
    """Whether marks can fix the rotation: three or more, not bunched on a hand or along an arm."""
    if len(marks) < 3:
        return False
    centered = marks - marks.mean(axis=0)
    spread = np.linalg.svd(centered, compute_uv=False) / np.sqrt(len(marks))
    return bool(spread[1] > SPREAD * base.diagonal)


def fit(
    base: Mesh,
    target: Mesh,
    up: int = 1,
    scale: float = 1.0,
    base_marks: Points | None = None,
    target_marks: Points | None = None,
    samples: int = 4000,
) -> Fit:
    """Place the target over the base: find its rotation by search or from marks, then size it and
    stand it on the floor."""
    bp, bn, _ = sample_surface(base, samples, seed=1)
    tp, tn, _ = sample_surface(target, samples, seed=2)
    base_tree = cKDTree(bp)

    if base_marks is not None and target_marks is not None and spread_out(base_marks, base):
        rotation = umeyama(target_marks, base_marks).rotation
        placed = _place(rotation, tp, base.points, target.points, up, scale)
        placed = _slide(placed, bp, bn, tp, tn, base_tree, up)
        score = _score(placed, bp, bn, tp, tn, base_tree)
        return Fit(placed, score, False, placed)

    ranked = []
    for rotation in axis_rotations():
        placed = _place(rotation, tp, base.points, target.points, up, scale)
        ranked.append((_score(placed, bp, bn, tp, tn, base_tree), rotation))
    ranked.sort(key=lambda item: item[0])

    refined = []
    for _, rotation in ranked[:4]:
        r = _refine(rotation, bp, bn, tp, tn, base_tree, base.points, target.points, up, scale)
        placed = _slide(
            _place(r, tp, base.points, target.points, up, scale), bp, bn, tp, tn, base_tree, up
        )
        refined.append((_score(placed, bp, bn, tp, tn, base_tree), placed))
    refined.sort(key=lambda item: item[0])
    best_score, best = refined[0]

    half_turn = -np.eye(3)
    half_turn[up, up] = 1
    flipped_rotation = half_turn @ best.rotation
    flipped_rotation = _refine(
        flipped_rotation, bp, bn, tp, tn, base_tree, base.points, target.points, up, scale
    )
    flipped = _place(flipped_rotation, tp, base.points, target.points, up, scale)
    flipped = _slide(flipped, bp, bn, tp, tn, base_tree, up)
    flipped_score = _score(flipped, bp, bn, tp, tn, base_tree)
    ambiguous = flipped_score < best_score * 1.05
    if flipped_score < best_score:
        best, flipped = flipped, best
        best_score = flipped_score
    return Fit(best, best_score, bool(ambiguous), flipped)


def _place(
    rotation: Matrix, samples: Points, base: Points, target: Points, up: int, scale: float
) -> Similarity:
    turned = target @ rotation.T
    sized = stand(turned, base, up, scale)
    return Similarity(sized.scale, rotation, sized.offset)


def _score(
    placed: Similarity,
    bp: Points,
    bn: Points,
    tp: Points,
    tn: Points,
    base_tree: cKDTree,
) -> float:
    """Trimmed two-way distance, made worse where normals disagree."""
    moved = placed.apply(tp)
    turned = placed.apply_vectors(tn)
    d_tb, i_tb = _nearest(base_tree, moved)
    d_bt, i_bt = _nearest(cKDTree(moved), bp)
    agree = 0.5 * (
        np.mean(np.einsum("ij,ij->i", turned, bn[i_tb]))
        + np.mean(np.einsum("ij,ij->i", bn, turned[i_bt]))
    )
    return float((_trimmed(d_tb) + _trimmed(d_bt)) * (2.0 - agree))


def _nearest(tree: cKDTree, points: Points) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
    distance, index = tree.query(points, workers=threads(len(points)))
    return np.asarray(distance, dtype=np.float64), np.asarray(index, dtype=np.int64)


def _trimmed(d: NDArray[np.float64], keep: float = 0.8) -> float:
    cut = np.quantile(d, keep)
    return float(d[d <= cut].mean())


def _slide(
    placed: Similarity,
    bp: Points,
    bn: Points,
    tp: Points,
    tn: Points,
    base_tree: cKDTree,
    up: int,
    iterations: int = 10,
) -> Similarity:
    """Shift the placed target across the floor until the surfaces sit on each other.

    Centering by bounding boxes is off whenever the shapes differ (a fuller
    chest, longer feet); matching the surfaces is not. Height and floor stay.
    """
    offset = placed.offset.copy()
    across = [axis for axis in range(3) if axis != up]
    for _ in range(iterations):
        current = Similarity(placed.scale, placed.rotation, offset)
        moved = current.apply(tp)
        turned = current.apply_vectors(tn)
        d_tb, i_tb = _nearest(base_tree, moved)
        d_bt, i_bt = _nearest(cKDTree(moved), bp)
        gap = np.concatenate([bp[i_tb] - moved, bp - moved[i_bt]])
        dist = np.concatenate([d_tb, d_bt])
        facing = np.concatenate(
            [np.einsum("ij,ij->i", turned, bn[i_tb]), np.einsum("ij,ij->i", turned[i_bt], bn)]
        )
        good = (dist <= np.quantile(dist, 0.8)) & (facing > 0.5)
        if good.sum() < 10:
            break
        step = np.median(gap[good], axis=0)
        offset[across] += step[across]
        if np.linalg.norm(step[across]) < 1e-6 * float(np.ptp(bp[:, up])):
            break
    return Similarity(placed.scale, placed.rotation, offset)


def _refine(
    rotation: Matrix,
    bp: Points,
    bn: Points,
    tp: Points,
    tn: Points,
    base_tree: cKDTree,
    base: Points,
    target: Points,
    up: int,
    scale: float,
    iterations: int = 12,
) -> Matrix:
    """Small rigid ICP steps on the rotation; size and floor are set again after each step."""
    for _ in range(iterations):
        placed = _place(rotation, tp, base, target, up, scale)
        moved = placed.apply(tp)
        turned = placed.apply_vectors(tn)
        d_tb, i_tb = _nearest(base_tree, moved)
        d_bt, i_bt = _nearest(cKDTree(moved), bp)
        src = np.concatenate([moved, moved[i_bt]])
        dst = np.concatenate([bp[i_tb], bp])
        dist = np.concatenate([d_tb, d_bt])
        facing = np.concatenate(
            [np.einsum("ij,ij->i", turned, bn[i_tb]), np.einsum("ij,ij->i", turned[i_bt], bn)]
        )
        good = (dist <= np.quantile(dist, 0.8)) & (facing > 0.3)
        if good.sum() < 10:
            break
        step = umeyama(src[good], dst[good], with_scale=False).rotation
        rotation = step @ rotation
        if np.allclose(step, np.eye(3), atol=1e-5):
            break
    return rotation
