"""An eye of the base over the eye hole of the target, and a mark far out on new volume."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.align import umeyama
from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Points
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import EDGE, ball, bulged
from wrapping.test_still import LID, ball_with_an_eye

RAISED = np.radians(6.0)


def raised(points: Points) -> Points:
    """Turned about the side axis: on a round head the hole is all that shows it."""
    c, s = np.cos(RAISED), np.sin(RAISED)
    return np.asarray(points @ np.array([[1.0, 0.0, 0.0], [0.0, c, s], [0.0, -s, c]]))


def test_a_lid_that_lies_in_a_pocket_goes_over_the_hole_of_the_target_in_its_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The edge of such a lid is not pulled: no border of the target led it, and it stayed."""
    eye = ball_with_an_eye()
    edge = np.linalg.norm(eye.points, axis=1) < 1.0 - LID / 2
    monkeypatch.setattr("bmaya_bridge.wrapping.lay.cavities", lambda mesh: edge.copy())

    laid = lay(eye, Surface(eye.mesh.moved(raised(eye.points)))).points[edge]

    there = raised(eye.points)[edge]
    off = np.linalg.norm((laid - there).mean(axis=0))
    assert off < 0.1 * np.linalg.norm((eye.points[edge] - there).mean(axis=0))
    form = umeyama(eye.points[edge], laid).apply(eye.points[edge])
    assert np.linalg.norm(form - laid, axis=1).max() < 0.02 * LID


def test_a_mark_on_new_volume_does_not_draw_the_body_after_it() -> None:
    net, whole = ball(12), ball(32)
    grown = Surface(whole.mesh.moved(bulged(whole.points, 1.0)))
    tip = int(net.points[:, 2].argmax())
    lower = np.array([[np.sin(0.2), 0.0, np.cos(0.2)]])
    marks = Marks.at_vertices([tip], grown.closest(bulged(lower, 1.0)).points)

    laid = lay(net, grown, marks, morph=True).points

    body = np.arccos(np.clip(net.points[:, 2], -1, 1)) > EDGE + 0.3
    assert np.array_equal(laid[body], net.points[body])
    assert np.linalg.norm(laid[tip] - marks.targets[0]) < 0.02
