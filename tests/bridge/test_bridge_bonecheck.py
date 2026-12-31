from __future__ import annotations

from bmaya_bridge import bonecheck
from bmaya_bridge.bonecheck import Bone
from bmaya_bridge.motioncheck import Setup, Track

SKELETON = {
    "root": "",
    "pelvis": "root",
    "ik_foot_root": "root",
    "ik_foot_l": "ik_foot_root",
    "spine": "pelvis",
    "thigh_l": "pelvis",
    "shin_l": "thigh_l",
    "foot_l": "shin_l",
    "thigh_r": "pelvis",
    "shin_r": "thigh_r",
    "upperarm_l": "spine",
    "upperarm_twist_l": "upperarm_l",
    "lowerarm_l": "upperarm_l",
    "hand_l": "lowerarm_l",
    "weapon": "hand_l",
    "neck": "spine",
    "head": "neck",
    "jaw": "head",
    "lip": "jaw",
}
FRAMES = 5


def tracks_of(bones: dict[str, list[float]]) -> dict[str, Track]:
    """Every joint 10 over its parent on x, or as far as `bones` says per frame."""
    places: dict[str, list[tuple[float, float, float]]] = {}
    for path, over in SKELETON.items():
        lengths = bones.get(path, [10.0] * FRAMES)
        start = places.get(over, [(0.0, 0.0, 0.0)] * FRAMES)
        places[path] = [(x + step, y, z) for (x, y, z), step in zip(start, lengths, strict=True)]
    still = [(0.0, 0.0, 0.0, 1.0)] * FRAMES
    return {path: Track(path, path, at, still) for path, at in places.items()}


def slid(bones: dict[str, list[float]]) -> list[str]:
    return [each.bone.joint for each in bonecheck.slides(SKELETON, tracks_of(bones), 100.0)]


def test_bones_of_the_limbs_only() -> None:
    found = bonecheck.limb_bones(SKELETON, lambda bone: 1.0)
    assert {bone.joint for bone in found} == {
        *("spine", "thigh_l", "shin_l", "foot_l", "thigh_r"),
        *("shin_r", "upperarm_l", "lowerarm_l", "hand_l", "neck", "head"),
    }


def test_a_chain_without_hips_leaves_its_top_out() -> None:
    chain = {"base": "", "arm": "base", "fore": "arm", "palm": "fore"}
    found = bonecheck.limb_bones(chain, lambda bone: 1.0)
    assert found == [Bone("fore", "arm"), Bone("palm", "fore")]


def test_a_hand_that_slides_is_told() -> None:
    torn = [10.0, 11.0, 12.0, 11.0, 10.0]
    assert slid({"hand_l": torn}) == ["hand_l"]
    assert slid({}) == []


def test_what_slides_by_design_is_quiet() -> None:
    bob = [10.0, 11.0, 12.0, 11.0, 10.0]
    for joint in ("pelvis", "ik_foot_l", "upperarm_twist_l", "weapon", "jaw", "lip"):
        assert slid({joint: bob}) == [], joint


def test_a_stretch_is_not_a_slide() -> None:
    long = [10.0, 11.0, 12.0, 11.0, 10.0]
    assert slid({"shin_l": long, "foot_l": [each * 0.9 for each in long]}) == []
    other_way = [12.0, 11.0, 10.0, 11.0, 12.0]
    assert slid({"shin_l": long, "foot_l": other_way}) == ["shin_l", "foot_l"]


def test_issue_has_the_frames_and_the_cause() -> None:
    tracks = tracks_of({"hand_l": [10.0, 10.0, 14.0, 13.0, 10.0]})
    slide = bonecheck.slides(SKELETON, tracks, 100.0)[0]
    setup = Setup([1.0, 2.0, 3.0, 4.0, 5.0], [(0, 4)], 100.0, 1.0, 1, 24.0)
    issue = bonecheck.issue_of(slide, tracks, setup, "moved by a parentConstraint to ctrl")
    assert issue == {
        "type": "bone_length",
        "node": "hand_l",
        "parent": "lowerarm_l",
        "frames": [3, 4],
        "min": 10,
        "max": 14,
        "share": 0.4,
        "why": "moved by a parentConstraint to ctrl",
    }
