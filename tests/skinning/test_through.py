from __future__ import annotations

import numpy as np
from bmaya_bridge.skinning.through import Clothes
from bmaya_bridge.wrapping.mesh import Mesh, Points

from skinning.test_worn import APART, LEG, LEGS, ROUND, box, mesh_of, trousers, tube

SIZE = LEGS.diagonal


def pushed(points: Points, x: float, by: float, wide: float = 6.0) -> Points:
    """The front of the leg at `x` and mid height moved forward by so much."""
    out = points.copy()
    near = np.linalg.norm(points - [x, 30.0, LEG], axis=1) < wide
    out[near, 2] += by
    return out


def test_nothing_comes_through_clothes_that_move_with_the_body() -> None:
    clothes = Clothes(LEGS, mesh_of(*trousers()))
    assert [len(verts) for verts in clothes.at_rest] == [0, 0]
    turn = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    found = clothes.look(LEGS.points @ turn + 7.0, clothes.cloth.points @ turn + 7.0)
    assert not len(found.skin.verts) and not len(found.cloth.verts)


def test_a_knee_that_moves_out_is_told_with_its_depth_and_its_vertices() -> None:
    clothes = Clothes(LEGS, mesh_of(*trousers()))
    body = pushed(LEGS.points, APART / 2, 3.0)
    found = clothes.look(body, clothes.cloth.points)
    moved = np.flatnonzero((body != LEGS.points).any(axis=1))
    assert len(found.skin.verts) and set(found.skin.verts) <= set(moved.tolist())
    assert 1.6 < found.skin.depths.max() < 2.2, "3 cm out through cloth that stands 1 cm off"
    assert not found.skin.hidden.any()
    over = clothes.cloth_by(found.skin.verts[:3].tolist())
    gaps = np.linalg.norm(clothes.cloth.points[over] - LEGS.points[found.skin.verts[0]], axis=1)
    assert gaps.max() < 6.0


def test_cloth_that_sinks_between_far_vertices_of_the_body_is_seen() -> None:
    """The body here is a box: no vertex of it lies near the middle of its sides."""
    body = mesh_of(box((0.0, 30.0, 0.0), 10.0))
    cloth = mesh_of(trousers(11.0)[0])
    cloth = Mesh(cloth.points + [APART / 2, 0.0, 0.0], cloth.triangles)
    clothes = Clothes(body, cloth)
    sunk = cloth.points.copy()
    front = (np.abs(cloth.points[:, 1] - 30.0) < 3.0) & (cloth.points[:, 2] > 10.6)
    sunk[front, 2] -= 3.0
    found = clothes.look(body.points, sunk)
    assert front.any() and set(found.cloth.verts) == set(np.flatnonzero(front).tolist())
    assert not len(found.skin.verts)


def test_what_is_through_at_rest_is_not_news_in_a_pose() -> None:
    cloth = mesh_of(*trousers())
    dented = Mesh(pushed(cloth.points, APART / 2, -1.6, 4.0), cloth.triangles)
    clothes = Clothes(LEGS, dented)
    dent = np.flatnonzero((dented.points != cloth.points).any(axis=1))
    assert set(clothes.at_rest[1]) <= set(dent.tolist()) and len(clothes.at_rest[1])
    found = clothes.look(LEGS.points, dented.points)
    assert not len(found.cloth.verts) and not len(found.skin.verts)


def test_skin_beyond_a_hem_is_not_through() -> None:
    clothes = Clothes(LEGS, mesh_of(*trousers()))
    raised = clothes.cloth.points + [0.0, 6.0, 0.0]
    found = clothes.look(LEGS.points, raised)
    assert not len(found.skin.verts)
    assert ROUND * 2 < len(clothes.skin_under.verts) < len(LEGS.points)


def test_skin_that_bulges_out_past_a_thick_hem_is_not_through() -> None:
    """The edge of the cloth is turned in, so skin beyond it lies over that edge."""
    points, quads = tube(LEG + 1.0, APART / 2, 4.0, 56.0)
    inside = points[:ROUND].copy()
    inside[:, [0, 2]] = (inside[:, [0, 2]] - [APART / 2, 0.0]) * 0.9 + [APART / 2, 0.0]
    outer = np.arange(ROUND)
    inner = outer + len(points)
    edge = np.stack([inner, outer, np.roll(outer, -1), np.roll(inner, -1)], axis=1)
    clothes = Clothes(LEGS, mesh_of((np.r_[points, inside], np.r_[quads, edge])))
    body = LEGS.points.copy()
    bare = (body[:, 1] < 7.0) & (body[:, 0] > 0.0)
    body[bare, 2] += 3.0
    found = clothes.look(body, clothes.cloth.points + [0.0, 3.0, 0.0])
    assert not len(found.skin.verts)


def test_skin_beside_a_wide_collar_is_not_under_it() -> None:
    """A thin neck stands up out of a cloth that lies on the leg under it."""
    neck = mesh_of(tube(1.5, 0.0, 30.0, 50.0), tube(LEG, 0.0, 0.0, 30.0))
    collar = mesh_of(tube(LEG + 1.0, 0.0, 4.0, 33.0))
    clothes = Clothes(neck, collar)
    watched = neck.points[clothes.skin_under.verts]
    assert len(watched) and np.linalg.norm(watched[:, [0, 2]], axis=1).min() > LEG - 0.1


def test_what_comes_through_out_of_sight_is_told_apart() -> None:
    clothes = Clothes(LEGS, mesh_of(*trousers()))
    body = pushed(LEGS.points, APART / 2, 3.0)
    assert not clothes.look(body, clothes.cloth.points).skin.hidden.any()

    # Now both legs stand in a closed box of cloth.
    room = mesh_of(*trousers(), box((0.0, 30.0, 0.0), 45.0))
    clothes = Clothes(LEGS, room)
    found = clothes.look(body, clothes.cloth.points).skin
    assert len(found.verts) and found.hidden.all()
