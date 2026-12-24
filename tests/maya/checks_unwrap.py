"""`uv --unwrap`: the layout it makes, and everything else about the mesh staying as it was."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from checks_cleanup import mesh_of, state
from harness import WORK_DIR, call, expect_error
from maya import cmds


@contextmanager
def nothing_left_over() -> Iterator[None]:
    """The scene has the same nodes and the same selection afterwards."""
    nodes, selection = set(cmds.ls()), cmds.ls(selection=True, long=True)
    yield
    assert set(cmds.ls()) == nodes, set(cmds.ls()) ^ nodes
    assert cmds.ls(selection=True, long=True) == selection


def unwrap(name: str, source: str, **params: object) -> dict[str, Any]:
    """The report of a layout that has to be sound."""
    report = call("unwrap_uv", name=name, **params)
    assert report["unwrapped"]["seams"] == source, report["unwrapped"]
    assert report["unwrapped"]["islands"] == report["shells"]["total"], report
    assert report["flipped"] == 0 and report["overlap"] == 0, report
    assert report["issues"] == [], report["issues"]
    low, high = zip(report["range"]["u"], report["range"]["v"], strict=True)
    assert min(low) >= 0 and max(high) <= 1, report["range"]
    return report


def without_uvs(name: str, uv_set: str = "map1") -> dict[str, Any]:
    """`state` without the one UV set that an unwrap rewrites."""
    found = state(name)
    at = mesh_of(name).getUVSetNames().index(uv_set)
    del found["uvs"][at], found["face_uvs"][at]
    mesh = mesh_of(name)
    found["normals"] = [(round(n.x, 5), round(n.y, 5), round(n.z, 5)) for n in mesh.getNormals()]
    found["face_normals"] = [list(values) for values in mesh.getNormalIds()]
    return found


def layout_hash(name: str, uv_set: str = "") -> str:
    return call("get_uv", name=name, uv_set=uv_set)["hash"]


def check_unwrap_cube() -> str:
    cmds.file(new=True, force=True)
    cube = cmds.polyCube(name="crate", constructionHistory=False)[0]
    cmds.select(cube + ".f[2]")
    with nothing_left_over():
        report = unwrap(cube, "hard", image=True)
    made = report["unwrapped"]
    assert (made["edges"], made["added"], made["islands"]) == (12, 0, 6), made
    assert report["stretch"]["low"] == report["stretch"]["high"] == 1, report["stretch"]
    assert report["padding"]["between"] >= 3, report["padding"]
    assert report["path"].endswith(".png") and report["width"] > 0
    return f"6 islands by hard edges, coverage {report['coverage']}"


def check_unwrap_extra_cuts() -> str:
    cmds.file(new=True, force=True)
    tin = cmds.polyCylinder(name="tin", subdivisionsY=3, constructionHistory=False)[0]
    made = unwrap(tin, "hard")["unwrapped"]
    assert (made["added"], made["islands"]) == (3, 3), made
    ring = cmds.polyTorus(name="ring", sectionRadius=0.2, constructionHistory=False)[0]
    report = unwrap(ring, "auto")
    assert report["unwrapped"]["islands"] == 1 and report["stretch"]["high"] < 1.3, report
    return "a tin's side opened along 3 edges, a ring laid out as one strip"


def check_unwrap_auto() -> str:
    cmds.file(new=True, force=True)
    ball = cmds.polySphere(name="ball", constructionHistory=False)[0]
    with nothing_left_over():
        report = unwrap(ball, "auto")
    assert report["unwrapped"]["islands"] <= 4, report["unwrapped"]
    assert 0.7 < report["stretch"]["low"] and report["stretch"]["high"] < 1.4, report["stretch"]
    assert "--seams auto" in str(expect_error("unwrap_uv", name=ball, seams="hard").hint)
    cube = cmds.polyCube(name="soft", constructionHistory=False)[0]
    cmds.polySoftEdge(cube, angle=180, constructionHistory=False)
    unwrap(cube, "auto")
    return f"a ball in {report['unwrapped']['islands']} islands, stretch {report['stretch']}"


def check_unwrap_given() -> str:
    cmds.file(new=True, force=True)
    cube = cmds.polyCube(name="crate", constructionHistory=False)[0]
    by_number = unwrap(cube, "given", seams="e:0-11")
    assert by_number["unwrapped"]["islands"] == 6, by_number["unwrapped"]
    # all but the front's edges and one between the top and the back: the cube as a cross
    cross = [[2, 4], [3, 5], [0, 6], [1, 7], [6, 7], [4, 6], [5, 7]]
    by_pair = unwrap(cube, "given", seams=cross)
    made = by_pair["unwrapped"]
    assert (made["edges"], made["added"], made["islands"]) == (7, 0, 1), made
    assert by_pair["stretch"]["low"] == by_pair["stretch"]["high"] == 1, by_pair["stretch"]
    mesh = mesh_of(cube)
    ends = [sorted(mesh.getEdgeVertices(edge)) for edge in range(mesh.numEdges)]
    numbers = ",".join(str(ends.index(pair)) for pair in cross)
    assert unwrap(cube, "given", seams=f"e:{numbers}")["hash"] == by_pair["hash"]

    before = layout_hash(cube)
    for seams in ("e:3,40,41", [[0, 1], [0, 7]], "e:", "e:5-2", "12", [[1, 2, 3]], [], ["a"]):
        expect_error("unwrap_uv", name=cube, seams=seams)
    assert "40, 41" in str(expect_error("unwrap_uv", name=cube, seams="e:3,40,41"))
    assert "[0, 7]" in str(expect_error("unwrap_uv", name=cube, seams=[[0, 1], [0, 7]]))
    assert layout_hash(cube) == before
    return "edge numbers and vertex pairs cut the same way, bad ones are named"


def character() -> str:
    """A bent, skinned tube with a blend shape, two more UV sets, colors, materials, hard and
    locked normals."""
    body = cmds.polyCylinder(
        name="body", height=6, subdivisionsX=16, subdivisionsY=6, constructionHistory=False
    )[0]
    cmds.polyColorPerVertex(body + ".vtx[0:20]", rgb=(1, 0, 0))
    cmds.polyUVSet(body, copy=True, uvSet="map1", newUVSet="second")
    cmds.polyUVSet(body, copy=True, uvSet="map1", newUVSet="third")
    cmds.polyUVSet(body, currentUVSet=True, uvSet="map1")
    cmds.polyNormalPerVertex(body + ".vtx[5]", xyz=(0, 1, 0))
    shader = cmds.shadingNode("lambert", asShader=True)
    group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True)
    cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
    cmds.sets(body + ".f[0:9]", edit=True, forceElement=group)
    cmds.delete(body, constructionHistory=True)

    fat = cmds.duplicate(body, name="fat")[0]
    cmds.scale(1.6, 1, 1.6, fat + ".vtx[*]")
    cmds.blendShape(fat, body, name="shapes")
    cmds.delete(fat)
    cmds.select(clear=True)
    joints = [cmds.joint(name=f"bone{at}", position=(0, at * 3 - 3, 0)) for at in range(3)]
    cmds.skinCluster(joints, body, toSelectedBones=True, name="bodySkin")
    cmds.select(body)
    return body


def pose(on: bool) -> None:
    cmds.setAttr("bone1.rotateZ", 80 if on else 0)
    cmds.setAttr("shapes.fat", 0.7 if on else 0)


def rigged(name: str) -> dict[str, Any]:
    """The posed and the unposed mesh, the weights and the target's points."""
    found = {}
    for on in (False, True):
        pose(on)
        found[f"posed {on}"] = without_uvs(name)
    vertices = range(mesh_of(name).numVertices)
    found["weights"] = [
        cmds.skinPercent("bodySkin", f"{name}.vtx[{at}]", query=True, value=True) for at in vertices
    ]
    group = "shapes.inputTarget[0].inputTargetGroup[0].inputTargetItem[6000]"
    found["target"] = cmds.getAttr(group + ".inputPointsTarget")
    return found


def check_unwrap_skinned() -> str:
    cmds.file(new=True, force=True)
    plain = cmds.polyCylinder(
        name="plain", height=6, subdivisionsX=16, subdivisionsY=6, constructionHistory=False
    )[0]
    wanted = unwrap(plain, "hard")
    body = character()
    before = rigged(body)
    with nothing_left_over():
        report = unwrap(body, "hard")
    assert report["hash"] == wanted["hash"], "the layout is not the rest shape's"
    assert report["stretch"] == wanted["stretch"], "the stretch is measured on the pose"
    assert rigged(body) == before, "something but the UVs changed"

    cmds.delete(body, constructionHistory=True)
    assert layout_hash(body) == wanted["hash"], "deleting history lost the layout"
    return "a bent, skinned mesh got its rest shape's layout and nothing else changed"


def check_unwrap_undo() -> str:
    cmds.file(new=True, force=True)
    body = character()
    pose(True)
    crate = cmds.polyCube(name="crate", constructionHistory=False)[0]
    fresh = cmds.polyCube(name="fresh")[0]
    # UV edits by hand go above the skin; the new layout replaces them
    cmds.polyEditUV(body + ".map[0:9]", uValue=0.2)
    cmds.polyMapCut(body + ".e[20:25]")
    cmds.select(crate)
    for name in (body, crate, fresh):
        nodes, before = set(cmds.ls()), state(name)
        old = layout_hash(name)
        new = unwrap(name, "hard")["hash"]
        assert new != old
        if name == body:
            assert "polyTweakUV" in before["history"], before["history"]
            kinds = {cmds.nodeType(node) for node in cmds.listHistory(body)}
            assert not kinds & {"polyTweakUV", "polyMapCut"}, kinds
        cmds.undo()
        assert layout_hash(name) == old and state(name) == before, name
        assert set(cmds.ls()) == nodes, set(cmds.ls()) ^ nodes
        cmds.redo()
        assert layout_hash(name) == new, name
        cmds.undo()

        # a set made for the layout goes away again
        unwrap(name, "hard", uv_set="light")
        assert "light" in cmds.polyUVSet(name, query=True, allUVSets=True)
        assert cmds.polyUVSet(name, query=True, currentUVSet=True) == ["map1"]
        assert layout_hash(name) == old and layout_hash(name, "light") == new
        cmds.undo()
        assert state(name) == before, name
        assert "light" not in cmds.polyUVSet(name, query=True, allUVSets=True)

        # and an empty one is empty again
        cmds.polyUVSet(name, create=True, uvSet="empty")
        unwrap(name, "hard", uv_set="empty")
        cmds.undo()
        assert mesh_of(name).numUVs("empty") == 0, name
    return "one undo brought back old, missing and empty UV sets on three kinds of mesh"


def check_unwrap_history() -> str:
    cmds.file(new=True, force=True)
    tin, maker = cmds.polyCylinder(name="tin", subdivisionsX=16)
    wanted = unwrap(tin, "hard")["hash"]
    cmds.setAttr(maker + ".radius", 3)
    assert layout_hash(tin) == wanted, "a new radius changed the layout"
    points = cmds.pointPosition(tin + ".vtx[0]")
    assert max(map(abs, points)) > 2.5, "the history is dead"
    wanted = unwrap(tin, "hard")["hash"]
    kinds = [cmds.nodeType(node) for node in cmds.listHistory(tin)]
    assert len(kinds) == len(set(kinds)), f"nodes pile up: {kinds}"

    # the same with a skin over the history: the nodes go under it
    cmds.select(clear=True)
    low, up = cmds.joint(name="low", position=(0, -1, 0)), cmds.joint(name="up")
    cmds.skinCluster(low, up, tin, toSelectedBones=True)
    cmds.setAttr(up + ".rotateZ", 60)
    cmds.polyEditUV(tin + ".map[0:9]", uValue=0.2)
    before = without_uvs(tin)
    del before["history"]
    assert unwrap(tin, "hard")["hash"] == wanted
    after = without_uvs(tin)
    history = after.pop("history")
    assert after == before, "the bent mesh changed"
    assert history.index("polyTweakUV") > history.index("skinCluster"), history
    return "the layout sits in the history under the skin, survives a new radius, does not pile up"


def check_unwrap_reopened() -> str:
    cmds.file(new=True, force=True)
    names = [character(), cmds.polyCube(name="crate")[0]]
    pose(True)
    made = {}
    for name in names:
        made[name, "map1"] = unwrap(name, "hard")["hash"]
        made[name, "light"] = unwrap(name, "hard", uv_set="light", size=256)["hash"]
    for suffix, kind in ((".ma", "mayaAscii"), (".mb", "mayaBinary")):
        path = (WORK_DIR / f"unwrapped{suffix}").as_posix()
        cmds.file(rename=path)
        cmds.file(save=True, type=kind)
        cmds.file(new=True, force=True)
        cmds.file(path, open=True, force=True)
        for (name, uv_set), wanted in made.items():
            assert layout_hash(name, uv_set) == wanted, (name, uv_set, suffix)
        assert abs(cmds.getAttr("bone1.rotateZ") - 80) < 1e-6
    return "two layouts of a skinned mesh and of one with history came back from .ma and .mb"


def check_unwrap_instances_and_refusals() -> str:
    cmds.file(new=True, force=True)
    cube = cmds.polyCube(name="crate", constructionHistory=False)[0]
    twin = cmds.instance(cube, name="twin")[0]
    made = unwrap(twin, "hard")["hash"]
    assert layout_hash(cube) == made

    card = cmds.polyPlane(name="card", subdivisionsX=2, subdivisionsY=2)[0]
    back = cmds.duplicate(card)[0]
    cmds.polyNormal(back, normalMode=0, constructionHistory=False)
    double = cmds.polyUnite(card, back, name="double", constructionHistory=False)[0]
    cmds.polyMergeVertex(double, distance=0.001, constructionHistory=False)
    assert "bmaya cleanup" in str(expect_error("unwrap_uv", name=double).hint)

    corners = [(0, 0, 0), (9, 0, 0), (9, 9, 0), (0, 9, 0), (), (3, 3, 0), (3, 6, 0), (6, 6, 0)]
    holed = cmds.polyCreateFacet(name="holed", point=corners)[0]
    assert "polyTriangulate" in str(expect_error("unwrap_uv", name=holed).hint)

    body = character()
    cmds.polyExtrudeFacet(body + ".f[3]", localTranslateZ=0.3)
    message = str(expect_error("unwrap_uv", name=body).hint)
    assert "bakePartialHistory" in message, message
    cmds.bakePartialHistory(body, prePostDeformers=True)
    pose(True)
    unwrap(body, "hard")
    return (
        "instances share the layout; double faces, holes and faces edited over a skin are refused"
    )


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("unwrap_uv", check_unwrap_cube),
    ("unwrap extra cuts", check_unwrap_extra_cuts),
    ("unwrap auto", check_unwrap_auto),
    ("unwrap given seams", check_unwrap_given),
    ("unwrap skinned", check_unwrap_skinned),
    ("unwrap undo", check_unwrap_undo),
    ("unwrap history", check_unwrap_history),
    ("unwrap reopened", check_unwrap_reopened),
    ("unwrap instances and refusals", check_unwrap_instances_and_refusals),
]
