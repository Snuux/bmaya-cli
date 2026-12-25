"""A part of a model finds its place on its target; whole figures stand as they always did."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from bmaya_bridge.wrapping import engine
from bmaya_bridge.wrapping.align import Fit, Similarity, fit, umeyama
from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.mesh import Mesh, face_areas, vertex_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.pairvotes import Pairs, guesses, thinned
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.surface import Surface, prepare_target
from scipy.spatial.transform import Rotation

from wrapping.body import ROUGH, make_case
from wrapping.figure import LEFT, RIGHT, TWIN, head, two_heads, whole_figure

AWAY = Similarity(
    1.7, Rotation.from_rotvec((0.4, -1.1, 0.3)).as_matrix(), np.array([3.0, 1.0, -2.0])
)
"""A target is sent here before it is placed: bigger, turned and far off."""


def off(found: Fit, away: Similarity, right: Similarity) -> tuple[float, float, float]:
    """How far a target sent `away` came back from where `right` puts it: degrees, share of
    size, diagonals of the head."""
    error = found.transform.after(away).after(right.inverse())
    middle = head().points.mean(axis=0)
    turn = float(np.degrees(Rotation.from_matrix(error.rotation).magnitude()))
    place = float(np.linalg.norm(error.apply(middle[None])[0] - middle) / head().diagonal)
    return turn, abs(error.scale - 1.0), place


def sent(mesh: Mesh) -> Mesh:
    return mesh.moved(AWAY.apply(mesh.points))


def test_a_pair_without_weight_does_not_count() -> None:
    rng = np.random.default_rng(0)
    source = rng.normal(size=(30, 3))
    turn = Rotation.from_rotvec((0.3, 0.2, -0.5)).as_matrix()
    target = 1.3 * source @ turn.T + [1.0, 2.0, 3.0]
    target[:5] += rng.normal(size=(5, 3))
    weights = np.ones(30)
    weights[:5] = 0.0

    found = umeyama(source, target, weights=weights)

    assert abs(found.scale - 1.3) < 1e-9
    assert np.allclose(found.rotation, turn)
    assert not np.allclose(umeyama(source, target).rotation, turn, atol=1e-3)


def test_thinning_leaves_one_point_a_cell_and_side() -> None:
    rng = np.random.default_rng(0)
    flat = np.column_stack([rng.random((4000, 2)), np.zeros(4000)])
    up = np.tile([0.0, 0.0, 1.0], (4000, 1))

    one_side = thinned(flat, up, 0.1)
    both_sides = thinned(np.concatenate([flat, flat]), np.concatenate([up, -up]), 0.1)

    assert 100 <= len(one_side.points) <= 121
    assert len(both_sides.points) == 2 * len(one_side.points)


def test_votes_find_a_turned_and_grown_copy() -> None:
    base = head()
    spacing = float(np.sqrt(face_areas(base).sum() / 256))
    own = thinned(base.points, vertex_normals(base), spacing)
    copy = base.moved(AWAY.apply(base.points))
    level = thinned(copy.points, vertex_normals(copy), AWAY.scale * spacing)

    best = max(guesses(Pairs(own), level, seed=0), key=lambda guess: guess.votes)

    turn = Rotation.from_matrix(best.rotation @ AWAY.rotation.T).magnitude()
    assert np.degrees(turn) < 15
    assert abs(best.scale / AWAY.scale - 1.0) < 0.2


def test_a_head_finds_its_place_on_a_whole_figure() -> None:
    """Not the belly, a hand or a foot, and the figure's height does not size it."""
    found = engine.place(head(), sent(whole_figure())).fit

    turn, size, place = off(found, AWAY, Similarity.identity())
    assert found.how == "part"
    assert turn < 5 and size < 0.05 and place < 0.03
    assert not found.others
    assert found.clear is not None and found.clear > 1.5


def test_two_whole_figures_stand_as_they_did() -> None:
    case = make_case(**ROUGH)
    target = sent(case.target)

    found = engine.place(case.base, target).fit

    before = fit(case.base, prepare_target(target))
    assert found.how == "standing"
    assert found.transform.scale == before.transform.scale
    assert np.array_equal(found.transform.rotation, before.transform.rotation)
    assert np.array_equal(found.transform.offset, before.transform.offset)
    assert found.ambiguous_facing == before.ambiguous_facing


def test_two_places_alike_are_named_and_a_mark_or_onto_picks_one() -> None:
    base, target = head(), sent(two_heads())
    right = TWIN.inverse().after(Similarity(1.0, np.eye(3), -RIGHT))

    doubt = engine.place(base, target).fit

    centres = np.array([AWAY.inverse().apply(other.centre[None])[0] for other in doubt.others])
    middle = base.points.mean(axis=0)
    assert len(doubt.others) == 2
    for at in (middle + LEFT, TWIN.apply(middle[None])[0] + RIGHT):
        assert np.linalg.norm(centres - at, axis=1).min() < 0.03 * base.diagonal

    nose = int(base.points[:, 2].argmax())
    landing = AWAY.apply(right.inverse().apply(base.points[[nose]]))
    marked = engine.place(
        base, target, marks=Marks.at_vertices([nose], landing), target_marks=landing
    )
    assert off(marked.fit, AWAY, right)[2] < 0.03
    assert not marked.fit.others

    there = AWAY.inverse().apply(target.points)[:, 0] > 0.0
    named = engine.place(base, target, onto=there, flip=True).fit
    assert not named.others
    assert off(replace(named, transform=named.flipped), AWAY, right)[2] < 0.03
    turn, _, place = off(named, AWAY, right)
    assert turn > 90 and place < 0.15, "--flip is the same place, facing the other way"


def test_a_part_does_not_have_to_cover_the_rest_of_its_target() -> None:
    base = head()
    net = Net.of(base.points, np.full(len(base.triangles), 3), base.triangles.ravel())

    found = measure(net, base.points + LEFT, Surface(two_heads()))

    assert found.metrics["uncovered"] < 5.0, "the other head counts as left bare"
