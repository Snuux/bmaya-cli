from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple

import body_sample
import numpy as np
import pytest
from bmaya_bridge import bendcheck, bendheat, bendreport, bendview, bodyposes
from bmaya_bridge.bendview import Eye, Sight, Stage
from bmaya_bridge.bodyroles import unit

BODY = body_sample.body()
PARTS = 3
UPRIGHT = (np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]))


class Bent(NamedTuple):
    stage: Stage
    cells: list[bendcheck.Cell]
    posed: np.ndarray
    moves: np.ndarray

    def cell(self, place: str) -> bendcheck.Cell:
        return next(cell for cell in self.cells if cell.place == place)

    def row(self, place: str, measure: str, *bones: str) -> dict[str, Any]:
        """The trouble as `bendreport.problem_rows` has it."""
        cell = self.cell(place)
        row = {"place": place, "pose": cell.pose, measure: getattr(cell, measure)}
        return {**row, "verts": cell.worst[measure], "bones": dict.fromkeys(bones, 0.5)}


def bent(sample: body_sample.Sample, pose_name: str) -> Bent:
    found = body_sample.roles(sample)
    skin = bendcheck.Skin(found, sample.points, np.array(sample.counts), np.array(sample.corners))
    pose = next(pose for pose in bodyposes.poses_of(found) if pose.name == pose_name)
    posed = body_sample.deformed(sample, found, pose)
    moves = bodyposes.carried(found, pose.turns)
    cells = skin.measure(pose, posed, moves)
    return Bent(bendview.stage_of(skin, pose_name, cells, posed, moves), cells, posed, moves)


def torn_groin(sample: body_sample.Sample) -> body_sample.Sample:
    """The skin inside the left thigh goes with the right leg."""
    offsets = body_sample.off_joint(sample, "thigh_l")
    near = (np.linalg.norm(offsets, axis=1) < 14.0) & (offsets[:, 0] < -2.0)
    return body_sample.given_to(sample, "_l", near.astype(float), {"thigh_r": 1.0})


def hit_by(points: np.ndarray, triangles: np.ndarray, start: np.ndarray, way: np.ndarray) -> bool:
    """Whether a ray meets a triangle, by the way of Moeller and Trumbore: not how the code asks."""
    a, b, c = (points[triangles[:, corner]] for corner in range(PARTS))
    one, two = b - a, c - a
    cross = np.cross(way, two)
    scale = (one * cross).sum(axis=1)
    fine = np.abs(scale) > 1e-9
    offset = (start - a)[fine]
    share = (offset * cross[fine]).sum(axis=1) / scale[fine]
    other = np.cross(offset, one[fine])
    second = other @ way / scale[fine]
    far = (two[fine] * other).sum(axis=1) / scale[fine]
    met = (share > 0) & (second > 0) & (share + second < 1) & (far > 0)
    return bool(met.any())


def in_sight(stage: Stage, spot: np.ndarray, eye: Eye) -> bool:
    start = spot + 2.0 * stage.sight.surroundings * eye.toward
    return not hit_by(stage.sight.points, stage.sight.triangles, start, eye.toward)


@pytest.mark.parametrize(
    ("spoil", "pose", "place", "bones"),
    [
        (body_sample.torn_armpit, "arm_up", "shoulder_l", ("chest", "upperarm_l")),
        (torn_groin, "leg_side", "hip_l", ("thigh_r", "thigh_l")),
    ],
)
def test_armpit_and_groin_are_taken_from_where_they_are_seen(
    spoil: Callable[[body_sample.Sample], body_sample.Sample],
    pose: str,
    place: str,
    bones: tuple[str, str],
) -> None:
    found = bent(spoil(BODY), pose)
    row = found.row(place, "stretch", *bones)
    trouble = bendview.trouble_of(found.stage.skin, row, found.cells, found.posed, found.moves)
    close = bendview.close_up(found.stage, row, trouble)
    assert not close.cut and close.seen > 0.4, close.seen
    assert in_sight(found.stage, close.spot, close.eye)
    eyes = bendview.eyes_round(found.stage.skin.body, bendview.CLOSE_TILTS)
    assert close.seen >= 0.8 * max(found.stage.sight.seen(trouble, eye) for eye in eyes)
    # All of the trouble is in the frame.
    flat = np.abs((found.posed[trouble.verts] - close.middle) @ close.eye.axes)
    assert flat[:, 0].max() <= close.wide and flat[:, 1].max() <= close.high

    figure = bendview.figure_of(found.stage, [trouble])
    assert in_sight(found.stage, figure.spots[0], figure.eye)
    assert figure.eye.toward @ found.stage.skin.body.front > -0.5


def test_a_thin_elbow_is_seen_from_its_side() -> None:
    elbow = bent(body_sample.body(), "elbow_90")
    stage = elbow.stage
    row = elbow.row("elbow_l", "volume", "upperarm_l", "lowerarm_l")
    ways = [
        unit(bone.end - bone.start)
        for bone, segment in zip(stage.bones, stage.skin.segments, strict=True)
        if "elbow_l" in segment.places
    ]
    hinge = unit(np.cross(ways[0], ways[1]))
    # The worst skin looks along the arm, so an eye that only wants to see it looks along too.
    verts = np.array(stage.skin.places["elbow_l"])
    verts = verts[stage.sight.normals[verts] @ ways[0] > 0.9]
    trouble = bendview.Trouble(verts, np.ones(len(verts)))
    close = bendview.close_up(stage, row, trouble)
    assert abs(close.eye.toward @ hinge) > 0.8


def test_what_is_visible_agrees_with_rays() -> None:
    stage = bent(BODY, "squat").stage
    verts = np.arange(0, len(BODY.points), 23)
    agreed = seen = 0
    for toward in ([0.0, 0.0, 1.0], [0.8, 0.3, 0.5], [-0.5, -0.6, 0.6]):
        eye = bendview.eye_from(np.array(toward), *UPRIGHT)
        shown = stage.sight.visible(verts, eye)
        facing = stage.sight.normals[verts] @ eye.toward > 0.05
        rays = [
            bool(turned) and in_sight(stage, stage.sight.points[vert], eye)
            for vert, turned in zip(verts, facing, strict=True)
        ]
        agreed += int((shown == np.array(rays)).sum())
        seen += int(shown.sum())
    # A vertex at the very edge of what hides it may go either way.
    assert agreed >= 0.97 * 3 * len(verts), (agreed, 3 * len(verts))
    assert 0.1 * 3 * len(verts) < seen < 0.6 * 3 * len(verts)


def test_a_hand_stuck_in_the_body_is_shown_without_it() -> None:
    found = bent(BODY, "fist")
    stage = found.stage
    hand = [i for i, name in enumerate(BODY.names) if name.endswith("_l") and i in fingers()]
    share = BODY.weights[:, hand].sum(axis=1)
    chest = stage.joints[BODY.names.index("chest")]
    at = found.posed[share > 0.5].mean(axis=0)
    points = found.posed + share[:, None] * (chest - at)
    stage = stage._replace(sight=Sight(stage.skin, points))
    verts = stage.skin.places["fingers_l"][::7]
    trouble = bendview.Trouble(verts, np.ones(len(verts)))
    row = {"place": "fingers_l", "pose": "fist", "crease": 90.0, "bones": {}}
    row["verts"] = verts.tolist()
    close = bendview.close_up(stage, row, trouble)
    assert close.cut and close.seen > bendview.BURIED, close.seen
    assert len(close.sight.triangles) < len(stage.sight.triangles) / 2


def fingers() -> set[int]:
    digits = ("thumb", "index", "middle", "ring", "pinky", "hand")
    return {i for i, name in enumerate(BODY.names) if name.startswith(digits)}


def test_skin_is_as_hot_as_the_score_of_its_place() -> None:
    found = bent(body_sample.torn_armpit(BODY), "arm_up")
    heat, skin = found.stage.heat, found.stage.skin
    for place in ("shoulder_l", "shoulder_r", "knee_l"):
        cell = found.cell(place)
        score = max(
            bendreport.score(measure, getattr(cell, measure), place, "arm_up")
            for measure in bendreport.MEASURES
            if getattr(cell, measure) is not None
        )
        assert heat[skin.places[place]].max() == pytest.approx(max(score, 0.0), abs=0.02), place
    assert heat[found.cell("shoulder_l").worst["stretch"]].min() > 2.0
    assert heat.max() == heat[skin.places["shoulder_l"]].max()


def test_nothing_is_hot_where_nothing_happened() -> None:
    found = bent(BODY, "arm_up")
    damage = found.stage.skin.damage(found.posed, found.moves)
    cell = found.cell("ankle_l")
    assert not any(
        bendheat.spread(found.stage.skin, cell, damage, measure).any()
        for measure in bendreport.MEASURES
    )


def trouble_row(place: str, pose: str, score: float, also: str = "") -> dict[str, Any]:
    return {"place": place, "pose": pose, "score": score, **({"also": also} if also else {})}


def test_close_ups_go_to_different_places_first() -> None:
    rows = [
        trouble_row("hip_r", "arm_up", 9.0, "hip_l"),
        trouble_row("hip_l", "arm_up", 8.0, "hip_r"),
        trouble_row("hip_r", "squat", 7.0, "hip_l"),
        trouble_row("spine", "arm_up", 3.0),
        trouble_row("knee_l", "squat", 2.0),
        trouble_row("spine", "arm_up", 1.5),
        trouble_row("spine", "arm_up", 0.8),
    ]
    three = bendview.pick_shots(rows, 3)
    assert [(shot.place, shot.pose, shot.rows) for shot in three] == [
        ("hip_r", "arm_up", [0, 1]),
        ("spine", "arm_up", [3, 5]),
        ("knee_l", "squat", [4]),
    ]
    four = bendview.pick_shots(rows, 4)
    assert ("hip_r", "squat", [2]) in [tuple(shot) for shot in four]
    # The shots of one pose stand side by side, under one body.
    assert [shot.pose for shot in four] == ["arm_up", "arm_up", "squat", "squat"]


def test_a_good_skin_has_no_needless_close_ups() -> None:
    rows = [trouble_row("hip_r", "squat", 0.9), trouble_row("hip_r", "arm_up", 0.7)]
    assert [shot.rows for shot in bendview.pick_shots(rows, 4)] == [[0]]


def test_named_poses_each_get_their_hardest_places() -> None:
    def row(place: str, pose: str, score: float) -> dict[str, Any]:
        return {**trouble_row(place, pose, score), "issue": "thin"}

    listed = [row("knee_l", "squat", 2.0), row("hip_l", "arm_up", 0.9)]
    squat = [row("knee_l", "squat", 2.0), row("hip_l", "squat", 0.6), row("spine", "squat", 0.1)]
    up = [row("hip_l", "arm_up", 0.9), row("spine", "arm_up", 0.2)]
    rows, shots = bendview.shots_of(listed, {"arm_up": up, "squat": squat}, 4)
    assert [(shot.pose, shot.place) for shot in shots] == [
        ("arm_up", "hip_l"),
        ("squat", "knee_l"),
        ("squat", "hip_l"),
    ]
    # Only what is worse than usual goes by its number in the list.
    assert [shot.rows for shot in shots] == [[2], [0], [3]]
    assert rows[:2] == listed
    assert len(bendview.shots_of(listed, {"squat": squat}, 4)[1]) == 2
