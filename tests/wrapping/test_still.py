"""What of the base a target says nothing about: it was made as a piece of the model."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.borders import rims
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Mesh
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.still import beyond, round_holes
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball, bulged
from wrapping.stand_shapes import tube

CUT = 0.3
"""The piece ends at this height of the unit ball."""


def bust() -> Mesh:
    """The top of a dense ball with a big bulge on it, cut off from the rest."""
    whole = ball(24).mesh
    keep = (whole.points[whole.triangles, 2] > CUT).all(axis=1)
    return Mesh(bulged(whole.points, 1.0), whole.triangles[keep])


def test_a_piece_of_the_model_changes_only_its_own_place_in_a_morph() -> None:
    net = ball(12)

    laid = lay(net, Surface(bust()), morph=True).points

    below = net.points[:, 2] < CUT - 0.1
    assert np.array_equal(laid[below], net.points[below])
    top = net.points[:, 2].argmax()
    assert laid[top, 2] > 2.0


def test_the_skin_goes_along_with_a_border_that_a_morph_moves() -> None:
    whole = ball(12)
    keep = (whole.points[whole.mesh.triangles, 2] > -0.1).all(axis=1)
    base = Mesh(whole.points, whole.mesh.triangles[keep])
    raised = whole.points.copy()
    raised[:, 2] = 0.25 + 0.75 * np.maximum(raised[:, 2], -0.1)
    raised /= np.linalg.norm(raised, axis=1, keepdims=True)

    assert not beyond(base, Surface(base.moved(raised))).any()
    assert beyond(whole.mesh, Surface(base.moved(raised))).any()


LID = 0.07
"""How thick the lid is: its edge turns this far into the ball."""


def ball_with_an_eye() -> Net:
    """A ball with a round hole at its front; the skin turns into it like the edge of a lid."""
    whole = ball(20)
    quads = whole.indices.reshape(-1, 4)
    front = np.linalg.norm(whole.points - [0.0, -1.0, 0.0], axis=1) < 0.12
    quads = quads[~front[quads].any(axis=1)]
    start, end = quads.ravel(), np.roll(quads, -1, axis=1).ravel()
    ways = set(zip(start.tolist(), end.tolist(), strict=True))
    edge = np.array([way for way in ways if way[::-1] not in ways])
    n = len(whole.points)
    lid = np.stack([edge[:, 1], edge[:, 0], edge[:, 0] + n, edge[:, 1] + n], axis=1)
    points = np.concatenate([whole.points, (1.0 - LID) * whole.points])
    used, indices = np.unique(np.concatenate([quads, lid]), return_inverse=True)
    return Net.of(points[used], [4] * (len(quads) + len(lid)), indices.ravel())


def test_a_hole_in_the_skin_is_told_from_the_end_of_a_tube() -> None:
    eye = ball_with_an_eye()
    (rim,) = round_holes(eye.mesh, rims(Surface(eye.mesh)))
    assert set(np.flatnonzero(np.linalg.norm(eye.points, axis=1) < 0.99)) <= set(rim)

    points, quads = tube(12, 40)
    sleeve = Net.of(points * [0.05, 1.0, 0.05], [4] * len(quads), np.ravel(quads)).mesh
    ends = round_holes(sleeve, rims(Surface(sleeve)))
    assert len(ends) == 2 and not any(map(len, ends))


def test_a_lid_is_left_alone_only_where_the_target_has_no_eye() -> None:
    eye = ball_with_an_eye()
    wide = np.array([1.2, 1.0, 1.0])
    whole = ball(24).mesh

    closed = lay(eye, Surface(whole.moved(whole.points * wide)))
    opened = lay(eye, Surface(eye.mesh.moved(eye.points * wide)))

    edge = np.linalg.norm(eye.points, axis=1) < 0.99
    assert closed.pockets[edge].all() and not opened.pockets.any()
    deep = 1.0 - np.linalg.norm(closed.points[edge] / wide, axis=1)
    assert np.abs(deep - LID).max() < 0.1 * LID
