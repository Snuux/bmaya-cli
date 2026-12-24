import math
from collections.abc import Callable

import pytest
from bmaya_bridge import seams
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.topology import Edge, Vec, edge_key
from bmaya_bridge.uvcheck import signed_area

CUBE_POINTS = [(float(x), float(y), float(z)) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
CUBE = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]]


def grid(
    around: int, along: int, closed: bool, place: Callable[[int, int], Vec]
) -> tuple[list[Vec], list[list[int]]]:
    """Quads on a tube of `around` columns; `closed` joins its two ends into a ring."""
    rows = along if closed else along + 1
    points = [place(row, column) for row in range(rows) for column in range(around)]
    faces = []
    for row in range(along):
        for column in range(around):
            up = (row + 1) % rows
            on = (column + 1) % around
            faces.append(
                [row * around + column, row * around + on, up * around + on, up * around + column]
            )
    return points, faces


def tube(around: int = 8, along: int = 4) -> tuple[list[Vec], list[list[int]]]:
    def place(row: int, column: int) -> Vec:
        angle = math.tau * column / around
        return math.cos(angle), float(row), math.sin(angle)

    return grid(around, along, False, place)


def torus(around: int = 6, along: int = 12) -> tuple[list[Vec], list[list[int]]]:
    def place(row: int, column: int) -> Vec:
        turn, angle = math.tau * row / along, math.tau * column / around
        reach = 3.0 + math.cos(angle)
        return reach * math.cos(turn), math.sin(angle), reach * math.sin(turn)

    return grid(around, along, True, place)


def pieces_after(
    points: list[Vec], faces: list[list[int]], cuts: set[Edge]
) -> tuple[set[Edge], seams.Pieces]:
    added = seams.disc_cuts(points, faces, cuts)
    pieces = seams.split(faces, seams.edge_sides(faces), cuts | added)
    for members in pieces.islands:
        sheet = seams.sheet_of([pieces.corners[face] for face in members])
        assert len(sheet.borders) == 1 and sheet.handles == 0, "a piece is not a disc"
    return added, pieces


def test_every_edge_cut_gives_one_island_per_face() -> None:
    added, pieces = pieces_after(CUBE_POINTS, CUBE, set(seams.edge_sides(CUBE)))
    assert not added and len(pieces.islands) == 6 and len(pieces.vertices) == 24


def test_a_tube_is_opened_along_its_shortest_line() -> None:
    points, faces = tube()
    added, pieces = pieces_after(points, faces, set())
    assert len(pieces.islands) == 1 and len(added) == 4
    assert all(abs(two - one) == 8 for one, two in added), added


def test_a_closed_piece_is_opened_between_far_ends() -> None:
    added, pieces = pieces_after(CUBE_POINTS, CUBE, set())
    assert len(pieces.islands) == 1 and len(added) == 3, added


def test_a_piece_with_all_points_joined_still_opens() -> None:
    points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    faces = [[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]]
    added, _ = pieces_after(points, faces, set())
    assert len(added) == 2


@pytest.mark.parametrize("cut", [(0, 1), (0, 2), (1, 2)])
def test_a_lone_cut_that_parts_the_piece_later_is_followed(cut: Edge) -> None:
    points = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    added, pieces = pieces_after(points, [[0, 1, 2], [0, 2, 1]], {cut})
    assert added and len(pieces.islands) <= 2


def test_a_ring_is_cut_across_and_along_its_inside() -> None:
    points, faces = torus()
    added, pieces = pieces_after(points, faces, set())
    assert len(pieces.islands) == 1 and len(added) == 6 + 12
    inside = {column for column in range(6) if points[column][0] == min(p[0] for p in points[:6])}
    along = [edge for edge in added if edge[0] // 6 != edge[1] // 6]
    assert len(along) == 12 and {vertex % 6 for edge in along for vertex in edge} == inside


def test_a_handle_on_an_open_piece_is_cut_too() -> None:
    points, faces = torus()
    added, pieces = pieces_after(points, faces[1:], set())
    assert len(pieces.islands) == 1 and 6 <= len(added) <= 6 + 12


def test_given_cuts_are_kept_and_not_counted_again() -> None:
    points, faces = tube()
    line = {edge_key(row * 8, row * 8 + 8) for row in range(4)}
    added, pieces = pieces_after(points, faces, line)
    assert not added and len(pieces.islands) == 1


def test_faces_wound_against_each_other_come_apart() -> None:
    points = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
    added, pieces = pieces_after(points, [[0, 1, 2], [0, 2, 3]], set())
    assert not added and len(pieces.islands) == 1
    added, pieces = pieces_after(points, [[0, 1, 2], [0, 3, 2]], set())
    assert added == {(0, 2)} and len(pieces.islands) == 2


def test_three_faces_on_an_edge_and_faces_meeting_in_a_point_come_apart() -> None:
    fan = [(0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)]
    added, pieces = pieces_after(fan, [[0, 1, 2], [0, 1, 3], [0, 1, 4]], set())
    assert added == {(0, 1)} and len(pieces.islands) == 3
    _, pieces = pieces_after(fan, [[0, 1, 2], [0, 3, 4]], set())
    assert len(pieces.islands) == 2 and len(pieces.vertices) == 6


def test_cut_edges_reads_a_layout_back() -> None:
    points, faces = tube()
    added, pieces = pieces_after(points, faces, set())
    assert seams.cut_edges(faces, seams.edge_sides(faces), pieces.corners) == added


def test_a_flat_island_keeps_its_size_and_faces_up() -> None:
    points = [(0.0, 5.0, 0.0), (0.0, 5.0, 2.0), (3.0, 5.0, 2.0), (3.0, 5.0, 0.0)]
    places = seams.flat_places(points, [[0, 1, 2], [0, 2, 3]])
    assert places is not None
    assert abs(signed_area([places[index] for index in range(4)]) - 6.0) < 1e-9
    assert abs(math.dist(places[0], places[2]) - math.dist(points[0], points[2])) < 1e-9
    points[3] = (3.0, 5.5, 0.0)
    assert seams.flat_places(points, [[0, 1, 2], [0, 2, 3]]) is None


def test_a_mirrored_island_is_turned_and_sized() -> None:
    points = [(0.0, 0.0, 0.0), (4.0, 0.0, 0.0), (4.0, 3.0, 1.0), (0.0, 3.0, 1.0)]
    area = 4.0 * math.sqrt(10.0)
    small = {0: (0.0, 0.0), 1: (0.4, 0.0), 2: (0.4, 0.3), 3: (0.0, 0.3)}
    mirrored = {uv: (-u, v) for uv, (u, v) in small.items()}
    for places in (small, mirrored):
        sized = seams.sized_places(points, [[0, 1, 2, 3]], places)
        assert abs(signed_area([sized[uv] for uv in range(4)]) - area) < 1e-9


def test_an_island_is_halved_across_its_length() -> None:
    points, faces = tube(around=4, along=8)
    added, pieces = pieces_after(points, faces, set())
    places = [points[vertex] for vertex in pieces.vertices]
    halves = {
        edge_key(pieces.vertices[one], pieces.vertices[two])
        for one, two in seams.halving_cuts(places, pieces.corners)
    }
    parts = seams.split(faces, seams.edge_sides(faces), added | halves).islands
    assert sorted(map(len, parts)) == [16, 16]
    assert seams.halving_cuts(points, faces[:1]) == []


ENDS = sorted(seams.edge_sides(CUBE))


def test_seams_are_picked_by_number_and_by_vertex_pair() -> None:
    assert seams.pick_edges("e:0,2-4", ENDS) == {ENDS[at] for at in (0, 2, 3, 4)}
    assert seams.pick_edges("e:2:4", ENDS) == set(ENDS[2:5])
    assert seams.pick_edges([1, list(reversed(ENDS[5]))], ENDS) == {ENDS[1], ENDS[5]}


@pytest.mark.parametrize(
    ("spec", "names"),
    [
        ("e:3,40-41", "40, 41"),
        ("e:20-90", "20, 21, 22, 23, 24 and 66 more"),
        ([[0, 7], [0, 1]], "[0, 7]"),
        ([12, -1], "12, -1"),
        ("e:5-2", "runs backwards"),
        ("e:", "Bad seams 'e:'"),
        ("vtx:1", "Bad seams 'vtx:1'"),
        ([[1, 2, 3]], "Bad seam [1, 2, 3]"),
        ([True], "Bad seam True"),
        (["3"], "Bad seam 3"),
        ([], "empty"),
    ],
)
def test_bad_seams_are_named(spec: str | list[object], names: str) -> None:
    with pytest.raises(BridgeError) as failure:
        seams.pick_edges(spec, ENDS)
    assert names in failure.value.message and failure.value.hint
