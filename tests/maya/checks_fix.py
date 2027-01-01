"""`bmaya skin --fix`: a spoiled place gets its weights back from the skin round it."""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import body_sample
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import numpy as np
from bmaya_bridge import bendreport
from body_sample import Sample
from checks_bend import build, set_weights, with_helper
from harness import WORK_DIR, call, expect_error
from maya import cmds

from bmaya_cli import cli

ARMPIT = {"zone": "shoulder_l:under", "grow": "12"}
ARM = ["upperarm_l", "clavicle_l", "chest", "spine_02", "spine_01"]
GROIN = {"zone": "hip_l:inner", "grow": "10"}
LEG = ["thigh_l", "pelvis"]


def torn_groin(sample: Sample) -> Sample:
    """The skin inside the thigh stays with the pelvis."""
    offsets = body_sample.off_joint(sample, "thigh_l")
    inner = (np.linalg.norm(offsets, axis=1) < 14.0) & (offsets[:, 0] < -4.0)
    return body_sample.given_to(sample, "_l", inner.astype(float), {"pelvis": 1.0})


def torn_both(sample: Sample) -> Sample:
    """Each armpit stays with the chest."""
    left = body_sample.torn_armpit(sample)
    offsets = body_sample.off_joint(sample, "upperarm_r")
    under = (np.linalg.norm(offsets, axis=1) < 12.0) & (offsets[:, 1] < -4.0)
    return body_sample.given_to(left, "_r", under.astype(float), {"chest": 1.0})


def weights(name: str = "body", cluster: str = "body_skin") -> tuple[np.ndarray, list[str]]:
    selection = om.MSelectionList().add(cluster).add(name)
    fn = oma.MFnSkinCluster(selection.getDependNode(0))
    path = selection.getDagPath(1)
    path.extendToShape()
    flat, width = fn.getWeights(path, om.MObject())
    joints = [joint.partialPathName() for joint in fn.influenceObjects()]
    return np.array(flat).reshape(-1, width), joints


def fix(bones: list[str], **params: object) -> dict[str, Any]:
    return call("fix_skin", name="body", bones=",".join(bones), **params)


def place_score(place: str) -> float:
    """Of this side alone: a row of `places` tells the worse of both."""
    file = WORK_DIR / "place_score.json"
    call("get_skin_bend", name="body", save=str(file))
    report = bendreport.from_dict(json.loads(file.read_text(encoding="utf-8")))
    return bendreport.shown("score", bendreport.place_scores(report)[place])


def mended(score: dict[str, float], healthy: float) -> float:
    """How much of the damage a fix took away, 1 for all of it."""
    assert score["was"] > 2.0 * healthy, (healthy, score)
    return (score["was"] - score["now"]) / (score["was"] - healthy)


def assert_kept(before: np.ndarray, after: np.ndarray, bones: list[str], most: int) -> np.ndarray:
    """The rows that changed: nobody but these bones holds them, and they add up to 1."""
    joints = weights()[1]
    changed = np.abs(after - before).max(axis=1) > 0.0
    others = [index for index, joint in enumerate(joints) if joint not in bones]
    assert (after[changed][:, others] == 0.0).all(), "another joint got weight in the zone"
    assert np.abs(after[changed].sum(axis=1) - 1.0).max() < 1e-9
    assert (after[changed] > 0.0).sum(axis=1).max() <= most
    return changed


def check_spoiled_places_come_back() -> str:
    build(body_sample.body())
    told = []
    for spoil, place, bones, params in (
        (body_sample.torn_armpit, "shoulder_l", ARM, ARMPIT),
        (torn_groin, "hip_l", LEG, GROIN),
    ):
        set_weights(body_sample.body())
        healthy = place_score(place)
        set_weights(spoil(body_sample.body()))
        before = weights()[0]
        found = fix(bones, **params)
        after = weights()[0]

        score = found["poses"]["score"][place]
        assert mended(score, healthy) > 0.95, (healthy, score)
        changed = assert_kept(before, after, bones, found["most_per_vertex"])
        assert changed.sum() == found["changed"] <= found["zone"]["verts"], found["zone"]
        assert found["most_per_vertex"] <= 4, found
        border = found["border"]
        assert border["now"] < 0.5 and "others" not in border, border
        assert "--bend" in found["next"], found["next"]

        cmds.undo()
        assert (weights()[0] == before).all(), "one undo did not bring every weight back"
        cmds.redo()
        assert (weights()[0] == after).all(), "redo did not repeat the fix"
        told.append(f"{place} {score['was']} to {score['now']} (was {healthy} unspoiled)")
    return ", ".join(told)


def check_zones_and_pins() -> str:
    spoiled = body_sample.torn_armpit(body_sample.body())
    build(spoiled)
    before = weights()[0]
    bad = np.flatnonzero(np.abs(spoiled.weights - body_sample.body().weights).max(axis=1) > 0.05)
    pinned = bad[:4]
    text = "vtx:" + ",".join(map(str, bad))
    pins = "vtx:" + ",".join(map(str, pinned))

    found = fix(ARM, zone=text, pin=pins)
    after = weights()[0]
    changed = np.flatnonzero(np.abs(after - before).max(axis=1) > 0.0)
    assert changed.tolist() == bad[4:].tolist(), "the zone is not the vertices that were named"
    assert (after[pinned] == before[pinned]).all(), "a pinned vertex moved"
    assert found["zone"]["pinned"] == 4 and found["zone"]["verts"] == len(bad) - 4, found["zone"]

    cmds.undo()
    fix(ARM, zone=text)
    free = weights()[0]
    cmds.undo()
    cmds.select([f"body.vtx[{index}]" for index in bad], "head")
    fix(ARM, zone="selection")
    assert (weights()[0] == free).all(), "a selection is another zone than the same numbers"
    assert "body.vtx" in str(cmds.ls(selection=True)), "the selection is gone"

    cmds.undo()
    cmds.select("body.f[0]")
    face = cmds.polyListComponentConversion("body.f[0]", toVertex=True)
    count = len(cmds.ls(face, flatten=True))
    both = fix(["pelvis"], zone="selection + vtx:900 + near:head:8")["zone"]["verts"]
    alone = fix(["head", "neck"], zone="near:head:8")["zone"]["verts"]
    assert both == count + 1 + alone, (both, count, alone)
    return f"{len(bad)} vertices by number and by selection alike, 4 pinned kept"


def check_the_other_side() -> str:
    build(body_sample.body())
    healthy = place_score("shoulder_l")
    set_weights(torn_both(body_sample.body()))
    before, joints = weights()
    fix(ARM, **ARMPIT)
    right = body_sample.body().points[:, 0] < -20.0
    assert (weights()[0][right] == before[right]).all(), "the right side changed unasked"
    cmds.undo()

    found = fix(ARM, **ARMPIT, mirror="x")
    after = weights()[0]
    scores = found["poses"]["score"]
    left, other = scores["shoulder_l"], scores["shoulder_r"]
    assert min(mended(left, healthy), mended(other, healthy)) > 0.95, (healthy, scores)
    assert abs(left["now"] - other["now"]) < 0.2, scores
    assert (after[right][:, joints.index("upperarm_l")] == 0.0).all()
    assert (after[right][:, joints.index("upperarm_r")] > 0.0).any()
    cmds.undo()
    assert (weights()[0] == before).all(), "both sides are not one step of undo"

    # Both hips take in the same pelvis: the two zones are one.
    set_weights(torn_groin(body_sample.body()))
    legs = fix(LEG, **GROIN, mirror="x=0")
    assert {"thigh_l", "thigh_r", "pelvis"} <= legs["bones"].keys(), legs["bones"]
    expect_error("fix_skin", "--mirror x=12.5", name="body", **ARMPIT, bones="chest", mirror="x=90")

    build(body_sample.renamed(body_sample.body(), {"upperarm_r": "wing"}))
    expect_error("fix_skin", "other side", name="body", **ARMPIT, bones="upperarm_l", mirror="x")
    return f"right {other['was']} to {other['now']}, left {left['was']} to {left['now']}"


def grown_together(sample: Sample) -> Sample:
    """The thighs of the figure are tubes apart: a strip of skin joins them, as in a body."""
    middles = []
    for joint, inward in (("thigh_l", -1.0), ("thigh_r", 1.0)):
        offsets = body_sample.off_joint(sample, joint)
        held = sample.weights[:, sample.names.index(joint)] > 0.1
        near = np.flatnonzero(held & (np.linalg.norm(offsets, axis=1) < 12.0))
        aside = np.abs(offsets[near][:, 1:]).sum(axis=1)
        middles.append(int(near[np.argmin(aside - inward * offsets[near][:, 0])]))
    left, right = middles
    corners = list(sample.corners)
    for ring in range(-3, 3):
        corners += [left + ring, right + ring, right + ring + 1, left + ring + 1]
    return sample._replace(counts=[*sample.counts, *[4] * 6], corners=corners)


def check_the_other_leg_is_left_alone() -> str:
    build(torn_groin(grown_together(body_sample.body())))
    before, joints = weights()
    right = joints.index("thigh_r")
    hint = expect_error("fix_skin", "leave them out", name="body", **GROIN).hint
    own, _, strangers = hint.partition(", the one that holds most first")
    assert "thigh_l" in own and "thigh_r" not in own and "thigh_r" in strangers, hint

    found = fix(LEG, **GROIN)
    after = weights()[0]
    held = before[:, right] > 0.5
    assert (after[held] == before[held]).all(), "the zone widened over the crotch"
    border = found["border"]
    assert border["other_side"] > 0.5 and "others" not in border, border
    score = found["poses"]["score"]["hip_l"]
    assert score["now"] < score["was"] and "thigh_r" not in found["next"], found
    cmds.undo()

    # The damage goes on in the other leg: widening never gets there, so the reply says how.
    offsets = body_sample.off_joint(body_sample.body(), "thigh_r")
    inside = held & (offsets[:, 0] > 4.0)
    torn = before.copy()
    torn[inside] = np.eye(len(joints))[joints.index("pelvis")]
    torn[inside & (offsets[:, 1] < 0.0)] = np.eye(len(joints))[joints.index("thigh_l")]
    set_weights(torn_groin(body_sample.body())._replace(weights=torn))
    half = fix(LEG, **GROIN)
    assert "--fix hip_l:inner+hip_r:inner" in half["next"], (half["border"], half["next"])
    cmds.undo()
    whole = fix([*LEG, "thigh_r"], zone="hip_l:inner+hip_r:inner", grow=GROIN["grow"])
    assert {"hip_l", "hip_r"} <= whole["zone"]["places"].keys(), whole["zone"]
    return f"hip_l {score['was']} to {score['now']}, none of the right leg changed"


def check_joints_and_pieces_out_of_reach() -> str:
    helped = with_helper(body_sample.body())
    twist, lower = (helped.names.index(name) for name in ("forearm_twist_l", "lowerarm_l"))
    bare = helped.weights.copy()
    bare[:, lower] += bare[:, twist]
    bare[:, twist] = 0.0
    build(helped._replace(weights=bare))
    held = np.flatnonzero(helped.weights[:, twist] > 0.0)
    zone = "vtx:" + ",".join(map(str, held))
    found = fix(["lowerarm_l", "hand_l", "forearm_twist_l", "head"], zone=zone)
    after, joints = weights()
    share = after[held, joints.index("forearm_twist_l")]
    assert share.max() > 0.5 and "forearm_twist_l" in found["notes"][0], found["notes"]
    assert "head got nothing" in found["notes"][1], found["notes"]
    assert (after[:, joints.index("head")] == weights()[0][:, joints.index("head")]).all()

    tip = int(helped.weights[:, helped.names.index("index_03_l")].argmax())
    face = cmds.ls(cmds.polyListComponentConversion(f"body.vtx[{tip}]", toFace=True), flatten=True)
    number = int(face[0].partition("[")[2].rstrip("]"))
    cmds.select(cmds.polySelect("body", extendToShell=number, asSelectString=True))
    lone = fix(["hand_l", "lowerarm_l"], zone="selection")
    assert f"{lone['zone']['verts']} vertices stand apart" in str(lone["notes"]), lone
    hand = weights()[0][tip, joints.index("hand_l")]
    assert hand > 0.95, hand
    return f"a joint nobody holds took up to {share.max():.2f}, a loose finger followed the hand"


def check_a_spoiling_fix_is_told() -> str:
    build(body_sample.body())
    found = fix(["chest"], zone="elbow_l")
    assert found["poses"]["verdict"].startswith("WORSE in "), found["poses"]
    elbow = found["poses"]["score"]["elbow_l"]
    assert elbow["now"] > elbow["was"] + 1.0, elbow
    assert found["poses"]["worse"]["shown"] <= 3 < found["poses"]["worse"]["total"], found["poses"]
    assert "bmaya undo" in found["next"] and "lowerarm_l" in found["next"], found["next"]
    return found["poses"]["verdict"]


def check_other_skins_and_units() -> str:
    cmds.file(new=True, force=True)
    joints = [cmds.joint(name=f"link_{i}", position=(300, 10 * i, 0)) for i in range(3)]
    cmds.polyCylinder(name="body", height=20, subdivisionsHeight=10, radius=2)
    cmds.move(300, 10, 0, "body")
    cmds.skinCluster(joints, "body", toSelectedBones=True, name="body_skin")
    cmds.setAttr("link_1.rotateZ", 40)
    cmds.currentUnit(linear="m")
    found = fix(["link_0", "link_1"], zone="near:link_1:0.025", grow="0.03")
    cmds.currentUnit(linear="cm")
    assert "poses" not in found and "not compared" in found["notes"][-1], found
    assert 20 < found["zone"]["verts"] < 160, found["zone"]
    expect_error("fix_skin", "no place", name="body", zone="elbow_l", bones="link_1")
    return f"a rope posed and in meters: {found['zone']['verts']} vertices"


def a_side_without_verts() -> tuple[str, str]:
    """A side of a place of the body that holds nothing, and one of the same place that does."""
    from bmaya_bridge import bendcheck
    from bmaya_bridge.handlers import _bend

    shape = cmds.listRelatives("body", shapes=True, noIntermediate=True, fullPath=True)[0]
    skin = _bend.measure(cmds.ls(type="skinCluster")[0], shape, "").skin
    for place in skin.places:
        sides = bendcheck.ways_from(skin, place)
        empty = [side for side in sides if not len(bendcheck.verts_at(skin, place, side))]
        filled = [side for side in sides if side not in empty]
        if empty and filled:
            return f"{place}:{empty[0]}", f"{place}:{filled[0]}"
    raise AssertionError("every side of the body holds vertices, the check has nothing to name")


def check_errors() -> str:
    build(body_sample.body())
    before = weights()[0]
    for contains, params in (
        ("held by", {"zone": "elbow_l", "bones": ""}),
        ("upperarm_l", {"zone": "elbow_l", "bones": ""}),
        ("no_such", {"zone": "elbow_l", "bones": "no_such"}),
        ("no side 'top'", {"zone": "elbow_l:top", "bones": "chest"}),
        ("take it whole", {"zone": "spine:front", "bones": "chest"}),
        ("shoulder_l:under", {"zone": "", "bones": "chest"}),
        ("Select them", {"zone": "selection", "bones": "chest"}),
        ("pinned", {"zone": "vtx:0:5", "pin": "vtx:0:9", "bones": "chest"}),
        ("--grow 6", {"zone": "elbow_l", "bones": "chest", "grow": "-1"}),
        ("ROLE=JOINT", {"zone": "elbow_l", "bones": "chest", "role": "elbow=chest"}),
    ):
        expect_error("fix_skin", contains, name="body", **params)
    empty, filled = a_side_without_verts()
    hint = expect_error("fix_skin", filled, name="body", zone=empty, bones="chest").hint
    assert f"{empty} (" not in hint, f"{empty} has no vertices, but the hint names it: {hint}"
    fix(["chest"], zone=filled)
    cmds.undo()
    assert (weights()[0] == before).all(), "a refused fix changed the skin"
    cmds.polyCube(name="crate")
    expect_error("fix_skin", "--bind", name="crate", zone="vtx:0", bones="chest")
    return "wrong zones, joints and pins say what to pass"


def run_advice(command: str) -> None:
    given = cli.build_parser().parse_args(shlex.split(command)[1:])
    name = given.names[0]
    if given.fold:
        call("fold_skin", name=name, joint=given.fold, width=given.width)
    elif given.helpers:
        call("helper_joints", name=name, kinds=given.helpers)
    else:
        call("fix_skin", name=name, zone=given.fix, grow=given.grow, bones=given.bones)


def check_the_advised_command_helps() -> str:
    """What `--bend` tells to run is run as it stands."""
    said = []
    for spoil, place, issue in (
        (body_sample.torn_armpit, "shoulder_l", "tear"),
        (body_sample.swollen_knee, "knee_l", "bulge"),
        (body_sample.thin_elbow, "elbow_l", "thin"),
    ):
        build(spoil(body_sample.body()))
        before = call("get_skin_bend", name="body", limit=100)
        row = trouble(before, place, issue)
        assert f"`{row['fix']}`" in before["next"], (row, before["next"])
        scores = [row["score"]]
        while scores[-1] > 1.0:
            run_advice(row["fix"])
            row = trouble(call("get_skin_bend", name="body", limit=100), place, issue)
            scores.append(row["score"] if row else 0.0)
            assert scores[-1] < 0.7 * scores[-2], (row, scores)
        said.append(f"{place} {' to '.join(map(str, scores))}")
    return ", ".join(said)


def check_the_guide_runs() -> str:
    """Every --fix and --fold of the guide's table by place, word for word but for joint names."""
    build(body_sample.body())
    guide = (Path(cli.__file__).parent / "guide" / "skin.md").read_text(encoding="utf-8")
    table = guide.partition("## By place")[2].partition("\n## ")[0]
    ran = []
    for line in re.findall(r"`(--(?:fix|fold) [^`]+)`", table):
        for guided, ours in (("calf", "shin"), ("spine_03", "chest"), ("neck_01", "neck")):
            line = line.replace(guided, ours)
        args = cli.build_parser().parse_args(["skin", "body", *shlex.split(line)])
        if args.fold:
            call("fold_skin", name="body", joint=args.fold, width=args.width)
        else:
            call("fix_skin", name="body", zone=args.fix, bones=args.bones)
        ran.append(line)
    assert len(ran) >= 10, ran
    return f"{len(ran)} commands of the guide run"


def trouble(found: dict[str, Any], place: str, issue: str) -> dict[str, Any] | None:
    rows = found["worst"]["items"]
    named = [row for row in rows if place in (row["place"], row.get("also"))]
    return next((row for row in named if row["issue"] == issue), None)


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("fix_skin", check_spoiled_places_come_back),
    ("fix zones and pins", check_zones_and_pins),
    ("fix other side", check_the_other_side),
    ("fix one leg", check_the_other_leg_is_left_alone),
    ("fix out of reach", check_joints_and_pieces_out_of_reach),
    ("fix that spoils", check_a_spoiling_fix_is_told),
    ("fix as advised", check_the_advised_command_helps),
    ("fix other skins", check_other_skins_and_units),
    ("fix errors", check_errors),
    ("fix guide", check_the_guide_runs),
]
