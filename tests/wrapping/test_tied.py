"""Seams of BASE whose two borders lie at one place."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.asked import Marks, Masks
from bmaya_bridge.wrapping.engine import Result, run
from bmaya_bridge.wrapping.mesh import Mesh
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.surface import prepare_target
from bmaya_bridge.wrapping.tied import tied

ACROSS, UP = 24, 10


def skirt(across: int, up: int, gap: float = 0.0) -> Net:
    """A cone of quads with a seam at the back: its first and last column are two borders, `gap`
    radians apart."""
    turn = np.linspace(gap / 2, 2 * np.pi - gap / 2, across + 1)
    high = np.linspace(0.0, 1.0, up + 1)
    turns, highs = np.meshgrid(turn, high, indexing="ij")
    wide = 0.5 - 0.25 * highs
    points = np.stack([wide * np.sin(turns), highs, wide * np.cos(turns)], axis=2).reshape(-1, 3)
    points[-up - 1 :] = points[: up + 1] if gap == 0 else points[-up - 1 :]
    corner = (np.arange(across)[:, None] * (up + 1) + np.arange(up)).ravel()
    quads = np.stack([corner, corner + up + 1, corner + up + 2, corner + 1], axis=1)
    return Net.of(points, np.full(len(quads), 4), quads.ravel())


BASE = skirt(ACROSS, UP)
FIRST = np.arange(UP + 1)
LAST = FIRST + ACROSS * (UP + 1)
CLOSED = prepare_target(skirt(61, 25).mesh)


def onto(target: Net) -> Result:
    """The base laid on a target that is wider, has a wave in its hem and leans to one side."""
    points = target.points * [1.3, 1.0, 1.3]
    points[:, 0] += 0.15 * (1 - points[:, 1])
    return run(BASE, Mesh(points, target.mesh.triangles), transform=Similarity.identity())


def test_the_borders_of_a_seam_stay_together() -> None:
    found = onto(skirt(61, 25))

    assert np.array_equal(found.points[FIRST], found.points[LAST])
    assert found.summary()["tied_vertices"] == UP + 1
    assert len(found.quality.distances) == len(found.held) == len(BASE.points)


def test_a_seam_that_is_open_on_the_target_opens() -> None:
    found = onto(skirt(61, 25, gap=0.3))

    apart = np.linalg.norm(found.points[FIRST] - found.points[LAST], axis=1)
    assert "tied_vertices" not in found.summary()
    assert np.median(apart) > 0.1


def test_the_two_sides_of_a_card_are_no_seam() -> None:
    line = np.linspace(0.0, 1.0, 5)
    x, y = np.meshgrid(line, line, indexing="ij")
    side = np.stack([x.ravel(), y.ravel(), np.zeros(25)], axis=1)
    corner = (np.arange(4)[:, None] * 5 + np.arange(4)).ravel()
    quads = np.stack([corner, corner + 5, corner + 6, corner + 1], axis=1)
    faces = np.concatenate([quads, quads[:, ::-1] + 25])
    card = Net.of(np.concatenate([side, side]), np.full(32, 4), faces.ravel())

    assert tied(card, skirt(8, 4).mesh) is None


def test_points_that_part_a_seam_leave_it_open() -> None:
    there = BASE.points[[5, 5]] + [[0.05, 0, 0], [-0.05, 0, 0]]
    marks = Marks.at_vertices([FIRST[5], LAST[5]], there)

    assert tied(BASE, CLOSED, marks) is None
    assert tied(BASE, CLOSED, Marks.at_vertices([FIRST[5]], there[:1])) is not None


def test_masks_and_problems_name_the_vertices_of_the_base() -> None:
    seams = tied(BASE, CLOSED)
    assert seams is not None
    keep = np.zeros(len(BASE.points), dtype=bool)
    keep[LAST[3]] = True

    masks = seams.masks(Masks(keep=keep))
    assert masks is not None and masks.keep is not None
    assert masks.keep[seams.into[FIRST[3]]] and masks.keep.sum() == 1

    vertex = LAST[0] - 1
    problem = {"kind": "far", "worst": int(seams.into[vertex]), "sample": [int(seams.into[vertex])]}
    assert seams.named([problem]) == [{"kind": "far", "worst": vertex, "sample": [vertex]}]
