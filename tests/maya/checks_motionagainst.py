"""`bmaya motion --against`: a clip against other clips and saved reports, in words and drawn."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any
from unittest import mock

import motion_sample
import numpy as np
from bmaya_bridge import motioncompare, motionlayout, motionreport
from bmaya_bridge.handlers import _board, _motionsheet
from bmaya_bridge.motioncompare import Sample
from checks_motion import (
    STRIDE,
    bend,
    build_skeleton,
    by_name,
    flex,
    key_walk,
    swing,
    walk_on_handles,
)
from checks_motionsheet import CLOSE, part
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of
from maya import cmds

FEET = "foot_l,foot_r"
WALK = {"names": "hips", "loop": True, "contacts": FEET}
KNEE = ("calf_l", "thigh_l")
HIP = ("thigh_r", "hips")
LEG = 2.0 * math.hypot(40.0, 1.0)


def mark(name: str, first: int, last: int) -> None:
    cmds.loadPlugin("timeSliderBookmark", quiet=True)
    node = cmds.createNode("timeSliderBookmark", name=f"mark_{name}")
    cmds.setAttr(f"{node}.name", name, type="string")
    cmds.setAttr(f"{node}.timeRangeStart", first)
    cmds.setAttr(f"{node}.timeRangeStop", last)


def key_clip(name: str, first: int, count: int, knee: float) -> None:
    """A walk of `count` frames from `first` on, its knees bent `knee` times as far."""
    moves = {"thigh_l": swing(), "calf_l": flex(), "thigh_r": swing(0.5), "calf_r": flex(0.5)}
    for at in range(count + 1):
        cmds.currentTime(first + at)
        for joint, angle in moves.items():
            turn = angle(at / count)
            bend(joint, knee * turn if joint.startswith("calf") else -turn)
            cmds.setKeyframe(joint, attribute="rotate")
        cmds.setKeyframe("hips", attribute="translateZ", value=STRIDE * at / count)
    cmds.currentTime(0)
    mark(name, first, first + count)


def turn_more(joint: str, degrees: float, frames: range) -> None:
    """An edit: the joint turned further about the world's side axis on some frames."""
    for at in frames:
        cmds.currentTime(at)
        cmds.rotate(degrees, 0, 0, joint, relative=True, worldSpace=True)
        cmds.setKeyframe(joint, attribute="rotate")
    cmds.currentTime(0)


def save(name: str, **params: object) -> str:
    target = str(WORK_DIR / name).replace("\\", "/")
    call("get_motion", save=target, **{**WALK, **params})
    return target


def compared(against: str, **params: object) -> dict[str, Any]:
    return call("get_motion", against=against, **{**WALK, **params})["against"]


def check_against_a_clip() -> str:
    build_skeleton()
    key_clip("walk", 0, 24, 1.0)
    key_clip("slow", 100, 48, 0.8)
    cmds.currentTime(5)
    cmds.select("spine")
    cmds.file(modified=False)
    asked = {"names": "hips", "loop": True}
    found = assert_read_only("get_motion", clip="walk", against="slow", **asked)["against"]
    assert cmds.currentTime(query=True) == 5, "--against moved the current time"
    assert not cmds.file(query=True, modified=True), "--against marked the scene modified"

    sample = found["samples"][0]
    assert (sample["name"], sample["range"], sample["skeleton"]) == ("slow", [100, 148], "same")
    joints = by_name(found)
    knee = joints[KNEE]
    assert (knee["off"], knee["at"], knee["sample"]["max"]) == (12, 12, 48), knee
    assert "max" in knee["outside"] and "peak_speed" in knee["outside"], knee
    assert joints[HIP]["off"] == 0 and "shift" not in joints[HIP], joints[HIP]
    cycle = found["cycle"]
    assert cycle["sample"]["frames"] == 48 and cycle["outside"] == ["frames", "seconds"], cycle

    both = compared("slow,walk", frames="0:24", contacts="")
    knee = by_name(both)[KNEE]
    assert knee["sample"]["max"] == [48, 60] and knee["off"] == 0, knee
    return "a walk twice as long by phase, two of them as a range, the scene kept"


def check_against_itself_before_an_edit() -> str:
    build_skeleton("xyz")
    key_clip("walk", 0, 24, 1.0)
    before = save("before.json", clip="walk")
    turn_more("calf_l", 7.0, range(15, 19))
    turn_more("thigh_r", 6.0, range(25))
    found = compared(before, clip="walk")
    joints = by_name(found)
    knee, hip = joints[KNEE], joints[HIP]
    assert (knee["off"], knee["at"], knee["mean"]) == (7, 15, 1.1), knee
    assert (hip["off"], hip["mean"]) == (-6, 6) and "shift" not in hip, "a pose off all the time"
    assert joints["calf_r", "thigh_r"]["off"] == 0, joints
    sample = found["samples"][0]
    assert (sample["name"], sample["clip"]) == ("before.json", "walk"), sample
    return f"the knee {knee['off']} off at {knee['at']}, the hip {hip['off']} off all the time"


def check_against_feet_and_units() -> str:
    build_skeleton("xyz")
    walk_on_handles()
    before = save("steps.json", frames="0:24")
    for at in range(25):
        cmds.currentTime(at)
        cmds.setKeyframe("hips", attribute="translateY", time=at, value=86)
    cmds.currentUnit(linear="m")
    found = compared(before, frames="0:24")
    cmds.currentUnit(linear="cm")
    assert found["cycle"]["sample"]["stride"] == STRIDE / 100.0, found["cycle"]
    assert "outside" not in found["cycle"], found["cycle"]
    assert found["samples"][0]["skeleton"] == "same", "the unit made it another skeleton"
    assert found["contacts"]["foot_l"]["sample"]["planted"] == [[0, 15]], found["contacts"]
    assert found["contacts"]["foot_r"]["sample"]["planted"] == [[0, 3], [12, 24]]
    lower = by_name(found)[KNEE]
    # The foot lands 30 ahead of the hip joint, which goes from 73 above the ankle to 71.
    knees = [2.0 * math.acos(math.hypot(height, 30.0) / LEG) for height in (73.0, 71.0)]
    assert lower["at"] == 0, lower
    assert abs(lower["off"] - math.degrees(knees[1] - knees[0])) < 0.1, lower
    return f"hips 2 cm lower bend the knee {lower['off']} more, a file in cm read in m"


def rename_skeleton() -> None:
    """The same walk on other proportions, other names and a rest pose with bent knees."""
    for side in "lr":
        cmds.setAttr(f"calf_{side}.translateY", 1.4 * cmds.getAttr(f"calf_{side}.translateY"))
        turn_more(f"calf_{side}", -10.0, range(25))
        for old, new in (("thigh", "upleg"), ("calf", "shin"), ("foot", "ankle")):
            cmds.rename(f"{old}_{side}", f"{new}_{side}")
    cmds.rename("spine", "chest")


def check_against_another_skeleton() -> str:
    build_skeleton()
    key_walk()
    rename_skeleton()
    other = save("other.json", frames="0:24", contacts="ankle_l,ankle_r")
    build_skeleton("yzx")
    key_walk()
    cmds.setKeyframe("spine", attribute="rotateX", time=0, value=0)
    cmds.setKeyframe("spine", attribute="rotateX", time=9, value=20)
    found = compared(other, frames="0:24", joints="spine,thigh_*,calf_*")
    sample = found["samples"][0]
    assert sample["skeleton"] == "other" and sample["no_pair"]["items"] == ["spine"], sample
    knee = by_name(found)[KNEE]
    assert (knee["pair"], knee["shift"], knee["off"]) == ("shin_l", 10, 0), knee
    assert by_name(found)[HIP]["shift"] == 0, found["joints"]
    return "the means are lined up and told, a joint without a pair is named"


def check_against_refuses() -> str:
    build_skeleton()
    key_clip("walk", 0, 24, 1.0)
    before = save("before.json", clip="walk")
    with open(before, encoding="utf-8") as handle:
        data = json.load(handle)
    foreign = WORK_DIR / "foreign.json"
    foreign.write_text(json.dumps({**data, "version": 99}), encoding="utf-8")
    broken = WORK_DIR / "broken.json"
    broken.write_text("{]", encoding="utf-8")
    cases = [
        (str(WORK_DIR / "nobody.json"), "There is no file"),
        (str(foreign), "99"),
        (str(broken), "cannot be compared"),
        ("nobody", "No clip named 'nobody'"),
        ("walk", "the clip itself"),
    ]
    for name, words in cases:
        expect_error("get_motion", words, clip="walk", against=name, **WALK)
    expect_error("get_motion", "evenly spaced", names="hips", frames="0:24:6", against=before)
    expect_error("get_motion", "--loop", names="hips", contacts=FEET, clip="walk", against=before)
    expect_error("get_motion", "--joints", names="spine", frames="0:24", loop=True, against=before)
    return f"{len(cases) + 3} bad samples say what to pass"


def words_of(**params: object) -> tuple[dict[str, Any], list[str]]:
    """The reply with a sheet, and every text on that sheet in the order it was written."""
    write = _board.Board.text
    with mock.patch.object(_board.Board, "text", autospec=True, side_effect=write) as written:
        result = call("get_motion", image=True, **{**WALK, **params})
    return result, [line.args[3] for line in written.call_args_list]


def signed(value: float) -> str:
    return f"{value:.1f}°".replace("-", "−")


def check_against_sheet_says_the_same() -> str:
    build_skeleton()
    key_clip("walk", 0, 24, 1.0)
    key_clip("slow", 100, 48, 0.8)
    key_clip("low", 200, 32, 0.9)
    result, words = words_of(clip="walk", against="slow")
    for joint in result["against"]["joints"]["items"]:
        label = joint["name"] + (" tilt" if joint["against"] == "ground" else "")
        row = words[words.index(label, words.index("off by")) :][:12]
        off = ("+" if joint["off"] > 0 else "") + signed(joint["off"])
        numbers = joint["sample"]
        wanted = [off, signed(numbers["min"]), signed(numbers["max"]), str(numbers["peak_speed"])]
        assert set(wanted) <= set(row), (joint, row)
        assert "at" not in joint or str(joint["at"]) in row, (joint, row)
    cycle = result["against"]["cycle"]["sample"]
    assert f"({cycle['frames']}, {cycle['seconds']})" in words, (cycle, words[-12:])

    _, words = words_of(clip="slow", against="walk", loop=False)
    assert any("walk lasts to frame 124." in line for line in words), words[-12:]

    result, words = words_of(clip="walk", against="slow,low")
    low, high = by_name(result["against"])[KNEE]["sample"]["max"]
    assert f"{low:.1f}–{high:.1f}°" in words, (low, high)
    return f"{len(result['against']['joints']['items'])} joints agree in the table and the reply"


def blue(pixels: np.ndarray) -> np.ndarray:
    return pixels[..., 2] - pixels[..., 0] > 30


def drawn(report: motionreport.Report, samples: list[Sample], stage: bool = False) -> tuple:
    beside = motioncompare.compare(report, samples) if samples else None
    plan = motionlayout.plan(report, stage, beside)
    path = str(WORK_DIR / "against.png")
    assert _motionsheet.draw(report, plan).save(path)
    return plan, pixels_of(path)


def check_against_curves() -> str:
    """Samples go through their values, the clip over them, and only calves have one apart."""
    walk = motion_sample.walk()
    for stage in (False, True):
        plan, pixels = drawn(walk, [Sample("low", motion_sample.walk(knee_scale=0.6))], stage)
        for match, plot in zip(plan.compared.joints, plan.angles, strict=True):
            colored = blue(part(pixels, plot.rect)).any()
            assert colored == match.joint.name.startswith("calf"), match.joint.name
        match, plot = plan.compared.joints[1], plan.angles[1]
        for color, values in (
            (_board.SAMPLE, match.angle.middle),
            (_board.CLIP, walk.joints[1].angle),
        ):
            for at in (6, 14, 25):
                x, y = round(plot.x(plan.axis.place(at))), round(plot.y(values[at]))
                near = pixels[y - 1 : y + 2, x - 1 : x + 2].reshape(-1, 3)
                off = np.abs(near - color).max(axis=1).min()
                assert off < CLOSE, f"no line of {color} at frame {at}, {off} off"

    samples = [
        Sample(f"s{scale}", motion_sample.walk(knee_scale=scale)) for scale in (0.5, 0.6, 0.8)
    ]
    plan, pixels = drawn(walk, samples)
    match, plot = plan.compared.joints[1], plan.angles[1]
    x = round(plot.x(plan.axis.place(25)))
    for low, high in (
        (match.angle.low, match.angle.middle),
        (match.angle.middle, match.angle.high),
    ):
        inside = pixels[round(plot.y((low[25] + high[25]) / 2.0)), x]
        assert blue(inside) and np.abs(inside - _board.SAMPLE).max() > CLOSE, inside
    above = pixels[round(plot.y(match.angle.high[25])) - 4, x]
    assert not blue(above), "the range goes past the highest sample"
    return "one sample is a line, three are a range with a middle, under the clip"


def check_against_nothing() -> str:
    build_skeleton()
    key_clip("walk", 0, 24, 1.0)
    key_clip("slow", 100, 48, 0.8)
    result, words = words_of(clip="walk")
    assert "against" not in result, sorted(result)
    told = [line for line in words if any(w in line for w in ("sample", "blue", "off by", "slow"))]
    assert not told, told
    assert not blue(pixels_of(result["path"])).any(), "something is blue with no sample"
    reply = json.dumps(result)
    assert not any(word in reply for word in ('"sample', '"outside"', "norm", "slow")), reply
    return "no sample, no range and no blue until one is named"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("motionagainst a clip", check_against_a_clip),
    ("motionagainst itself before an edit", check_against_itself_before_an_edit),
    ("motionagainst feet and units", check_against_feet_and_units),
    ("motionagainst another skeleton", check_against_another_skeleton),
    ("motionagainst refuses", check_against_refuses),
    ("motionagainst sheet says the same", check_against_sheet_says_the_same),
    ("motionagainst curves", check_against_curves),
    ("motionagainst nothing", check_against_nothing),
]
