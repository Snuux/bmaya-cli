"""Picking points through views, mirroring them, and proposing where they land."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.mesh import Mesh
from bmaya_bridge.wrapping.points import (
    VIEWS,
    crop,
    facing_view,
    mirror_spot,
    mirrored_name,
    overview,
    parse_spec,
    propose,
    ray_cast,
    resolve,
)
from bmaya_bridge.wrapping.surface import Surface, prepare_target

from wrapping.body import Case


def cube() -> Mesh:
    p = np.array(list(np.ndindex(2, 2, 2)), dtype=np.float64) - 0.5
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    return Mesh.of(p, np.array(tris))


def test_specs_parse_and_refuse() -> None:
    assert parse_spec("front:0.5,0.25").uv == (0.5, 0.25)
    assert parse_spec("crop:0.1,0.9").kind == "crop"
    assert parse_spec("vtx:12").vertex == 12
    assert parse_spec("1,-2.5,3").point == (1.0, -2.5, 3.0)
    for bad in ("side:0.5,0.5", "front:0.5", "chin", "vtx:-1"):
        with pytest.raises(ValueError):
            parse_spec(bad)


def test_views_are_right_handed_cameras() -> None:
    for right, up, look in VIEWS.values():
        assert np.allclose(np.cross(right, up), -np.asarray(look))


def test_ray_hits_the_near_face_first() -> None:
    mesh = cube()
    found = ray_cast(mesh, np.array([0.1, 0.2, 5.0]), np.array([0.0, 0.0, -1.0]))
    assert found is not None
    spot, distance = found
    assert distance == pytest.approx(4.5)
    assert np.allclose(spot.on(mesh), [0.1, 0.2, 0.5])
    assert ray_cast(mesh, np.array([3.0, 0.0, 5.0]), np.array([0.0, 0.0, -1.0])) is None


def test_overview_grid_maps_corners_and_back(case: Case) -> None:
    points = case.base.points
    for view in ("front", "right", "back", "top"):
        frame = overview(points, view)
        for u, v in ((0.0, 0.0), (0.3, 0.7), (1.0, 1.0)):
            assert frame.uv(frame.at(u, v)) == pytest.approx((u, v))
    front = overview(points, "front")
    top_left = front.at(0, 0)
    assert top_left[0] == pytest.approx(points[:, 0].min())
    assert top_left[1] == pytest.approx(points[:, 1].max())


def test_view_pick_lands_where_the_sheet_says(case: Case) -> None:
    base = case.base
    frame = overview(base.points, "front")
    nose = np.array([0.0, 1.69, 0.12])
    u, v = frame.uv(nose)
    spot = resolve(parse_spec(f"front:{u:.4f},{v:.4f}"), base, None, 0.1)
    hit = spot.on(base)
    assert abs(hit[0] - nose[0]) < 0.005 and abs(hit[1] - nose[1]) < 0.005
    assert hit[2] > 0.05  # the face, not the back of the head

    here = crop(hit, "front", 0.15)
    moved = resolve(parse_spec("crop:0.5,0.5"), base, here, 0.15)
    assert np.linalg.norm(moved.on(base) - hit) < 1e-6
    with pytest.raises(ValueError, match="misses"):
        resolve(parse_spec("front:0.02,0.02"), base, None, 0.1)


def test_a_ray_just_beside_a_finger_moves_onto_it(case: Case) -> None:
    base = case.base
    frame = overview(base.points, "front")
    tip = base.points[np.argmax(base.points[:, 0])]
    u, v = frame.uv(tip)
    notes: list[str] = []
    spot = resolve(parse_spec(f"front:{u + 0.01:.4f},{v:.4f}"), base, None, 0.1, notes)
    assert np.linalg.norm(spot.on(base) - tip) < 0.03
    assert len(notes) == 1 and "missed" in notes[0]


def test_mirror_names_and_spots(case: Case) -> None:
    assert mirrored_name("eye_l") == "eye_r"
    assert mirrored_name("hand_R") == "hand_L"
    assert mirrored_name("left_knee") == "right_knee"
    assert mirrored_name("chin") is None
    base = case.base
    spot = resolve(parse_spec("vtx:100"), base, None, 0.1)
    twin = mirror_spot(base, spot).on(base)
    here = spot.on(base)
    assert np.allclose(twin * [-1, 1, 1], here, atol=0.01)


def test_facing_view_follows_the_normal() -> None:
    assert facing_view(np.array([0.0, 0.0, 1.0])) == "front"
    assert facing_view(np.array([1.0, 0.1, 0.0])) == "right"
    assert facing_view(np.array([0.0, -1.0, 0.0])) == "bottom"


def test_proposals_trust_a_good_wrap_and_doubt_a_torn_one(case: Case) -> None:
    surface = Surface(prepare_target(case.target))
    base = case.base
    spots = [resolve(parse_spec(f"vtx:{i}"), base, None, 0.1) for i in (50, 900, 4000)]
    at, good = propose(base, case.answer, surface, spots)
    assert np.all(good > 0.8)
    truth = np.array([s.on(Mesh(case.answer, base.triangles)) for s in spots])
    assert np.linalg.norm(at - truth, axis=1).max() < 0.01

    torn = case.answer.copy()
    rng = np.random.default_rng(1)
    torn += rng.normal(scale=0.03, size=torn.shape)
    _, bad = propose(base, torn, surface, spots)
    assert np.all(bad < 0.6)
