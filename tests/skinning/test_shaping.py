"""Corrective shapes: when they come in, and which goal is taken or refused."""

from __future__ import annotations

from functools import cache

import body_sample
import numpy as np
from bmaya_bridge import bendcheck, bodyposes, shapepose
from bmaya_bridge.bendcheck import Skin
from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.skinning.choosing import Chooser, Shape, Side, Spoiled, State, carried
from bmaya_bridge.skinning.shaping import Patch, before_skin, blended, windings
from bmaya_bridge.wrapping.mesh import Mesh, Points

BODY = body_sample.body()
PLACE = "knee_l"


@cache
def bent() -> Skin:
    counts, corners = np.array(BODY.counts), np.array(BODY.corners)
    return bendcheck.Skin(body_sample.roles(BODY), BODY.points, counts, corners)


def pose_named(name: str) -> Pose:
    return next(pose for pose in bodyposes.poses_of(bent().body) if pose.name == name)


def state(pose: Pose) -> State:
    moves = bodyposes.carried(bent().body, pose.turns)
    points = body_sample.deformed(BODY, bent().body, pose)
    return State(pose, points, moves, blended(BODY.weights, moves))


def chosen(goal: Points) -> Shape | Spoiled | None:
    skin = bent()
    mesh = Mesh.of(BODY.points, skin.triangles)
    patch = Patch(mesh, skin.places[PLACE], skin.centre(PLACE), skin.radius[PLACE])
    pose = shapepose.of_side(skin.body, pose_named("knee_140"), "l")
    chooser = Chooser(skin, mesh, patch, PLACE, state(pose), goal)
    sides = [Side(shapepose.cone_of(skin, PLACE, pose), lambda offsets: offsets)]
    return chooser.choose([state(pose_named(name)) for name in ("knee_90", "knee_140")], sides)


def pushed_out(length: float) -> Points:
    """The bent skin with the vertices at the knee pushed away from the leg, in radii of it."""
    skin = bent()
    now = state(shapepose.of_side(skin.body, pose_named("knee_140"), "l"))
    own = skin.places[PLACE]
    offs = BODY.points[own] - skin.centre(PLACE)
    # The leg stands along y.
    away = offs * [1.0, 0.0, 1.0]
    out = carried(away / np.linalg.norm(away, axis=1)[:, None], now.blend[own])
    near = np.exp(-((np.linalg.norm(offs, axis=1) / skin.radius[PLACE]) ** 2))
    goal = now.points.copy()
    goal[own] += length * skin.radius[PLACE] * near[:, None] * out
    return goal


def test_a_shape_is_near_its_joint_and_comes_nearer_to_the_goal() -> None:
    found = chosen(pushed_out(-0.6))
    assert isinstance(found, Shape), found
    assert found.gap[1] < 0.6 * found.gap[0]
    moved = np.abs(found.offsets[0]).max(axis=1) > 1e-6
    gaps = np.linalg.norm(BODY.points[moved] - bent().centre(PLACE), axis=1)
    assert moved.any() and gaps.max() < 5.0 * bent().radius[PLACE]


def test_a_shape_that_only_sharpens_the_fold_is_not_taken() -> None:
    assert chosen(pushed_out(0.2)) is None


def test_a_goal_that_spoils_the_pose_is_refused() -> None:
    found = chosen(pushed_out(-3.0))
    assert isinstance(found, Spoiled) and found.place == PLACE, found


def test_a_shape_is_nothing_at_bind_and_blind_to_the_rest_of_the_body() -> None:
    skin = bent()
    own = shapepose.of_side(skin.body, pose_named("knee_140"), "l")
    cone = shapepose.cone_of(skin, PLACE, own)

    def share(turns: dict[int, np.ndarray]) -> float:
        return cone.share(bodyposes.carried(skin.body, turns), 1.0)

    assert share({}) == 0.0
    assert abs(share(own.turns) - 1.0) < 1e-9
    around = bodyposes.turned(np.array([0.3, 1.0, -0.2]), 77.0)
    others = {skin.body.roles[role]: around for role in ("thigh_l", "shin_r", "arm_l")}
    assert share(others) == 0.0
    assert abs(share({**others, **own.turns}) - 1.0) < 1e-9

    poses = bodyposes.poses_of(skin.body)
    ways = []
    for degrees in range(5, 145, 5):
        pose = shapepose.bent_by(poses, PLACE, degrees)
        assert pose is not None
        ways.append(share(shapepose.of_side(skin.body, pose, "l").turns))
    steps = np.diff(ways)
    assert steps.min() >= 0.0 and steps.max() < 0.12


def test_an_offset_before_the_skin_gives_the_way_after_it() -> None:
    turn = np.stack([bodyposes.turned(np.array([1.0, 0.2, 0.0]), angle) for angle in (0, 90, 140)])
    flat = np.array([[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 0.05]]])
    blend = np.concatenate([turn[:, :3, :3], flat])
    way = np.array([[0.1, 0.2, 0.3], [0.0, -1.0, 0.5], [1.0, 1.0, 1.0], [0.0, 0.5, 1.0]])
    offsets = before_skin(way, blend)
    np.testing.assert_allclose(carried(offsets, blend)[:3], way[:3], atol=1e-9)
    # Nothing brings a flattened vertex back, and it must not fly off for that.
    assert np.linalg.norm(offsets[3]) < 2.0


def test_the_skin_goes_round_what_is_inside_it() -> None:
    mesh = Mesh.of(BODY.points, bent().triangles)
    inside = bent().centre(PLACE)
    spots = np.array([inside, inside + [0.0, 0.0, 30.0], inside + [500.0, 0.0, 0.0]])
    np.testing.assert_allclose(np.abs(windings(mesh, spots)), [1.0, 0.0, 0.0], atol=0.01)
