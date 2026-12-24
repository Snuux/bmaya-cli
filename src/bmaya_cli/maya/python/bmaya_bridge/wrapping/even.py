"""Lay the changed parts of a base evenly over the target, everything else stays as it is.

This is the other way to wrap, beside `solver.wrap`: for a target that is the base with a big
new volume somewhere. The solver follows closest points and suits everything else.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.chart import POINT_OFF, Ground, Pins, lay, piece_under
from bmaya_bridge.wrapping.mesh import Mesh, Points, vertex_normals
from bmaya_bridge.wrapping.parts import ChartError, Part, moving, parts_of
from bmaya_bridge.wrapping.solver import Marks, Masks, mirrored_moves, where_settled
from bmaya_bridge.wrapping.surface import Surface

GROWTH = 1.25
"""From this growth of its area on, a changed part is laid evenly without being asked."""


@dataclass(frozen=True)
class Evened:
    points: Points
    moved: NDArray[np.bool_]
    """The base vertices of the parts that were laid again."""
    parts: int
    growth: float
    """The largest growth in area among the parts."""


def lay_changed(
    base: Mesh,
    surface: Surface,
    marks: Marks | None = None,
    masks: Masks | None = None,
    least_growth: float = 0.0,
) -> Evened:
    """New positions of the base's vertices. Base and target must share a frame.

    Raises ChartError when a changed part does not suit, or when none grows `least_growth`
    times in area.
    """
    masks = masks or Masks()
    unit = base.diagonal
    allowed = np.ones(len(base.points), dtype=bool) if masks.keep is None else ~masks.keep
    under, sure = where_settled(base, surface)
    changed = sure < 1
    movable = moving(base, changed, allowed, masks.mirror)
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

    parts = parts_of(base, vertex_normals(base), movable)
    pins = [_pins_of(part, marks) for part in parts]
    _refuse_loose_marks(base, marks, movable, POINT_OFF * unit)
    ground = Ground(surface)
    pieces = [piece_under(part, ground, unit) for part in parts]
    growth = max(piece.growth(part) for part, piece in zip(parts, pieces, strict=True))
    if growth < least_growth:
        raise ChartError(
            f"the changed part grows only {growth:.2f} times in area",
            "Closest points follow its detail better. `--layout even` spreads it anyway.",
        )

    out = base.points.copy()
    specks = changed & allowed & ~movable & (sure > 0)
    if masks.free is not None:
        specks &= ~masks.free
    out[specks] = under[specks]
    for part, piece, pinned in zip(parts, pieces, pins, strict=True):
        out[part.source] = lay(part, piece, unit, masks.feather * unit, pinned)
    if masks.mirror is not None:
        out = mirrored_moves(base.points, out, masks)
    return Evened(out, movable, len(parts), growth)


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
