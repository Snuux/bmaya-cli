"""What `audit` says to run next, and one UV overlap number for `audit` and `uv`."""

from __future__ import annotations

import math
import re
import shlex
from collections.abc import Callable
from typing import Any

from bmaya_bridge import uvcheck
from harness import call
from maya import cmds

from bmaya_cli.cli import build_parser


def audit(names: str) -> dict[str, Any]:
    return call("audit_mesh", names=names)


def issues(name: str) -> str:
    return " | ".join(audit(name)["meshes"][0]["issues"])


def run_next(report: dict[str, Any], starts: str) -> None:
    """Runs the command of the `next` entry that starts so, as the CLI would parse it."""
    found = [text for text in re.findall(r"`bmaya ([^`]+)`", report.get("next", ""))]
    command = next((text for text in found if text.startswith(starts)), None)
    assert command, f"no `bmaya {starts}` in {report.get('next')!r}"
    words = shlex.split(command)
    build_parser().parse_args(words)
    if words[0] == "exec":
        call("execute_maya_code", code=words[1])
    elif words[0] == "cleanup":
        call("cleanup_mesh", name=words[1], ngons="--ngons" in words)
    elif words[0] == "skin" and len(words) == 2:
        rows = call("get_skin_info", names=words[1])["meshes"][0]
        assert rows["sample"]["unweighted"], rows
    elif words[0] == "skin":
        most = int(words[3]) if words[2] == "--max" else 0
        call("edit_skin", name=words[1], max=most, normalize=words[2] == "--normalize")
    elif words[0] == "uv":
        report = call("get_uv", name=words[1], image="-o" in words)
        assert report["sets"], report
    else:
        assert call("get_scene_info", materials=True)["materials"]["total"] > 1


def cube(name: str) -> str:
    return cmds.polyCube(name=name, constructionHistory=False)[0]


def turned_face(name: str) -> str:
    box = cube(name)
    cmds.polyNormal(box + ".f[0]", normalMode=0, userNormalMode=0, constructionHistory=False)
    return box


def inward(name: str) -> str:
    box = cube(name)
    cmds.polyNormal(box, normalMode=0, userNormalMode=0, constructionHistory=False)
    return box


def doubled_vertex(name: str) -> str:
    box = cube(name)
    cmds.xform(
        box + ".vtx[1]",
        worldSpace=True,
        translation=cmds.pointPosition(box + ".vtx[0]", world=True),
    )
    return box


def pillow(name: str) -> str:
    """Two triangles on the same three vertices."""
    triangle = cmds.polyCreateFacet(
        point=[(0, 0, 0), (1, 0, 0), (0, 0, 1)], name=name, constructionHistory=False
    )[0]
    cmds.polyAppendVertex(triangle, append=[1, 0, 2], constructionHistory=False)
    return triangle


def mirror_frozen(name: str) -> str:
    box = cube(name)
    cmds.setAttr(box + ".scaleX", -1)
    cmds.makeIdentity(box, apply=True, scale=True)
    return box


def check_audit_next_cleanup() -> str:
    cmds.file(new=True, force=True)
    cases = {
        "flipped winding": turned_face,
        "normals point inward": inward,
        "zero-length edges": doubled_vertex,
        "opposite flag": mirror_frozen,
        "lamina faces": pillow,
    }
    for issue, make in cases.items():
        box = make("m")
        report = audit(box)
        assert issue in issues(box), (issue, report)
        run_next(report, "cleanup m")
        assert issue not in issues(box), (issue, issues(box))
        cmds.delete(box)
    both = cmds.polyCylinder(name="m", subdivisionsCaps=0, constructionHistory=False)[0]
    cmds.polyNormal(both + ".f[0]", normalMode=0, userNormalMode=0, constructionHistory=False)
    report = audit(both)
    assert "flipped winding" in issues(both), report
    assert report["next"].count("bmaya cleanup") == 1, report
    run_next(report, "cleanup m --ngons")
    left = issues(both)
    assert "n-gons" not in left and "flipped" not in left, left
    return f"cleanup takes {len(cases) + 1} issue kinds out of the next audit"


def check_audit_next_transform_and_history() -> str:
    cmds.file(new=True, force=True)
    box = cmds.polyCube(name="m")[0]
    cmds.setAttr(box + ".translate", 3, 1, 0)
    cmds.setAttr(box + ".rotateY", 30)
    bounds = cmds.exactWorldBoundingBox(box)
    report = audit(box)
    run_next(report, 'exec "cmds.delete')
    run_next(report, 'exec "cmds.makeIdentity')
    left = issues(box)
    assert not any(t in left for t in ("history", "unfrozen", "pivot")), left
    moved = max(abs(a - b) for a, b in zip(bounds, cmds.exactWorldBoundingBox(box), strict=True))
    assert moved < 1e-5, moved

    cmds.xform(box, pivots=(1, 0, 0))
    run_next(audit(box), 'exec "cmds.xform')
    assert "pivot" not in issues(box), issues(box)

    cmds.setAttr(box + ".scaleX", -1)
    run_next(audit(box), 'exec "cmds.makeIdentity')
    run_next(audit(box), "cleanup m")
    left = issues(box)
    assert not any(t in left for t in ("scale", "unfrozen", "pivot", "opposite")), left

    shape = cmds.listRelatives(box, shapes=True)[0]
    old = cmds.polySphere(constructionHistory=False)[0]
    stray = cmds.parent(cmds.listRelatives(old, shapes=True)[0], box, shape=True, relative=True)
    cmds.setAttr(stray[0] + ".intermediateObject", True)
    cmds.delete(old)
    run_next(audit(box), 'exec "cmds.delete')
    assert "unused" not in issues(box), issues(box)
    assert cmds.listRelatives(box, shapes=True) == [shape], cmds.listRelatives(box, shapes=True)
    return "history, freeze, pivot and unused shapes fixed, the shape did not move"


def check_audit_next_not_offered() -> str:
    """What would break something, or has no command, gets no advice."""
    cmds.file(new=True, force=True)
    skinned = cmds.polyCube(name="skinned")[0]
    cmds.select(clear=True)
    joint = cmds.joint(name="root")
    cmds.skinCluster(joint, skinned, toSelectedBones=True)
    cmds.setAttr(joint + ".rotateY", 10)
    cmds.polySoftEdge(skinned, angle=30)
    report = audit(skinned)
    assert "construction history" in issues(skinned), report
    assert "next" not in report, report

    animated = cube("animated")
    cmds.setKeyframe(animated, attribute="translateX", time=1, value=2)
    cmds.setKeyframe(animated, attribute="translateX", time=5, value=4)
    report = audit(animated)
    assert "unfrozen" in issues(animated) and "next" not in report, report

    parent = cube("parent")
    child = cube("child")
    cmds.parent(child, parent)
    cmds.setAttr(parent + ".translateX", 2)
    cmds.polyNormal(parent + ".f[0]", normalMode=0, userNormalMode=0, constructionHistory=False)
    report = audit(parent)
    assert "next" not in report, report

    fin = cube("fin")
    cmds.polyExtrudeEdge(fin + ".e[0]", constructionHistory=False, localTranslateZ=0.3)
    cmds.polyExtrudeEdge(fin + ".e[0]", constructionHistory=False, localTranslateY=0.3)
    cmds.sets(fin, edit=True, forceElement=material("blue"))
    clean = cube("clean")
    cmds.sets(clean, edit=True, forceElement=material("red"))
    assert "non-manifold" in issues(fin), issues(fin)
    for name in (fin, clean):
        report = audit(name)
        assert "cleanup" not in report.get("next", ""), report
    return "skinned history, keyed and parented transforms, non-manifold and clean meshes left"


def material(name: str) -> str:
    shader = cmds.shadingNode("lambert", asShader=True, name=name)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    return group


def check_audit_next_skin() -> str:
    cmds.file(new=True, force=True)
    tube = cmds.polyCylinder(name="tube", subdivisionsHeight=4, constructionHistory=False)[0]
    cmds.select(clear=True)
    joints = [cmds.joint(name=f"j{i}", position=(0, -1 + i * 0.4, 0)) for i in range(6)]
    cmds.skinCluster(joints, tube, toSelectedBones=True, maximumInfluences=6, dropoffRate=0.5)
    report = audit(tube)
    assert "more than 4 influences" in issues(tube), report
    run_next(report, "skin tube --max 4")
    assert "influences" not in issues(tube), issues(tube)

    box = cube("box")
    cmds.select(clear=True)
    ends = [cmds.joint(name="low", position=(3, -1, 0)), cmds.joint(name="up", position=(3, 1, 0))]
    cluster = cmds.skinCluster(ends, box, toSelectedBones=True)[0]
    cmds.setAttr(cluster + ".normalizeWeights", 0)
    cmds.skinPercent(cluster, box + ".vtx[0]", transformValue=[("low", 0.3), ("up", 0.3)])
    cmds.skinPercent(cluster, box + ".vtx[1]", transformValue=[("low", 0), ("up", 0)])
    report = audit(box)
    run_next(report, "skin box --normalize")
    assert "add up to 1" not in issues(box), issues(box)
    assert "unweighted" in issues(box), issues(box)
    run_next(audit(box), "skin box")
    return "influences and weight sums fixed, unweighted vertices listed"


def check_audit_next_examine_and_several() -> str:
    cmds.file(new=True, force=True)
    boxes = [turned_face(f"box{i}") for i in range(7)]
    text = audit(", ".join(boxes))["next"]
    assert "`bmaya cleanup NAME` for box0, box1, box2, box3, box4 and 2 more" in text, text

    stacked = two_cubes("stacked")
    cmds.polyUVSet(stacked, create=True, uvSet="second")
    cmds.sets(stacked + ".f[0:2]", edit=True, forceElement=material("red"))
    report = audit(stacked)
    for starts in ("uv stacked -o", "uv stacked", "scene --materials"):
        run_next(report, starts)
    return "several meshes named, UV, UV set and material commands run"


def two_cubes(name: str) -> str:
    pair = [cube(f"{name}_a"), cube(f"{name}_b")]
    return cmds.polyUnite(pair, constructionHistory=False, name=name)[0]


def overlaps(name: str) -> tuple[float, float, float]:
    """The share from `audit`, from `uv`, and from `uv` with another --size."""
    audited = audit(name)["meshes"][0]
    share = audited.get("overlap", 0)
    if share:
        assert f"{100 * share:.2f}% of the texture is used twice" in " ".join(audited["issues"])
    report = call("get_uv", name=name)
    assert bool(share) == any("UVs overlap" in issue for issue in report["issues"]), report
    return share, report["overlap"], call("get_uv", name=name, size=256)["overlap"]


def check_audit_uv_overlap_matches_uv() -> str:
    cmds.file(new=True, force=True)
    box = two_cubes("m")
    share = overlaps(box)
    # Two cubes with the same layout, which fills half the square.
    assert share[0] == share[1] == share[2] and abs(share[0] - 0.5) < 0.002, share

    cmds.move(0, 2, 0, box + ".vtx[0:3]", relative=True)
    cmds.setAttr(box + ".translateX", 5)
    cmds.makeIdentity(box, apply=True, translate=True)
    cmds.polySoftEdge(box, angle=45)
    cmds.delete(box, constructionHistory=True)
    assert overlaps(box) == share, (share, overlaps(box))

    faces = cmds.polyEvaluate(box, face=True)
    second = f"{box}.map[{cmds.polyEvaluate(box, uv=True) // 2}:]"
    cmds.polyEditUV(second, uValue=1, relative=True)
    assert overlaps(box) == (0, 0, 0), ("tiles side by side", overlaps(box), faces)
    cmds.polyEditUV(box + ".map[*]", uValue=2, vValue=3, relative=True)
    cmds.polyEditUV(second, uValue=-1, relative=True)
    assert overlaps(box) == share, ("stacked in another tile", overlaps(box))

    dense = cmds.polySphere(name="dense", sx=500, sy=101, constructionHistory=False)[0]
    assert cmds.polyEvaluate(dense, face=True) > 50000
    cmds.polyEditUV(dense + ".map[*]", scaleU=2, scaleV=1, pivotU=0, pivotV=0)
    cmds.polyEditUV(dense + ".map[0:2000]", uValue=0.05, relative=True)
    folded = overlaps(dense)
    assert folded[0] == folded[1] and folded[0] > 0, folded
    return f"audit and uv agree: {share[0]} stacked, {folded[0]} on {faces} and 50k faces"


QUAD = [(0.1, 0.1), (0.4, 0.1), (0.4, 0.4), (0.1, 0.4)]
FACES = [[0, 1, 2, 3], [4, 5, 6, 7]]


def moved_quad(du: float, dv: float = 0.0) -> list[tuple[float, float]]:
    return [(u + du, v + dv) for u, v in QUAD]


def check_uv_overlap_share() -> str:
    """`uvcheck.overlap_share` on layouts with a known share: it needs numpy, so it runs here."""
    ell = [(0.0, 0.0), (0.8, 0.0), (0.8, 0.4), (0.4, 0.4), (0.4, 0.8), (0.0, 0.8)]
    notch = [(0.4, 0.4), (0.8, 0.4), (0.8, 0.8), (0.4, 0.8)]
    huge = [(u * 10000.0, v * 10000.0) for u, v in QUAD]
    cases: dict[str, tuple[list[tuple[float, float]], list[list[int]], float]] = {
        "apart": (QUAD + moved_quad(0.5), FACES, 0.0),
        "partly": (QUAD + moved_quad(0.2), FACES, 0.03),
        "sharing an edge": (QUAD + moved_quad(0.3), FACES, 0.0),
        "in a concave face's notch": (ell + notch, [list(range(6)), [6, 7, 8, 9]], 0.0),
        "ten layers count once": (QUAD, [[0, 1, 2, 3]] * 10, 0.09),
        "tiles side by side": (QUAD + moved_quad(1.0), FACES, 0.0),
        "stacked in another tile": (moved_quad(-3.0, 2.0) * 2, FACES, 0.09),
        "not numbers": ([(math.nan, 0.1), *QUAD[1:]] * 2, FACES, 0.0),
        "too few corners": (QUAD, [[0, 1], []], 0.0),
    }
    for label, (uvs, faces, share) in cases.items():
        found = uvcheck.overlap_share(uvs, faces)
        assert abs(found - share) < 0.001, (label, found, share)
    spread = uvcheck.overlap_share(huge * 2, FACES)
    assert abs(spread - 0.09e8) < 0.01e8, spread
    return f"{len(cases) + 1} layouts give their share"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("audit next cleanup", check_audit_next_cleanup),
    ("audit next transform and history", check_audit_next_transform_and_history),
    ("audit next not offered", check_audit_next_not_offered),
    ("audit next skin", check_audit_next_skin),
    ("audit next examine and several", check_audit_next_examine_and_several),
    ("audit uv overlap matches uv", check_audit_uv_overlap_matches_uv),
    ("uv overlap share", check_uv_overlap_share),
]
