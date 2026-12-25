"""Faces turned over: which ones are, and small folds laid flat again."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.cells import Cells
from bmaya_bridge.wrapping.inside import inside_out, unfold
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

SIDE = 13
FLOOR = Surface(Mesh.of([[-9, -9, 0], [9, -9, 0], [0, 9, 0]], [[0, 1, 2]]))


def sheet() -> Net:
    """A flat square of quads of size 1."""
    y, x = np.divmod(np.arange(SIDE * SIDE), SIDE)
    points = np.stack([x, y, 0 * x], axis=1) / (SIDE - 1) - [0.5, 0.5, 0.0]
    first = np.flatnonzero((x < SIDE - 1) & (y < SIDE - 1))
    quads = np.stack([first, first + 1, first + SIDE + 1, first + SIDE], axis=1)
    return Net.of(points, [4] * len(quads), quads.ravel())


def flips(net: Net, points: Points, target: Surface = FLOOR) -> int:
    pulled = np.ones(len(points), dtype=bool)
    return int(inside_out(net.mesh, net.mesh.moved(points), target, pulled).sum())


def test_a_small_fold_opens_and_the_skin_around_it_stays() -> None:
    net = sheet()
    folded = net.points.copy()
    middle = len(folded) // 2
    folded[middle, 0] += 1.6 / (SIDE - 1)
    assert flips(net, folded) > 0

    everywhere = np.ones(len(folded), dtype=bool)
    nowhere = np.zeros_like(folded)
    held = ~everywhere
    flat = unfold(net, Cells(net), folded, FLOOR, nowhere, everywhere, held)

    assert flips(net, flat) == 0
    far = np.linalg.norm(net.points - net.points[middle], axis=1) > 5 / (SIDE - 1)
    assert np.array_equal(flat[far], folded[far])

    held[middle] = True
    kept = unfold(net, Cells(net), folded, FLOOR, nowhere, everywhere, held)
    assert np.array_equal(kept[middle], folded[middle]), "a marked vertex left its place"


def test_a_triangle_without_height_is_not_a_flip() -> None:
    """A polygon with a corner in the middle of its side: the triangle over that side is flat."""
    points = np.array([[0, 0, 0], [0.5, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
    net = Net.of(points, [3, 4], [0, 1, 2, 0, 2, 3, 4])
    bent = points.copy()
    bent[1, 1] = 0.01
    assert flips(net, bent) == 0
    bent[1, 1] = 0.2
    assert flips(net, bent) == 1


def test_an_edge_turned_under_as_on_the_base_is_not_a_flip() -> None:
    """The edge of an ear or a lid, over a target whose skin just goes on there."""
    net = sheet()
    under = net.points.copy()
    last = under[:, 0] > 0.49
    under[last] += [-1.6 / (SIDE - 1), 0.0, -0.01]
    base = Net(under, net.counts, net.indices)

    assert flips(base, under + [0.0, 0.0, 0.005]) == 0
    assert flips(net, under + [0.0, 0.0, 0.005]) > 0
