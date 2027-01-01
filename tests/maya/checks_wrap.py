"""`bmaya wrap`: a sphere wrapped onto an egg."""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import maya.api.OpenMaya as om
import numpy as np
from bmaya_bridge.handlers import _wrapadvice, wrap
from harness import call, expect_error
from maya import cmds

BASE = "wrap_base"
TARGET = "wrap_scan"
PAIR = {"base": BASE, "target": TARGET}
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


def check_wrap_at_target() -> str:
    with meshes():
        cmds.xform(BASE, pivots=(3, 4, 5), rotation=(0, 20, 0), worldSpace=True)
        cmds.xform(TARGET, scale=(2, 2, 2), rotation=(0, 90, 0), translation=(80, 5, 0))
        goal = points(TARGET)

        there = call("wrap_mesh", **PAIR, name="there", on_target=True)
        here = call("wrap_mesh", **PAIR, name="here")

        assert (
            there["stands_at"] == "target" and here["stands_at"] == "base" and here["target_moved"]
        )
        assert "--on-target" in here["hint"] and "--on-target" not in there["hint"], here["hint"]
        off = far_from(TARGET, points(there["mesh"]))
        size = float(np.linalg.norm(np.ptp(goal, axis=0)))
        assert off < 0.003 * size, (off, size)
        assert far_from(TARGET, points(here["mesh"])) > 0.5 * size
        own = [
            np.array(shape(name).getPoints(om.MSpace.kObject))[:, :3]
            for name in (there["mesh"], here["mesh"])
        ]
        assert np.abs(own[0] - own[1]).max() < 1e-3, "the points left the frame of the base"
        expect_error("wrap_mesh", "goes with --keep mesh", **PAIR, keep="shape", on_target=True)
        expect_error("wrap_mesh", "away from the base", **IN_PLACE)
    return f"the result lies on a target turned, doubled and moved, {off:.4f} off"


def check_wrap_fixes() -> str:
    with meshes():
        cmds.select(clear=True)
        spike = cmds.polyCube(width=3, height=30, depth=3, name="fix_spike")[0]
        cmds.move(0, 20, 0, spike)
        united = cmds.polyUnite(TARGET, spike, name="fix_target", constructionHistory=False)[0]
        try:
            reply = call("wrap_mesh", base=BASE, target=united, in_place=True, keep="none")
        finally:
            cmds.delete(united)
        kinds = list(dict.fromkeys(problem["kind"] for problem in reply["problems"]))
        assert {fix["kind"] for fix in reply["fixes"]} <= set(kinds) and reply["fixes"], reply
        said = [fix["do"] for fix in reply["fixes"]]
        assert all("bmaya wrap" in do or "do not help" in do for do in said), said
        assert all("--in-place --" in do for do in said if "bmaya wrap" in do), said
        assert "`fixes`" in reply["hint"], reply["hint"]

        apart = (*_wrapadvice.INSTEAD, "passage")
        named = [kind for kind in _wrapadvice.ADVICE if kind not in apart]
        every = {
            "problems": [{"kind": kind, "worst": 7, "point": "nose"} for kind in reversed(named)],
            "quality": {"flipped": 500},
            "passage": {
                "step": 2.0,
                "used": {"width": 3.0, "feather": 2.0},
                "wanted": {"width": 9.0, "feather": 6.0},
                "lacking": 4.0,
                "unit": "cm",
            },
        }

        def advice(told: dict[str, Any], shows: str, feather: bool = False) -> dict[str, str]:
            fixes = _wrapadvice.fixes(told, "a b", False, shows, feather)
            return {fix["kind"]: fix["do"] for fix in fixes}

        fixes = _wrapadvice.fixes(every, "a b", False, "body", False)
        assert [fix["kind"] for fix in fixes] == named, fixes
        assert not any("{" in fix["do"] for fix in fixes), fixes

        bad = {"kind": "passage", "worst": 7}
        narrow = {**every, "problems": [*every["problems"], bad]}
        assert "about 4 cm wider" in advice(narrow, "body")["passage"]
        assert "give it 6 and more" in advice(narrow, "body", feather=True)["passage"]
        assert "coarse" not in advice(narrow, "body"), "what a bad passage causes has its own fix"
        for shows, says in (
            ("body", "--add body"),
            ("hands", "--add hands"),
            ("face", "--add face"),
        ):
            assert says in advice(every, shows)["flipped"] and says in advice(every, shows)["loose"]
        alone = advice(every, "")
        assert not any("--add body" in do or "feature" in do for do in alone.values()), alone

        every["folds"] = {
            "width": 1.5,
            "polygon": 2.0,
            "surface": 2.8,
            "times": 6,
            "unit": "cm",
        }
        do = advice(every, "")
        assert "6 times finer" in do["coarse"] and "1.5 cm wide" in do["coarse"], do
        assert set(do).isdisjoint(_wrapadvice.FROM_FOLDS), do
        lies = {"surface": 2.8, "followed": True, "stretched": 90}
        said = wrap.next_step({"ok": True, "folds": lies}, False)
        assert "2.8 times" in said and "90 vertices" in said and "No problems found" in said, said

        passage = {**every["passage"], "features": {"mouth": 0.8, "chin": 0.5}}
        said = wrap.next_step({"ok": True, "passage": passage}, False)
        assert "goes over in 3 cm (feather 2), a smooth way takes 9 cm (6)" in said, said
        assert "in cm off: mouth 0.8, chin 0.5" in said and "No other problems" in said, said
        passage = {**passage, "used": passage["wanted"], "features": {}}
        assert wrap.next_step({"ok": True, "passage": passage}, False).startswith("No problems")

        every.pop("folds")
        every["problems"] = [{"kind": "flipped", "worst": 7, "beside_held": True}]
        assert "next to the held part" in advice(every, "face")["flipped"]

        flipped = {"kind": "flipped", "worst": 7, "centre": [0.0, 0.0, 1.0]}
        told = {"problems": [flipped], "quality": {"flipped": 500}}
        spots = {"wrist": np.array([0.0, 0.0, 3.0]), "crown": np.array([0.0, 60.0, 0.0])}
        _wrapadvice.name_near(told["problems"], spots, 100.0)
        (fix,) = _wrapadvice.fixes(told, "a b", False, "body", False)
        assert flipped["near"] == ["wrist"], flipped
        assert "--remove it" in fix["do"] and "--add body" not in fix["do"], fix
    return f"what to do about {', '.join(kinds)}"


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


def check_wrap_stood_there() -> str:
    with meshes():
        cmds.delete(BASE, TARGET)
        cmds.polyCylinder(name=BASE, radius=10, height=40, subdivisionsY=8, subdivisionsCaps=0)
        front = [f"{BASE}.f[{20 * row}:{20 * row + 4}]" for row in range(8)]
        cmds.delete(f"{BASE}.f[160:161]", *front)
        cmds.delete(BASE, constructionHistory=True)
        cmds.duplicate(BASE, name=TARGET)
        low = np.flatnonzero(points(TARGET)[:, 1] < -19)
        cmds.move(0, -4, 0, *(f"{TARGET}.vtx[{v}]" for v in low), relative=True)
        sized = call("wrap_mesh", **PAIR)
        assert sized["fit"]["scale"] < 0.95, sized["fit"]
        assert "--in-place keeps TARGET where it is" in sized["hint"], sized["hint"]
        kept = call("wrap_mesh", **IN_PLACE)
        assert "--in-place" not in kept["hint"], kept["hint"]
    return f"sized {sized['fit']['scale']:.2f} times though it stood there: --in-place"


def check_wrap_riding() -> str:
    with meshes():
        skin = len(points(BASE))
        eye = cmds.polySphere(radius=1.5, subdivisionsX=8, subdivisionsY=8)[0]
        cmds.move(1, 0, 9.4, eye)  # on one side alone: --symmetry is not refused for it
        cmds.polyUnite(BASE, eye, name="wrap_head", constructionHistory=False)
        reply = call("wrap_mesh", **{**IN_PLACE, "base": "wrap_head"}, symmetry=True)
        riding = reply["riding"]
        assert riding["total"] == 1 and riding["parts"][0]["vertex"] == skin, riding
        laid = points(reply["mesh"])[skin:]
        out = np.linalg.norm(laid - laid.mean(axis=0), axis=1)
        assert out.max() / out.min() < 1.02, "the eye lost its shape"
    return f"an eye rode with the skin, its radius within {out.max() / out.min() - 1:.1%}"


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
        assert "other_side" not in kept["points"][0], kept["points"]
        cmds.undo()
        assert call("wrap_points", **IN_PLACE)["set"] == 0, "one undo left the points set"
        cmds.redo()

        behind = points(TARGET)[int(np.argmin(points(TARGET)[:, 2]))]
        front = call("wrap_points", **IN_PLACE, set=[f"ear_l={','.join(map(str, behind))}"])
        assert [row["name"] for row in front["points"] if row.get("other_side")] == ["ear_l"], front
        assert "ear_l lands on the other side" in front["hint"], front["hint"]
        cmds.undo()
        wrapped = call("wrap_mesh", **IN_PLACE)
        assert wrapped["points"]["used"] == 2
        assert not cmds.attributeQuery("mwrapPoints", node=wrapped["mesh"], exists=True)

        drawing = {**IN_PLACE, "only": "nose", "image": True}
        expect_error("wrap_points", "lists the points", **drawing)
        left = call("wrap_points", **IN_PLACE, remove="ear_l, ear_r")
        assert left["points"] == [] and "No points yet" in left["hint"], left
        for mesh in (BASE, TARGET):
            assert not cmds.attributeQuery("mwrapPoints", node=mesh, exists=True), mesh
    return "add with its mirror, set, accept, one undo, an unknown name, remove"


def check_wrap_lines() -> str:
    """A quarter of a ring of the ball, led to a row above it on the target."""
    from bmaya_bridge.handlers import _images

    ring = [6 * 16 + column for column in range(9)]
    adds = [f"start_l=vtx:{ring[0]}", f"low=vtx:{ring[4]}", f"end=vtx:{ring[8]}"]
    with meshes():
        drawn = call(
            "wrap_points",
            **IN_PLACE,
            add=adds,
            line=["lip=start_l,low,end"],
            image=True,
            only="lip",
            max_size=960,
        )
        assert [row["edges"] for row in drawn["lines"]] == [8], drawn["lines"]
        assert drawn["lines"][0]["waits_for"] == ["start_l", "low", "end"], drawn["lines"]
        picture = _images.load_opaque(drawn["path"])
        assert picture.width() == drawn["width"] and "not_drawn" not in drawn, drawn
        assert drawn["only"] == ["lip"], "the CLI takes a reply without it for an older bridge"
        Path(drawn["path"]).unlink()
        assert call("wrap_mesh", **IN_PLACE, keep="none")["lines"] == {"used": [], "on_base": 1}

        assert "zigzag" not in drawn["lines"][0], drawn["lines"]
        across = [f"{name}=vtx:{row * 16 + row}" for name, row in (("a", 2), ("b", 5), ("c", 8))]
        bent = call("wrap_points", **IN_PLACE, add=across, line=["slant=a,b,c"])
        assert bent["lines"][1]["zigzag"] >= 2 and "slant zigzags" in bent["hint"], bent
        cmds.undo()

        expect_error("wrap_points", "is on line lip", **IN_PLACE, remove="low")
        expect_error("wrap_points", "no point 'top' for the line", **IN_PLACE, line=["b=low,top"])
        expect_error("wrap_points", "is a point", **IN_PLACE, line=["low=start_l,end"])
        expect_error("wrap_points", "NAME=A,B,C", **IN_PLACE, line=["lip"])

        goal = points(TARGET)
        up = np.argsort(np.linalg.norm(goal - points(BASE)[ring[4]] - [0, 3, 0], axis=1))[0]
        ready = call("wrap_points", **IN_PLACE, set=[f"low=vtx:{up}"], accept="start_l,end")
        assert ready["lines"][0]["state"] == "set", ready["lines"]
        wrapped = call("wrap_mesh", **IN_PLACE, keep="mesh")
        assert wrapped["lines"]["used"] == ["lip"], wrapped["lines"]
        lip = points(wrapped["mesh"])[ring]
        assert np.linalg.norm(lip[4] - goal[up]) < 0.1, lip[4] - goal[up]
        steps = np.linalg.norm(np.diff(lip, axis=0), axis=1)
        for half in (steps[:4], steps[4:]):
            assert half.max() / half.min() < 1.15, steps

        cmds.duplicate(TARGET, name="wrap_other_scan")
        cmds.deleteAttr("wrap_other_scan.mwrapPoints")
        again = call("wrap_points", base=BASE, target="wrap_other_scan", in_place=True)
        assert again["lines"][0]["state"] == "waits" and again["proposed"] == 3, again
        cmds.undo()
        gone = call("wrap_points", **IN_PLACE, remove="lip,low")
        assert gone["lines"] == [] and len(gone["points"]) == 2, gone
    return f"8 edges on the line, spacing within {max(steps[:4]) / min(steps[:4]) - 1:.0%}"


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


def check_wrap_hidden_target() -> str:
    from bmaya_bridge.handlers import _images

    def overview() -> np.ndarray:
        reply = call("wrap_points", **IN_PLACE, image=True, show="overview", max_size=480)
        image = _images.load_opaque(reply["path"])
        Path(reply["path"]).unlink()
        return np.array(image.constBits()).reshape(image.height(), -1).astype(int)

    with meshes():
        cmds.group(TARGET, name="wrap_parent")
        layer = cmds.createDisplayLayer(name="wrap_layer", empty=True)
        cmds.editDisplayLayerMembers(layer, "wrap_parent")
        plain = overview()
        for plug in (f"{TARGET}.visibility", "wrap_parent.visibility", f"{layer}.visibility"):
            cmds.setAttr(plug, False)
            apart = float((np.abs(plain - overview()) > 8).mean())
            assert apart < 0.001, f"{plug} off: {apart:.0%} of the sheet differs"
            assert not cmds.getAttr(plug), f"{plug} was left on"
            cmds.setAttr(plug, True)
        cmds.delete(layer)
    return "drawn though hidden itself, by its parent and by a layer; left hidden after"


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


def check_wrap_grown() -> str:
    with meshes():
        cmds.delete(BASE, TARGET)
        for name, count in ((BASE, 48), (TARGET, 80)):
            cmds.polySphere(n=name, r=10, sx=count, sy=count, constructionHistory=False)
        swell(TARGET)
        rest = points(BASE)
        top = rest[:, 1] > 10 * np.cos(0.8)

        wrapped = call("wrap_mesh", **IN_PLACE, morph=True, name="wrap_grown", image=True)
        quality = wrapped["quality"]
        # the sharp crease under the ball falls inside one row of faces, which cuts it off
        assert quality["flipped"] == 0 and quality["uncovered"] < 3, quality
        assert quality["jump_p95"] < 1.3, quality
        laid = points(wrapped["mesh"])
        away = rest[:, 1] < 10 * np.cos(1.2)
        assert np.array_equal(laid[away], rest[away]), "skin far from the part moved"
        assert far_from(TARGET, laid[top]) < 0.5
        close = wrapped["close_up"]
        assert close["of"] == "the worst spot" and len(close["views"]) == 3, close
        Path(wrapped["path"]).unlink()

        cmds.sets([f"{BASE}.vtx[{v}]" for v in np.flatnonzero(top)], name="wrap_top")
        named = call("wrap_mesh", **IN_PLACE, region=["wrap_top"], keep="none")
        assert named["held_vertices"] == int((~top).sum()), named
    return (
        f"{quality['uncovered']}% bare, neighbors differ {quality['jump_p95']} times, drawn close"
    )


def check_wrap_sheet() -> str:
    """TARGET stands under the result on the sheet, and a stretch all over is said in words."""
    from bmaya_bridge.handlers import _images

    with meshes():
        cmds.scale(1.0, 2.2, 1.0, TARGET)
        reply = call("wrap_mesh", **IN_PLACE, image=True, max_size=1200)
        picture = _images.load_opaque(reply["path"])
        assert (picture.width(), picture.height()) == (reply["width"], reply["height"]), reply
        data = np.frombuffer(picture.constBits(), dtype=np.uint8)
        pixels = data.reshape(picture.height(), -1, 4)[:, : picture.width(), :3].astype(int)
        bluer = (
            (pixels[..., 0] - pixels[..., 2] > 12)
            & (pixels.min(axis=2) > 110)
            & (pixels.max(axis=2) < 225)
        )
        rows = np.flatnonzero(bluer.mean(axis=1) > 0.05) / picture.height()
        assert 0.15 < rows.min() < 0.35 and rows.max() > 0.7, (rows.min(), rows.max())
        assert reply["height"] <= 1300 and len(reply["views"]) == 3, reply
        Path(reply["path"]).unlink()
    return f"the target is drawn over {len(rows) / len(pixels):.0%} of the sheet's height"


def add_mesh(name: str, mesh: object, scale: float = 100.0) -> str:
    """A mesh of the wrap's test shapes in the scene, in centimeters."""
    points = [om.MPoint(*(scale * point)) for point in mesh.points]  # type: ignore[attr-defined]
    triangles = mesh.triangles  # type: ignore[attr-defined]
    made = om.MFnMesh().create(points, [3] * len(triangles), triangles.ravel().tolist())
    return str(cmds.rename(om.MFnDagNode(made).fullPathName(), name))


def check_wrap_part() -> str:
    from bmaya_bridge.handlers.wrap import load_wrapping

    load_wrapping()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from wrapping.figure import CELL, HEAD_AT, figure, head, two_heads

    before = set(cmds.ls(long=True))
    try:
        base = add_mesh("wrap_head", head())
        rest = points(base)
        whole = add_mesh("wrap_figure", figure(CELL))
        cmds.xform(whole, translation=(300, 20, -50), rotation=(20, 130, -40), scale=(1.6,) * 3)
        reply = call("wrap_mesh", base=base, target=whole, keep="none")
        fit = reply["fit"]
        size = 1.6 * fit["scale"]
        assert fit["how"] == "part" and "candidates" not in fit and fit["clear"] > 1.5, fit
        assert abs(size - 1) < 0.05, f"the head of the figure came out {size:.2f} times the base"
        matrix = np.array(cmds.xform(whole, query=True, worldSpace=True, matrix=True)).reshape(4, 4)
        neck = 100 * HEAD_AT.offset @ matrix[:3, :3] + matrix[3, :3]
        landed = fit["scale"] * np.array(fit["rotation"]) @ neck + fit["offset"]
        assert np.linalg.norm(landed) < 1.5, f"the head of the figure lies {landed} cm off the base"
        assert reply["quality"]["distance_p95"] < 1 and np.array_equal(points(base), rest), reply

        twins = add_mesh("wrap_twins", two_heads())
        cmds.move(0, 200, 0, twins)
        doubt = call("wrap_mesh", base=base, target=twins, keep="none")
        places = doubt["fit"]["candidates"]
        assert len(places) == 2 and "--onto" in doubt["hint"], doubt["fit"]
        sides = sorted(points(twins)[place["vertex"]][0] for place in places)
        assert sides[0] < 0 < sides[1], f"the two places are one head: {places}"
        assert all(abs(place["centre"][1] - 200) < 20 for place in places), places

        right = [f"{twins}.vtx[{v}]" for v in np.flatnonzero(points(twins)[:, 0] > 0)]
        cmds.sets(cmds.polyListComponentConversion(right, toFace=True), name="wrap_right_head")
        named = call("wrap_mesh", base=base, target=twins, keep="mesh", onto=["wrap_right_head"])
        assert "candidates" not in named["fit"] and named["onto"]["vertices"] > 100, named
        made = points(named["mesh"])
        assert np.abs(made.mean(axis=0) - rest.mean(axis=0)).max() < 2, "the base left its place"
        assert far_from(base, made) < 3, "the wrap is not the right head, turned a quarter"

        pair = call("wrap_points", base=base, target=twins, onto=[f"{twins}.f[0:3]"])
        assert pair["fit"]["how"] in ("part", "standing"), pair["fit"]
        hint = f'"{twins}.f[1:5],{twins}.f[8]"'
        for item, says in ((f"{base}.f[1]", f"Name parts of {twins}"), ("wrap_nothing", hint)):
            expect_error("wrap_mesh", says, base=base, target=twins, onto=[item])
        expect_error("wrap_mesh", "", base=base, target=twins, onto=[f"{twins}.vtx[3]"])
    finally:
        left = [node for node in set(cmds.ls(long=True)) - before if cmds.objExists(node)]
        cmds.delete([node for node in left if cmds.objExists(node)])
    return f"a head found on a figure at {size:.3f} of its size; two heads named, --onto takes one"


def built(
    name: str,
    sdf: Callable[[np.ndarray], np.ndarray],
    cell: float,
    bend: object,
    box: tuple[object, object] | None = None,
) -> None:
    """A shape of the stand as a mesh in the scene, in centimetres; in the box of a hand unless
    another is given."""
    from wrapping.body import surface_nets
    from wrapping.stand_shapes import HAND

    at, quads = surface_nets(sdf, cell, *(np.array(corner) for corner in box or HAND))
    at = 100.0 * (at if bend is None else bend(at))
    counts = [4] * len(quads)
    made = om.MFnMesh().create(
        [om.MPoint(*p) for p in at], counts, np.asarray(quads).ravel().tolist()
    )
    om.MFnDagNode(made).setName(name)
    cmds.sets(name, edit=True, forceElement="initialShadingGroup")


def check_wrap_finds_hands() -> str:
    tests = str(Path(__file__).resolve().parents[1])
    if tests not in sys.path:
        sys.path.insert(0, tests)
    from bmaya_bridge.handlers.wrap import load_wrapping

    load_wrapping()
    from wrapping.heads_and_hands import curl, hand_sdf, mitten_sdf

    before = set(cmds.ls(long=True))
    try:
        built("found_hand", hand_sdf, 0.004, None)
        built("found_fist", hand_sdf, 0.003, lambda p: curl(p, (95.0, 100.0, 90.0, 1.0, 60.0)))
        built("found_mitten", mitten_sdf((0, 1, 2, 3)), 0.003, None)
        fist = {"base": "found_hand", "target": "found_fist", "in_place": True}
        mitten = {**fist, "target": "found_mitten"}

        found = call("wrap_points", **fist, add=["hands", "knuckle=vtx:10"])
        rows = {row["name"]: row for row in found["points"]}
        assert len(rows) == 12 and found["proposed"] == 12, found
        assert found["to_check"] == ["wrist_thumb", "wrist_little"], found["to_check"]
        tip = np.array(rows["little_tip"]["target"])
        assert far_from("found_fist", tip[None]) < 0.05, tip
        assert tip[2] > 1.0, f"the little finger is rolled in, its tip was found at {tip}"

        other = call("wrap_points", **mitten)
        rows = {row["name"]: row for row in other["points"]}
        assert other["fused"] == ["index", "middle", "ring", "little"], other
        assert rows["thumb_tip"]["state"] == "proposed", rows["thumb_tip"]
        assert rows["middle_tip"]["state"] == "missing", rows["middle_tip"]
        assert "one lump" in other["hint"], other["hint"]

        wrapped = call("wrap_mesh", **fist, keep="none")
        assert "little_tip" in wrapped["found"] and "wrist_thumb" not in wrapped["found"], wrapped
        expect_error("wrap_points", "has none to find", **mitten, add=["body"])
    finally:
        left = [node for node in set(cmds.ls(long=True)) - before if cmds.objExists(node)]
        cmds.delete([node for node in left if cmds.objExists(node) and "|" in node])
    return "eleven points of a hand, the doubtful wrists, a rolled finger, a mitten, a plain wrap"


def check_wrap_finds_face() -> str:
    tests = str(Path(__file__).resolve().parents[1])
    if tests not in sys.path:
        sys.path.insert(0, tests)
    from bmaya_bridge.handlers.wrap import load_wrapping

    load_wrapping()
    from wrapping.heads_and_hands import FEATURES, head_sdf, other_head
    from wrapping.stand_shapes import HEAD

    def shut(p: np.ndarray) -> np.ndarray:
        return head_sdf(p, mouth=False)

    before = set(cmds.ls(long=True))
    try:
        built("found_head", head_sdf, 0.003, None, HEAD)
        built("found_other", head_sdf, 0.003, other_head, HEAD)
        built("found_shut", shut, 0.004, None, HEAD)
        other = {"base": "found_head", "target": "found_other", "in_place": True}

        found = call("wrap_points", **other, add=["face"], image=True, max_size=900)
        Path(found["path"]).unlink()
        rows = {row["name"]: row for row in found["points"]}
        lines = {row["name"]: row for row in found["lines"]}
        assert {"nose_tip", "chin", "ear_top_l", "ear_lobe_r", "mouth_l", "lip_top"} <= set(rows)
        assert not [name for name in rows if name.startswith(("eye", "lid"))], sorted(rows)
        assert sorted(lines) == ["lip_lower", "lip_upper"], lines
        assert lines["lip_upper"]["state"] == "waits", lines["lip_upper"]
        assert found["proposed"] == len(rows) and "nose_root" in found["to_check"], found
        assert "nose_tip" not in found["to_check"], found["to_check"]
        assert found["no_opening"] == ["eye_l", "eye_r"], found.get("no_opening")
        assert "no opening at eye_l, eye_r" in found["hint"], found["hint"]
        tip = np.array(rows["nose_tip"]["target"])
        nose = 100.0 * other_head(np.array(FEATURES[:1]))[0]
        assert np.linalg.norm(tip - nose) < 1.2, f"the nose landed at {tip}, it is at {nose}"

        accepted = call("wrap_points", **other, accept="all")
        assert [row["state"] for row in accepted["lines"]] == ["set", "set"], accepted["lines"]
        wrapped = call("wrap_mesh", **other, keep="none")
        assert wrapped["lines"]["used"] == ["lip_upper", "lip_lower"], wrapped["lines"]

        shut_mouth = {"base": "found_head", "target": "found_shut", "in_place": True}
        closed = call("wrap_points", **shut_mouth, image=True, max_size=900)
        Path(closed["path"]).unlink()
        rows = {row["name"]: row for row in closed["points"]}
        assert sorted(closed["unseen"]) == ["lip_bottom", "lip_top", "mouth_l", "mouth_r"], closed
        assert rows["mouth_l"]["state"] == "missing", rows["mouth_l"]
        assert rows["chin"]["state"] == "proposed", rows["chin"]
        assert "shows no such place" in closed["hint"], closed["hint"]
    finally:
        left = [node for node in set(cmds.ls(long=True)) - before if cmds.objExists(node)]
        cmds.delete([node for node in left if cmds.objExists(node) and "|" in node])
    return "nose, chin, ears and a mouth with its lip lines, a wrap along them, a shut mouth unseen"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("wrap_mesh", check_wrap_mesh),
    ("wrap at the target", check_wrap_at_target),
    ("wrap says what to fix", check_wrap_fixes),
    ("wrap as a blend shape", check_wrap_shape),
    ("wrap masks", check_wrap_masks),
    ("wrap onto a target that stands right", check_wrap_stood_there),
    ("wrap riding parts", check_wrap_riding),
    ("wrap lays a grown part evenly", check_wrap_grown),
    ("wrap sheet shows the target", check_wrap_sheet),
    ("wrap a part of a model", check_wrap_part),
    ("wrap hints", check_wrap_hints),
    ("wrap_points", check_wrap_points),
    ("wrap points found by shape", check_wrap_finds_hands),
    ("wrap face found by shape", check_wrap_finds_face),
    ("wrap lines", check_wrap_lines),
    ("wrap problem labels", check_wrap_labels),
    ("wrap points sheet", check_wrap_points_sheet),
    ("wrap points of a hidden target", check_wrap_hidden_target),
    ("wrap without scipy", check_wrap_without_scipy),
    ("wrap without mwrap", check_wrap_without_mwrap),
    ("wrap old points", check_wrap_old_points),
]
