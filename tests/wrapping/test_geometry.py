from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.align import Similarity, axis_rotations, umeyama
from bmaya_bridge.wrapping.mesh import (
    Mesh,
    edges,
    face_normals,
    mirror_twins,
    triangulate_polygons,
    weld,
)
from bmaya_bridge.wrapping.points import mirror_spot, parse_spec, resolve
from bmaya_bridge.wrapping.surface import closest_on_triangles, prepare_target, without_specks
from numpy.typing import NDArray
from scipy.spatial.transform import Rotation


def cube() -> Mesh:
    points = np.array(list(np.ndindex(2, 2, 2)), dtype=float)
    quads = [
        [0, 1, 3, 2],
        [4, 6, 7, 5],
        [0, 4, 5, 1],
        [2, 3, 7, 6],
        [0, 2, 6, 4],
        [1, 5, 7, 3],
    ]
    return Mesh.of(points, triangulate_polygons([4] * 6, [i for q in quads for i in q]))


def sphere(meridians: int = 24, rings: int = 12) -> Mesh:
    """A latitude-longitude unit sphere; symmetric about the plane X = 0 for even `meridians`."""
    theta = np.pi * np.arange(1, rings) / rings
    phi = 2 * np.pi * np.arange(meridians) / meridians
    ring = np.stack(
        [
            np.outer(np.sin(theta), np.cos(phi)),
            np.outer(np.cos(theta), np.ones(meridians)),
            np.outer(np.sin(theta), np.sin(phi)),
        ],
        axis=-1,
    ).reshape(-1, 3)
    points = np.concatenate([[[0, 1, 0], [0, -1, 0]], ring])

    def at(r: int, j: int) -> int:
        return 2 + (r - 1) * meridians + j % meridians

    tris = []
    for j in range(meridians):
        tris.append([0, at(1, j + 1), at(1, j)])
        tris.append([1, at(rings - 1, j), at(rings - 1, j + 1)])
        for r in range(1, rings - 1):
            tris.append([at(r, j), at(r, j + 1), at(r + 1, j)])
            tris.append([at(r, j + 1), at(r + 1, j + 1), at(r + 1, j)])
    return Mesh.of(points, tris)


def test_mirror_twins_pair_a_symmetric_mesh() -> None:
    mesh = sphere()
    twin, found = mirror_twins(mesh)
    assert found.all()
    assert np.array_equal(twin[twin], np.arange(len(twin)))
    assert np.allclose(mesh.points[twin] * [-1, 1, 1], mesh.points)
    on_plane = np.abs(mesh.points[:, 0]) < 1e-9
    assert on_plane.sum() > 2
    assert np.array_equal(twin[on_plane], np.flatnonzero(on_plane))


def shut_lips() -> Mesh:
    """Two sheets, one above the other, that touch along y = 0 and are not joined there."""
    points, triangles = [], []
    for up in (1.0, -1.0):
        first = len(points)
        points += [[x, up * y, 0.0] for y in (0.0, 1.0) for x in (-2.0, -1.0, 0.0, 1.0, 2.0)]
        for k in range(4):
            a, b, c, d = (first + at for at in (k, k + 1, k + 6, k + 5))
            triangles += [[a, b, c], [a, c, d]] if up > 0 else [[a, c, b], [a, d, c]]
    order = [0, 11, 2, 3, 4, 5, 6, 7, 8, 9, 10, 1, 12, 13, 14, 15, 16, 17, 18, 19]
    return Mesh.of(np.array(points)[order], np.argsort(order)[np.array(triangles)])


def test_mirror_twins_stay_on_their_own_lip_where_two_lips_touch() -> None:
    mesh = shut_lips()
    upper = np.zeros(len(mesh.points), dtype=bool)
    upper[mesh.triangles[:8]] = True

    twin, found = mirror_twins(mesh)

    assert found.all()
    assert np.array_equal(upper, upper[twin])
    assert np.allclose(mesh.points[twin] * [-1, 1, 1], mesh.points)


def test_a_point_on_a_lower_lip_mirrors_onto_the_lower_lip() -> None:
    mesh = shut_lips()
    lower = np.unique(mesh.triangles[8:])
    for vertex in lower[mesh.points[lower, 1] == 0.0]:
        spot = resolve(parse_spec(f"vtx:{vertex}"), mesh, None, 0.1)

        twin = mirror_spot(mesh, spot)

        assert twin.corner(mesh) in lower
        assert np.allclose(twin.on(mesh) * [-1, 1, 1], mesh.points[vertex])


def shortest_edge(mesh: Mesh, vertex: int) -> float:
    e = edges(mesh)
    own = e[(e == vertex).any(axis=1)]
    return float(np.linalg.norm(mesh.points[own[:, 0]] - mesh.points[own[:, 1]], axis=1).min())


def test_mirror_twins_report_only_the_vertex_that_lost_its_twin() -> None:
    mesh = sphere()
    twin, _ = mirror_twins(mesh)
    moved = int(np.flatnonzero(mesh.points[:, 0] > 0.5)[0])
    points = mesh.points.copy()
    points[moved] += mesh.points[moved] * shortest_edge(mesh, moved)
    _, found = mirror_twins(mesh.moved(points))
    assert np.flatnonzero(~found).tolist() == sorted([moved, int(twin[moved])])


def test_mirror_twins_keep_a_vertex_nudged_by_a_tenth_of_its_shortest_edge() -> None:
    mesh = sphere()
    moved = int(np.flatnonzero(mesh.points[:, 0] > 0.5)[0])
    points = mesh.points.copy()
    points[moved] += 0.1 * shortest_edge(mesh, moved) * mesh.points[moved]
    twin, found = mirror_twins(mesh.moved(points))
    assert found.all()
    assert np.array_equal(twin[twin], np.arange(len(twin)))


def test_mirror_twins_tolerate_a_quarter_edge_and_no_more() -> None:
    mesh = sphere()
    twin, _ = mirror_twins(mesh)
    moved = int(np.flatnonzero(mesh.points[:, 0] > 0.5)[0])
    for share, lost in ((0.2, []), (0.4, sorted([moved, int(twin[moved])]))):
        points = mesh.points.copy()
        points[moved, 0] += share * shortest_edge(mesh, moved)
        _, found = mirror_twins(mesh.moved(points))
        assert np.flatnonzero(~found).tolist() == lost


def test_mirror_twins_pair_coincident_duplicates_one_to_one() -> None:
    mesh = sphere()
    twin, _ = mirror_twins(mesh)
    a = int(np.flatnonzero(mesh.points[:, 0] > 0.5)[0])
    b = int(twin[a])
    n = len(mesh.points)
    tris = mesh.triangles
    extra = []
    for k, vertex in enumerate((a, b)):
        first = tris[(tris == vertex).any(axis=1)][0].copy()
        first[first == vertex] = n + k
        extra.append(first)
    points = np.concatenate([mesh.points, mesh.points[[a, b]]])
    doubled = Mesh.of(points, np.concatenate([tris, extra]))
    twins, found = mirror_twins(doubled)
    assert found.all()
    assert np.array_equal(twins[twins], np.arange(len(twins)))


def test_mirror_twins_pair_an_open_seam_across_the_plane_not_each_side_with_itself() -> None:
    points = np.array(
        [[-0.01, 0, 0], [0.01, 0, 0], [-1, 0, 0], [1, 0, 0], [-0.01, 1, 0], [0.01, 1, 0]],
        dtype=np.float64,
    )
    mesh = Mesh.of(points, np.array([[0, 2, 4], [1, 5, 3]]))
    twin, found = mirror_twins(mesh)
    assert found.all()
    assert twin.tolist() == [1, 0, 3, 2, 5, 4]


def test_triangulate_keeps_vertex_order() -> None:
    tris = triangulate_polygons([3, 4, 5], [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11])
    assert tris.tolist() == [
        [0, 1, 2],
        [3, 4, 5],
        [3, 5, 6],
        [7, 8, 9],
        [7, 9, 10],
        [7, 10, 11],
    ]


def test_triangulate_rejects_bad_counts() -> None:
    with pytest.raises(ValueError, match="add up"):
        triangulate_polygons([4], [0, 1, 2])


def test_weld_merges_a_soup_back() -> None:
    mesh = cube()
    t = mesh.triangles
    soup = Mesh.of(mesh.points[t.ravel()], np.arange(3 * len(t)).reshape(-1, 3))
    welded, inverse = weld(soup, 1e-6)
    assert len(welded.points) == 8
    assert len(welded.triangles) == 12
    assert np.allclose(welded.points[inverse], soup.points)


def test_closest_on_triangles_matches_brute_force() -> None:
    rng = np.random.default_rng(0)
    a, ab, ac = rng.normal(size=(3, 500, 3))
    p = rng.normal(size=(500, 3)) * 2
    found, _ = closest_on_triangles(p, a, ab, ac)
    uv = np.array(
        [(u, v) for u in np.linspace(0, 1, 60) for v in np.linspace(0, 1, 60) if u + v <= 1]
    )
    dense = a[:, None] + uv[None, :, :1] * ab[:, None] + uv[None, :, 1:] * ac[:, None]
    brute = np.linalg.norm(dense - p[:, None], axis=2).min(axis=1)
    exact = np.linalg.norm(found - p, axis=1)
    assert np.all(exact <= brute + 1e-9)
    assert np.all(brute - exact < 0.05)


def test_prepare_target_turns_an_inside_out_part_outward() -> None:
    mesh = cube()
    inside_out = Mesh(mesh.points, mesh.triangles[:, ::-1].copy())
    ready = prepare_target(inside_out)
    p = ready.points
    t = ready.triangles
    volume = np.einsum("ij,ij->i", p[t[:, 0]], np.cross(p[t[:, 1]], p[t[:, 2]])).sum() / 6
    assert volume == pytest.approx(1.0)


def test_surfaces_that_only_touch_are_not_welded() -> None:
    """An eyeball that touched its lid at one vertex became one part with the face."""
    size = len(cube().points)
    beside = cube().moved(cube().points + np.ptp(cube().points, axis=0))
    touching = Mesh(
        np.concatenate([cube().points, beside.points]),
        np.concatenate([cube().triangles, beside.triangles + size]),
    )

    assert len(prepare_target(touching).points) == 2 * size


def test_specks_are_dropped_and_a_model_made_of_small_pieces_is_not() -> None:
    def pieces(count: int, size: float) -> list[Mesh]:
        return [cube().moved(size * cube().points + [3.0 + k, 0, 0]) for k in range(count)]

    def joined(parts: list[Mesh]) -> Mesh:
        first = np.cumsum([0, *(len(part.points) for part in parts)])
        triangles = [part.triangles + at for part, at in zip(parts, first)]  # noqa: B905
        return Mesh(np.concatenate([part.points for part in parts]), np.concatenate(triangles))

    locks = joined(pieces(300, 0.5))

    assert len(without_specks(joined([cube(), *pieces(5, 0.05)])).points) == len(cube().points)
    assert without_specks(locks) is locks


def test_umeyama_recovers_a_similarity() -> None:
    rng = np.random.default_rng(1)
    source = rng.normal(size=(50, 3))
    truth = Similarity(3.5, Rotation.random(random_state=2).as_matrix(), np.array([1.0, -2, 5]))
    found = umeyama(source, truth.apply(source))
    assert found.scale == pytest.approx(3.5)
    assert np.allclose(found.rotation, truth.rotation)
    assert np.allclose(found.apply(source), truth.apply(source))


def test_similarity_inverse_round_trips() -> None:
    s = Similarity(2.0, Rotation.random(random_state=4).as_matrix(), np.array([3.0, 0, 1]))
    p = np.random.default_rng(5).normal(size=(10, 3))
    assert np.allclose(s.inverse().apply(s.apply(p)), p)


def test_there_are_24_axis_rotations() -> None:
    rotations = axis_rotations()
    assert len({tuple(r.ravel()) for r in rotations}) == 24
    assert all(np.isclose(np.linalg.det(r), 1) for r in rotations)


@pytest.mark.parametrize("away", [0.0, 50.0, -50.0])
def test_an_open_part_is_not_turned_wherever_the_model_stands(away: float) -> None:
    """The volume seen from the scene's origin turned the ears of a real head inside out."""
    ball = sphere()
    middles = ball.points[ball.triangles].mean(axis=1)
    sheet = ball.triangles[middles[:, 0] > 0.6]
    cut_body = ball.triangles[middles[:, 1] < 0.9]

    def looks_out(triangles: NDArray[np.int64]) -> bool:
        ready = prepare_target(Mesh(ball.points + [away, 0, 0], triangles.copy()))
        out = ready.points[ready.triangles].mean(axis=1) - [away, 0, 0]
        return bool((face_normals(ready) * out).sum() > 0)

    assert looks_out(sheet)
    assert not looks_out(sheet[:, ::-1])
    assert looks_out(cut_body)
    assert looks_out(cut_body[:, ::-1])
