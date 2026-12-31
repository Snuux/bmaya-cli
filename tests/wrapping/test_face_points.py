"""The places of a face read from its shape, on built heads turned any way."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from bmaya_bridge.wrapping import engine, surface
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.face import (
    DOUBTED,
    LINES,
    ON_RIM,
    Face,
    _at_rim,
    lines_on_rims,
    openings_missing,
    paired,
    read_face,
    rows,
    with_corners_of,
)
from bmaya_bridge.wrapping.folds import Rim
from bmaya_bridge.wrapping.frame import Frame, Seen
from bmaya_bridge.wrapping.landmarks import Reading, _face_pairs, hints, kind_of, match
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.lids import rows_onto
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.points import CHECK_BELOW
from scipy.spatial.transform import Rotation

from wrapping.body import quads_to_mesh, surface_nets
from wrapping.heads_and_hands import FEATURES, MOUTH, head_sdf, other_head
from wrapping.stand_shapes import HEAD

LOW, HIGH = (np.array(corner) for corner in HEAD)
TURN = Rotation.from_euler("xyz", (50.0, -70.0, 130.0), degrees=True).as_matrix()
EYE = np.array([0.032, 0.022, 0.079])
EYE_RADIUS = 0.017
HEAD_LONG = 0.22
TIP, *_, LOBE, EAR, CHIN = (np.array(place) for place in FEATURES)
CORNER, LOWER, UPPER = (np.array(place) for place in MOUTH)
RIGHT = np.array([-1.0, 1.0, 1.0])
HOLE = EYE_RADIUS + 0.0015
NEAR = 0.04
"""Two cells of the built mesh, in head lengths: the rim of its slit is no sharper than that."""


def built(mouth: bool = True, shut: bool = False) -> Mesh:
    def shape(p: Points) -> Points:
        return head_sdf(p, mouth=mouth, shut=shut)

    points, quads = surface_nets(shape, 0.005, LOW, HIGH)
    return quads_to_mesh(points, quads)


def turned(mesh: Mesh) -> Mesh:
    return Mesh.of(mesh.points @ TURN.T, mesh.triangles)


def with_eye_holes(mesh: Mesh) -> Mesh:
    """The sockets of the built head cut out, the way a game head has its eyes."""
    mirrored = np.abs(mesh.points[:, :1]) * [1.0, 0.0, 0.0] + mesh.points * [0.0, 1.0, 1.0]
    socket = np.linalg.norm(mirrored - EYE, axis=1) < HOLE
    return Mesh.of(mesh.points, mesh.triangles[~socket[mesh.triangles].all(axis=1)])


def rim_of_hole(mesh: Mesh, flip: Points) -> dict[str, Points]:
    """The four places of the rim of a cut out socket: its open edges where they reach farthest."""
    sides = np.sort(np.concatenate([mesh.triangles[:, [k, (k + 1) % 3]] for k in range(3)]), axis=1)
    edges, counts = np.unique(sides, axis=0, return_counts=True)
    rim = mesh.points[np.unique(edges[counts == 1])]
    rim = rim[np.linalg.norm(rim - EYE * flip, axis=1) < 2.0 * HOLE]
    aside = rim[:, 0] * flip[0]
    return {
        "eye_inner": rim[np.argmin(aside)],
        "eye_outer": rim[np.argmax(aside)],
        "lid_top": rim[np.argmax(rim[:, 1] - np.abs(aside - EYE[0]))],
        "lid_bottom": rim[np.argmin(rim[:, 1] + np.abs(aside - EYE[0]))],
    }


def ball(middle: Points, radius: float, first: int) -> tuple[Points, Points]:
    """An octahedron blown up to a sphere, split twice."""
    points = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], float)
    faces = [[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]]
    triangles = np.array(faces)
    for _ in range(3):
        a, b, c = (points[triangles[:, k]] for k in range(3))
        count = len(points)
        middles = np.concatenate([a + b, b + c, c + a])
        points = np.concatenate([points, middles / np.linalg.norm(middles, axis=1)[:, None]])
        ab, bc, ca = (count + k * len(triangles) + np.arange(len(triangles)) for k in range(3))
        corners = triangles.T
        triangles = np.concatenate(
            [
                np.stack([corners[0], ab, ca], axis=1),
                np.stack([ab, corners[1], bc], axis=1),
                np.stack([ca, bc, corners[2]], axis=1),
                np.stack([ab, bc, ca], axis=1),
            ]
        )
    return middle + radius * points, triangles + first


@pytest.fixture(scope="module")
def head() -> Mesh:
    return turned(built())


@pytest.fixture(scope="module")
def face(head: Mesh) -> Face:
    return read_face(head)


@pytest.fixture(scope="module")
def holed() -> Mesh:
    return turned(with_eye_holes(built()))


def off(mesh: Mesh, face: Face, name: str, truth: Points) -> float:
    """How far a place is from where the built head has it, in head lengths."""
    return float(np.linalg.norm(mesh.points[face.places[name].vertex] - truth @ TURN.T)) / HEAD_LONG


def test_a_turned_head_shows_its_nose_chin_and_ears_on_their_sides(head: Mesh, face: Face) -> None:
    assert off(head, face, "nose_tip", TIP) < 0.03
    assert off(head, face, "chin", CHIN) < 0.05
    for side, flip in (("l", np.ones(3)), ("r", RIGHT)):
        assert off(head, face, f"ear_top_{side}", EAR * flip) < 0.05, side
        assert off(head, face, f"ear_lobe_{side}", LOBE * flip) < 0.05, side
    assert face.places["nose_tip"].sure >= CHECK_BELOW
    assert face.frame.unit == pytest.approx(HEAD_LONG, rel=0.1)
    assert face.frame.up @ (TURN @ [0.0, 1.0, 0.0]) > 0.95


def test_a_mouth_with_a_pocket_has_corners_lips_and_both_lines(head: Mesh, face: Face) -> None:
    assert off(head, face, "lip_top", UPPER) < NEAR
    assert off(head, face, "lip_bottom", LOWER) < NEAR
    assert off(head, face, "mouth_l", CORNER) < NEAR
    assert off(head, face, "mouth_r", CORNER * RIGHT) < NEAR

    assert {"lip_upper", "lip_lower"} <= set(face.rims)
    rim = (face.rims["lip_upper"] @ TURN - UPPER)[:, 1]
    assert np.abs(rim).max() < 0.03 * HEAD_LONG


def test_a_place_on_a_rim_is_not_past_it_in_the_pocket() -> None:
    """The edge under the rim goes from the skin of the lip into the mouth, and its end inside
    lies nearer."""
    points = np.array([[0.0, 0.0, 1.0], [0.0, 0.1, 0.0], [1.0, 0.0, 1.0]])
    frame = Frame(np.zeros(3), np.eye(3)[0], np.eye(3)[1], np.eye(3)[2], 1.0)
    mesh = Mesh.of(points, [[0, 1, 2]])
    dives = Rim(np.array([0.0, 0.07, 0.3]), np.array([0, 1]))
    assert _at_rim(mesh, frame, dives, 1.0).vertex == 0
    along = Rim(np.array([0.9, 0.0, 1.0]), np.array([0, 2]))
    assert _at_rim(mesh, frame, along, 1.0).vertex == 2


def test_sockets_without_an_opening_and_a_shut_mouth_are_not_named(face: Face) -> None:
    shut = read_face(turned(built(mouth=False)))

    assert not [name for name in face.places if "eye" in name or "lid" in name]
    assert not [name for name in shut.places if "mouth" in name or "lip" in name]
    assert not shut.rims
    assert "nose_tip" in shut.places
    assert openings_missing(face) == ["eye_l", "eye_r"]
    assert openings_missing(shut) == ["eye_l", "eye_r", "mouth"]


def test_eyes_shut_and_smoothed_over_are_not_named_and_the_base_knows_it(holed: Mesh) -> None:
    smooth = turned(built(shut=True))

    led = hints(holed, smooth)

    assert not [name for name in read_face(smooth).places if "eye" in name or "lid" in name]
    assert not [name for name in led.names if "eye" in name or "lid" in name]
    unseen = holed.points[led.unseen] @ TURN
    eyes = np.abs(unseen) * [1.0, 0.0, 0.0] + unseen * [0.0, 1.0, 1.0]
    assert len(led.unseen) == 8
    assert (np.linalg.norm(eyes - EYE, axis=1) < 2.0 * HOLE).all()
    assert not len(hints(holed, holed).unseen)


def test_eyes_that_are_holes_have_corners_lids_and_lines(holed: Mesh) -> None:
    face = read_face(holed)

    for side, flip in (("l", np.ones(3)), ("r", RIGHT)):
        for name, place in rim_of_hole(with_eye_holes(built()), flip).items():
            assert off(holed, face, f"{name}_{side}", place) < 0.03, (name, side)
        upper = face.rims[f"lid_upper_{side}"] @ TURN
        assert (upper[:, 1] > EYE[1] - 0.003).all(), side
    assert face.places["eye_inner_l"].sure >= CHECK_BELOW


def with_balls(skin: Mesh, balls: list[tuple[Points, float]]) -> Mesh:
    points, triangles = [skin.points], [skin.triangles]
    for middle, radius in balls:
        more, faces = ball(middle, radius, sum(len(each) for each in points))
        points.append(more)
        triangles.append(faces)
    return Mesh.of(np.concatenate(points), np.concatenate(triangles))


def test_an_eyeball_behind_the_lids_marks_the_same_rims_and_a_brow_none(holed: Mesh) -> None:
    eyeball, brow = EYE - [0.0, 0.0, 0.026], EYE + [0.0, 0.022, 0.012]
    balls = [
        ((middle * flip) @ TURN.T, radius)
        for flip in (np.ones(3), RIGHT)
        for middle, radius in ((eyeball, 0.02), (brow, 0.008))
    ]
    whole = with_balls(holed, balls)

    face = read_face(whole)

    rim = rim_of_hole(with_eye_holes(built()), RIGHT)
    assert off(whole, face, "lid_top_r", rim["lid_top"]) < 0.03
    assert off(whole, face, "lid_bottom_r", rim["lid_bottom"]) < 0.03
    assert off(whole, face, "eye_outer_r", rim["eye_outer"]) < NEAR
    assert face.places["lid_top_r"].vertex < len(holed.points)


def test_eyes_are_read_by_eyeballs_too_small_to_be_laid_onto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The eyeballs were dropped with the specks before the face was read."""
    monkeypatch.setattr(surface, "SPECK", 0.1)
    head = built()
    behind = EYE - [0.0, 0.0, 0.026]
    target = with_balls(head, [(behind, 0.02), (behind * RIGHT, 0.02)])
    base = with_eye_holes(head)
    net = Net.of(base.points, np.full(len(base.triangles), 3), base.triangles.ravel())

    found = engine.run(net, target, transform=Similarity.identity()).extra["found"]

    assert {"eye_inner_l", "eye_outer_l", "lid_top_r", "lid_bottom_r"} <= set(found)


def test_a_target_is_read_where_the_base_stands_and_paired_by_name(head: Mesh) -> None:
    fine, quads = surface_nets(head_sdf, 0.004, LOW, HIGH)
    target = Mesh.of(other_head(fine) @ TURN.T, quads_to_mesh(fine, quads).triangles)

    found = match(Reading(head), Reading(target), "face")

    for name, truth in (("nose_tip", TIP), ("chin", CHIN), ("mouth_l", CORNER)):
        pair = found.pairs[name]
        assert np.linalg.norm(pair.target - other_head(truth[None])[0] @ TURN.T) < 0.012, name
    assert set(LINES["lip_upper"]) <= set(found.pairs)
    assert "lid_top_l" not in found.pairs
    assert kind_of("lid_top_l") == "face"


def flat_face(rim: Points, place: Points) -> Face:
    frame = Frame(np.zeros(3), np.eye(3)[0], np.eye(3)[1], np.eye(3)[2], 1.0)
    places = {name: Seen(place, 0, 1.0) for name in LINES["lid_upper_l"]}
    return Face(frame, places, {"lid_upper_l": rim}, {"eye_l": "open"})


def test_a_place_on_a_rim_goes_as_far_along_the_other_rim_as_its_vertex_lies() -> None:
    here = flat_face(np.array([[0.1, 0.2, 0.0], [0.2, 0.2, 0.0]]), np.array([0.15, 0.2, 0.0]))
    there = flat_face(np.array([[0.1, 0.2, 0.0], [0.16, 0.26, 0.0], [0.22, 0.2, 0.0]]), np.zeros(3))
    vertex = np.array([[0.125, 0.2, 0.0]])

    _, at, sure = paired(here, there, vertex)["lid_top_l"]

    assert at == pytest.approx([0.13, 0.23, 0.0])
    assert sure == 1.0


def test_a_pair_whose_ends_lie_at_different_spots_of_their_faces_is_left_to_check() -> None:
    here = flat_face(np.array([[0.1, 0.2, 0.0], [0.2, 0.2, 0.0]]), np.array([0.15, 0.2, 0.0]))
    there = flat_face(np.array([[0.1, 0.4, 0.0], [0.2, 0.4, 0.0]]), np.zeros(3))

    _, _, sure = paired(here, there, np.array([[0.15, 0.2, 0.0]]))["lid_top_l"]

    assert sure == DOUBTED < CHECK_BELOW


def test_the_corner_of_the_same_eye_is_told_by_the_skin_around_it(holed: Mesh) -> None:
    read = Reading(holed)
    face = read.seen_face
    corner = face.places["eye_outer_l"]
    inside = corner.point - 0.02 * face.frame.unit * face.frame.left
    wrong = replace(face, places=face.places | {"eye_outer_l": replace(corner, point=inside)})

    pair = _face_pairs(read, read, wrong)["eye_outer_l"]

    assert np.linalg.norm(pair.target - holed.points[pair.base]) < 0.003 * face.frame.unit


def test_a_nose_alone_is_no_face(head: Mesh, face: Face) -> None:
    nose = replace(face, places={"nose_tip": face.places["nose_tip"]})

    pairs = _face_pairs(Reading(head), Reading(head), nose)

    assert list(pairs) == ["nose_tip"]
    assert pairs["nose_tip"].sure < CHECK_BELOW


def test_a_line_is_offered_where_a_row_of_edges_runs_along_the_rim(holed: Mesh) -> None:
    face = read_face(holed)
    net = Net.of(holed.points, np.full(len(holed.triangles), 3), holed.triangles.ravel())

    offered = lines_on_rims(face, net)

    assert {"lid_upper_l", "lid_lower_l", "lid_upper_r", "lid_lower_r"} <= set(offered)
    far = {name: rim + 0.02 * face.frame.up for name, rim in face.rims.items()}
    assert not lines_on_rims(Face(face.frame, face.places, far, face.read), net)


def test_a_row_of_edges_runs_along_each_lid_from_corner_to_corner(holed: Mesh) -> None:
    face = read_face(holed)

    found = rows(face, holed)

    assert set(found) == set(LINES)
    for name, row in found.items():
        assert [row[0], row[-1]] == [face.places[LINES[name][k]].vertex for k in (0, 2)]
        away = np.linalg.norm(holed.points[row][:, None] - face.rims[name][None], axis=2).min(
            axis=1
        )
        assert away.max() < ON_RIM * face.frame.unit, name
    far = {name: rim + 0.02 * face.frame.up for name, rim in face.rims.items()}
    assert not rows(Face(face.frame, face.places, far, face.read), holed)


def test_a_corner_read_too_far_in_moves_out_to_where_the_lids_of_the_net_meet() -> None:
    columns, levels = 14, np.array([0.012, 0.0, -0.015, -0.027])
    x, y = np.meshgrid(0.012 * np.arange(columns), levels)
    points = np.stack([x.ravel(), y.ravel(), np.zeros(x.size)], axis=1)
    quads = [
        [row * columns + at + step for step in (0, columns, columns + 1, 1)]
        for row in range(3)
        for at in range(columns - 1)
        if row != 1 or not 1 <= at < 11
    ]
    mesh = quads_to_mesh(points, np.array(quads))
    start, meet, misread = columns + 1, columns + 11, 2 * columns + 9
    face = flat_face(points[columns + 1 : columns + 12], points[columns + 6])
    ends = {"eye_inner_l": start, "eye_outer_l": misread}
    places = face.places | {name: Seen(points[at], at, 1.0) for name, at in ends.items()}
    wrong = Face(face.frame, places, face.rims, face.read)

    fixed = with_corners_of(wrong, mesh)

    assert not rows(wrong, mesh)
    assert [fixed.places[name].vertex for name in ends] == [start, meet]
    assert len(rows(fixed, mesh)) == 1


def test_lids_are_led_onto_an_eye_in_the_same_state_with_both_corners_sure(holed: Mesh) -> None:
    face = read_face(holed)
    landings = {name: seen.point for name, seen in face.places.items()}
    shut = Face(face.frame, face.places, face.rims, face.read | {"eye_l": "shut"})
    unsure = {name: at for name, at in landings.items() if name != "eye_outer_r"}

    assert set(rows_onto(face, face, holed, landings)) == set(LINES)
    assert not [name for name in rows_onto(face, shut, holed, landings) if name.endswith("_l")]
    assert not [name for name in rows_onto(face, face, holed, unsure) if name.endswith("_r")]
    for name, row in rows_onto(face, face, holed, landings).items():
        first = landings[LINES[name][0]]
        assert np.linalg.norm(row.onto[0] - first) < np.linalg.norm(row.onto[-1] - first), name


def test_a_face_leads_a_wrap_without_points_by_its_sure_places_and_its_lids(holed: Mesh) -> None:
    led = hints(holed, holed)

    assert led.marks is not None and led.rims is not None
    assert {"nose_tip", "eye_inner_l", "lid_upper_l", "lid_lower_r"} <= set(led.names)
    assert len(led.rims.rows) == len(LINES)


def test_the_bag_of_a_mouth_stays_inside_a_head_whose_mouth_is_shut() -> None:
    points, quads = surface_nets(head_sdf, 0.008, LOW, HIGH)
    net = Net.of(points, np.full(len(quads), 4), np.asarray(quads).ravel())
    fine, sides = surface_nets(lambda p: head_sdf(p, mouth=False), 0.006, LOW, HIGH)
    shut = surface.Surface(quads_to_mesh(fine * [1.0, 1.05, 1.0], sides))
    bag = head_sdf(points, mouth=False) < -0.0015
    led = hints(net.mesh, shut.mesh)

    def sticks_out(pocket: float) -> float:
        laid = lay(net, shut, hints=led.marks, rims=led.rims, unseen=led.unseen, pocket=pocket)
        near = shut.closest(laid.points[bag])
        out = np.einsum("ij,ij->i", laid.points[bag] - near.points, shut.normals[near.triangles])
        return float(out.max()) / HEAD_LONG

    assert led.pocket > 0.1
    assert sticks_out(led.pocket) < 0.002
    assert sticks_out(0.0) > 0.015
