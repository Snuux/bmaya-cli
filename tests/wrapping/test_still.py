"""What of the base a target says nothing about: it was made as a piece of the model."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Mesh
from bmaya_bridge.wrapping.still import beyond
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball, bulged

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
