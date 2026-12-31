"""What `bmaya skin --check` finds, on the body of the bend tests with one thing spoiled."""

from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import sections
from bmaya_bridge.bindcheck import Bench, Finding
from body_sample import Sample

FINGERS = [f"{name}_0{part}_l" for name in ("index", "middle", "pinky") for part in (1, 2, 3)]
Rows = list[tuple[Finding, str]]


@pytest.fixture(scope="module")
def dense() -> Sample:
    """With rings 7 mm apart every bend of the body has its three loops."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(body_sample, "RING_STEP", 0.7)
        patch.setattr(body_sample, "SIDES_ROUND", 8)
        return body_sample.body()


def faces_of(sample: Sample) -> list[list[int]]:
    cuts = np.cumsum(sample.counts)[:-1]
    return [face.tolist() for face in np.split(np.array(sample.corners), cuts)]


def check(sample: Sample, faces: list[list[int]] | None = None) -> tuple[Rows, list[str]]:
    bench = Bench(body_sample.roles(sample), sample.points, faces or faces_of(sample))
    found = [(one, bench.name(one.joint) if one.joint >= 0 else "") for one in bench.findings()]
    return found, bench.notes


def edges_of(faces: list[list[int]]) -> list[tuple[int, int]]:
    return [pair for face in faces for pair in zip(face, [*face[1:], face[0]], strict=True)]


def moved(sample: Sample, names: list[str], step: list[float]) -> Sample:
    at = sample.at.copy()
    at[[sample.names.index(name) for name in names]] += step
    return sample._replace(at=at)


def place(sample: Sample, name: str) -> np.ndarray:
    return sample.at[sample.names.index(name)]


def test_a_good_body_is_quiet(dense: Sample) -> None:
    assert check(dense) == ([], [])


@pytest.mark.parametrize("step", [[0.0, 0.0, 2.0], [0.0, 0.0, 3.0], [1.3, 1.5, 0.0]])
def test_finger_joints_beside_the_fingers(dense: Sample, step: list[float]) -> None:
    """Three centimeters forward put every joint in the middle of the next finger."""
    found, _ = check(moved(dense, FINGERS, step))
    assert sorted(name for _, name in found) == sorted(FINGERS)
    assert {one.issue for one, _ in found} <= {"outside", "wrong finger", "aside"}
    for one, name in found:
        assert np.allclose(one.data["to"], place(dense, name), atol=0.01)
        assert one.data["off"] == pytest.approx(np.linalg.norm(step), abs=0.01)


def test_one_finger_joint_aside_leaves_the_rest_alone(dense: Sample) -> None:
    [(one, name)] = check(moved(dense, ["index_02_l"], [0.0, 0.0, 2.0]))[0]
    assert (one.issue, name) == ("outside", "index_02_l")


def test_both_hands_wrong_go_to_the_middle_of_the_fingers(dense: Sample) -> None:
    both = FINGERS + [name[:-1] + "r" for name in FINGERS]
    found, _ = check(moved(dense, both, [0.0, 0.0, 2.0]))
    assert sorted(name for _, name in found) == sorted(both)
    assert all(np.linalg.norm(one.data["to"] - place(dense, name)) < 0.3 for one, name in found)


def test_a_knee_may_stand_to_the_front_but_not_to_the_side(dense: Sample) -> None:
    knees = ["shin_l", "shin_r"]
    assert check(moved(dense, knees, [0.0, 0.0, 2.0]))[0] == []
    aside = moved(dense, ["shin_l"], [5.0, 0.0, 0.0])
    [(one, name)] = check(aside)[0]
    assert (one.issue, name, one.data["like"]) == ("aside", "shin_l", "shin_r")


def test_an_elbow_out_of_the_arm(dense: Sample) -> None:
    [(one, name)] = check(moved(dense, ["lowerarm_l"], [0.0, 0.0, 6.0]))[0]
    assert (one.issue, name) == ("outside", "lowerarm_l")


def test_few_loops_at_the_fingers() -> None:
    sample = body_sample.body()
    edges = {tuple(sorted(edge)) for edge in edges_of(faces_of(sample))}
    found, notes = check(sample)
    assert len(found) == 16 and notes == []
    for one, name in found:
        assert one.issue == "loops" and one.data["loops"] < 3 and "_0" in name
        cut = edges & {tuple(sorted(pair)) for pair in one.ring.tolist()}
        assert len(cut) == body_sample.SIDES_ROUND


def test_triangles_without_loops_are_a_note_and_no_trouble() -> None:
    sample = body_sample.body()
    faces = [
        [face[0], one, other]
        for face in faces_of(sample)
        for one, other in zip(face[1:], face[2:], strict=False)
    ]
    found, notes = check(sample, faces)
    assert found == []
    assert len(notes) == 1 and notes[0].startswith("few vertices to bend at index_0"), notes
    assert "a triangulated mesh has none" in notes[0]


def test_quads_without_loops_are_not_called_a_scan() -> None:
    """Every other quad across a finger is cut aslant: four edges on every face, and no loop."""
    sample = body_sample.body()
    bench = Bench(body_sample.roles(sample), sample.points, faces_of(sample))
    said = bench.coarse(["index_02_l"], 1.0)
    assert "as little as 1 row across" in said and "the quads run in none there" in said
    assert "scan" not in said and "triang" not in said


def test_two_joints_in_one_place(dense: Sample) -> None:
    step = place(dense, "lowerarm_r") - place(dense, "hand_r")
    [(one, name)] = check(moved(dense, ["hand_r"], step))[0]
    assert (one.issue, name, one.data["with"]) == ("one place", "hand_r", "lowerarm_r")


def test_reversed_normals(dense: Sample) -> None:
    faces = faces_of(dense)
    faces[50] = faces[50][::-1]
    [(one, _)] = check(dense, faces)[0]
    assert (one.issue, one.data) == ("normals", {"faces": 1})
    inside_out = [face[::-1] for face in faces_of(dense)]
    [(one, _)] = check(dense, inside_out)[0]
    assert one.issue == "normals" and one.data["shells"] > 1


def test_sides_that_differ(dense: Sample) -> None:
    [(one, name)] = check(moved(dense, ["shin_l"], [0.0, 0.0, 2.0]))[0]
    assert (one.issue, name, one.data["twin"]) == ("sides", "shin_l", "shin_r")
    assert np.allclose(one.data["to"], place(dense, "shin_l"), atol=0.01)

    points = dense.points.copy()
    knee = place(dense, "shin_l")
    leg = (points[:, 0] > 0.0) & (points[:, 1] < 85.0) & (points[:, 1] > 12.0)
    points[leg] += 0.5 * (points[leg] - knee) * [1.0, 0.0, 1.0]
    found, _ = check(dense._replace(points=points))
    assert {one.issue for one, _ in found} == {"sides"}
    assert "shin_l" in {name for _, name in found}


def test_a_sleeve_is_not_judged_where_it_ends(dense: Sample) -> None:
    faces = faces_of(dense)
    past = dense.points[:, 0] > 48.0
    kept = [face for face in faces if not past[face].any()]
    used = np.unique(np.concatenate(kept))
    number = np.zeros(len(dense.points), int)
    number[used] = np.arange(len(used))
    shirt = dense._replace(points=dense.points[used])
    assert check(shirt, [number[face].tolist() for face in kept])[0] == []


def test_a_hollow_is_no_way_out() -> None:
    turns = np.linspace(0.0, 2.0 * np.pi, 40, endpoint=False)
    ring = np.stack([np.cos(turns), np.sin(turns), 0.0 * turns], axis=1)
    triangles = []
    points = []
    for radius in (4.0, 2.0):
        first = sum(map(len, points))
        points += [ring * radius + [0.0, 0.0, height] for height in (-1.0, 1.0)]
        for here in range(40):
            after = (here + 1) % 40
            low, high = first + here, first + here + 40
            triangles += [(low, first + after, high), (high, first + after, first + after + 40)]
    cut = sections.outlines(
        np.concatenate(points), np.array(triangles), np.zeros(3), np.array([0.0, 0.0, 1.0])
    )
    assert len(cut) == 2
    assert sections.walled(cut, np.zeros(3))
    assert not sections.walled(cut, np.array([5.0, 0.0, 0.0]))
