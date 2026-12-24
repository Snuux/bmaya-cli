from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.mesh import adjacency, face_normals
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball, bulged

SIZE = 1.2


def test_the_side_of_a_bulge_is_not_inside_out_and_a_fold_is() -> None:
    base, fine = ball(16), ball(41)
    target = Surface(fine.moved(bulged(fine.points, SIZE)))
    known = bulged(base.points, SIZE)
    turned = np.einsum("ij,ij->i", face_normals(base), face_normals(base.moved(known))) < 0
    assert turned.sum() > 20, "the bulge must hang over for this test to say anything"
    assert measure(base, known, target).metrics["flipped"] == 0

    links = adjacency(base)
    top = int(np.argmax(known[:, 2]))
    ring = links[top].indices
    beyond = next(v for v in links[ring[0]].indices if v != top and v not in ring)
    known[top] = known[beyond]
    found = measure(base, known, target)
    assert found.metrics["flipped"] >= 1
    spots = [spot for spot in found.problems if spot["kind"] == "flipped"]
    assert set(spots[0]["sample"]) & {top, *ring.tolist()}, "the label is not on the fold"
