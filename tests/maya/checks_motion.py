"""`bmaya motion` as a measurement: joint angles, contacts, the cycle, the saved files."""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Callable
from typing import Any
from unittest import mock

from bmaya_bridge.handlers import _board
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of
from maya import cmds

FRAMES = 24
STRIDE = 96.0
STANCE = 0.625
LEG = (
    ("thigh", (9.0, 90.0, 0.0)),
    ("calf", (9.0, 50.0, 1.0)),
    ("foot", (9.0, 10.0, 0.0)),
    ("ball", (9.0, 2.0, 14.0)),
)
# The knee stands 1 forward of a line 80 long, so the leg is bent by this much at rest.
AT_REST = 2.0 * math.degrees(math.atan2(1.0, 40.0))


def build_skeleton(orient: str = "") -> None:
    """Hips with two legs that face +Z. `orient` names an axis order for cmds.joint, which
    changes where the local axes point and nothing else."""
    cmds.file(new=True, force=True)
    cmds.currentUnit(time="film", linear="cm")
    cmds.playbackOptions(minTime=0, maxTime=FRAMES, animationStartTime=0, animationEndTime=FRAMES)
    cmds.select(clear=True)
    cmds.joint(name="hips", position=(0, 95, 0))
    cmds.joint(name="spine", position=(0, 130, 0))
    for side, sign in (("l", 1.0), ("r", -1.0)):
        cmds.select("hips")
        for name, (x, y, z) in LEG:
            cmds.joint(name=f"{name}_{side}", position=(sign * x, y, z))
        if orient:
            chain = f"thigh_{side}"
            cmds.joint(chain, edit=True, orientJoint=orient, children=True, zeroScaleOrient=True)
    cmds.select(clear=True)


def bend(joint: str, degrees: float) -> None:
    """Turns a joint about the world's side axis from its rest, whatever its own axes are."""
    cmds.setAttr(f"{joint}.rotate", 0, 0, 0)
    cmds.rotate(degrees, 0, 0, joint, relative=True, worldSpace=True)


def key_angles(angles: dict[str, Callable[[float], float]]) -> None:
    """Keys every frame: positive swings a thigh forward and bends a knee."""
    for at in range(FRAMES + 1):
        cmds.currentTime(at)
        for joint, angle in angles.items():
            sign = 1.0 if joint.startswith("calf") else -1.0
            bend(joint, sign * angle(at / FRAMES))
            cmds.setKeyframe(joint, attribute="rotate")
        cmds.setKeyframe("hips", attribute="translateZ", value=STRIDE * at / FRAMES)
    cmds.currentTime(0)


def swing(offset: float = 0.0) -> Callable[[float], float]:
    return lambda phase: 5.0 + 20.0 * math.cos(2.0 * math.pi * (phase + offset))


def flex(offset: float = 0.0) -> Callable[[float], float]:
    return lambda phase: 30.0 - 30.0 * math.cos(2.0 * math.pi * (phase + offset))


def key_walk() -> None:
    key_angles({"thigh_l": swing(), "calf_l": flex(), "thigh_r": swing(0.5), "calf_r": flex(0.5)})


def by_name(report: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(item["name"], item["against"]): item for item in report["joints"]["items"]}


def saved(name: str, **params: object) -> dict[str, Any]:
    target = str(WORK_DIR / name).replace("\\", "/")
    result = call("get_motion", names="hips", save=target, **params)
    assert result["saved"]["path"] == target, result["saved"]
    with open(target, encoding="utf-8") as handle:
        return json.load(handle)


def angles(data: dict[str, Any], name: str) -> list[float]:
    return next(j["angle"] for j in data["joints"] if j["name"] == name and j["kind"] == "joint")


def near(first: list[float], second: list[float], off: float = 0.05) -> bool:
    return max(abs(a - b) for a, b in zip(first, second, strict=True)) < off


def check_motion_angles() -> str:
    build_skeleton()
    key_walk()
    cmds.currentTime(5)
    cmds.select("spine")
    cmds.file(modified=False)
    keys = cmds.keyframe("calf_l", query=True, keyframeCount=True)
    report = assert_read_only("get_motion", names="hips", loop=True, contacts="foot_l,foot_r")
    assert cmds.currentTime(query=True) == 5, "motion moved the current time"
    assert not cmds.file(query=True, modified=True), "motion marked the scene modified"
    assert cmds.keyframe("calf_l", query=True, keyframeCount=True) == keys

    joints = by_name(report)
    knee = joints["calf_l", "thigh_l"]
    assert (knee["min"], knee["max"]) == (0, 60), knee
    assert abs(knee["peak_speed"] - 30.0 * 2.0 * math.pi) < 4.0, knee
    assert knee["peak_at"] in (5, 6, 7, 17, 18, 19), knee
    hip = joints["thigh_r", "hips"]
    assert (hip["min"], hip["max"]) == (-15, 25), hip
    assert {("foot_l", "calf_l"), ("foot_l", "ground"), ("foot_r", "ground")} <= set(joints)
    assert report["joints"]["rest"] == "zero" and report["joints"]["total"] == 8
    return f"knee {knee['min']}..{knee['max']}, hip {hip['min']}..{hip['max']}, state kept"


def check_motion_same_for_any_orient() -> str:
    found = []
    for orient in ("", "xyz", "zxy", "yzx"):
        build_skeleton(orient)
        key_walk()
        report = saved(f"orient_{orient}.json", loop=True, contacts="foot_l,foot_r")
        found.append({j["name"] + j["kind"]: j for j in report["joints"]})
    first = found[0]
    for other in found[1:]:
        for name, joint in first.items():
            assert near(joint["angle"], other[name]["angle"]), name
            assert near(joint["axis"], other[name]["axis"], 1e-3), name
    assert near(first["calf_ljoint"]["axis"], first["calf_rjoint"]["axis"], 1e-3)
    return f"{len(first)} joints read the same with {len(found)} orients"


def foot_at(phase: float) -> tuple[float, float]:
    """How far the foot has gone in its stride, and how high: still, then swinging through."""
    share = (phase - STANCE) / (1.0 - STANCE)
    if share <= 0.0:
        return 0.0, 0.0
    gone = share - math.sin(2.0 * math.pi * share) / (2.0 * math.pi)
    return STRIDE * gone, 10.0 * math.sin(math.pi * share)


def walk_on_handles() -> None:
    """The hips go on evenly, an IK handle puts each foot down and a constraint keeps it flat."""
    start = -STANCE * STRIDE / 2.0
    for side, sign, offset in (("l", 1.0, 0.0), ("r", -1.0, 0.5)):
        handle = cmds.ikHandle(
            startJoint=f"thigh_{side}", endEffector=f"foot_{side}", solver="ikRPsolver"
        )[0]
        flat = cmds.group(empty=True, name=f"flat_{side}")
        cmds.orientConstraint(flat, f"foot_{side}", maintainOffset=True)
        for at in range(FRAMES + 1):
            landed = math.floor(at / FRAMES + offset) - offset
            along, height = foot_at(at / FRAMES - landed)
            place = (sign * 9.0, 10.0 + height, STRIDE * landed + along - start)
            for attr, value in zip("XYZ", place, strict=True):
                cmds.setKeyframe(handle, attribute=f"translate{attr}", time=at, value=value)
    for at in range(FRAMES + 1):
        cmds.setKeyframe("hips", attribute="translateY", time=at, value=88)
        cmds.setKeyframe("hips", attribute="translateZ", time=at, value=STRIDE * at / FRAMES)


def check_motion_ik_walk() -> str:
    build_skeleton("xyz")
    walk_on_handles()
    cmds.currentTime(3)
    cmds.file(modified=False)
    report = assert_read_only("get_motion", names="hips", loop=True, contacts="foot_l,foot_r")
    assert cmds.currentTime(query=True) == 3 and not cmds.file(query=True, modified=True)
    left, right = report["contacts"]["foot_l"], report["contacts"]["foot_r"]
    assert left["planted"] == [[0, 15]] and right["planted"] == [[0, 3], [12, 24]], (left, right)
    assert left["share"] == right["share"] == 0.62, (left, right)
    assert left["slide"] < 0.02 and right["slide"] < 0.02, (left, right)
    cycle = report["cycle"]
    assert (cycle["frames"], cycle["seconds"], cycle["stride"]) == (24, 1, STRIDE), cycle
    assert abs(cycle["leg"] - 80.0) < 0.1 and cycle["stride_to_leg"] == 1.2, cycle
    joints = by_name(report)
    sole = joints["foot_l", "ground"]
    assert (sole["min"], sole["max"], sole["peak_speed"]) == (0, 0, 0), sole

    data = saved("ik.json", loop=True, contacts="foot_l,foot_r")
    knee = angles(data, "calf_l")
    ankle = angles(data, "foot_l")
    hip = angles(data, "thigh_l")
    for at in (0, 6, 14, 20):
        cmds.currentTime(at)
        top, middle, end = (
            cmds.xform(name, query=True, worldSpace=True, translation=True)
            for name in ("thigh_l", "calf_l", "foot_l")
        )
        assert abs(knee[at] - (bent(top, middle, end) - AT_REST)) < 0.1, (at, knee[at])
        swung = math.degrees(math.atan2(middle[2] - top[2], top[1] - middle[1]))
        assert abs(hip[at] - (swung - AT_REST / 2.0)) < 0.1, (at, hip[at], swung)
        assert abs(ankle[at] + hip[at] - knee[at]) < 0.1, "the angles of a flat foot add up"
    return f"IK walk: stride {cycle['stride']}, knee {min(knee):.1f}..{max(knee):.1f}"


def check_motion_any_name_measures_the_same_body() -> str:
    """A locator, a group, the top joint and a joint deep inside, with the same contacts."""
    build_skeleton("xyz")
    walk_on_handles()
    handle = cmds.ls(type="ikHandle")[0]
    for at in range(6, 16):
        cmds.setKeyframe(handle, attribute="translateX", time=at, value=9.0 + min(at - 6, 5))
    cmds.parent("hips", cmds.spaceLocator(name="rig")[0])
    cmds.group("rig", name="holder")
    cmds.parent(cmds.polyCube(name="sword", height=400)[0], "ball_l")

    def report(names: str, **params: object) -> dict[str, Any]:
        found = assert_read_only("get_motion", names=names, loop=True, **params)
        slides = [item for item in found["issues"]["items"] if item["type"] == "foot_slide"]
        return {**found, "slides": slides}

    feet = {"contacts": "foot_l,foot_r"}
    first = report("hips", **feet)
    (slide,) = first["slides"]
    left = first["contacts"]["foot_l"]
    assert (slide["node"], slide["frames"]) == ("foot_l", [6, 11]), slide
    assert slide["slide"] == left["slide"] and abs(left["slide"] - 5.0) < 0.05, (slide, left)
    same = ("size", "limits", "contacts", "joints", "cycle", "slides")
    for names in ("rig", "holder", "spine", "foot_r", "hips,sword"):
        other = report(names, **feet)
        for key in same:
            assert other[key] == first[key], (names, key, other[key], first[key])

    alone, whole = report("hips"), report("rig")
    assert alone["nodes"]["total"] == 10 and whole["size"] == alone["size"] > 100, whole["size"]
    assert whole["nodes"] == alone["nodes"] and whole["loop"] == alone["loop"], whole["loop"]
    values = call("get_motion", names="rig", frames="0:4", attrs="tx")["values"]
    assert list(values["nodes"]) == ["rig"], values
    cmds.setKeyframe("rig", attribute="translateX", time=0, value=0)
    cmds.setKeyframe("rig", attribute="translateX", time=24, value=5)
    moving = report("rig")
    assert moving["nodes"]["total"] == 11 and moving["size"] == alone["size"], moving["nodes"]
    return f"size {first['size']} and a slide of {slide['slide']} by any of six names"


def check_motion_contacts_without_a_skeleton() -> str:
    build_skeleton()
    walk_on_handles()
    handles = cmds.ls(type="ikHandle")
    cmds.group(handles, name="controls")
    report = call("get_motion", names="controls", loop=True, contacts=",".join(handles))
    left, right = (report["contacts"][name] for name in handles)
    assert left["planted"] == [[0, 15]] and right["planted"] == [[0, 3], [12, 24]], (left, right)
    assert report["cycle"]["stride"] == STRIDE and "leg" not in report["cycle"], report["cycle"]
    return f"two IK handles walk {report['cycle']['stride']} a cycle"


def bent(top: list[float], middle: list[float], end: list[float]) -> float:
    upper, lower, whole = math.dist(top, middle), math.dist(middle, end), math.dist(top, end)
    cosine = (upper**2 + lower**2 - whole**2) / (2.0 * upper * lower)
    return 180.0 - math.degrees(math.acos(max(-1.0, cosine)))


def check_motion_constraint_drives_a_joint() -> str:
    build_skeleton("xyz")
    driver = cmds.group(empty=True, name="driver")
    cmds.delete(cmds.orientConstraint("calf_l", driver))
    cmds.orientConstraint(driver, "calf_l")
    for at in range(FRAMES + 1):
        cmds.setKeyframe(driver, attribute="rotate", time=at)
        cmds.rotate(60.0 / FRAMES, 0, 0, driver, relative=True, worldSpace=True)
    held = angles(saved("held.json", joints="calf_l"), "calf_l")
    assert near(held, [60.0 * at / FRAMES for at in range(FRAMES + 1)], 0.1), held
    return f"a constraint bends the knee to {held[-1]:.1f}"


def check_motion_rest_from_the_skin() -> str:
    build_skeleton()
    mesh = cmds.polyCube(width=30, height=120, depth=10)[0]
    cmds.move(0, 60, 0, mesh)
    skin = [joint for joint in cmds.ls(type="joint") if joint not in ("hips", "ball_l")]
    cmds.skinCluster(skin, mesh, toSelectedBones=True)
    key_walk()
    plain = by_name(call("get_motion", names="hips", contacts="foot_l,foot_r"))
    # Zero rotate values mean nothing now: only the skin knows the rest pose.
    for joint in ("thigh_l", "calf_l", "thigh_r", "calf_r"):
        cmds.cutKey(joint, attribute="rotate", clear=True)
        for at in range(FRAMES + 1):
            cmds.setKeyframe(joint, attribute="rotateZ", time=at, value=0)
        cmds.setAttr(joint + ".rotate", 0, 0, 0)
        cmds.setAttr(joint + ".jointOrientX", 20)
    report = call("get_motion", names="hips", contacts="foot_l,foot_r")
    assert report["joints"]["rest"] == "bind", report["joints"]
    knee = by_name(report)["calf_l", "thigh_l"]
    assert abs(knee["min"] - 20) < 0.2 and abs(knee["max"] - 20) < 0.2, knee
    assert (plain["calf_l", "thigh_l"]["min"], plain["calf_l", "thigh_l"]["max"]) == (0, 60)
    return "a knee 20 off the bind pose reads 20"


def check_motion_without_cycle_or_contacts() -> str:
    build_skeleton()
    key_walk()
    report = call("get_motion", names="hips")
    assert "cycle" not in report and "contacts" not in report, sorted(report)
    names = {item["name"] for item in report["joints"]["items"]}
    assert names == {"thigh_l", "calf_l", "thigh_r", "calf_r"}, names
    still = call("get_motion", names="spine", frames="0:4")
    assert "joints" not in still or still["joints"]["total"] <= 8, still
    loop = call("get_motion", names="hips", loop=True)
    assert loop["cycle"]["frames"] == 24 and "leg" not in loop["cycle"], loop["cycle"]

    cmds.file(new=True, force=True)
    door = cmds.group(empty=True, name="door", parent=cmds.group(empty=True, name="frame"))
    cmds.setAttr("frame.rotateY", 30)
    cmds.setKeyframe(door, attribute="rotateY", time=0, value=0)
    cmds.setKeyframe(door, attribute="rotateY", time=10, value=-90)
    opened = call("get_motion", names="door", frames="0:10")["joints"]["items"]
    assert [(item["name"], item["against"]) for item in opened] == [("door", "frame")], opened
    assert opened[0]["max"] - opened[0]["min"] == 90, opened
    ball = cmds.polySphere(name="ball")[0]
    cmds.setKeyframe(ball, attribute="translateY", time=0, value=0)
    cmds.setKeyframe(ball, attribute="translateY", time=10, value=20)
    bounce = call("get_motion", names="ball", frames="0:10", contacts="ball", loop=True)
    assert bounce["cycle"]["stride"] == 0 and "leg" not in bounce["cycle"], bounce["cycle"]
    return "no cycle, no contacts, a door and a ball all measured"


def check_motion_picks_and_saves() -> str:
    build_skeleton()
    key_walk()
    chosen = call("get_motion", names="hips", joints="calf_*", contacts="foot_l,foot_r")
    assert {item["name"] for item in chosen["joints"]["items"]} == {"calf_l", "calf_r"}
    target = WORK_DIR / "deep" / "walk.csv"
    cmds.file(modified=False)
    result = assert_read_only(
        "get_motion",
        names="hips",
        loop=True,
        contacts="foot_l,foot_r",
        save=str(target).replace("\\", "/"),
    )
    assert not cmds.file(query=True, modified=True), "--save marked the scene modified"
    assert result["saved"]["frames"] == 25 and result["saved"]["size"] > 1000
    with open(target, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 25 and rows[12]["frame"] == "12.0" and rows[12]["time_s"] == "0.5"
    assert abs(float(rows[12]["calf_l_deg"]) - 60.0) < 0.05, rows[12]
    assert {"calf_l_deg_s", "foot_l_ground_deg", "foot_l_height_cm", "phase"} <= set(rows[0])
    data = saved("walk.json", loop=True, contacts="foot_l,foot_r")
    assert data["format"] == "bmaya-motion" and data["loop"] is True
    assert len(data["frames"]) == 25 and len(data["contacts"][0]["leg"]["points"]) == 25

    cmds.currentUnit(linear="m")
    metres = call("get_motion", names="hips", loop=True, contacts="foot_l,foot_r")
    cmds.currentUnit(linear="cm")
    assert metres["cycle"]["leg"] == 0.8002 and metres["unit"] == "m", metres["cycle"]
    expect_error("get_motion", "--frames A:B", names="hips", frames="0:24:6", joints="calf_l")
    expect_error("get_motion", "bmaya scene", names="hips", joints="nobody")
    return f"csv with {len(rows[0])} columns, json, metres"


def check_motion_says_when_a_file_cannot_be_written() -> str:
    build_skeleton()
    key_walk()
    folder = WORK_DIR / "held"
    folder.mkdir()
    for name in ("walk.csv", "walk.json"):
        target = folder / name
        target.write_text("before", encoding="utf-8")
        with open(target, encoding="utf-8"):
            path = str(target).replace("\\", "/")
            expect_error("get_motion", "another program", names="hips", save=path)
        assert target.read_text(encoding="utf-8") == "before"
    inside = str(folder / "walk.csv" / "deeper.json").replace("\\", "/")
    expect_error("get_motion", "Cannot write", names="hips", save=inside)
    left = sorted(path.name for path in folder.iterdir())
    assert left == ["walk.csv", "walk.json"], left
    return "a file held open keeps what it had and leaves nothing beside it"


def check_motion_rest_of_every_skeleton() -> str:
    build_skeleton()
    mesh = cmds.polyCube(width=30, height=120, depth=10)[0]
    cmds.move(0, 60, 0, mesh)
    cmds.skinCluster("hips", "thigh_l", "calf_l", mesh, toSelectedBones=True)
    key_walk()
    door = cmds.group(empty=True, name="door", parent=cmds.group(empty=True, name="frame"))
    cmds.setKeyframe(door, attribute="rotateY", time=0, value=0)
    cmds.setKeyframe(door, attribute="rotateY", time=10, value=-90)
    asked = {"names": "hips", "frames": "0:24"}
    rests = {
        joints: call("get_motion", joints=joints, **asked)["joints"]["rest"]
        for joints in ("calf_l", "door", "calf_l,door", "door,calf_l")
    }
    assert rests.pop("calf_l") == "bind" and rests.pop("door") == "zero", rests
    assert set(rests.values()) == {"bind, zero"}, rests
    return "a knee and a door say both poses they count from"


def check_motion_measures_the_whole_range() -> str:
    build_skeleton()
    key_walk()
    asked = {"loop": True, "contacts": "foot_l,foot_r"}
    plain = saved("whole.json", **asked)
    added = call("edit_clip", name="part", add="6:12")
    assert added["range"] == [6, 12], added
    parted = saved("parted.json", **asked)
    for name in ("joints", "contacts", "cycle"):
        assert parted[name] == plain[name], name
    return "a clip over a part of the range changes no number"


def check_motion_in_metres() -> str:
    build_skeleton()
    key_walk()
    asked = {"names": "hips", "loop": True, "contacts": "foot_l,foot_r"}
    cm = call("get_motion", **asked)
    cmds.currentUnit(linear="m")
    metres = call("get_motion", **asked)
    cmds.currentUnit(linear="cm")
    for foot in ("foot_l", "foot_r"):
        for name in ("slide", "lowest"):
            here, there = metres["contacts"][foot][name], cm["contacts"][foot][name]
            assert abs(100.0 * here - there) < 0.011, (foot, name, here, there)
    assert abs(100.0 * metres["cycle"]["leg"] - cm["cycle"]["leg"]) < 0.011, metres["cycle"]
    walked = [report["nodes"]["items"][0]["path"] for report in (metres, cm)]
    assert abs(100.0 * walked[0] - walked[1]) < 0.011, walked
    return f"a slide of {metres['contacts']['foot_l']['slide']} m is not rounded away"


def row_after(words: list[str], name: str, head: str) -> list[str]:
    """The cells of a table's row: they are written one after another, the name first."""
    at = words.index(name, words.index(head))
    return words[at + 1 : at + 6]


def check_motion_sheet_says_the_same() -> str:
    """The sheet, the reply and both saved files hold the same numbers."""
    build_skeleton("xyz")
    walk_on_handles()
    cmds.setKeyframe("flat_l", attribute="rotateX", time=0, value=0)
    cmds.setKeyframe("flat_l", attribute="rotateX", time=9, value=7.77)
    cmds.setKeyframe("flat_l", attribute="rotateX", time=24, value=0)
    cmds.file(modified=False)
    asked = {"names": "hips", "loop": True, "contacts": "foot_l,foot_r"}
    plain = call("get_motion", **asked)
    data = saved("same.json", loop=True, contacts="foot_l,foot_r")
    table = WORK_DIR / "same.csv"
    write = _board.Board.text
    with mock.patch.object(_board.Board, "text", autospec=True, side_effect=write) as written:
        target = str(table).replace("\\", "/")
        report = assert_read_only("get_motion", image=True, save=target, **asked)
    words = [line.args[3] for line in written.call_args_list]
    assert not cmds.file(query=True, modified=True), "-o marked the scene modified"
    size = report.pop("width"), report.pop("height")
    assert size == (1920, 1080) and pixels_of(report.pop("path")).shape == (1080, 1920, 3)
    assert report.pop("at") == 0
    report.pop("saved")
    assert report == plain, "-o changed the numbers of the reply"
    with open(table, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    for joint, whole in zip(report["joints"]["items"], data["joints"], strict=True):
        ground = joint["against"] == "ground"
        column = f"{joint['name']}_ground_deg" if ground else f"{joint['name']}_deg"
        angles_in_table = [float(row[column]) for row in rows]
        speeds = [abs(float(row[column + "_s"])) for row in rows if row.get(column + "_s")]
        label = joint["name"] + (" tilt" if ground else "")
        cells = row_after(words, label, "peak °/s")
        for values in (whole["angle"], angles_in_table):
            assert round(min(values), 1) == joint["min"], (joint, min(values))
            assert round(max(values), 1) == joint["max"], (joint, max(values))
        assert round(max(abs(value) for value in whole["speed"])) == joint["peak_speed"], joint
        assert not speeds or round(max(speeds)) == joint["peak_speed"], joint
        assert cells[0].replace("−", "-") == f"{joint['min']:.1f}°", (joint, cells)
        assert cells[1].replace("−", "-") == f"{joint['max']:.1f}°", (joint, cells)
        assert cells[3:] == [str(joint["peak_speed"]), str(joint["peak_at"])], (joint, cells)

    for contact in data["contacts"]:
        entry = report["contacts"][contact["name"]]
        cells = row_after(words, contact["name"], "Contact")
        assert cells[0] == f"{entry['share']:.0%}" and round(contact["share"], 2) == entry["share"]
        assert float(cells[2]) == entry["slide"] == round(max(contact["slide"]), 2), cells
        assert contact["planted"] == entry["planted"], (contact["planted"], entry)
    footer = " ".join(line for line in words if line.startswith(("cycle ", "stride ", "leg ")))
    cycle = report["cycle"]
    for name in ("frames", "seconds", "stride", "leg", "stride_to_leg"):
        assert str(cycle[name]) in footer, (name, cycle, footer)
    assert round(data["cycle"]["stride"], 2) == cycle["stride"]
    return f"{len(data['joints'])} joints, 2 contacts and the cycle agree in 4 places"


def check_motion_sheet_refuses() -> str:
    build_skeleton()
    cmds.setKeyframe("hips", attribute="translateY", time=0, value=95)
    cmds.setKeyframe("hips", attribute="translateY", time=24, value=100)
    plain = call("get_motion", names="hips")
    assert "joints" not in plain, plain
    expect_error("get_motion", "--joints", names="hips", image=True)
    named = call("get_motion", names="hips", image=True, joints="calf_l", max_size=2880)
    assert (named["width"], named["height"]) == (2880, 1620), named
    key_walk()
    expect_error("get_motion", "--frames A:B", names="hips", image=True, frames="0:24:6")
    return "no angles and uneven frames say what to pass"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("motion angles", check_motion_angles),
    ("motion any orient", check_motion_same_for_any_orient),
    ("motion ik walk", check_motion_ik_walk),
    ("motion any name", check_motion_any_name_measures_the_same_body),
    ("motion without a skeleton", check_motion_contacts_without_a_skeleton),
    ("motion constraint", check_motion_constraint_drives_a_joint),
    ("motion rest from the skin", check_motion_rest_from_the_skin),
    ("motion without cycle or contacts", check_motion_without_cycle_or_contacts),
    ("motion picks and saves", check_motion_picks_and_saves),
    ("motion file held open", check_motion_says_when_a_file_cannot_be_written),
    ("motion rest of every skeleton", check_motion_rest_of_every_skeleton),
    ("motion whole range", check_motion_measures_the_whole_range),
    ("motion in metres", check_motion_in_metres),
    ("motion sheet says the same", check_motion_sheet_says_the_same),
    ("motion sheet refuses", check_motion_sheet_refuses),
]
