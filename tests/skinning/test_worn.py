from __future__ import annotations

from functools import cache

import numpy as np
from bmaya_bridge.nearest import Surface
from bmaya_bridge.skinning import clothed, worn
from bmaya_bridge.skinning.fill import steps
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, edges, triangulate_polygons

from skinning import stand_shapes
from skinning.stand import bound

ROUND = 24
RINGS = 30
TALL = 60.0
APART = 10.5
LEG = 5.0
"""Two legs with half a centimeter between them, in trousers a centimeter off the skin."""


def tube(radius: float, x: float, low: float = 0.0, high: float = TALL) -> tuple[Points, Index]:
    """An upright tube with open ends, its faces looking out, a ring after another."""
    turn = np.linspace(0.0, 2.0 * np.pi, ROUND, endpoint=False)
    ring = np.stack([radius * np.cos(turn) + x, radius * np.sin(turn)], axis=1)
    points = np.array([[a, y, b] for y in np.linspace(low, high, RINGS) for a, b in ring])
    quads = [
        [r * ROUND + k, (r + 1) * ROUND + k, (r + 1) * ROUND + after, r * ROUND + after]
        for r in range(RINGS - 1)
        for k in range(ROUND)
        for after in [(k + 1) % ROUND]
    ]
    return points, np.array(quads)


def mesh_of(*pieces: tuple[Points, Index]) -> Mesh:
    points, faces, start = [], [], 0
    for spots, quads in pieces:
        points.append(spots)
        faces.append(quads + start)
        start += len(spots)
    corners = np.concatenate(faces)
    triangles = triangulate_polygons(np.full(len(corners), 4), corners.ravel())
    return Mesh.of(np.concatenate(points), triangles)


def box(middle: tuple[float, float, float], half: float) -> tuple[Points, Index]:
    corners = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
    quads = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return np.array(middle) + half * corners, np.array(quads)


LEGS = mesh_of(tube(LEG, -APART / 2), tube(LEG, APART / 2))


def of_legs(points: Points, left: np.ndarray) -> np.ndarray:
    """Left and right thigh over the knee, left and right shin under it, with a soft bend."""
    low = np.clip((36.0 - points[:, 1]) / 12.0, 0.0, 1.0)
    return np.stack([left * (1 - low), ~left * (1 - low), left * low, ~left * low], axis=1)


HELD = of_legs(LEGS.points, LEGS.points[:, 0] > 0.0)


def trousers(radius: float = LEG + 1.0) -> list[tuple[Points, Index]]:
    return [tube(radius, x, 4.0, 56.0) for x in (-APART / 2, APART / 2)]


def of_other_leg(weights: np.ndarray) -> np.ndarray:
    """The first half of the vertices are the right leg's."""
    half = len(weights) // 2
    return np.r_[weights[:half, [0, 2]].sum(axis=1), weights[half:, [1, 3]].sum(axis=1)]


def test_a_trouser_leg_takes_nothing_from_the_other_leg() -> None:
    cloth = mesh_of(*trousers())
    hits = Surface(LEGS.points, LEGS.triangles).closest(cloth.points)
    copied = worn.blended(HELD, LEGS, hits)
    assert (of_other_leg(copied) > 0.9).sum() > 40, "the nearest skin has to be wrong here"

    dressed = worn.dress(LEGS, HELD, cloth, 4)
    assert of_other_leg(dressed.weights).max() < 1e-6
    np.testing.assert_allclose(dressed.weights.sum(axis=1), 1.0, atol=1e-9)
    left = np.arange(len(cloth.points)) >= len(cloth.points) // 2
    np.testing.assert_allclose(dressed.weights, of_legs(cloth.points, left), atol=0.05)


def test_cloth_turned_inside_out_gets_the_same_weights() -> None:
    cloth = mesh_of(*trousers())
    turned = Mesh(cloth.points, cloth.triangles[:, ::-1])
    np.testing.assert_allclose(
        worn.dress(LEGS, HELD, turned, 4).weights,
        worn.dress(LEGS, HELD, cloth, 4).weights,
        atol=1e-9,
    )


def thick_leg(x: float) -> tuple[Points, Index]:
    outer, quads = tube(LEG + 1.0, x, 4.0, 56.0)
    inner, _ = tube(LEG + 0.6, x, 4.0, 56.0)
    count = len(outer)
    ends = []
    for start, turned in ((0, False), (count - ROUND, True)):
        for k in range(ROUND):
            after = (k + 1) % ROUND
            hem = [start + k, start + after, count + start + after, count + start + k]
            ends.append(hem[::-1] if turned else hem)
    return np.concatenate([outer, inner]), np.concatenate([quads, quads[:, ::-1] + count, ends])


def test_the_lining_goes_with_the_outer_side_of_its_own_leg() -> None:
    cloth = mesh_of(thick_leg(-APART / 2), thick_leg(APART / 2))
    dressed = worn.dress(LEGS, HELD, cloth, 4)
    weights = dressed.weights
    assert of_other_leg(weights).max() < 1e-6
    side = ROUND * RINGS
    inside = np.arange(len(weights)) // side % 2 == 1
    rings = np.arange(len(weights)) % side // ROUND
    middle = (rings > 1) & (rings < RINGS - 2)
    np.testing.assert_array_equal(dressed.lining[middle], inside[middle])
    np.testing.assert_allclose(weights[inside], weights[~inside], atol=0.02)


def test_a_button_moves_as_one_and_a_box_as_big_as_a_leg_does_not() -> None:
    at_knee = (APART / 2, 32.0, LEG + 1.3)
    cloth = mesh_of(*trousers(), box(at_knee, 0.4), box((APART / 2, 32.0, 14.0), 6.0))
    button = np.arange(8) + len(cloth.points) - 16
    dressed = worn.dress(LEGS, HELD, cloth, 4)
    assert [verts.tolist() for verts in dressed.hard] == [button.tolist()]
    row = dressed.weights[button]
    assert np.ptp(row, axis=0).max() == 0.0
    assert 0.2 < row[0, 2] < 0.5, "it has to go with the cloth of the knee it lies on"

    bent = worn.dress(LEGS, HELD, cloth, 4, []).weights[button]
    assert np.ptp(bent, axis=0).max() > 0.02
    every = worn.dress(LEGS, HELD, cloth, 4, worn.shells_of(cloth))
    assert len(every.hard) == 4 and np.ptp(every.weights[button + 8], axis=0).max() == 0.0


def test_an_eye_of_a_remeshed_body_keeps_its_own_joint() -> None:
    eye = box((APART / 2, 50.0, 3.0), 0.5)
    body = mesh_of(tube(LEG, -APART / 2), tube(LEG, APART / 2), eye)
    held = np.c_[of_legs(body.points, body.points[:, 0] > 0.0), np.zeros(len(body.points))]
    held[-8:] = np.eye(5)[4]
    dressed = worn.dress(body, held, body, 4)
    np.testing.assert_allclose(dressed.weights, held, atol=1e-6)
    assert dressed.hard == [] and dressed.taken.all()


def test_a_loose_leg_goes_on_from_the_part_that_lies_on_the_skin() -> None:
    points, quads = tube(LEG + 1.0, APART / 2, -40.0, 56.0)
    wide = 1.0 + np.clip(-points[:, 1], 0.0, 40.0) / 20.0
    points[:, [0, 2]] = (points[:, [0, 2]] - [APART / 2, 0.0]) * wide[:, None] + [APART / 2, 0.0]
    dressed = worn.dress(LEGS, HELD, mesh_of((points, quads)), 4)
    hem = points[:, 1] < -30.0
    assert hem.any() and not dressed.taken[hem].any()
    np.testing.assert_allclose(dressed.weights[hem], np.eye(4)[[2] * hem.sum()], atol=0.05)


def test_a_skirt_goes_over_smoothly_from_one_leg_to_the_other() -> None:
    points, quads = tube(1.0, 0.0, 4.0, 56.0)
    points[:, [0, 2]] *= [APART / 2 + LEG + 1.0, LEG + 1.0]
    skirt = mesh_of((points, quads))
    a, b = edges(skirt).T
    copied = worn.blended(HELD, LEGS, Surface(LEGS.points, LEGS.triangles).closest(points))
    assert steps(copied, a, b).max() > 0.9
    assert steps(worn.dress(LEGS, HELD, skirt, 4).weights, a, b).max() < 0.6


def test_the_two_layers_of_a_wrapped_skirt_go_together() -> None:
    """It starts between the legs, goes round both and ends over its own beginning."""
    columns = ROUND + 4
    turn = np.radians(75.0) + np.arange(columns) * 2.0 * np.pi / ROUND
    out = np.linspace(0.0, 0.6, columns)
    ring = np.stack([(APART / 2 + LEG + 1.0 + out) * np.cos(turn), (9.0 + out) * np.sin(turn)], 1)
    heights = np.linspace(4.0, 56.0, RINGS)
    points = np.array([[x, y, z] for y in heights for x, z in ring])
    corner = np.array([r * columns + k for r in range(RINGS - 1) for k in range(columns - 1)])
    quads = np.stack([corner, corner + columns, corner + columns + 1, corner + 1], axis=1)
    rows = worn.dress(LEGS, HELD, mesh_of((points, quads)), 4).weights.reshape(RINGS, columns, 4)
    apart = 0.5 * np.abs(rows[:, :4] - rows[:, -4:]).sum(axis=2)
    assert apart[2:-2, 1:-1].max() < 0.1


def test_coarse_cloth_over_a_knee_still_goes_by_the_skin() -> None:
    points, quads = tube(LEG + 1.0, APART / 2, 4.0, 56.0)
    rings = np.linspace(4.0, 56.0, 6)
    points = points[: 6 * ROUND]
    points[:, 1] = np.repeat(rings, ROUND)
    dressed = worn.dress(LEGS, HELD, mesh_of((points, quads[: 5 * ROUND])), 4)
    assert dressed.taken.all()
    np.testing.assert_allclose(
        dressed.weights, of_legs(points, np.ones(len(points), bool)), atol=0.05
    )


@cache
def baggy() -> stand_shapes.Case:
    return stand_shapes.dressed(2.0)


def test_no_edge_of_the_cloth_jumps_from_the_ribs_to_the_arm() -> None:
    case = baggy()
    whole = Mesh.of(case.points, triangulate_polygons(case.counts, case.corners))
    body, skin = clothed.part(whole, ~case.cloth)
    cloth, over = clothed.part(whole, case.cloth)
    weights = bound(case)
    copied = worn.blended(
        weights[skin], body, Surface(body.points, body.triangles).closest(cloth.points)
    )
    a, b = edges(cloth).T
    assert (steps(copied, a, b) > 0.9).sum() > 50
    assert steps(weights[over], a, b).max() < 0.7


def test_clothes_in_the_mesh_of_a_body_are_found_with_their_buttons() -> None:
    case = baggy()
    whole = Mesh.of(case.points, triangulate_polygons(case.counts, case.corners))
    np.testing.assert_array_equal(clothed.clothes_in(whole), case.cloth)
    bare, _ = clothed.part(whole, ~case.cloth)
    assert not clothed.clothes_in(bare).any()
