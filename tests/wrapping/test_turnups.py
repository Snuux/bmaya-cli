from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface
from bmaya_bridge.wrapping.turnups import outer, turned_in

from wrapping.stand_shapes import tube

WIDE = 0.15
TURNED = 6


def sleeve(across: int, up: int, long: float = 1.0, turned: int = 0) -> Net:
    """A round sleeve along y, open at both ends; the last `turned` rows go back up inside it."""
    grid, quads = tube(across, up)
    row = np.rint(grid[:, 1] * up)
    outside = up - turned
    inside = np.clip(row - outside, 0, None)
    high = long * np.minimum(row, outside) / outside - 0.03 * inside
    width = WIDE - 0.02 * np.minimum(inside, 1)
    points = np.stack([width * grid[:, 0], high, width * grid[:, 2]], axis=1)
    return Net.of(points, np.full(len(quads), 4), np.ravel(quads))


def rows(points: Points, across: int) -> Points:
    return points.reshape(-1, across, 3)


def test_the_strip_inside_a_sleeve_is_found_and_a_hole_in_a_sheet_is_not() -> None:
    target = sleeve(36, 60 + TURNED, turned=TURNED).mesh
    found = turned_in(Surface(target))
    assert np.array_equal(
        np.unique(target.triangles[found]) // 36, np.repeat(np.arange(60, 67), 36)
    )
    assert len(turned_in(Surface(sleeve(36, 60).mesh))) == 0

    turn, ring = np.meshgrid(2 * np.pi * np.arange(24) / 24, np.arange(1, 9))
    flat = np.stack([ring * np.cos(turn), ring * np.sin(turn), 0.0 * turn], axis=-1).reshape(-1, 3)
    grid, quads = tube(24, 7)
    assert len(grid) == len(flat)
    assert len(turned_in(Surface(Net.of(flat, np.full(len(quads), 4), np.ravel(quads)).mesh))) == 0


def test_a_plain_sleeve_ends_where_the_outside_of_a_turned_one_does() -> None:
    target = sleeve(36, 60 + TURNED, turned=TURNED)
    laid = lay(sleeve(20, 16, long=1.1), outer(Surface(target.mesh))).points
    end = rows(laid, 20)[-1]
    assert np.allclose(end[:, 1], 1.0, atol=0.005)
    assert np.hypot(end[:, 0], end[:, 2]).min() > WIDE - 0.01


def test_a_longer_sleeve_is_shortened_along_its_whole_length() -> None:
    laid = lay(sleeve(20, 16, long=1.2), Surface(sleeve(36, 60).mesh)).points
    high = rows(laid, 20)[:, :, 1].mean(axis=1)
    assert np.allclose(high[[0, -1]], [0.0, 1.0], atol=0.005)
    assert np.diff(high).max() < 1.3 * np.diff(high).min()


def test_the_end_of_a_narrower_sleeve_opens_evenly() -> None:
    base = sleeve(20, 16, long=1.15)
    base.points[:, 0] = 0.55 * base.points[:, 0] + 0.09
    base.points[:, 2] *= 0.55

    end = rows(lay(base, Surface(sleeve(36, 60).mesh)).points, 20)[-1]

    sides = np.linalg.norm(end - np.roll(end, 1, axis=0), axis=1)
    assert np.allclose(end[:, 1], 1.0, atol=0.005)
    assert sides.max() < 1.5 * sides.min()
