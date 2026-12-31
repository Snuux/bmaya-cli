"""What counts as the inside of a mesh, each rule on the smallest shape that shows it."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.skinning.volume import NoInside, Volume
from bmaya_bridge.wrapping.mesh import Mesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

CUBES = 100
SIDES = [[0, 4, 5, 1], [2, 3, 7, 6], [0, 1, 3, 2], [4, 6, 7, 5], [0, 2, 6, 4], [1, 5, 7, 3]]


def box(low: tuple[float, ...], high: tuple[float, ...], sides: slice = slice(None)) -> Mesh:
    corners = np.array([low, high])
    points = [[corners[i, 0], corners[j, 1], corners[k, 2]] for i, j, k in np.ndindex(2, 2, 2)]
    faces = [[side[0], side[n], side[n + 1]] for side in SIDES[sides] for n in (1, 2)]
    return Mesh.of(points, faces)


def together(*meshes: Mesh) -> Mesh:
    starts = np.cumsum([0, *(len(mesh.points) for mesh in meshes)])
    triangles = [mesh.triangles + start for mesh, start in zip(meshes, starts, strict=False)]
    return Mesh.of(np.concatenate([mesh.points for mesh in meshes]), np.concatenate(triangles))


def cubes(mesh: Mesh) -> Volume:
    return Volume(mesh, CUBES)


def litres(volume: Volume) -> float:
    return len(volume.cells) * volume.grid.size**3


def pieces(volume: Volume) -> int:
    n = len(volume.at)
    graph = coo_matrix((np.ones(len(volume.a)), (volume.a, volume.b)), (n, n))
    return connected_components(graph, directed=False)[0]


def test_a_missing_side_does_not_empty_a_box() -> None:
    whole = litres(cubes(box((0, 0, 0), (4, 2, 2))))
    lidless = litres(cubes(box((0, 0, 0), (4, 2, 2), slice(1, None))))

    assert whole == pytest.approx(16, rel=0.03)
    assert lidless == pytest.approx(whole, rel=0.03)


def test_a_box_turned_inside_out_is_still_full() -> None:
    mesh = box((0, 0, 0), (4, 2, 2))
    turned = Mesh.of(mesh.points, mesh.triangles[:, ::-1])

    assert litres(cubes(turned)) == litres(cubes(mesh))


def test_a_gap_thinner_than_a_cube_keeps_two_parts_apart() -> None:
    gap = 0.3 * 4 / CUBES
    parts = together(box((0, 0, 0), (4, 1, 1)), box((0, 1 + gap, 0), (4, 2, 1)))
    # a face across the gap at one end makes the two boxes one shell
    folded = Mesh.of(parts.points, np.append(parts.triangles, [[6, 7, 12]], 0))

    assert pieces(cubes(folded)) == 2


def test_pieces_that_cross_share_their_inside() -> None:
    crossing = cubes(together(box((0, 0, 0), (4, 1, 1)), box((1, -1, 0.2), (2, 2, 0.8))))

    assert pieces(crossing) == 1
    assert litres(crossing) == pytest.approx(4 + 2 * 0.6, rel=0.04)


def legs_in_a_skirt() -> Mesh:
    legs = [box((0, 0, 0), (1, 4, 1)), box((1.5, 0, 0), (2.5, 4, 1))]
    return together(*legs, box((-0.3, 1, -0.3), (2.8, 3, 1.3), slice(2, None)))


def test_a_skirt_does_not_join_the_legs_under_it() -> None:
    dressed = cubes(legs_in_a_skirt())

    assert pieces(dressed) == 2
    assert litres(dressed) == pytest.approx(8, rel=0.04)


def test_each_side_of_a_skirt_follows_its_own_leg() -> None:
    dressed = cubes(legs_in_a_skirt())
    skirt = dressed.skin.points[:, 0]
    onto, found = dressed.under_skin(np.ones(len(dressed.at), bool))
    follows = onto @ dressed.at[:, 0]

    assert found.all()
    assert follows[skirt < 0].max() < 1
    assert follows[skirt > 2.5].min() > 1.5


def test_a_body_is_not_worn_by_the_belt_round_it() -> None:
    """Most of the skin of a thick body is outside its belt too: only the other way tells."""
    body = box((0, 0, 0), (3, 2, 3))
    belt = box((-0.2, 0.7, -0.2), (3.2, 1.32, 3.2), slice(2, None))

    assert litres(cubes(together(body, belt))) == pytest.approx(18, rel=0.04)
    assert litres(cubes(together(belt, body))) == pytest.approx(18, rel=0.04)


def test_a_flat_sheet_has_no_inside() -> None:
    with pytest.raises(NoInside):
        cubes(box((0, 0, 0), (4, 2, 2), slice(0, 1)))


def test_heat_runs_evenly_between_two_held_ends() -> None:
    volume = cubes(box((0, 0, 0), (4, 1, 1)))
    x = volume.at[:, 0]
    held = (x < 0.5) | (x > 3.5)
    warmth, reached = volume.spread(held, (x[held] > 2)[:, None].astype(float))
    onto, found = volume.under_skin(reached)

    assert reached.all() and found.all()
    straight = np.clip((x - 0.5) / 3, 0, 1)
    assert abs(warmth[:, 0] - straight).max() < 0.03
    assert (onto @ warmth)[volume.skin.points[:, 0] > 3.9].min() == pytest.approx(1)
