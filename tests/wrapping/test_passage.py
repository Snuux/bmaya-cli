"""A part wrapped while the rest stays: the skin between them."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.align import Similarity
from bmaya_bridge.wrapping.asked import Marks, Masks
from bmaya_bridge.wrapping.engine import Result, _off_their_place, run
from bmaya_bridge.wrapping.landmarks import Hints, feature_of
from bmaya_bridge.wrapping.lay import Laid
from bmaya_bridge.wrapping.mesh import Mesh, Points, mirror_twins, vertex_normals
from bmaya_bridge.wrapping.passage import kinks
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball

BASE = ball(24)
HIGH = BASE.points[:, 2] / BASE.points[:, 2].max()


def narrower(points: Points) -> Points:
    """The ball a tenth narrower, with a nose on top of it."""
    out = 0.9 * points
    out[:, 2] += 0.25 * np.exp(-((points[:, 0] ** 2 + points[:, 1] ** 2) / 0.02)) * (out[:, 2] > 0)
    return out


def wrapped(region: np.ndarray, feather: float | None = None) -> Result:
    fine = ball(49)
    target = Mesh(narrower(fine.points), fine.mesh.triangles)
    masks = Masks(keep=~region, feather=feather)
    return run(BASE, target, masks=masks, transform=Similarity.identity())


def ragged(high: float) -> np.ndarray:
    """The cap above this height, its border as uneven as a set picked by hand."""
    turn = np.arctan2(BASE.points[:, 1], BASE.points[:, 0])
    return np.asarray(high + 0.04 * np.sign(np.sin(23 * turn)) < HIGH)


def kinds(found: Result) -> set[str]:
    return {problem["kind"] for problem in found.quality.problems}


def turned_more(points: Points) -> float:
    """How many degrees more than on the base the skin turns at most along an edge."""
    first, second = BASE.sides.T

    def turn(at: Points) -> np.ndarray:
        normals = vertex_normals(BASE.mesh.moved(at))
        return np.degrees(np.arccos(np.clip((normals[first] * normals[second]).sum(1), -1, 1)))

    beside = (np.abs(HIGH[first]) < 0.8) & (np.abs(HIGH[second]) < 0.8)
    return float((turn(points) - turn(BASE.points))[beside].max())


def test_a_part_goes_over_into_a_narrower_target_without_a_kink() -> None:
    region = ragged(0.0)

    found = wrapped(region)

    assert np.array_equal(found.points[~region], BASE.points[~region])
    assert found.quality.ok, found.quality.problems
    assert turned_more(found.points) < 12
    top = HIGH > 0.9
    fine = ball(49)
    nose = Surface(Mesh(narrower(fine.points), fine.mesh.triangles))
    assert nose.closest(found.points[top]).distances.max() < 0.01


def test_a_passage_named_too_narrow_is_a_problem() -> None:
    found = wrapped(ragged(0.0), feather=0.01)

    assert "passage" in kinds(found)
    passage = found.summary()["passage"]
    assert 0.09 < passage["step"] < 0.12
    assert passage["used"]["feather"] == 1.0
    assert passage["wanted"]["width"] > 5 * passage["step"]


def test_a_ledge_is_a_problem_though_it_turns_little_at_any_edge() -> None:
    found = wrapped(ragged(0.0), feather=0.1)

    assert not kinks(BASE, found.held, found.points).any()
    assert "passage" in kinds(found)


def test_the_features_in_a_passage_are_named_with_how_far_off_they_are() -> None:
    count = len(BASE.points)
    held = np.full(count, 0.5)
    held[0], held[1] = 0.0, 1.0
    points = BASE.points.copy()
    points[:5, 0] += [0.3, 0.3, 0.1, 0.2, 1e-4]
    names = ["chin", "nose_tip", "lip_top", "mouth_l", "eye_inner_r"]
    none = np.empty(0, dtype=np.int64)
    marks = Marks.at_vertices(np.arange(5), BASE.points[:5])
    found = Hints(marks, [*names, "lip_upper"], [], none, none, None, none)
    laid = Laid(points, np.zeros(count, dtype=bool), held, [])

    off = _off_their_place(BASE.mesh, BASE.mesh, laid, found)

    assert off == {"mouth": 0.2}, "the chin is wrapped, the nose held, the eye in its place"
    assert feature_of("ear_top_l") == "left ear" and feature_of("eye_inner_r") == "right eye"


def test_a_small_set_beside_a_step_asks_to_be_wider() -> None:
    found = wrapped(ragged(0.93))

    assert found.summary()["passage"]["lacking"] > 0.3


def test_a_border_that_lies_on_the_target_needs_no_passage() -> None:
    fine = ball(49)
    points = fine.points.copy()
    points[:, 2] += (
        0.25 * np.exp(-((points[:, 0] ** 2 + points[:, 1] ** 2) / 0.02)) * (points[:, 2] > 0)
    )
    masks = Masks(keep=~ragged(0.0))

    found = run(
        BASE, Mesh(points, fine.mesh.triangles), masks=masks, transform=Similarity.identity()
    )

    lying = found.held < 1
    near = lying & (HIGH < 0.25)
    assert found.quality.ok
    assert Surface(fine.mesh).closest(found.points[near]).distances.max() < 0.01


def test_a_symmetric_wrap_keeps_its_passage_symmetric() -> None:
    twins, _ = mirror_twins(BASE.mesh)
    region = HIGH > 0.0
    region |= region[twins]
    fine = ball(49)
    target = Mesh(narrower(fine.points), fine.mesh.triangles)

    found = run(
        BASE, target, masks=Masks(keep=~region, mirror=twins), transform=Similarity.identity()
    )

    assert np.allclose(found.points[twins] * [-1, 1, 1], found.points, atol=1e-6)


def test_a_crease_the_target_itself_has_at_the_border_is_no_bad_passage() -> None:
    """A funnel stands on the border of the held part: its foot is as sharp on the target."""
    region = HIGH > 0.5
    fine = ball(49)
    points, high = fine.points.copy(), fine.points[:, 2] / fine.points[:, 2].max()
    points[:, :2] *= 1.0 + 3.0 * np.maximum(high - 0.5, 0.0)[:, None]

    found = run(
        BASE,
        Mesh(points, fine.mesh.triangles),
        masks=Masks(keep=~region),
        transform=Similarity.identity(),
    )

    assert turned_more(found.points) > 15
    assert "passage" not in kinds(found) and "passage" not in found.summary()
