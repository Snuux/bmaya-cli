from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.mesh import Mesh, adjacency, face_normals, vertex_normals
from bmaya_bridge.wrapping.net import Net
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
