"""Lines: the row on the base, and where its vertices land on the target."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.engine import run
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.lines import Line
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import Surface

SIDE = 13


def sheet(spacing: Points) -> Net:
    """Quads in the plane z = 0, vertex SIDE * column + row; `spacing` places the columns."""
    x, y = np.meshgrid(spacing, np.linspace(0.0, 1.0, SIDE), indexing="ij")
    points = np.stack([x.ravel(), y.ravel(), np.zeros(x.size)], axis=1)
    corner = (np.arange(SIDE - 1)[:, None] * SIDE + np.arange(SIDE - 1)).ravel()
    quads = np.stack([corner, corner + SIDE, corner + SIDE + 1, corner + 1], axis=1)
    return Net.of(points, np.full(len(quads), 4), quads.ravel())


EVEN = np.linspace(0.0, 1.0, SIDE)


def test_a_line_goes_along_the_border_and_does_not_cut_its_corner() -> None:
    net = sheet(EVEN)
    net.points[0] = [-0.04, -0.04, 0.0]
    (row,) = Line("hem", (3, 3 * SIDE)).spans(net)
    assert row.tolist() == [3, 2, 1, 0, SIDE, 2 * SIDE, 3 * SIDE]


def test_a_line_that_turns_back_is_refused_by_its_name() -> None:
    with pytest.raises(ValueError, match="Line 'lip': it passes vertex"):
        Line("lip", (0, 6 * SIDE, 3 * SIDE)).spans(sheet(EVEN))


def test_a_line_across_the_loops_goes_round_the_corners_of_polygons() -> None:
    net = sheet(EVEN)
    assert Line("loop", (6 + 2 * SIDE, 6 + 9 * SIDE)).around_corners(net) == 0
    assert Line("two loops", (4 + 3 * SIDE, 4 + 6 * SIDE, 8 + 6 * SIDE)).around_corners(net) == 0
    slant = sheet(EVEN)
    slant.points[:, 1] += 0.5 * slant.points[:, 0]
    assert Line("across", (4 + 3 * SIDE, 8 + 7 * SIDE)).around_corners(slant) >= 2


def test_the_vertices_of_a_line_keep_their_spacing_on_an_arc() -> None:
    uneven = np.linspace(0.0, 1.0, SIDE) ** 2
    net = sheet(uneven)
    middle = SIDE // 2
    stops = tuple(SIDE * column + middle for column in (0, 8, SIDE - 1))
    line = Line("lip", stops)
    angle = np.pi * net.points[list(stops), 0]
    landings = np.stack([-np.cos(angle), np.sin(angle), np.zeros(3)], axis=1)
    plane = Mesh.of([[-9, -9, 0], [9, -9, 0], [0, 9, 0]], [[0, 1, 2]])

    spans = line.spans(net)
    spots = line.places(net, spans, landings, Surface(plane))

    for span, spot in zip(spans, spots, strict=True):
        long = np.linalg.norm(np.diff(spot, axis=0), axis=1)
        rest = np.linalg.norm(np.diff(net.points[span], axis=0), axis=1)
        assert np.allclose(long / long.sum(), rest / rest.sum(), atol=0.01)
    from_middle = np.linalg.norm(np.concatenate(spots), axis=1)
    assert from_middle.min() > 0.78, "straight chords come as near as 0.64"


def test_a_wrapped_row_lies_on_its_line() -> None:
    net = sheet(EVEN)
    middle = SIDE // 2
    row = SIDE * np.arange(SIDE) + middle
    stops = (int(row[0]), int(row[middle]), int(row[-1]))
    landings = net.points[list(stops)] + [[0, 0, 0], [0, 0.2, 0], [0, 0, 0]]
    marks = Marks.at_vertices(stops, landings)
    result = run(
        net,
        net.mesh,
        marks=marks,
        lines=[Line("lip", stops, (0, 1, 2))],
        transform=Similarity.identity(),
    ).points
    rise = result[row, 1] - 0.5
    assert np.abs(rise - 0.2 * np.sin(np.pi * EVEN)).max() < 0.03, rise
    assert np.ptp(np.diff(result[row, 0])) < 0.02


def test_a_mark_in_a_morph_leaves_the_far_skin_in_place() -> None:
    net = sheet(EVEN)
    corner, far = SIDE + 1, SIDE * SIDE - 1
    marks = Marks.at_vertices([corner], net.points[[corner]] + [0.04, 0.04, 0.0])
    moved = lay(net, Surface(net.mesh), marks, morph=True).points - net.points
    assert np.linalg.norm(moved[corner]) > 0.05
    away = np.linalg.norm(net.points - net.points[corner], axis=1)
    assert np.abs(moved[away > 0.35]).max() == 0.0 and away[far] > 0.35
    assert np.abs(moved[(away > 0) & (away < 0.1)]).max() > 0.01
    assert np.abs(moved[away > 0.15]).max() < 0.004


def test_skin_that_hardly_follows_a_mark_in_a_morph_goes_back_to_its_place() -> None:
    net = sheet(EVEN)
    middle = SIDE * SIDE // 2
    marks = Marks.at_vertices([middle], net.points[[middle]] + [0.1, 0.1, 0.0])
    moved = lay(net, Surface(net.mesh), marks, morph=True).points - net.points
    away = np.linalg.norm(net.points - net.points[middle], axis=1)
    assert np.abs(moved[(away > 0) & (away < 0.1)]).max() > 0.04
    assert np.abs(moved[away > 0.3]).max() < 1e-6
