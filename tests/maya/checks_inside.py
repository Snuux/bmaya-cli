"""`bmaya audit --inside`: a finger in its palm, in the pose that --with holds."""

from __future__ import annotations

import re
import shlex

from harness import assert_read_only, call
from maya import cmds

from bmaya_cli.cli import build_parser
from bmaya_cli.commands import with_state

FINGER = ("finger_01", "finger_02", "finger_03")
CURLED = ("finger_01.rz=90", "finger_02.rz=90", "finger_03.rz=80")
"""The tip goes about 1 into the palm."""
NEAR = ("finger_01.rz=90", "finger_02.rz=90", "finger_03.rz=20")
"""The tip stays over the palm."""


def hand(name: str = "hand_geo", button: bool = False) -> str:
    """A palm up to x = 10 and a finger of three bones on it; with `button` a piece is stuck into
    the back of the palm."""
    cmds.file(new=True, force=True)
    mesh = cmds.polyCube(width=22, height=2, depth=2, sx=44, sy=3, sz=3, name=name)[0]
    cmds.move(11, 0, 0, mesh)
    cmds.makeIdentity(mesh, apply=True)
    thin = [v for v in cmds.ls(f"{mesh}.vtx[*]", flatten=True) if cmds.pointPosition(v)[0] > 10.2]
    cmds.scale(1, 0.5, 0.5, thin, relative=True, pivot=(0, 0, 0))
    if button:
        piece = cmds.polyCube(width=1, height=1, depth=1, sx=3, sy=3, sz=3)[0]
        cmds.move(4, -1.2, 0, piece)
        cmds.delete(mesh, piece, constructionHistory=True)
        made = cmds.polyUnite(mesh, piece, constructionHistory=False)[0]
        mesh = cmds.rename(made, name)
    cmds.makeIdentity(mesh, apply=True)
    cmds.delete(mesh, constructionHistory=True)

    cmds.select(clear=True)
    joints = [
        cmds.joint(name=joint, position=(x, 0, 0))
        for joint, x in zip(("palm", *FINGER), (0, 10, 14, 18), strict=True)
    ]
    cluster = cmds.skinCluster(joints, mesh, toSelectedBones=True, name="hand_skin")[0]
    for vertex in range(cmds.polyEvaluate(mesh, vertex=True)):
        at = f"{mesh}.vtx[{vertex}]"
        x = cmds.pointPosition(at, world=True)[0]
        bone = sum(x > start for start in (10, 14, 18))
        cmds.skinPercent(cluster, at, transformValue=[(joints[bone], 1)])
    cmds.select(clear=True)
    return mesh


def inside(name: str, *sets: str) -> dict:
    params = {"names": name, "inside": True, "state": {"set": list(sets)}}
    return assert_read_only("audit_mesh", **params)


def check_inside_fingertip() -> str:
    mesh = hand()
    palm = call("audit_mesh", names=mesh)
    assert "inside" not in palm and "inside" not in palm["meshes"][0], "an ordinary audit changed"

    calm = inside(mesh)["meshes"][0]["inside"]
    assert calm["ok"] and not calm["worst"]["items"] and "at_rest" not in calm, calm
    near = inside(mesh, *NEAR)["meshes"][0]["inside"]
    parts = [set(row["parts"]) for row in near["worst"]["items"]]
    assert {"finger_03", "palm"} not in parts, near

    report = inside(mesh, *CURLED)
    found = report["meshes"][0]["inside"]
    assert not found["ok"], found
    row = next(r for r in found["worst"]["items"] if set(r["parts"]) == {"finger_03", "palm"})
    assert 0.3 < row["depth"] < 1.5, row
    gap = sum((a - b) ** 2 for a, b in zip(row["at"], row["out"], strict=True)) ** 0.5
    assert abs(gap - row["depth"]) < 1e-3, row
    assert any("inside" in issue for issue in report["meshes"][0]["issues"]), report
    assert cmds.getAttr("finger_02.rotateZ") == 0, "the pose stayed"
    return f"{row['parts']} {row['depth']}"


def check_inside_fold() -> str:
    """Skin that goes into itself at a bend is how a bend looks: only a count tells of it."""
    mesh = hand()
    bent = inside(mesh, "finger_03.rz=150")
    row = bent["meshes"][0]["inside"]
    assert row["folds"] == 1 and row["ok"] and not row["worst"]["items"], row
    assert not any("inside" in issue for issue in bent["meshes"][0]["issues"]), bent
    assert "--inside" not in bent.get("next", ""), bent["next"]
    assert "folds" not in inside(mesh)["meshes"][0]["inside"]
    return "finger_03 on finger_02 is a fold"


def check_inside_next() -> str:
    """Every command of `next` is one the command line takes, and the picture is drawn."""
    mesh = hand()
    report = inside(mesh, *CURLED)
    text = report["next"]
    assert "less" in text and "finger_0" in text, text
    commands = re.findall(r"`bmaya ([^`]+)`", text)
    assert {line.split()[0] for line in commands} >= {"views", "audit"}, text
    for line in commands:
        args = build_parser().parse_args(shlex.split(line))
        if args.command != "views":
            continue
        params = {
            "names": args.names[0],
            "views": args.views,
            "section": args.section,
            "fit": args.fit,
        }
        drawn = call("get_model_views", **with_state(args, "get_model_views", params))
        assert drawn["section"] and drawn["state"]["set"], drawn
    return text


def check_inside_at_rest() -> str:
    """A piece stuck in on purpose is told apart from what the pose did."""
    mesh = hand(button=True)
    calm = inside(mesh)["meshes"][0]["inside"]
    assert calm["ok"] and calm["at_rest"]["total"] == 1, calm
    assert abs(calm["at_rest"]["items"][0]["depth"] - 0.3) < 0.05, calm

    posed = inside(mesh, *CURLED)["meshes"][0]["inside"]
    assert posed["at_rest"]["total"] == 1, posed
    assert all("piece" not in part for row in posed["worst"]["items"] for part in row["parts"])
    turned = inside(mesh, "palm.rz=40")["meshes"][0]["inside"]
    assert turned["ok"], turned
    return posed["note"]


def check_inside_plain_mesh_and_unit() -> str:
    """Without a skin pieces are facts, not a fault; the numbers are in the scene's unit."""
    hand(button=True)
    cmds.delete("hand_geo", constructionHistory=True)
    found = inside("hand_geo")["meshes"][0]
    assert found["inside"]["ok"] and found["inside"]["worst"]["total"] == 1, found
    assert not any("inside" in issue for issue in found["issues"]), found["issues"]
    assert "often meant" in found["inside"]["note"], found
    deep = found["inside"]["worst"]["items"][0]["depth"]

    cmds.currentUnit(linear="m")
    metres = inside("hand_geo")["meshes"][0]["inside"]["worst"]["items"][0]
    cmds.currentUnit(linear="cm")
    assert abs(metres["depth"] * 100 - deep) < 0.02, (metres, deep)
    return str(metres)


CHECKS = [
    ("inside fingertip", check_inside_fingertip),
    ("inside fold", check_inside_fold),
    ("inside next", check_inside_next),
    ("inside at rest", check_inside_at_rest),
    ("inside plain mesh, unit", check_inside_plain_mesh_and_unit),
]
