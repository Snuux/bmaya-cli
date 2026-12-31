"""How bad the skin of a posed body is at every vertex, in the same scores `bmaya skin --bend` gives
to places: for the colors of its sheet. No maya import."""

from __future__ import annotations

import numpy as np

from bmaya_bridge import bendreport
from bmaya_bridge.bendcheck import Cell, Damage, Skin, worst_level

WHOLE = {"volume": 100.0, "stretch": 1.0}
"""What a measure shows where nothing happened, when that is not 0."""
WORST_THIN = 0.03
SOFTENINGS = 2


def spread(skin: Skin, cell: Cell, damage: Damage, measure: str) -> np.ndarray:
    """The score of a cell shared out over its skin: a vertex as bad as the value of the cell has
    all of it, one that is half as bad has half."""
    out = np.zeros(len(skin.points))
    value = getattr(cell, measure)
    if value is None:
        return out
    score = bendreport.score(measure, value, cell.place, cell.pose)
    if score <= 0.0:
        return out

    if measure == "bulge":
        verts = skin.places[cell.place]
        out[verts] = skin.swelling(damage.off, cell.place, verts) / value
    elif measure == "volume":
        verts = skin.rims[cell.place].verts
        thin = -skin.swelling(damage.off, cell.place, verts)
        out[verts] = thin / max(worst_level(thin, skin.areas_at[verts], WORST_THIN), 1e-6)
    else:
        edges, folds = skin.edges_of(cell.place)
        ends = skin.edges[edges] if measure == "stretch" else skin.folds[folds]
        each = damage.grown[edges] if measure == "stretch" else damage.folded[folds]
        whole = WHOLE.get(measure, 0.0)
        for side in range(2):
            np.maximum.at(out, ends[:, side], (each - whole) / (value - whole))
    return score * out.clip(0.0, 1.0)


def heat_of(skin: Skin, cells: list[Cell], damage: Damage) -> np.ndarray:
    """How many times worse than usual every vertex is in one pose, by its worst measure."""
    heat = np.zeros(len(skin.points))
    for cell in cells:
        for measure in bendreport.MEASURES:
            np.maximum(heat, spread(skin, cell, damage, measure), out=heat)
    return softened(skin, heat)


def softened(skin: Skin, heat: np.ndarray) -> np.ndarray:
    """Without the sharp points that single edges make. What a place comes to at its worst
    stays."""
    count = len(heat)
    one, two = skin.edges.T
    near = np.maximum(np.bincount(one, minlength=count) + np.bincount(two, minlength=count), 1)
    soft = heat
    for _ in range(SOFTENINGS):
        around = np.bincount(one, soft[two], count) + np.bincount(two, soft[one], count)
        soft = 0.5 * soft + 0.5 * around / near

    for verts in skin.places.values():
        worst, left = heat[verts].max(), soft[verts].max()
        if left > 0.0:
            soft[verts] = np.minimum(soft[verts] * (worst / left), worst)
    return soft
