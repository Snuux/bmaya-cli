from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import bendcheck, bendreport, bodyposes, bodyroles

BODY = body_sample.body()
Z_UP = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
BACKWARD = np.diag([-1.0, 1.0, -1.0])
SLANTED = bodyposes.turned(np.array([1.0, 2.0, -0.5]), 37.0)


def measured(
    sample: body_sample.Sample, names: set[str], up: int = 1
) -> tuple[bendcheck.Skin, dict[tuple[str, str], bendcheck.Cell]]:
    found = body_sample.roles(sample, up=up)
    skin = bendcheck.Skin(found, sample.points, np.array(sample.counts), np.array(sample.corners))
    cells = {}
    for pose in bodyposes.poses_of(found):
        if pose.name not in names:
            continue
        moves = bodyposes.carried(found, pose.turns)
        for cell in skin.measure(pose, body_sample.deformed(sample, found, pose), moves):
            cells[cell.place, cell.pose] = cell
    return skin, cells


def worst(cells: dict[tuple[str, str], bendcheck.Cell]) -> tuple[str, str, bendcheck.Cell]:
    """The place, the trouble and the cell with the highest score."""
    found = []
    for cell in cells.values():
        for measure in bendreport.MEASURES:
            value = getattr(cell, measure)
            if value is not None:
                score = bendreport.score(measure, value, cell.place, cell.pose)
                rolled = cell.pose in bodyposes.ROLLS
                kind = bendreport.issue_of(measure, cell.place, rolled)
                found.append((score, cell.place, kind, cell))
    return max(found, key=lambda entry: entry[0])[1:]


@pytest.mark.parametrize("issue", list(body_sample.SPOILED))
def test_a_spoiled_skin_is_found_under_its_own_name(issue: str) -> None:
    spoil, place = body_sample.SPOILED[issue]
    poses = {"arm_up", "elbow_90", "elbow_140", "wrist_down", "forearm_roll_in", "knee_90", "squat"}
    _, cells = measured(spoil(BODY), poses)
    assert worst(cells)[:2] == (place, issue)


def test_the_bone_that_tears_the_armpit_is_named_first() -> None:
    spoiled = body_sample.torn_armpit(BODY)
    skin, cells = measured(spoiled, {"arm_up"})
    cell = cells["shoulder_l", "arm_up"]
    verts = cell.worst["stretch"]
    moves = next(p for p in bodyposes.poses_of(skin.body) if p.name == "arm_up").turns
    pulls = bendcheck.pulls(skin, verts, spoiled.weights, bodyposes.carried(skin.body, moves))
    assert spoiled.names[pulls[0][0]] == "chest"
    assert bendcheck.spot(skin, "shoulder_l", verts) == "under"


def test_the_sides_of_a_place_share_out_its_skin() -> None:
    skin, _ = measured(BODY, set())
    parts = {
        side: bendcheck.verts_at(skin, "hip_l", side) for side in bendcheck.ways_from(skin, "hip_l")
    }
    shared = sorted(vertex for part in parts.values() for vertex in part.tolist())
    assert shared == sorted(skin.places["hip_l"].tolist())
    towards_middle = skin.points[parts["inner"]][:, 0] - skin.centre("hip_l")[0]
    assert len(towards_middle) and (towards_middle < 0.0).all()
    assert bendcheck.ways_from(skin, "spine") == {}


@pytest.mark.parametrize(("bone", "kept"), [("lowerarm_l", False), ("neck", True)])
def test_a_patch_among_skin_of_far_bones_goes_to_them(bone: str, kept: bool) -> None:
    sample = body_sample.body()
    found = body_sample.roles(sample)
    skin = bendcheck.Skin(found, sample.points, np.array(sample.counts), np.array(sample.corners))
    names = [joint.name for joint in skin.body.joints]
    bones = [names[segment.start] for segment in skin.segments]
    face = np.array([0.0, 172.0, 10.0])
    lips = np.argsort(np.linalg.norm(sample.points - face, axis=1))[:10]
    assert {bones[home] for home in skin.home[lips]} == {"head"}

    home = skin.home.copy()
    home[lips] = bones.index(bone)
    touching = np.eye(len(bones), dtype=bool)
    for index, others in enumerate(skin.neighbours()):
        touching[index, others] = True
    found = skin.without_islands(home, touching)
    assert (found == (home if kept else skin.home)).all()


def test_a_patch_on_one_side_of_a_hip_has_no_volume_to_lose() -> None:
    whole, _ = measured(BODY, set())
    off = BODY.points - whole.centre("hip_l")
    gone = (np.linalg.norm(off, axis=1) < 3.0 * whole.radius["hip_l"]) & (off[:, 0] < 4.0)
    gone &= BODY.points[:, 0] > 0.0
    owners = np.repeat(np.arange(len(BODY.counts)), BODY.counts)
    kept = np.bincount(owners, gone[np.array(BODY.corners)]) == 0
    patched = BODY._replace(
        counts=np.array(BODY.counts)[kept].tolist(),
        corners=np.array(BODY.corners)[kept[owners]].tolist(),
    )
    _, cells = measured(patched, {"leg_side"})
    assert cells["hip_l", "leg_side"].volume is None
    assert cells["hip_l", "leg_side"].stretch > 1.0
    assert 50.0 < cells["hip_r", "leg_side"].volume < 110.0


def test_skin_that_goes_into_itself_is_not_lost() -> None:
    corners = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    triangles = np.array([part for a, b, c, d in faces for part in ((a, b, c), (a, c, d))])
    both = bendcheck.Rims(np.vstack([triangles, triangles + 8]), 16)
    assert both.volume(np.vstack([corners, corners + [0.3, 0.0, 0.0]])) == pytest.approx(2.0)


def test_a_roll_shared_along_the_bone_loses_nothing_and_a_wrung_wrist_does() -> None:
    skin, cells = measured(BODY, {"forearm_roll_in"})
    assert cells["wrist_l", "forearm_roll_in"].volume < 75.0

    elbow, wrist = (BODY.at[BODY.names.index(name)] for name in ("lowerarm_l", "hand_l"))
    along = (wrist - elbow) / np.linalg.norm(wrist - elbow)
    shares = ((BODY.points - elbow) @ along / np.linalg.norm(wrist - elbow)).clip(0.0, 1.0)
    posed = np.array(
        [
            elbow + bodyposes.turned(along, 80.0 * share) @ (point - elbow)
            for point, share in zip(BODY.points, shares, strict=True)
        ]
    )
    still = np.broadcast_to(np.eye(4), (len(BODY.names), 4, 4))
    assert skin.wrung("wrist_l", posed, still) == pytest.approx(100.0, abs=0.1)


@pytest.mark.parametrize("off", [-0.5, 0.5])
def test_a_joint_off_the_middle_of_the_limb_keeps_the_scale(off: float) -> None:
    whole, _ = measured(BODY, set())
    at = BODY.at.copy()
    at[BODY.names.index("lowerarm_l"), 2] += off * whole.radius["elbow_l"]
    skin, _ = measured(BODY._replace(at=at), set())
    assert skin.size["elbow_l"] == pytest.approx(whole.size["elbow_l"], rel=0.25)


def test_a_sleeve_on_an_arm_loses_as_much_as_the_arm() -> None:
    count = len(BODY.points)
    skin, bare = measured(BODY, {"elbow_90"})
    normals = np.zeros_like(BODY.points)
    for corner in range(3):
        np.add.at(normals, skin.triangles[:, corner], skin.normals * skin.areas[:, None])
    normals *= skin.facing / np.linalg.norm(normals, axis=1, keepdims=True).clip(1e-12)
    dressed = BODY._replace(
        points=np.vstack([BODY.points, BODY.points + 0.3 * normals]),
        weights=np.vstack([BODY.weights, BODY.weights]),
        counts=[*BODY.counts, *BODY.counts],
        corners=[*BODY.corners, *(corner + count for corner in BODY.corners)],
    )
    _, both = measured(dressed, {"elbow_90"})
    key = ("elbow_l", "elbow_90")
    assert both[key].volume == pytest.approx(bare[key].volume, abs=3.0)


@pytest.mark.parametrize(("turn", "up"), [(BACKWARD, 1), (Z_UP, 2)])
def test_a_body_that_faces_another_way_measures_the_same(turn: np.ndarray, up: int) -> None:
    poses = {"arm_up", "elbow_140", "forearm_roll_in", "fist", "squat", "head_turn"}
    _, plain = measured(BODY, poses)
    _, other = measured(body_sample.turned(BODY, turn), poses, up)
    assert plain.keys() == other.keys()
    for key, cell in plain.items():
        assert cell[2:6] == pytest.approx(other[key][2:6], abs=1e-4), key


def test_poses_point_the_bones_where_their_names_say() -> None:
    found = body_sample.roles(BODY)
    poses = {pose.name: pose.turns for pose in bodyposes.poses_of(found)}

    def way(pose: str, start: str, end: str) -> np.ndarray:
        moves = bodyposes.carried(found, poses[pose])
        ends = [
            (np.append(BODY.at[index], 1.0) @ moves[index])[:3]
            for index in (BODY.names.index(start), BODY.names.index(end))
        ]
        return bodyroles.unit(ends[1] - ends[0])

    assert way("arm_side", "upperarm_l", "lowerarm_l") == pytest.approx([1, 0, 0], abs=1e-6)
    assert way("arm_side", "upperarm_r", "lowerarm_r") == pytest.approx([-1, 0, 0], abs=1e-6)
    assert way("leg_front", "thigh_l", "shin_l")[2] > 0.95
    assert way("knee_90", "shin_l", "foot_l")[2] < -0.9
    assert way("head_down", "neck", "head")[2] > 0.3
    upper, lower = (
        way("elbow_90", "upperarm_l", "lowerarm_l"),
        way("elbow_90", "lowerarm_l", "hand_l"),
    )
    assert upper @ lower == pytest.approx(0.0, abs=1e-6) and lower[2] > 0.5


def test_turns_survive_as_quaternions() -> None:
    x, y, z, w = bodyposes.quaternion(bodyposes.turned(np.array([0.0, 1.0, 0.0]), 90.0))
    assert (x, y, z, w) == pytest.approx((0.0, 0.5**0.5, 0.0, 0.5**0.5))


def carried_off(body: bodyroles.Body, turn: np.ndarray, size: float) -> bodyroles.Body:
    joints = [
        joint._replace(at=tuple((size * np.array(joint.at) @ turn).tolist()))
        for joint in body.joints
    ]
    out = {side: way @ turn for side, way in body.out.items()}
    return body._replace(joints=joints, up=body.up @ turn, front=body.front @ turn, out=out)


@pytest.mark.parametrize("size", [0.01, 1.0, 100.0])
@pytest.mark.parametrize("turn", [np.eye(3), BACKWARD, SLANTED], ids=["as is", "back", "slanted"])
def test_axes_and_size_move_no_skin_to_another_bone(turn: np.ndarray, size: float) -> None:
    sample = body_sample.torn_armpit(BODY)
    counts, corners = np.array(sample.counts), np.array(sample.corners)
    found = body_sample.roles(sample)
    other = carried_off(found, turn, size)
    plain = bendcheck.Skin(found, sample.points, counts, corners)
    moved = bendcheck.Skin(other, size * sample.points @ turn, counts, corners)
    assert np.flatnonzero(plain.home != moved.home).tolist() == []

    changed = sample._replace(points=moved.points)
    names = {"arm_roll_out", "elbow_140", "squat"}
    pairs = zip(bodyposes.poses_of(found), bodyposes.poses_of(other), strict=True)
    for one, two in [pair for pair in pairs if pair[0].name in names]:
        first = plain.measure(
            one, body_sample.deformed(sample, found, one), bodyposes.carried(found, one.turns)
        )
        second = moved.measure(
            two, body_sample.deformed(changed, other, two), bodyposes.carried(other, two.turns)
        )
        for before, after in zip(first, second, strict=True):
            assert before[2:6] == pytest.approx(after[2:6], abs=1e-3), (before, after)
