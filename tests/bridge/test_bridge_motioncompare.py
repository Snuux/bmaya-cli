from __future__ import annotations

import math
from typing import Any

import motion_sample
import pytest
from bmaya_bridge import jointmotion as jm
from bmaya_bridge import motioncompare
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.motioncompare import Sample
from bmaya_bridge.motionreport import Joint, Report, joint_entry

from . import test_bridge_jointmotion as rigs

FRAMES = motion_sample.FRAMES
LEGS = ["thigh_l", "calf_l", "foot_l", "thigh_r", "calf_r", "foot_r"]


def against(report: Report, *others: Report) -> dict[str, Any]:
    samples = [Sample(f"sample{index}", other) for index, other in enumerate(others)]
    return motioncompare.summary(report, motioncompare.compare(report, samples))


def joints_of(found: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(entry["name"], entry["against"]): entry for entry in found["joints"]["items"]}


def bent(report: Report, name: str, by: float, frames: range) -> Report:
    """The report with one joint turned further on some frames, as an edit does."""
    joints = []
    for joint in report.joints:
        if joint.name == name and joint.kind == "joint":
            angle = [value + by * (at in frames) for at, value in enumerate(joint.angle)]
            turns = [motion_sample.about_side(value) for value in angle]
            joint = joint._replace(angle=angle, turn=turns)
        joints.append(joint)
    return report._replace(joints=joints)


def renamed(report: Report, change: dict[str, str]) -> Report:
    def named(name: str) -> str:
        part, _, side = name.partition("_")
        return change.get(part, part) + "_" + side

    return report._replace(
        joints=[joint._replace(name=named(joint.name)) for joint in report.joints],
        contacts=[contact._replace(name=named(contact.name)) for contact in report.contacts],
    )


def longer_legs(report: Report) -> Report:
    """The same clip on a skeleton with a longer shin."""
    joints = []
    for joint in report.joints:
        zero = joint.zero
        if joint.name.startswith("calf"):
            x, y, z = zero.below
            zero = zero._replace(below=(x, 1.3 * y, z))
        joints.append(joint._replace(zero=zero))
    return report._replace(joints=joints)


def test_an_edit_shows_on_its_joint_and_its_frame_and_nowhere_else() -> None:
    before = motion_sample.walk()
    found = against(bent(before, "calf_l", 8.0, range(12, 15)), before)
    entries = joints_of(found)
    knee = entries.pop(("calf_l", "thigh_l"))
    assert (knee["off"], knee["at"]) == (8, 12) and knee["mean"] == pytest.approx(24 / 33, abs=0.1)
    assert {entry["off"] for entry in entries.values()} == {0}
    assert not any("at" in entry or "outside" in entry for entry in entries.values())
    assert found["joints"]["items"][0]["name"] == "calf_l", "the largest difference comes first"
    assert found["samples"][0]["lined_up"] == "first frame"


def test_a_pose_that_is_off_all_the_time_is_not_lined_up_away_on_one_skeleton() -> None:
    before = motion_sample.walk()
    after = bent(before, "thigh_r", -12.0, range(FRAMES + 1))
    found = against(after, before)
    hip = joints_of(found)["thigh_r", "pelvis"]
    assert found["samples"][0]["skeleton"] == "same" and "shift" not in hip
    assert hip["off"] == hip["mean"] * -1 == -12 and hip["outside"] == ["min", "max"]


def test_on_another_skeleton_the_means_are_lined_up_and_the_shift_is_told() -> None:
    sample = bent(motion_sample.walk(), "thigh_r", -12.0, range(FRAMES + 1))
    found = against(motion_sample.walk(), longer_legs(sample))
    entries = joints_of(found)
    assert found["samples"][0]["skeleton"] == "other"
    assert entries["thigh_r", "pelvis"]["shift"] == 12 and entries["thigh_r", "pelvis"]["off"] == 0
    assert entries["thigh_l", "pelvis"]["shift"] == 0


def test_cycles_of_different_length_are_read_at_the_same_phase() -> None:
    clip = motion_sample.walk()
    slow = motion_sample.walk("slow", count=3 * FRAMES)
    found = against(clip, slow)
    assert all(abs(entry["off"]) < 0.3 for entry in found["joints"]["items"])
    assert found["cycle"]["sample"]["frames"] == 96
    assert found["cycle"]["outside"] == ["frames", "seconds"]
    assert found["contacts"]["foot_l"]["sample"]["planted"] == [[0, 19]]
    assert found["contacts"]["foot_r"]["sample"]["planted"] == [[0, 3], [16, 32]]


def rolled(report: Report, by: int, count: int = FRAMES) -> Report:
    """The same cycle cut at another frame: it starts `by` frames later in the stride."""

    def cut(values: list) -> list:
        return [values[(at + by) % count] for at in range(count + 1)]

    contacts = []
    for contact in report.contacts:
        down = cut([any(a <= at <= b for a, b in contact.planted) for at in range(count + 1)])
        runs = [at for at in range(count + 1) if down[at]]
        starts = [at for at in runs if at - 1 not in runs]
        ends = [at for at in runs if at + 1 not in runs]
        contacts.append(
            contact._replace(planted=list(zip(map(float, starts), map(float, ends), strict=True)))
        )
    return report._replace(
        joints=[
            joint._replace(angle=cut(joint.angle), speed=cut(joint.speed), turn=cut(joint.turn))
            for joint in report.joints
        ],
        contacts=contacts,
        cycle=report.cycle._replace(phase=cut(report.cycle.phase)),
    )


def test_a_cycle_cut_elsewhere_goes_by_the_landing_of_the_same_foot() -> None:
    clip = motion_sample.walk()
    sample = rolled(motion_sample.walk("slow"), 10)
    # Measured with the feet named the other way round, its phase starts at the other foot.
    sample = sample._replace(contacts=sample.contacts[::-1])
    found = against(clip, sample)
    assert found["samples"][0]["lined_up"] == "foot_l lands"
    assert all(entry["off"] == 0 for entry in found["joints"]["items"])


def test_a_landing_told_a_frame_late_moves_no_curve() -> None:
    sample = motion_sample.walk("slow", count=40)
    late = [
        contact._replace(planted=[(first + (first > 0), last) for first, last in contact.planted])
        for contact in sample.contacts
    ]
    found = against(motion_sample.walk(), sample._replace(contacts=late[::-1]))
    late_first = against(
        motion_sample.walk()._replace(contacts=motion_sample.walk().contacts[::-1]),
        sample._replace(contacts=late),
    )
    for entry in [*found["joints"]["items"], *late_first["joints"]["items"]]:
        assert abs(entry["off"]) < 1, entry


def test_another_motion_is_lined_up_by_the_landing_and_not_by_the_best_fit() -> None:
    sample = motion_sample.walk("run", knee_scale=2.0, count=20)
    ahead = rolled(sample._replace(contacts=[]), 1, 20)._replace(contacts=sample.contacts)
    found = against(motion_sample.walk(), ahead)
    assert found["contacts"]["foot_l"]["sample"]["planted"][0][0] == 0


def test_a_sample_with_more_strides_gives_their_mean() -> None:
    clip = motion_sample.walk()
    twice = motion_sample.walk("twice", count=2 * FRAMES)

    def doubled(values: list) -> list:
        return [values[2 * at % (2 * FRAMES)] for at in range(2 * FRAMES + 1)]

    joints = [
        joint._replace(
            angle=doubled(joint.angle), turn=doubled(joint.turn), speed=doubled(joint.speed)
        )
        for joint in twice.joints
    ]
    joints[1] = joints[1]._replace(
        angle=[value + 4.0 * (at > FRAMES) for at, value in enumerate(joints[1].angle)]
    )
    contacts = [contact._replace(planted=[]) for contact in twice.contacts]
    cycle = twice.cycle._replace(frames=float(FRAMES))
    found = against(clip, twice._replace(joints=joints, contacts=contacts, cycle=cycle))
    entries = joints_of(found)
    assert entries["thigh_l", "pelvis"]["off"] == 0
    assert entries["calf_l", "thigh_l"]["off"] == -2


def test_an_action_goes_by_seconds_from_its_start_as_far_as_the_sample_lasts() -> None:
    clip = motion_sample.punch()
    frames = [float(at) for at in range(0, 31, 1)]
    joints = []
    for joint in clip.joints:
        reach = [90.0 * math.exp(-(((at / 2.0 - 10.0) / 4.0) ** 2)) for at in frames]
        turns = [motion_sample.about_side(value) for value in reach]
        joints.append(joint._replace(angle=reach, turn=turns, speed=[0.0] * len(frames)))
    sample = clip._replace(clip="fast camera", fps=60.0, frames=frames, joints=joints)
    found = against(clip, sample)
    assert all(entry["off"] == 0 for entry in found["joints"]["items"])
    assert found["samples"][0]["to"] == 115, "15 frames at 30 a second are 30 at 60"
    assert "cycle" not in found and "contacts" not in found


def test_several_samples_leave_a_range_and_a_middle() -> None:
    samples = [motion_sample.walk(knee_scale=scale) for scale in (0.8, 1.0, 1.1)]
    inside = motion_sample.walk(knee_scale=0.9)
    outside = motion_sample.walk(knee_scale=1.5)
    compared = motioncompare.compare(inside, [Sample("s", sample) for sample in samples])
    knee = compared.joints[1]
    assert knee.angle.middle == pytest.approx(samples[1].joints[1].angle)
    assert knee.angle.low == pytest.approx(samples[0].joints[1].angle)
    assert knee.angle.high == pytest.approx(samples[2].joints[1].angle)

    entry = joints_of(against(inside, *samples))["calf_l", "thigh_l"]
    assert (entry["off"], entry["mean"]) == (0, 0) and "outside" not in entry
    entry = joints_of(against(outside, *samples))["calf_l", "thigh_l"]
    tops = [joint_entry(sample.joints[1], sample.frames)["max"] for sample in samples]
    assert entry["sample"]["max"] == [min(tops), max(tops)] and "max" in entry["outside"]
    assert entry["off"] == pytest.approx(1.5 * max(samples[1].joints[1].angle) - max(tops), abs=0.3)


def test_joints_pair_by_name_then_by_their_place_in_the_limb_and_the_rest_are_named() -> None:
    clip = motion_sample.walk()
    names = {"thigh": "mixamorig:UpLeg", "calf": "mixamorig:Leg", "foot": "mixamorig:Foot"}
    found = against(clip, renamed(clip, names))
    entries = joints_of(found)
    assert entries["calf_l", "thigh_l"]["pair"] == "mixamorig:Leg_l"
    assert all(entry["off"] == 0 for entry in entries.values())
    assert found["contacts"].keys() == {"foot_l", "foot_r"}

    spaced = renamed(clip, {"thigh": "a:thigh", "calf": "b|calf"})
    assert not any("pair" in entry for entry in joints_of(against(clip, spaced)).values())

    lost = [
        joint._replace(name=joint.name.replace("calf", "bone"), place="")
        for joint in clip.joints
        if joint.name != "thigh_r"
    ]
    entry = against(clip, clip._replace(joints=lost))["samples"][0]
    assert entry["no_pair"]["items"] == ["calf_l", "thigh_r", "calf_r"]
    assert entry["not_here"]["items"] == ["bone_l", "bone_r"]


def test_what_cannot_be_compared_says_what_to_do() -> None:
    clip = motion_sample.walk()
    with pytest.raises(BridgeError, match="without") as caught:
        against(clip, clip._replace(loop=False, cycle=None))
    assert "--loop" in caught.value.hint
    with pytest.raises(BridgeError, match="No joint measured here has a pair in sample0") as caught:
        against(clip, motion_sample.punch()._replace(loop=True, cycle=clip.cycle))
    assert "upperarm_r" in caught.value.hint and "--joints" in caught.value.hint


def rig_report(
    moves: rigs.Moves, count: int, rest_moves: rigs.Moves, orients: dict | None = None
) -> Report:
    """A clip of the test skeleton with its angles counted from a pose of its own."""
    skeleton, rest = rigs.play(rigs.human(), moves, count, orients)
    posed, _ = rigs.play(rigs.human(), rest_moves, 1, orients)
    rest = {path: jm.Place(node.positions[0], node.rotations[0]) for path, node in posed.items()}
    joints = jm.joint_angles(skeleton, rest, LEGS, rigs.FEET, rigs.setup(count), False)
    frames = [float(at) for at in range(count)]
    return Report("", "", "cm", "y", 30.0, frames, False, "built", joints, [], None, [])


def test_one_skeleton_counted_from_two_rest_poses_is_counted_from_the_clips() -> None:
    """A built rest pose comes from the clip: what differs between two of them is no motion."""
    straight = {"thigh_l": [rigs.toward(rigs.DOWN, rigs.FORWARD, 9.0)]}
    crouched = {
        "thigh_l": [rigs.toward(rigs.DOWN, rigs.FORWARD, 25.0)],
        "calf_l": [rigs.toward(rigs.DOWN, rigs.BACK, 30.0)],
        "foot_r": [rigs.toward(rigs.FORWARD, rigs.UP, 14.0)],
        "pelvis": [rigs.spin(rigs.LEFT, 6.0)],
    }
    clip = rig_report(rigs.walk(), 25, straight)
    sample = rig_report(rigs.walk(), 25, crouched)
    knees = [max(report.joints[1].angle) for report in (clip, sample)]
    assert abs(knees[0] - knees[1]) > 20, "the two clips read apart"
    found = against(clip, sample)
    assert found["samples"][0]["skeleton"] == "same"
    assert all(entry["off"] == 0 for entry in found["joints"]["items"]), found["joints"]
    assert not any("outside" in entry for entry in found["joints"]["items"])


def test_two_built_rest_poses_a_degree_apart_are_not_taken_for_one() -> None:
    clip = rig_report(rigs.walk(), 25, {})
    lean = {"thigh_l": [rigs.toward(rigs.DOWN, rigs.FORWARD, 1.0)]}
    found = against(clip, rig_report(rigs.walk(), 25, lean))
    assert all(entry["off"] == 0 for entry in found["joints"]["items"]), found["joints"]


def test_joints_oriented_anew_are_still_one_skeleton() -> None:
    orients = {name: rigs.spin((0.3, 0.9, 0.2), 40.0 + len(name)) for name in rigs.human()}
    clip = rig_report(rigs.walk(), 25, {})._replace(rest="bind")
    sample = rig_report(rigs.walk(knee=36.0), 25, {}, orients)._replace(rest="zero")
    found = against(clip, sample)
    assert found["samples"][0]["skeleton"] == "same"
    knee = joints_of(found)["calf_l", "thigh_l"]
    assert knee["off"] == -12 and knee["sample"]["max"] == 72


def test_a_built_pose_is_noticed_beside_another_skeleton() -> None:
    clip = rig_report(rigs.walk(), 25, {})._replace(rest="built, zero")
    lean = {"thigh_l": [rigs.toward(rigs.DOWN, rigs.FORWARD, 1.0)]}
    found = against(clip, rig_report(rigs.walk(), 25, lean)._replace(rest="zero"))
    assert all(entry["off"] == 0 for entry in found["joints"]["items"]), found["joints"]


def test_what_is_out_is_told_from_the_numbers_before_they_are_rounded() -> None:
    def slid(slide: float) -> Report:
        walk = motion_sample.walk()
        contacts = [contact._replace(slide=[slide] * len(walk.frames)) for contact in walk.contacts]
        return walk._replace(unit="m", contacts=contacts)

    entry = against(slid(0.0041), slid(0.0046))["contacts"]["foot_l"]
    assert entry["outside"] == ["slide"] and entry["sample"]["slide"] == 0.0046
    entry = against(slid(0.00454), slid(0.00456))["contacts"]["foot_l"]
    assert "outside" not in entry


def test_a_recount_is_what_measuring_the_sample_from_that_pose_gives() -> None:
    pose = {"calf_l": [rigs.toward(rigs.DOWN, rigs.BACK, 20.0)]}
    clip = rig_report(rigs.walk(), 25, pose)
    sample = rig_report(rigs.walk(knee=20.0), 25, {})
    wanted = rig_report(rigs.walk(knee=20.0), 25, pose)
    for ours, theirs, joint in zip(clip.joints, sample.joints, wanted.joints, strict=True):
        found: Joint = motioncompare.recounted(ours, theirs, sample, "bones")
        assert found.angle == pytest.approx(joint.angle, abs=1e-3), joint.name
        assert found.speed == pytest.approx(joint.speed, abs=0.05), joint.name


def test_a_whole_turn_is_no_difference() -> None:
    clip = motion_sample.punch()
    spun = [joint._replace(angle=[value - 360.0 for value in joint.angle]) for joint in clip.joints]
    assert all(
        entry["off"] == 0 for entry in against(clip, clip._replace(joints=spun))["joints"]["items"]
    )
