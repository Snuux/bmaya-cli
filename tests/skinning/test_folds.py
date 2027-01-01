"""The inside of a bend: wide enough to stay out of itself, and nothing else is touched."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pytest
from bmaya_bridge import bodyposes, foldwidth
from bmaya_bridge.bendjoints import Bones
from bmaya_bridge.foldwidth import MIXED
from bmaya_bridge.insidecheck import Surfaces
from bmaya_bridge.skinning.bones import Skeleton
from bmaya_bridge.skinning.folds import Hinge, opened, radii
from bmaya_bridge.skinning.passages import body_of
from bmaya_bridge.skinning.volume import Values
from bmaya_bridge.wrapping.mesh import Mesh, Points

from skinning.figure import skeleton
from skinning.test_passages import z_up

AROUND = 24
RADII = {"shin_l": 0.06, "forearm_r": 0.04}
SOFTENED = 0.9
"""How far each way the skin passes without the fold, in radii."""
ENOUGH = 2.4


class Tube(NamedTuple):
    """A limb of the figure alone: `along` in radii down from the joint that bends, `inner` from
    -1 on the outside of the bend to 1 on the inside."""

    figure: Skeleton
    mesh: Mesh
    joint: int
    over: int
    along: Values
    inner: Values

    def passing(self, up: float, down: float) -> Values:
        share = foldwidth.passage(self.along, np.array(up), np.array(down))
        weights = np.zeros((len(share), len(self.figure.names)))
        weights[:, self.joint] = share
        weights[:, self.over] = 1.0 - share
        return weights

    def opened(self, weights: Values) -> Values:
        return opened(self.mesh, *body_of(self.figure), weights, 4)


def tube(name: str) -> Tube:
    figure = skeleton(0.0)
    radius = RADII[name]
    joint = figure.names.index(name)
    over = int(figure.parents[joint])
    after = int(np.flatnonzero(figure.parents == joint)[0])
    body, order = body_of(figure)
    bones = Bones(body)
    bend = bones.bend(order.index(joint))
    assert bend is not None
    toward = bones.limb(bend).toward

    at, start, end = figure.at[[joint, over, after]]
    down = foldwidth.unit(end - start)
    aside = np.cross(down, toward)
    reach = np.array([(start - at) @ down, (end - at) @ down])
    steps = np.linspace(*reach, int(np.ptp(reach) / (radius / 5.0)))
    angles = np.linspace(0.0, 2.0 * np.pi, AROUND, endpoint=False)
    ring = np.outer(np.cos(angles), toward) + np.outer(np.sin(angles), aside)
    rings = at + steps[:, None, None] * down + radius * ring
    points = np.concatenate([rings.reshape(-1, 3), at + reach[:, None] * down])

    first = np.arange(AROUND)
    beside = (first + 1) % AROUND
    faces = [np.stack([beside, first, np.full(AROUND, len(points) - 2)], axis=1)]
    for step in range(len(steps) - 1):
        a, b = step * AROUND + first, step * AROUND + beside
        faces += [np.stack([a, b, a + AROUND], axis=1)]
        faces += [np.stack([b, b + AROUND, a + AROUND], axis=1)]
    last = AROUND * (len(steps) - 1)
    faces.append(np.stack([last + first, last + beside, np.full(AROUND, len(points) - 1)], axis=1))

    offsets = points - at
    mesh = Mesh.of(points, np.concatenate(faces))
    return Tube(figure, mesh, joint, over, offsets @ down / radius, offsets @ toward / radius)


def bent(limb: Tube, weights: Values, pose: str) -> Points:
    body, order = body_of(limb.figure)
    turns = next(one.turns for one in bodyposes.poses_of(body) if one.name == pose)
    joint = order.index(limb.joint)
    moves = bodyposes.carried(body, {joint: turns[joint]})
    whole = np.column_stack([limb.mesh.points, np.ones(len(limb.mesh.points))])
    return np.einsum("ni,nj,jik->nk", whole, weights[:, order], moves)[:, :3]


@pytest.mark.parametrize(("name", "pose"), [("shin_l", "knee_90"), ("forearm_r", "elbow_90")])
def test_the_skin_inside_a_right_angle_stays_out_of_itself(name: str, pose: str) -> None:
    limb = tube(name)
    surface = Surfaces(limb.mesh.points, limb.mesh.triangles)
    softened = limb.passing(SOFTENED, SOFTENED)

    assert len(surface.look(bent(limb, softened, pose)).verts) > 0
    assert len(surface.look(bent(limb, limb.opened(softened), pose)).verts) == 0


def test_the_outside_of_a_bend_keeps_its_weights() -> None:
    limb = tube("shin_l")
    softened = limb.passing(SOFTENED, SOFTENED)
    changed = (limb.opened(softened) != softened).any(axis=1)

    assert not changed[limb.inner < -0.3].any()
    folding = (limb.inner > 0.6) & (abs(limb.along) > 0.3) & (abs(limb.along) < 1.1)
    assert changed[folding].all()


def test_a_passage_that_is_wider_already_stays() -> None:
    limb = tube("shin_l")
    wide = limb.passing(ENOUGH, ENOUGH)
    np.testing.assert_array_equal(limb.opened(wide), wide)


def test_the_end_of_a_passage_that_is_wider_already_is_not_drawn_in() -> None:
    limb = tube("shin_l")
    found = limb.opened(limb.passing(ENOUGH, 0.5))[:, limb.joint]
    inside = limb.inner > 0.6
    assert found[inside & (abs(limb.along + 1.7) < 0.2)].min() > MIXED
    assert found[inside & (abs(limb.along - 1.2) < 0.2)].max() < 1.0


def test_a_vertex_gets_no_fifth_joint() -> None:
    limb = tube("shin_l")
    weights = 0.7 * limb.passing(1e-6, 1e-6)
    weights[:, [limb.figure.names.index(name) for name in ("hips", "spine", "chest")]] = 0.1

    found = limb.opened(weights)

    assert (found != weights).any()
    assert (found > 0.0).sum(axis=1).max() == 4
    np.testing.assert_allclose(found.sum(axis=1), 1.0)


def test_the_unit_the_up_axis_and_the_order_of_the_joints_do_not_matter() -> None:
    limb = tube("shin_l")
    softened = limb.passing(SOFTENED, SOFTENED)
    turned = z_up(limb.figure)
    last = len(turned.names) - 1
    parents = np.array([last - up if up >= 0 else -1 for up in turned.parents[::-1]])
    other = Skeleton(turned.names[::-1], parents, 100.0 * turned.at[::-1], up=2)
    mesh = Mesh.of(100.0 * limb.mesh.points[:, [2, 0, 1]], limb.mesh.triangles)

    found = opened(mesh, *body_of(other), softened[:, ::-1], 4)

    np.testing.assert_allclose(found[:, ::-1], limb.opened(softened), atol=1e-6)


def test_a_skeleton_that_is_no_body_is_left_alone() -> None:
    limb = tube("shin_l")
    figure = Skeleton(
        ["upper", "lower"], np.array([-1, 0]), limb.figure.at[[limb.over, limb.joint]]
    )
    weights = limb.passing(SOFTENED, SOFTENED)[:, [limb.over, limb.joint]]
    np.testing.assert_array_equal(opened(limb.mesh, *body_of(figure), weights, 4), weights)


def test_a_finger_is_as_thick_as_at_the_next_joint_where_the_outline_is_the_palms() -> None:
    def thick(*found: float) -> list[float]:
        none = np.zeros(0)
        fields = [foldwidth.Field(radius, none, none, none) for radius in found]
        limb = foldwidth.Limb(none, none, none, None, [], [], [])
        return radii([Hinge(limb, [], [], none.astype(int), field) for field in fields])

    assert thick(3.6, 0.9) == [0.9, 0.9]
    assert thick(1.1, 0.9) == [1.1, 0.9]
