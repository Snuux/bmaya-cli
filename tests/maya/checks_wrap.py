"""`bmaya wrap`: a sphere wrapped onto an egg."""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import maya.api.OpenMaya as om
import numpy as np
from harness import call, expect_error
from maya import cmds

BASE = "wrap_base"
TARGET = "wrap_scan"
PAIR = {"base": BASE, "target": TARGET, "preset": "fast"}
IN_PLACE = {**PAIR, "in_place": True}


def shape(name: str) -> om.MFnMesh:
    path = om.MSelectionList().add(name).getDagPath(0)
    path.extendToShape(0)
    return om.MFnMesh(path)


def points(name: str) -> np.ndarray:
    return np.array([list(p)[:3] for p in shape(name).getPoints(om.MSpace.kWorld)])


def far_from(name: str, spots: np.ndarray) -> float:
    """The farthest of `spots` from the surface of `name`."""
    surface = shape(name)
    near = [surface.getClosestPoint(om.MPoint(*spot), om.MSpace.kWorld)[0] for spot in spots]
    return max(
        np.linalg.norm(np.array(list(p)[:3]) - at) for p, at in zip(near, spots, strict=True)
    )


@contextlib.contextmanager
def meshes() -> Iterator[None]:
    before = set(cmds.ls(long=True))
    try:
        cmds.polySphere(
            name=BASE, radius=10, subdivisionsX=16, subdivisionsY=12, constructionHistory=False
        )
        cmds.polySphere(
            name=TARGET, radius=10, subdivisionsX=24, subdivisionsY=24, constructionHistory=False
        )
        cmds.scale(1.15, 1.3, 0.9, TARGET)
        cmds.makeIdentity(TARGET, apply=True, scale=True)
        yield
    finally:
        left = [node for node in set(cmds.ls(long=True)) - before if cmds.objExists(node)]
        cmds.delete([node for node in left if cmds.objExists(node) and "|" in node])


def check_wrap_mesh() -> str:
    with meshes():
        rest, goal = points(BASE), points(TARGET)
        reply = call("wrap_mesh", **IN_PLACE)
        made = reply["mesh"]
        assert made == f"|{TARGET}_wrap", reply
        assert list(map(list, shape(made).getVertices())) == list(
            map(list, shape(BASE).getVertices())
        ), "the vertex order changed"
        assert list(map(list, shape(made).getUVs())) == list(map(list, shape(BASE).getUVs()))
        assert np.array_equal(points(BASE), rest), "the base moved"
        assert np.array_equal(points(TARGET), goal), "the target moved"
        before, after = far_from(TARGET, rest), far_from(TARGET, points(made))
        assert before > 2 and after < 0.1, (before, after)
        cmds.undo()
        assert not cmds.objExists(made), "one undo left the wrapped mesh"

        cmds.move(80, 5, 0, TARGET)
        placed = points(call("wrap_mesh", **PAIR, name="placed")["mesh"])
        floor, height = placed[:, 1].min(), np.ptp(placed[:, 1])
        assert abs(floor + 10) < 0.3 and abs(height - 20) < 0.3, (floor, height)
        assert np.abs(placed[:, 0]).max() < 15, "the wrap stands at the target"
    return f"order, UVs and originals kept, farthest vertex {before:.2f} -> {after:.3f} cm; placed"


def check_wrap_shape() -> str:
    with meshes():
        rest = points(BASE)
        reply = call("wrap_mesh", **IN_PLACE, keep="shape", name="egg", image=True)
        sheet = Path(reply["path"])
        assert sheet.stat().st_size > 10_000 and reply["views"] == ["front", "right", "back"], reply
        sheet.unlink()
        weight = f"{reply['shape']['node']}.egg"
        assert cmds.getAttr(weight) == 0 and np.array_equal(points(BASE), rest), "left at weight 1"
        cmds.setAttr(weight, 1)
        assert far_from(TARGET, points(BASE)) < 0.1
        cmds.undo()

        expect_error("wrap_mesh", "--name OTHER", **IN_PLACE, keep="shape", name="egg")
        for bad in ("2egg", "an egg", "envelope"):
            expect_error("wrap_mesh", "Pass --name", **IN_PLACE, keep="shape", name=bad)
        cmds.undo()
        assert not cmds.ls(cmds.listHistory(BASE), type="blendShape"), "one undo left the target"
    return "target at weight 0, drawn at 1, gone with one undo; a taken or bad name is refused"


def check_wrap_masks() -> str:
    with meshes():
        rest = points(BASE)
        first, second = f"{BASE}.f[0:47]", f"{BASE}.f[60:70]"
        faces = cmds.polyListComponentConversion([first, second], toVertex=True)
        named = [int(v.split("[")[1][:-1]) for v in cmds.ls(faces, flatten=True)]
        made = []
        for hold in ([f"{first}, {second},,"], [first, "", second]):
            reply = call("wrap_mesh", **IN_PLACE, hold=hold)
            assert reply["held_vertices"] == len(named), (reply["held_vertices"], len(named))
            made.append(points(reply["mesh"]))
        assert np.array_equal(made[0], made[1]), "a comma list and repeats differ"
        assert np.abs(made[0][named] - rest[named]).max() < 1e-5, "held vertices moved"
        assert np.abs(made[0] - rest).max() > 1, "nothing changed"

        free = f"{BASE}.vtx[100:120],{BASE}.vtx[130]"
        region = f"{first}, {BASE}.f[60:175]"
        reply = call("wrap_mesh", **IN_PLACE, keep="none", free=[free], region=[region])
        assert reply["free_vertices"] == 21 + 1 and reply["held_vertices"] > 0, reply
    return f"{len(named)} held vertices exact, commas and repeats alike; free and region too"


def check_wrap_hints() -> str:
    with meshes():
        for option, item, says in (
            ("free", f"{BASE}.f[", "not a component"),
            ("hold", f"{BASE}.nope[1]", "not in the scene"),
            ("hold", "wrap_nothing", "not in the scene"),
            ("region", f"{BASE}.f[5:9000]", "reaches outside the mesh"),
            ("region", "persp", "names no part of a mesh"),
        ):
            hint = f"--{option}: '{item}' "
            failed = expect_error("wrap_mesh", hint, **IN_PLACE, **{option: [item]})
            assert says in str(failed) and f'"{BASE}.f[1:5],{BASE}.f[8]"' in failed.hint, failed

        cmds.sets(f"{TARGET}.f[1:3]", name="wrap_other_set")
        one_side = f"{BASE}.vtx[{int(np.argmax(points(BASE)[:, 0]))}]"
        flat = cmds.polyPlane(name="wrap_flat", constructionHistory=False)[0]
        name_parts = "Name parts of wrap_base"
        for hint, params in (
            (name_parts, {"hold": [f"{TARGET}.f[1]"]}),
            (name_parts, {"hold": ["wrap_other_set"]}),
            ("Leave a part of wrap_base", {"hold": [BASE]}),
            ("Leave a part of wrap_base", {"free": [BASE]}),
            ("on both sides", {"hold": [one_side], "symmetry": True}),
            ("on both sides", {"free": [one_side], "symmetry": True}),
            ("bmaya guide wrap", {"hold": [one_side], "feather": -1}),
            ("--in-place takes it", {"target": flat, "in_place": False}),
            ("Name another mesh", {"target": BASE}),
        ):
            expect_error("wrap_mesh", hint, **{**IN_PLACE, **params})

        spot = f"side_l=vtx:{one_side.split('[')[1][:-1]}"
        call("wrap_points", **IN_PLACE, add=[spot], set=["side_l=vtx:400"])
        expect_error("wrap_mesh", "pairs.png` proposes the twins", **IN_PLACE, symmetry=True)
        cmds.move(1.5, 0, 0, f"{BASE}.vtx[40]", relative=True)
        expect_error("wrap_mesh", "vertices named above", **IN_PLACE, symmetry=True)

        for params in ({"remove": "ghost"}, {"accept": "ghost"}, {"set": ["ghost=vtx:1"]}):
            expect_error("wrap_points", "--points` lists", **IN_PLACE, **params)
        for spec in ("front:2", "left:0.01,0.01", "vtx:99999", "crop:0.5,0.5"):
            expect_error("wrap_points", "A spot is VIEW:U,V", **IN_PLACE, add=[f"p={spec}"])

        for stored in ("{broken", '{"points": {"side_l": {"vertices": [1, 2, 3]}}}'):
            cmds.setAttr(f"{BASE}.mwrapPoints", stored, type="string")
            expect_error("wrap_mesh", "cmds.deleteAttr(...) above", **IN_PLACE)
            expect_error("wrap_points", "cmds.deleteAttr(...) above", **IN_PLACE)
        cmds.delete("wrap_other_set")
        assert not cmds.objExists(f"{TARGET}_wrap"), "a refused wrap left a mesh"
    return "parts, symmetry, points, stored points, flat and same mesh: each its own next step"


def check_wrap_points() -> str:
    with meshes():
        added = call("wrap_points", **IN_PLACE, add=["ear_l=front:0.8,0.4"], mirror=True)
        rows = {row["name"]: row for row in added["points"]}
        assert sorted(rows) == ["ear_l", "ear_r"] and added["proposed"] == 2, added
        assert abs(rows["ear_l"]["base"][0] + rows["ear_r"]["base"][0]) < 0.1, rows
        assert far_from(TARGET, np.array([row["target"] for row in rows.values()])) < 0.1

        kept = call("wrap_points", **IN_PLACE, accept="ear_l", set=["ear_r=vtx:400"])
        assert kept["set"] == 2 and kept["proposed"] == 0, kept
        landing = next(row["target"] for row in kept["points"] if row["name"] == "ear_r")
        assert np.allclose(landing, points(TARGET)[400], atol=1e-2), landing
        cmds.undo()
        assert call("wrap_points", **IN_PLACE)["set"] == 0, "one undo left the points set"
        cmds.redo()
        assert call("wrap_mesh", **IN_PLACE, keep="none")["points"]["used"] == 2

        drawing = {**IN_PLACE, "only": "nose", "image": True}
        expect_error("wrap_points", "lists the points", **drawing)
        left = call("wrap_points", **IN_PLACE, remove="ear_l, ear_r")
        assert left["points"] == [] and "No points yet" in left["hint"], left
    return "add with its mirror, set, accept, one undo, an unknown name, remove"


def check_wrap_labels() -> str:
    from bmaya_bridge.handlers import _wrapsheet

    spots: list[tuple[np.ndarray, str]] = []
    for at, text in ((0.0, "#1"), (0.5, "#2"), (5.0, "#3")):
        _wrapsheet.add_spot(spots, np.array([at, 0.0, 0.0]), text, 1.0)
    assert [text for _, text in spots] == ["#1 #2", "#3"], spots
    return "problems in one place share a label"


def check_wrap_points_sheet() -> str:
    """The camera of a tile is set in the scene's unit, the plan is in centimetres."""
    from bmaya_bridge.handlers import _images

    unit = cmds.currentUnit(query=True, linear=True)
    sheets = []
    with meshes():
        call("wrap_points", **IN_PLACE, add=["ear_l=front:0.8,0.4"], set=["ear_l=vtx:300"])
        try:
            for linear in ("cm", "m"):
                cmds.currentUnit(linear=linear)
                reply = call("wrap_points", **IN_PLACE, image=True, show="overview", max_size=720)
                image = _images.load_opaque(reply["path"])
                assert (image.width(), image.height()) == (reply["width"], reply["height"])
                sheets.append(np.array(image.constBits()).reshape(image.height(), -1))
                Path(reply["path"]).unlink()
        finally:
            cmds.currentUnit(linear=unit)
    light = float((sheets[0] > 150).mean())
    apart = float((np.abs(sheets[0].astype(int) - sheets[1]) > 8).mean())
    assert light > 0.4, f"only {light:.0%} of the sheet is mesh"
    assert apart < 0.01, f"{apart:.0%} of the sheet differs in a scene in metres"
    return f"{light:.0%} of the overview is mesh, the same in centimetres and metres"


@contextlib.contextmanager
def blocked(package: str, reload: str = "") -> Iterator[None]:
    """Importing `package` fails; modules under `reload` are imported anew and put back after."""

    def loaded() -> dict[str, object]:
        roots = [root for root in (package, reload) if root]
        return {
            name: module
            for name, module in sys.modules.items()
            if any(name == root or name.startswith(f"{root}.") for root in roots)
        }

    kept = loaded()
    for name in kept:
        del sys.modules[name]
    sys.modules[package] = None
    try:
        yield
    finally:
        for name in loaded():
            del sys.modules[name]
        sys.modules.update(kept)
        for name, module in kept.items():
            parent, _, child = name.rpartition(".")
            if parent in sys.modules:
                setattr(sys.modules[parent], child, module)


def check_wrap_without_scipy() -> str:
    with meshes():
        nodes, rest = cmds.ls(), points(BASE)
        with blocked("scipy", reload="bmaya_bridge.wrapping"):
            for command in ("wrap_mesh", "wrap_points"):
                failed = expect_error(command, "Run `bmaya install`", **IN_PLACE)
                assert "needs scipy" in str(failed), failed
        assert cmds.ls() == nodes and np.array_equal(points(BASE), rest)
    return "refused with the way to install, nothing changed"


def check_wrap_without_mwrap() -> str:
    with meshes(), blocked("mwrap"):
        assert call("wrap_points", **IN_PLACE, add=["ear_l=front:0.8,0.4"])["proposed"] == 1
        assert call("wrap_mesh", **IN_PLACE)["ok"]
    return "both commands work where mwrap cannot be imported"


def check_wrap_old_points() -> str:
    """Points as mwrap's version 1 stored them, written by hand."""
    with meshes():
        face = shape(BASE).getPolygonVertices(40)
        vertices = [int(face[0]), int(face[1]), int(face[2])]
        landing = [round(float(v), 6) for v in points(TARGET)[300]]
        for node, entry in (
            (BASE, {"vertices": vertices, "weights": [1.0, 0.0, 0.0]}),
            (TARGET, {"at": landing, "set": True, "confidence": 1.0}),
        ):
            cmds.addAttr(node, longName="mwrapPoints", dataType="string")
            text = json.dumps({"version": 1, "points": {"ear": entry}})
            cmds.setAttr(f"{node}.mwrapPoints", text, type="string")

        listed = call("wrap_points", **IN_PLACE)
        [row] = listed["points"]
        assert listed["set"] == 1 and row["name"] == "ear" and row["state"] == "set", listed
        assert np.allclose(row["base"], points(BASE)[vertices[0]], atol=1e-2), row
        assert np.allclose(row["target"], landing, atol=1e-2), row

        reply = call("wrap_mesh", **IN_PLACE)
        assert reply["points"] == {"used": 1, "on_base": 1}, reply
        off = np.linalg.norm(points(reply["mesh"])[vertices[0]] - landing)
        assert off < 0.5, off
    return f"listed as set, used by the wrap, the point {off:.3f} cm from its landing"


def swell(name: str) -> None:
    """The upper side of the sphere `name` turned into a ball four times as wide as it was."""
    fn = shape(name)
    at = np.array([list(p)[:3] for p in fn.getPoints()])
    unit = at / np.linalg.norm(at, axis=1)[:, None]
    edge, size = 0.7, 14.0
    foot = np.arccos(np.clip(unit[:, 1], -1, 1))
    grown = np.pi - np.arcsin(10 * np.sin(edge) / size)
    angle = foot / edge * grown
    flat = np.hypot(unit[:, 0], unit[:, 2])
    out = unit[:, [0, 2]] / np.maximum(flat, 1e-9)[:, None] * (size * np.sin(angle))[:, None]
    up = size * np.cos(angle) + 10 * np.cos(edge) - size * np.cos(grown)
    ball = np.column_stack([out[:, 0], up, out[:, 1]])
    fn.setPoints([om.MPoint(*p) for p in np.where((foot < edge)[:, None], ball, at)])


def check_wrap_even() -> str:
    with meshes():
        cmds.delete(BASE, TARGET)
        for name, count in ((BASE, 32), (TARGET, 80)):
            cmds.polySphere(n=name, r=10, sx=count, sy=count, constructionHistory=False)
        swell(TARGET)
        rest = points(BASE)
        top = rest[:, 1] > 10 * np.cos(0.8)

        wrapped = call("wrap_mesh", **IN_PLACE, morph=True, keep="mesh", name="wrap_even")
        layout, quality = wrapped["layout"], wrapped["quality"]
        assert layout["method"] == "even" and layout["growth"] > 4, layout
        assert quality["flipped"] == 0 and quality["uncovered"] < 2, quality
        laid = points(wrapped["mesh"])
        away = rest[:, 1] < 10 * np.cos(1.2)
        assert np.array_equal(laid[away], rest[away]), "skin far from the part moved"
        assert far_from(TARGET, laid[top]) < 0.5

        cmds.sets([f"{BASE}.vtx[{v}]" for v in np.flatnonzero(top)], name="wrap_top")
        named = call("wrap_mesh", **IN_PLACE, region=["wrap_top"], keep="none")
        assert named["layout"]["method"] == "even", named["layout"]
        assert named["held_vertices"] == int((~top).sum()), named

        old = call("wrap_mesh", **IN_PLACE, region=["wrap_top"], keep="none", layout="nearest")
        assert old["layout"] == {"method": "nearest"} and "--region" in old["hint"], old

        ring = [f"{BASE}.vtx[{v}]" for v in np.flatnonzero(np.abs(rest[:, 1]) < 3)]
        swollen = {**IN_PLACE, "keep": "none", "region": ring}
        cmds.scale(1.4, 1, 1.4, [f"{TARGET}.vtx[{v}]" for v in low(TARGET)])
        error = expect_error("wrap_mesh", **swollen, layout="even")
        assert "--layout even does not suit" in str(error) and error.hint, error
        fallen = call("wrap_mesh", **swollen)["layout"]
        assert fallen["method"] == "nearest" and fallen["advice"], fallen
        both = call("wrap_mesh", **{**swollen, "region": [*ring, "wrap_top"]})["layout"]
        assert both["method"] == "even" and both["parts"] == 1 and both["advice"], both
        expect_error("wrap_mesh", **IN_PLACE, layout="flat")
    return f"grew {layout['growth']} times, {quality['uncovered']}% bare, reasons given"


def low(name: str) -> list[int]:
    return np.flatnonzero(np.abs(points(name)[:, 1]) < 3).tolist()


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("wrap_mesh", check_wrap_mesh),
    ("wrap as a blend shape", check_wrap_shape),
    ("wrap masks", check_wrap_masks),
    ("wrap lays a grown part evenly", check_wrap_even),
    ("wrap hints", check_wrap_hints),
    ("wrap_points", check_wrap_points),
    ("wrap problem labels", check_wrap_labels),
    ("wrap points sheet", check_wrap_points_sheet),
    ("wrap without scipy", check_wrap_without_scipy),
    ("wrap without mwrap", check_wrap_without_mwrap),
    ("wrap old points", check_wrap_old_points),
]
