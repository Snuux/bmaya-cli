from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.mesh import Mesh, adjacency, face_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball, bulged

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
