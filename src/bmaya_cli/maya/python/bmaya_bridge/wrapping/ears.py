"""The ears of a head: what stands out of its side where an ear is."""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from bmaya_bridge.wrapping.frame import CELL, RING, Frame, Seen, alike, seen
from bmaya_bridge.wrapping.mesh import Mesh
from bmaya_bridge.wrapping.relief import View, relief

EAR_WINDOW = ((-0.8, -0.2), (-0.25, 0.45))
"""An ear lies this far behind and above the tip of the nose."""
EAR_WIDE = 0.16
"""It stands out of a skull that is smooth over this length: an ear is 3 cm wide, this is 3.5."""
EAR_OUT = 0.02
"""By at least this much: 4 mm."""
EAR_HIGH = (0.15, 0.42)
"""And is this high: 6 cm of 21 on a head, 3.5 on a small one, up to 9."""


def ears(mesh: Mesh, frame: Frame, sure: float, places: dict[str, Seen]) -> None:
    """The top and the lobe of each ear: what stands out of the side of the head where an ear
    is, when it is as high as an ear and alike on both sides."""
    cell = CELL * frame.unit
    (back, fore), (low, high) = EAR_WINDOW
    columns, rows = (int(round((b - a) / CELL)) for a, b in ((back, fore), (low, high)))
    middle = frame.world(np.array([0.0, 0.5 * (low + high), 0.5 * (back + fore)]))
    found = {}
    for side, sign in (("l", 1.0), ("r", -1.0)):
        view = View(middle, -sign * frame.front, frame.up, sign * frame.left, cell, columns, rows)
        shown = relief(mesh, view)
        floor = np.nanmin(shown.height) if np.isfinite(shown.height).any() else 0.0
        height = np.where(np.isnan(shown.height), floor, shown.height) / frame.unit
        size = int(round(EAR_WIDE / CELL))
        bump = height - ndimage.grey_opening(height, size=(size, size))
        blobs, count = ndimage.label(bump > EAR_OUT)
        if not count:
            continue
        biggest = 1 + int(
            np.argmax(ndimage.sum(np.ones_like(blobs), blobs, np.arange(1, count + 1)))
        )
        at_rows, at_columns = np.nonzero(blobs == biggest)
        tall = (at_rows.max() - at_rows.min()) * CELL
        if not EAR_HIGH[0] < tall < EAR_HIGH[1]:
            continue
        ends = {}
        for name, pick in (("ear_top", np.argmax), ("ear_lobe", np.argmin)):
            k = int(pick(at_rows))
            row, column = int(at_rows[k]), int(at_columns[at_rows == at_rows[k]].mean())
            column = int(
                at_columns[np.argmin(np.abs(at_columns - column) + 1e9 * (at_rows != row))]
            )
            triangle = int(shown.triangle[row, column])
            ends[name] = (shown.point(column, row), mesh.triangles[triangle])
        found[side] = (tall, ends)
    even = alike(*(tall for tall, _ in found.values())) if len(found) == 2 else 0.5
    for side, (_, ends) in found.items():
        for name, (point, corners) in ends.items():
            places[f"{name}_{side}"] = seen(mesh, point, RING * sure * even, corners)
