"""`bmaya wrap` through the real mwrap: a sphere wrapped onto an egg."""

from __future__ import annotations

import contextlib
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


def mwrap_missing() -> str:
    """Why mwrap cannot be used here, or "" when it can."""
    from bmaya_bridge.errors import BridgeError
    from bmaya_bridge.handlers import wrap

    try:
        wrap.mwrap_commands()
    except BridgeError as exc:
        return exc.message
    return ""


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
    missing = mwrap_missing()
    if missing:
        return f"skipped, {missing}"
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
    missing = mwrap_missing()
    if missing:
        return f"skipped, {missing}"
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
    missing = mwrap_missing()
    if missing:
        return f"skipped, {missing}"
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
    missing = mwrap_missing()
    if missing:
        return f"skipped, {missing}"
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
    missing = mwrap_missing()
    if missing:
        return f"skipped, {missing}"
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

        left = call("wrap_points", **IN_PLACE, remove="ear_l, ear_r")
        assert left["points"] == [] and "No points yet" in left["hint"], left
    return "add with its mirror, set, accept, one undo, remove"


def check_wrap_labels() -> str:
    from bmaya_bridge.handlers import wrap

    spots: list[tuple[np.ndarray, str]] = []
    for at, text in ((0.0, "#1"), (0.5, "#2"), (5.0, "#3")):
        wrap.add_spot(spots, np.array([at, 0.0, 0.0]), text, 1.0)
    assert [text for _, text in spots] == ["#1 #2", "#3"], spots
    return "problems in one place share a label"


def check_wrap_points_sheet() -> str:
    """The camera of a tile is set in the scene's unit, the plan is in centimetres."""
    from bmaya_bridge.handlers import _images

    missing = mwrap_missing()
    if missing:
        return f"skipped, {missing}"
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


def check_wrap_without_mwrap() -> str:
    def imported() -> dict[str, object]:
        return {name: mod for name, mod in sys.modules.items() if name.split(".")[0] == "mwrap"}

    def without(module: str, contains: str) -> None:
        kept = imported()
        blocked = {name: sys.modules.get(name) for name in (module,)}
        for name in kept:
            del sys.modules[name]
        sys.modules[module] = None
        try:
            for command in ("wrap_mesh", "wrap_points"):
                expect_error(command, contains, **IN_PLACE)
        finally:
            del sys.modules[module]
            for name in imported():
                del sys.modules[name]
            sys.modules.update({name: mod for name, mod in blocked.items() if mod is not None})
            sys.modules.update(kept)

    with meshes():
        nodes, rest = cmds.ls(), points(BASE)
        installed = not mwrap_missing()
        without("mwrap", "https://github.com/Snuux/mwrap")
        if installed:
            without("scipy", "pip install --no-deps")
        assert cmds.ls() == nodes and np.array_equal(points(BASE), rest)
    return "refused with the way to install, nothing changed" + (
        "" if installed else "; the missing package skipped, no mwrap here"
    )


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("wrap_mesh", check_wrap_mesh),
    ("wrap as a blend shape", check_wrap_shape),
    ("wrap masks", check_wrap_masks),
    ("wrap hints", check_wrap_hints),
    ("wrap_points", check_wrap_points),
    ("wrap problem labels", check_wrap_labels),
    ("wrap points sheet", check_wrap_points_sheet),
    ("wrap without mwrap", check_wrap_without_mwrap),
]
