"""`uv --pack`: one density for all shells, the gap held, and nothing else changed."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from checks_cleanup import mesh_of, state
from checks_unwrap import character, layout_hash, nothing_left_over, pose, without_uvs
from harness import call, expect_error
from maya import cmds


def pack(names: str, least: float = 4.0, **params: object) -> dict[str, Any]:
    """The report of a pack that has to be sound."""
    report = call("pack_uv", names=names, **params)
    packed = report["packed"]
    assert report["overlap"] == 0, report
    assert packed["padding"] >= least - 0.01, packed
    assert not [issue for issue in report["issues"] if "texels apart" in issue], report["issues"]
    return report


def spread_uvs(name: str) -> None:
    """Every face a shell of its own, turned and sized at random, all on one spot."""
    cmds.polyMapCut(name + ".e[*]", constructionHistory=False)
    for face in range(cmds.polyEvaluate(name, face=True)):
        uvs = cmds.polyListComponentConversion(f"{name}.f[{face}]", toUV=True)
        found = cmds.polyEditUV(uvs, query=True)
        us, vs = found[::2], found[1::2]
        cmds.polyEditUV(uvs, uValue=-sum(us) / len(us), vValue=-sum(vs) / len(vs))
        size = 0.2 + 0.13 * (face % 5)
        cmds.polyEditUV(uvs, angle=17 * face, scaleU=size, scaleV=size)
    cmds.delete(name, constructionHistory=True)


def shells_by_id(name: str, **params: object) -> dict[int, dict[str, Any]]:
    report = call("get_uv", name=name, **params)
    return {shell["id"]: shell for shell in report["shells"]["items"]}


def even(densities: list[float]) -> bool:
    return max(densities) < 1.01 * min(densities)


def texels(name: str) -> float:
    """Texels of 1024 per scene unit by Maya's own areas."""
    uv_area = cmds.polyEvaluate(name, uvArea=True)
    return 1024 * math.sqrt(uv_area / cmds.polyEvaluate(name, worldArea=True))


def box(name: str, width: float, height: float, depth: float) -> str:
    return cmds.polyCube(
        name=name, width=width, height=height, depth=depth, constructionHistory=False
    )[0]


def check_pack_one() -> str:
    cmds.file(new=True, force=True)
    crate = box("crate", 3, 2, 1)
    spread_uvs(crate)
    before = shells_by_id(crate)
    kept = without_uvs(crate)
    cmds.select(crate + ".f[2]")
    with nothing_left_over():
        report = pack(crate, image=True)
    after = shells_by_id(crate)
    assert {at: shell["area"] for at, shell in before.items()} == {
        at: shell["area"] for at, shell in after.items()
    }, "the shells changed their numbers"
    assert not even([shell["density"] for shell in before.values()])
    assert even([shell["density"] for shell in after.values()]), after
    for shell in after.values():
        left, low, right, high = shell["box"]
        filled = shell["uv_area"] / ((right - left) * (high - low))
        assert filled > 0.98, "a rectangle does not lie straight"
    assert without_uvs(crate) == kept, "something but the UVs changed"
    packed = report["packed"]
    assert (packed["meshes"], packed["islands"]) == (1, 6), packed
    assert abs(packed["density"] - after[0]["density"]) < 0.1, packed
    assert packed["coverage"] == report["coverage"] > 0.6, packed
    assert any("lay on others" in issue for issue in report["issues"]), report["issues"]
    assert report["path"].endswith(".png") and report["width"] > 0
    return f"6 turned, stacked shells of a box laid straight, coverage {packed['coverage']}"


def check_pack_several() -> str:
    cmds.file(new=True, force=True)
    names = [box("small", 1, 1, 1), box("grown", 1, 2, 1), box("flat", 4, 0.5, 4)]
    cmds.polySphere(name="ball", radius=0.8, constructionHistory=False)
    cmds.setAttr("grown.scale", 3, 3, 3)
    cmds.setAttr("small.scale", 1, 1, -1)
    cmds.rotate(20, 30, 40, "flat")
    group = cmds.group("grown", "flat", name="props")
    cmds.setAttr(group + ".scale", 0.5, 0.5, 0.5)
    report = pack("small,props,ball", image=True)
    meshes = {mesh["name"]: mesh for mesh in report["meshes"]["items"]}
    assert set(meshes) == {*names, "ball"}, meshes
    assert report["packed"]["islands"] == sum(mesh["shells"] for mesh in meshes.values())
    densities = [mesh["density"][end] for mesh in meshes.values() for end in ("low", "high")]
    assert even(densities), densities
    alone = [call("get_uv", name=name)["density"]["low"] for name in names]
    maya = [texels(name) for name in meshes]
    assert even([*alone, *maya, report["packed"]["density"]]), (alone, maya, report["packed"])
    assert report["path"].endswith(".png") and report["height"] > report["width"]
    assert {mesh["name"]: layout_hash(mesh["name"]) for mesh in meshes.values()} == {
        name: mesh["hash"] for name, mesh in meshes.items()
    }
    return f"4 meshes of other sizes and scales at {report['packed']['density']} texels per cm"


def check_pack_scale() -> str:
    cmds.file(new=True, force=True)
    for name in ("head", "body"):
        spread_uvs(box(name, 1, 1.2, 1.4))

    def ratios(names: str, *scale: str) -> dict[str, dict[int, float]]:
        base = pack(names, scale=list(scale))["packed"]["density"]
        found = {name: shells_by_id(name) for name in names.split(",")}
        return {
            name: {at: round(shell["density"] / base, 1) for at, shell in shells.items()}
            for name, shells in found.items()
        }

    assert set(ratios("head")["head"].values()) == {1.0}
    assert ratios("head", "3=2") == {"head": {0: 1, 1: 1, 2: 1, 3: 2, 4: 1, 5: 1}}
    several = ratios("head,body", "head=1.5", "body:2=0.5", "head:0=2")
    assert several["head"] == {0: 3, **dict.fromkeys(range(1, 6), 1.5)}, several
    assert several["body"] == {**dict.fromkeys(range(6), 1), 2: 0.5}, several

    before = layout_hash("head"), layout_hash("body")
    for bad in ("3", "head=", "head=0", "head=-1", "head=big", "=2", "head=nan"):
        expect_error("pack_uv", "--scale takes a mesh", names="head", scale=[bad])
    expect_error("pack_uv", "0 to 5", names="head", scale=["6=2"])
    expect_error("pack_uv", "head:3=2", names="head,body", scale=["3=2"])
    expect_error("pack_uv", "They are: head", names="head", scale=["body=2"])
    expect_error("pack_uv", names="head", scale=["nobody=2"])
    assert (layout_hash("head"), layout_hash("body")) == before, "a refusal changed the UVs"
    return "a mesh, a shell and both at once get the length asked for, bad ones are named"


def climbs(name: str, up: int) -> list[float]:
    """For each side edge that runs up in the scene, how much of its UV length runs to +V."""
    mesh = mesh_of(name)
    found = []
    for face in range(mesh.numPolygons):
        vertices = mesh.getPolygonVertices(face)
        spots = [cmds.pointPosition(f"{name}.vtx[{at}]", world=True) for at in vertices]
        uvs = [mesh.getPolygonUV(face, corner) for corner in range(len(vertices))]
        for corner in range(len(vertices)):
            rise = spots[corner][up] - spots[corner - 1][up]
            if rise > 0.7 * math.dist(spots[corner], spots[corner - 1]):
                (u, v), (to_u, to_v) = uvs[corner - 1], uvs[corner]
                found.append((to_v - v) / math.hypot(to_u - u, to_v - v))
    return found


def check_pack_upright() -> str:
    cmds.file(new=True, force=True)
    up = cmds.upAxis(query=True, axis=True)
    try:
        for axis, index in (("y", 1), ("z", 2)):
            cmds.upAxis(axis=axis)
            crate = box(f"crate_{axis}", 1, 1.7, 0.6)
            spread_uvs(crate)
            pack(crate)
            assert min(climbs(crate, index)) < 0.5, "the test needs a shell on its side"
            pack(crate, upright=True)
            assert min(climbs(crate, index)) > 0.999, climbs(crate, index)
            cmds.rotate(0, 0, 90, crate) if axis == "y" else cmds.rotate(90, 0, 0, crate)
            assert min(climbs(crate, index)) < 0.5, "the test needs a turned mesh"
            pack(crate, upright=True)
            assert min(climbs(crate, index)) > 0.999, "the mesh's own axis, not the scene's"
            tin = cmds.polyCylinder(name=f"tin_{axis}", axis=(0, axis == "y", axis == "z"))[0]
            report = call("unwrap_uv", name=tin, upright=True)
            assert min(climbs(tin, index)) > 0.999 and not report["overlap"], report
    finally:
        cmds.upAxis(axis=up)
    return "the scene's up runs to +V in every side shell, y up and z up, --unwrap too"


def check_pack_padding() -> str:
    cmds.file(new=True, force=True)
    ball = cmds.polySphere(name="ball", constructionHistory=False)[0]
    crate = box("crate", 2, 1, 3)
    spread_uvs(crate)
    found = {}
    for size, padding in ((1024, 0), (4096, 0), (256, 0), (512, 12), (2048, 1.5), (1024, 40)):
        wanted = padding or 4 * max(1, size / 1024)
        for names in (crate, "ball,crate"):
            asked = {"padding": padding} if padding else {}
            packed = pack(names, wanted, size=size, **asked)["packed"]
            assert packed["padding"] < 1.6 * wanted + 3, (size, wanted, packed)
            found[size, wanted] = packed["padding"]
    before = layout_hash(ball), layout_hash(crate)
    expect_error("pack_uv", "do not fit", names="ball,crate", size=64, padding=30)
    expect_error("pack_uv", "more than 0", names=crate, padding=-2)
    assert (layout_hash(ball), layout_hash(crate)) == before
    report = call("unwrap_uv", name=ball, size=512, padding=10)
    assert report["padding"]["between"] >= 9.99 and report["padding"]["edge"] >= 9.99, report
    return f"held at every size: {found}"


def check_pack_all_or_nothing() -> str:
    cmds.file(new=True, force=True)
    body = character()
    pose(True)
    cmds.polyEditUV(body + ".map[0:9]", uValue=0.2)
    fresh = cmds.polyCube(name="fresh")[0]
    plain = box("plain", 1, 2, 3)
    names = [body, fresh, plain]
    before = {name: (layout_hash(name), state(name)) for name in names}
    nodes = set(cmds.ls())
    pack(",".join(names))
    packed = [layout_hash(name) for name in names]
    assert all(hash_ != before[name][0] for hash_, name in zip(packed, names, strict=True))
    cmds.undo()
    assert {name: (layout_hash(name), state(name)) for name in names} == before
    assert set(cmds.ls()) == nodes, set(cmds.ls()) ^ nodes
    cmds.redo()
    assert [layout_hash(name) for name in names] == packed
    cmds.undo()

    # nodes above the place the layout is written to put other UVs on the last one
    source = box("source", 1, 1, 1)
    stuck = cmds.polyCube(name="stuck")[0]
    cmds.transferAttributes(source, stuck, transferUVs=2, sampleSpace=4)
    nodes = set(cmds.ls())
    stuck_hash = layout_hash(stuck)
    cmds.file(modified=False)
    expect_error("pack_uv", "stuck", names=",".join([*names, stuck]))
    assert not cmds.file(query=True, modified=True), "a refusal left the scene modified"
    assert {name: (layout_hash(name), state(name)) for name in names} == before
    assert layout_hash(stuck) == stuck_hash and set(cmds.ls()) == nodes
    return "one undo took three kinds of mesh back; one that cannot be written stopped them all"


def check_pack_rest_shape() -> str:
    cmds.file(new=True, force=True)
    body = character()
    wanted = pack(body)["hash"]
    cmds.undo()
    pose(True)
    before = without_uvs(body)
    with nothing_left_over():
        assert pack(body)["hash"] == wanted, "the pose changed the layout"
    assert without_uvs(body) == before, "something but the UVs changed"
    assert pack(body, uv_set="second")["set"] == "second"
    assert layout_hash(body) == wanted

    twin = cmds.instance(box("one", 1, 1, 1), name="two")[0]
    assert pack(f"one,{twin}")["packed"]["meshes"] == 1
    tin, maker = cmds.polyCylinder(name="tin", subdivisionsX=16)
    first = pack(tin)["hash"]
    assert pack(tin)["hash"] == first, "packing again moved the shells"
    kinds = [cmds.nodeType(node) for node in cmds.listHistory(tin)]
    assert len(kinds) == len(set(kinds)), f"nodes pile up: {kinds}"
    cmds.setAttr(maker + ".radius", 3)
    assert layout_hash(tin) == first
    return "a posed mesh is measured at rest, instances count once, history keeps the layout"


def check_pack_odd_faces() -> str:
    """Faces without UVs, a shell without area, and a face without area far out of its shell."""
    cmds.file(new=True, force=True)
    for history in (False, True):
        crate = cmds.polyCube(name="crate", constructionHistory=history)[0]
        cmds.polyMapDel(crate + ".f[2]", constructionHistory=history)
        shells = call("get_uv", name=crate)["shells"]["total"]
        report = pack(crate)
        assert report["faces_without_uvs"] == 1 and report["packed"]["islands"] == shells, report
        assert mesh_of(crate).getAssignedUVs()[0][2] == 0, "the face without UVs got some"
        cmds.delete(crate)

    square = cmds.polyCreateFacet(point=[(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)])[0]
    sliver = cmds.polyCreateFacet(point=[(1, 0, 0), (1, 1, 0), (1, 0.5, 0)])[0]
    line = cmds.polyCreateFacet(point=[(3, 0, 0), (4, 0, 0), (3.5, 0, 0)])[0]
    odd = cmds.polyUnite(square, sliver, line, name="odd", constructionHistory=False)[0]
    cmds.polyMergeVertex(odd, distance=0.001, constructionHistory=False)
    cmds.polyProjection(odd + ".f[*]", type="Planar", mapDirection="z", constructionHistory=False)
    mesh = mesh_of(odd)
    far = mesh.getPolygonUVid(1, 2)
    cmds.polyEditUV(f"{odd}.map[{far}]", uValue=9, vValue=7)
    crate = box("crate", 1, 1, 1)
    report = pack(f"{odd},{crate}")
    assert report["packed"]["coverage"] > 0.5, report["packed"]
    us, vs = mesh_of(odd).getUVs()
    assert 0 <= min([*us, *vs]) and max([*us, *vs]) <= 1, (list(us), list(vs))

    spread_uvs(crate)
    for face in (1, 4):
        uvs = cmds.polyListComponentConversion(f"{crate}.f[{face}]", toUV=True)
        cmds.polyEditUV(uvs, scaleU=0, scaleV=0)
    issues = pack(f"{odd},{crate}")["issues"]
    assert any("2 shells have no area in UV" in issue for issue in issues), issues
    cmds.polyEditUV(crate + ".map[*]", scaleU=0, scaleV=0)
    before = layout_hash(odd), layout_hash(crate)
    expect_error("pack_uv", "bmaya uv crate --unwrap", names=f"{odd},{crate}")
    assert (layout_hash(odd), layout_hash(crate)) == before
    return "a spike, a line, an unmapped face and collapsed shells left the rest sound"


def check_pack_hints_and_refusals() -> str:
    cmds.file(new=True, force=True)
    beam = box("beam", 40, 0.3, 0.3)
    call("unwrap_uv", name=beam)
    issues = pack(beam)["issues"]
    assert any("as long as the whole square" in issue and "beam" in issue for issue in issues)
    crate = box("crate", 1, 1, 1)
    cmds.polyMapCut(crate + ".e[*]", constructionHistory=False)
    assert not pack(crate)["issues"], "a box has nothing to say"

    bare = box("bare", 1, 1, 1)
    cmds.polyMapDel(bare + ".f[*]", constructionHistory=False)
    before = layout_hash("crate")
    expect_error("pack_uv", "bmaya uv bare --unwrap", names=f"crate,{bare}")
    cmds.polyUVSet(beam, copy=True, uvSet="map1", newUVSet="light")
    beam_before = layout_hash(beam)
    expect_error("pack_uv", "'crate'", names="beam,crate", uv_set="light")
    expect_error("pack_uv", names="crate,nobody")
    expect_error("pack_uv", names="")
    cmds.group(empty=True, name="nothing")
    expect_error("pack_uv", names="nothing")
    assert (layout_hash("crate"), layout_hash(beam)) == (before, beam_before)
    return "a beam names what holds it back; a mesh without UVs or set is named, nothing changed"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("pack_uv", check_pack_one),
    ("pack several", check_pack_several),
    ("pack scale", check_pack_scale),
    ("pack upright", check_pack_upright),
    ("pack padding", check_pack_padding),
    ("pack all or nothing", check_pack_all_or_nothing),
    ("pack rest shape", check_pack_rest_shape),
    ("pack odd faces", check_pack_odd_faces),
    ("pack hints and refusals", check_pack_hints_and_refusals),
]
