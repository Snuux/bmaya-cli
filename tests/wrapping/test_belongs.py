"""A base that is a part of a model takes only its own part of the target."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.belongs import own_part
from bmaya_bridge.wrapping.borders import rims
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.pulls import REACH_FIRST
from bmaya_bridge.wrapping.surface import Surface

from wrapping.stand_shapes import split, tube

LEG, APART = 2.0, 0.5
"""Two legs side by side, joined by a half ring at the top."""


def hairpin(points: Points, thick: float) -> Points:
    """A tube along y in 0..1 bent into two legs with a half ring between them."""
    arch = 0.5 * np.pi * APART
    along = points[:, 1] * (2 * LEG + arch)
    turn = np.clip((along - LEG) / arch, 0.0, 1.0) * np.pi
    middle = np.stack([0.5 * APART * (1 - np.cos(turn)), np.minimum(along, LEG), 0 * along], axis=1)
    down = np.maximum(along - LEG - arch, 0.0)
    middle[:, 1] += 0.5 * APART * np.sin(turn) - down
    out = np.stack([-np.cos(turn), np.sin(turn), 0 * turn], axis=1)
    around = thick * points[:, :1] * -out + thick * points[:, 2:] * [0, 0, 1]
    return middle + around


@pytest.fixture
def pair() -> tuple[Net, Mesh]:
    """The lower half of one leg, and a thicker model that goes on where it ends."""
    grid, quads = tube(16, 8)
    leg = Net.of(grid * [0.15, 1.0, 0.15], np.full(len(quads), 4), np.ravel(quads))
    grid, quads = tube(24, 120)
    return leg, split(hairpin(grid, 0.17), quads)


def test_the_target_is_cut_where_the_base_ends(pair: tuple[Net, Mesh]) -> None:
    base, target = pair
    top = np.flatnonzero(base.points[:, 1] > 0.99)
    own = own_part(base.mesh, top, Surface(target), REACH_FIRST)
    middle = target.points[target.triangles].mean(axis=1)
    near_leg = middle[:, 0] < 0.5 * APART
    assert own[near_leg & (middle[:, 1] < 1)].all(), "a hole in the base's own part"
    assert not own[~near_leg].any(), "the other leg pulls too"
    assert not own[middle[:, 1] > 1.2].any(), "the leg goes on too far past the cut"


def test_a_part_does_not_go_over_to_the_next_one(pair: tuple[Net, Mesh]) -> None:
    base, target = pair
    result = lay(base, Surface(target)).points
    assert result[:, 0].max() < 0.2
    assert result[:, 1].max() < 1.1
    assert Surface(target).closest(result).distances.max() < 0.01


def test_an_eye_hole_leaves_nothing_of_the_target_out(pair: tuple[Net, Mesh]) -> None:
    _, target = pair
    middle = target.points[target.triangles].mean(axis=1)
    hole = np.linalg.norm(middle - [0, 1, 0.17], axis=1) < 0.08
    base = Mesh(target.points, target.triangles[~hole])
    eye = min(rims(Surface(base)), key=len)
    assert own_part(base, np.unique(eye[:, :2]), Surface(target), REACH_FIRST).all()
