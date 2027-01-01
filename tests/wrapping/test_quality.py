from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.mesh import Mesh, adjacency, face_normals, vertex_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.pleats import pleats_at
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball, bulged
from wrapping.stand_shapes import lining_alone, tube

SIZE = 1.2


def test_the_side_of_a_bulge_is_not_inside_out_and_a_fold_is() -> None:
    base, fine = ball(16), ball(41)
    target = Surface(fine.mesh.moved(bulged(fine.points, SIZE)))
    known = bulged(base.points, SIZE)
    turned = (
        np.einsum("ij,ij->i", face_normals(base.mesh), face_normals(base.mesh.moved(known))) < 0
    )
    assert turned.sum() > 20, "the bulge must hang over for this test to say anything"
    assert measure(base, known, target).metrics["flipped"] == 0

    links = adjacency(base.mesh)
    top = int(np.argmax(known[:, 2]))
    ring = links[top].indices
    beyond = next(v for v in links[ring[0]].indices if v != top and v not in ring)
    known[top] = known[beyond]
    found = measure(base, known, target)
    assert found.metrics["flipped"] >= 1
    spots = [spot for spot in found.problems if spot["kind"] == "flipped"]
    assert set(spots[0]["sample"]) & {top, *ring.tolist()}, "the label is not on the fold"


def test_the_edge_of_a_lid_that_turns_into_the_socket_is_not_inside_out() -> None:
    """The last row of a flat strip goes back under it, as on the base; only the strip is pulled."""
    x = np.array([0.0, 0.5, 1.0, 0.5])
    z = np.array([0.0, 0.0, 0.0, -0.002])
    points = np.array([[x[i], y, z[i]] for i in range(4) for y in (0.0, 0.5)])
    quads = [[2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1] for i in range(3)]
    base = Net.of(points, [4] * 3, np.ravel(quads))
    skin = Surface(Mesh.of([[-9, -9, 0], [9, -9, 0], [0, 9, 0]], [[0, 1, 2]]))
    pulled = np.arange(8) < 6
    assert measure(base, points, skin, pulled=pulled).metrics["flipped"] == 0
    assert measure(base, points * [-1, 1, 1], skin, pulled=pulled).metrics["flipped"] > 0


def test_a_crumpled_net_on_the_target_is_a_problem_at_its_place() -> None:
    """Every vertex stays on the ball, but near its top the rows are pushed together."""
    base = ball(24)
    target = Surface(ball(41).mesh)
    even = measure(base, base.points, target)
    assert even.ok and even.spoiled.max() == 0

    pushed = base.points.copy()
    near = pushed[:, 2] > 0.8
    pushed[near, 0] *= 0.2
    pushed /= np.linalg.norm(pushed, axis=1, keepdims=True)
    found = measure(base, pushed, target)
    skewed = [spot for spot in found.problems if spot["kind"] == "skewed"]
    assert found.metrics["shear_p99"] > 3 and skewed[0]["centre"][2] > 0.8
    assert found.spoiled[near].mean() > 0.5 and found.spoiled[base.points[:, 2] < 0.5].max() == 0


def test_the_inner_side_of_cloth_over_a_target_with_one_side_is_not_inside_out() -> None:
    line = np.linspace(-0.5, 0.5, 9)
    x, y = np.meshgrid(line, line, indexing="ij")
    outer = np.stack([x.ravel(), y.ravel(), np.full(x.size, 0.02)], axis=1)
    corner = (np.arange(8)[:, None] * 9 + np.arange(8)).ravel()
    quads = np.stack([corner, corner + 9, corner + 10, corner + 1], axis=1)
    cloth = np.concatenate([outer, outer - [0.0, 0.0, 0.02]])
    sides = np.concatenate([quads, quads[:, ::-1] + len(outer)])
    base = Net.of(cloth, np.full(len(sides), 4), sides.ravel())
    halves = np.concatenate([quads[:, :3], quads[:, [0, 2, 3]]])

    found = measure(base, cloth, Surface(Mesh.of(outer, halves)))

    assert found.metrics["flipped"] == 0


def test_the_inner_side_of_thick_cloth_is_not_off_a_target_with_one_side() -> None:
    case = lining_alone()
    base = Net.of(case.points, case.counts, case.indices)

    found = measure(base, case.answer, Surface(case.target))

    assert 0.3 < found.inner.mean() < 0.6
    assert found.metrics["distance_max"] < 0.2 and found.distances[found.inner].max() == 0
    both = measure(base, case.answer, Surface(base.mesh.moved(case.answer)))
    assert not both.inner.any()


def test_the_fold_of_a_hem_over_a_target_with_one_side_is_not_inside_out() -> None:
    case = lining_alone()

    found = measure(
        Net.of(case.points, case.counts, case.indices), case.answer, Surface(case.target)
    )

    assert found.metrics["flipped"] == 0


def test_relief_between_the_vertices_is_coarse_and_a_part_left_out_is_uncovered() -> None:
    line = np.linspace(-0.5, 0.5, 9)
    x, y = np.meshgrid(line, line, indexing="ij")
    flat = np.stack([x.ravel(), y.ravel(), np.zeros(x.size)], axis=1)
    corner = (np.arange(8)[:, None] * 9 + np.arange(8)).ravel()
    quads = np.stack([corner, corner + 9, corner + 10, corner + 1], axis=1)
    base = Net.of(flat, np.full(len(quads), 4), quads.ravel())

    fine = np.linspace(-0.5, 0.5, 161)
    x, y = np.meshgrid(fine, fine, indexing="ij")
    waves = 0.05 * np.sin(np.pi * 8 * (x + 0.5)) ** 2
    cell = (np.arange(160)[:, None] * 161 + np.arange(160)).ravel()
    halves = [[cell, cell + 161, cell + 162], [cell, cell + 162, cell + 1]]
    triangles = np.concatenate([np.stack(half, axis=1) for half in halves])
    folded = Surface(Mesh.of(np.stack([x.ravel(), y.ravel(), waves.ravel()], axis=1), triangles))
    tent = 0.3 * np.maximum(0.0, 1.0 - np.maximum(np.abs(x), np.abs(y)) / 0.3)
    grown = Surface(Mesh.of(np.stack([x.ravel(), y.ravel(), tent.ravel()], axis=1), triangles))
    both = np.maximum(waves, tent)
    grown_folds = Surface(
        Mesh.of(np.stack([x.ravel(), y.ravel(), both.ravel()], axis=1), triangles)
    )

    def kinds(target: Surface) -> set[str]:
        return {problem["kind"] for problem in measure(base, flat, target).problems}

    assert "coarse" in kinds(folded) and "uncovered" not in kinds(folded)
    assert "uncovered" in kinds(grown) and "coarse" not in kinds(grown)
    assert "uncovered" in kinds(grown_folds) and "coarse" not in kinds(grown_folds)


def test_a_hem_that_stops_short_of_the_hem_of_the_target_is_a_problem() -> None:
    grid, quads = tube(16, 10)
    sleeve = Net.of(grid, np.full(len(quads), 4), np.ravel(quads))
    longer = sleeve.mesh.moved(grid * [1.0, 1.08, 1.0])

    short = measure(sleeve, sleeve.points, Surface(longer)).problems
    right = measure(sleeve, longer.points, Surface(longer)).problems

    assert [(problem["kind"], problem["vertices"]) for problem in short] == [("edge", 16)]
    assert right == []


def test_a_lining_that_came_through_its_cloth_is_a_problem() -> None:
    case = lining_alone()
    base = Net.of(case.points, case.counts, case.indices)
    target = Surface(case.target)
    assert measure(base, case.answer, target).ok

    inner = case.loose
    out = vertex_normals(base.mesh.moved(case.answer))
    spoiled = case.answer.copy()
    spoiled[np.flatnonzero(inner)[300:304]] -= 0.006 * out[np.flatnonzero(inner)[300:304]]
    found = measure(base, spoiled, target)
    assert "lining" in {problem["kind"] for problem in found.problems}


def test_the_paint_leaves_out_what_was_so_on_the_base_and_what_the_target_asks_of_all() -> None:
    """A sheet twice as long everywhere, with a sliver of a quad and a dot of one in it."""
    x, y = np.meshgrid(np.arange(9.0), np.arange(9.0), indexing="ij")
    points = np.stack([x.ravel(), y.ravel(), np.zeros(81)], axis=1)
    points[41] = points[40] + [0.0, 0.01, 0.0]
    points[50] = points[49] + [0.0, 0.01, 0.0]
    dot = np.array([[60, 61], [69, 70]])
    points[dot, :2] = points[60, :2] + 1e-9 * np.array([[[0, 0], [0, 1]], [[1, 0], [1, 1]]])
    corner = (np.arange(8)[:, None] * 9 + np.arange(8)).ravel()
    quads = np.stack([corner, corner + 9, corner + 10, corner + 1], axis=1)
    base = Net.of(points, np.full(64, 4), quads.ravel())
    long = points * [2.0, 1.0, 1.0]
    long[41, 1] -= 0.0095
    long[70, 1] += 1e-3
    plane = Surface(Mesh.of([[-9, -9, 0], [99, -9, 0], [0, 99, 0]], [[0, 1, 2]]))

    found = measure(base, long, plane)

    assert found.asked == pytest.approx(2.0, rel=0.05)
    assert found.spoiled[:27].max() < 0.05, "the stretch all of it was asked for is painted"
    assert found.spoiled[[40, 49, 60]].max() < 0.5, "a sliver of the base is painted as spoiled"
    long[13] += [0.0, 0.8, 0.0]
    assert measure(base, long, plane).spoiled[13] > 0.4


@pytest.mark.parametrize(("depth", "helps"), [(0.6, True), (2.0, False)])
def test_folds_finer_than_the_net_say_how_wide_they_are_and_if_cutting_helps(
    depth: float, helps: bool
) -> None:
    """A square sheet onto waves two apart; its own polygons are 1.5 wide."""
    waves = np.arange(0.0, 60.01, 0.1)
    x, y = np.meshgrid(waves, np.arange(0.0, 60.5, 1.0), indexing="ij")
    ridges = np.stack([x.ravel(), y.ravel(), depth * np.cos(np.pi * x.ravel())], axis=1)
    folded = Surface(Mesh(ridges, _quads_as_triangles(len(waves), 61)))
    across = np.arange(41) * 1.5
    x, y = np.meshgrid(across, across, indexing="ij")
    flat = np.stack([x.ravel(), y.ravel(), np.zeros(x.size)], axis=1)
    corner = (np.arange(40)[:, None] * 41 + np.arange(40)).ravel()
    quads = np.stack([corner, corner + 41, corner + 42, corner + 1], axis=1)
    base = Net.of(flat, np.full(len(quads), 4), quads.ravel())
    onto = flat + np.stack([0 * x.ravel(), 0 * x.ravel(), depth * np.cos(np.pi * x.ravel())], 1)

    folds = pleats_at(base, onto, folded.mesh, np.ones(len(flat), dtype=bool))

    assert folds is not None
    said = folds.summary()
    long = np.linalg.norm(np.diff(ridges[::61], axis=0), axis=1).sum() / 60.0
    assert said["width"] == pytest.approx(2.0, rel=0.1)
    assert said["polygon"] == pytest.approx(1.5, rel=0.05)
    assert said["surface"] == pytest.approx(long, rel=0.1)
    assert said["times"] == (4 if helps else 0)


def _quads_as_triangles(rows: int, columns: int) -> np.ndarray:
    corner = (np.arange(rows - 1)[:, None] * columns + np.arange(columns - 1)).ravel()
    a, b, c, d = corner, corner + columns, corner + columns + 1, corner + 1
    return np.concatenate([np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)])
