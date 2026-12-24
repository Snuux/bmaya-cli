"""Lay the changed parts of a base evenly over the target, everything else stays as it is.

This is the other way to wrap, beside `solver.wrap`: for a target that is the base with a big
new volume somewhere. The solver follows closest points and suits everything else.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.chart import (
    POINT_OFF,
    Ground,
    Piece,
    Pins,
    facing_hits,
    lay,
    piece_under,
)
from bmaya_bridge.wrapping.mesh import Mesh, Points, adjacency, face_normals, vertex_normals
from bmaya_bridge.wrapping.parts import (
    ChartError,
    Part,
    moving,
    part_of,
    patches,
    skins,
)
from bmaya_bridge.wrapping.solver import Marks, Masks, mirrored_moves, where_settled
from bmaya_bridge.wrapping.surface import Surface

GROWTH = 1.25
"""From this growth of its area on, a changed part is laid evenly without being asked."""
SLIGHT = 0.005
"""A patch no farther than this from the target, in base diagonals (1 cm on a body), has not
grown: it is where the target's own triangles cut corners."""


@dataclass(frozen=True)
class Evened:
    points: Points
    moved: NDArray[np.bool_]
    """The base vertices that were laid on the target here."""
    left: NDArray[np.bool_]
    """Changed vertices not laid here: their parts do not suit or hardly grow."""
    parts: int
    growth: float
    """The largest growth in area among the laid parts."""
    refusal: ChartError | None
    """Why the largest of the parts in `left` was not laid."""


def lay_changed(
    base: Mesh,
    surface: Surface,
    marks: Marks | None = None,
    masks: Masks | None = None,
    least_growth: float | None = None,
) -> Evened:
    """New positions of the base's vertices. Base and target must share a frame.

    Every changed part is laid, or ChartError says which does not suit. With `least_growth`
    only parts that suit and grow so many times in area are; ChartError when none does.
    """
    masks = masks or Masks()
    unit = base.diagonal
    allowed = np.ones(len(base.points), dtype=bool) if masks.keep is None else ~masks.keep
    normals = vertex_normals(base)
    changed, grown = _changes(base, surface, allowed)
    movable = moving(base, grown, allowed, masks.mirror)
    if masks.free is not None and (movable & masks.free).any():
        raise ChartError(
            f"{int((movable & masks.free).sum())} free vertices lie in the part that changes",
            "An even layout puts the whole part on the target: leave them out of --free, or "
            "keep them out of --region.",
        )
    if not movable.any():
        raise ChartError(
            "base and target are the same but for a few vertices",
            "Check that the target is the changed model and --region holds the change.",
        )

    slight = changed & ~movable
    if masks.free is not None:
        slight &= ~masks.free
    out = _settle(base, surface, normals, slight)

    rest = base.moved(out)
    ground = Ground(surface)
    moved = np.zeros(len(base.points), dtype=bool)
    left = moved.copy()
    growths: list[float] = []
    refusal: ChartError | None = None
    for skin in skins(base, movable):
        own = skin[1][movable[skin[1]]]
        try:
            part = part_of(rest, normals, movable, skin)
            piece = piece_under(part, ground, unit)
            growth = _growth(part, piece, least_growth)
            laid = lay(part, piece, unit, masks.feather * unit, _pins_of(part, marks))
        except ChartError as exc:
            if least_growth is None:
                raise
            refusal = refusal or exc
            left[own] = True
            continue
        out[part.source] = laid
        moved[own] = True
        growths.append(growth)
    if not growths:
        assert refusal is not None
        raise refusal
    _refuse_loose_marks(base, marks, moved, POINT_OFF * unit)
    if masks.mirror is not None and (moved != moved[masks.mirror]).any():
        raise ChartError(
            "only one of the two sides can be laid evenly",
            "Name both sides in --region, or leave --symmetry out.",
        )

    if masks.mirror is not None:
        out = mirrored_moves(base.points, out, masks)
    return Evened(out, moved | slight, left, len(growths), max(growths), refusal)


def _changes(
    base: Mesh, surface: Surface, allowed: NDArray[np.bool_]
) -> tuple[NDArray[np.bool_], NDArray[np.bool_]]:
    """The vertices off the target, and those among them whose patch left it for good."""
    under, sure = where_settled(base, surface)
    changed = (sure < 1) & allowed
    off = np.linalg.norm(under - base.points, axis=1)
    grown = np.zeros(len(off), dtype=bool)
    for patch in patches(adjacency(base), changed):
        grown[patch] = off[patch].max() > SLIGHT * base.diagonal
    return changed, grown


def _growth(part: Part, piece: Piece, least: float | None) -> float:
    growth = piece.growth(part)
    if least is not None and growth < least:
        raise ChartError(
            f"the changed part grows only {growth:.2f} times in area",
            "Closest points follow its detail better. `--layout even` spreads it anyway.",
        )
    return growth


def _settle(base: Mesh, surface: Surface, normals: Points, chosen: NDArray[np.bool_]) -> Points:
    """The chosen vertices on the closest target that faces their way, unless a face turns over."""
    out = base.points.copy()
    ids = np.flatnonzero(chosen)
    hits = facing_hits(surface, base.points[ids], normals[ids])
    near = hits.distances <= SLIGHT * base.diagonal
    out[ids[near]] = hits.points[near]
    before = face_normals(base)
    while True:
        after = face_normals(base.moved(out))
        over = base.triangles[np.einsum("ij,ij->i", before, after) < 0]
        back = np.unique(over[(out[over] != base.points[over]).any(axis=2)])
        if not len(back):
            return out
        out[back] = base.points[back]


def _pins_of(part: Part, marks: Marks | None) -> Pins | None:
    """The marks that lie in the part, over its own vertices."""
    if marks is None or not len(marks):
        return None
    slot = np.full(int(max(part.source.max(), marks.corners.max())) + 1, -1, dtype=np.int64)
    slot[part.source] = np.arange(len(part.source))
    corners = np.where(marks.weights > 0, slot[marks.corners], 0)
    on_edge = np.isin(corners, part.loop) | (marks.weights <= 0)
    inside = (corners >= 0).all(axis=1) & ~on_edge.all(axis=1)
    if not inside.any():
        return None
    return Pins(corners[inside], marks.weights[inside], marks.targets[inside])


def _refuse_loose_marks(
    base: Mesh, marks: Marks | None, movable: NDArray[np.bool_], most: float
) -> None:
    if marks is None or not len(marks):
        return
    still = ~(movable[marks.corners] & (marks.weights > 0)).any(axis=1)
    off = np.linalg.norm(marks.on(base.points) - marks.targets, axis=1)
    loose = int((still & (off > most)).sum())
    if loose:
        raise ChartError(
            f"{loose} of the set points would move skin that is the same on base and target",
            "Remove those points, or take the area around them into --region.",
        )
