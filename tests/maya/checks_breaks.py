"""The places `views --style zebra` names, the rings it draws and the blend shapes it checks."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from typing import Any

import numpy as np
from checks_zebra import DENTED, RADIUS, ball, push_in, vertex_near
from harness import assert_read_only, call, expect_error
from maya import cmds

# Spots on the ball that `--views front` sees, far enough apart to break on their own.
RED = 130
SPOTS = (DENTED, (-1.8, 1.2, 4.5), (1.8, -1.6, 4.4))


def sheet(name: str, **params: object) -> dict[str, Any]:
    options: dict[str, Any] = {"views": "front", "max_size": 600, **params}
    return assert_read_only("get_model_views", names=name, style="zebra", **options)


def breaks(name: str, **params: object) -> list[dict[str, Any]]:
    found = sheet(name, **params)["breaks"]
    assert found["shown"] == len(found["items"]) <= found["total"], found
    return found["items"]


def number_of(vertex: str) -> int:
    return int(vertex.split("[")[1].rstrip("]"))


def ring_pixels(path: str) -> np.ndarray:
    """Which pixels are the red of a ring, rows by columns. Smoothed text has only faint red."""
    from bmaya_bridge.handlers._qt import qt_gui

    gui = qt_gui()
    image = gui.QImage(path).convertToFormat(gui.QImage.Format_RGB32)
    data = np.frombuffer(image.constBits(), dtype=np.uint8)
    pixels = data.reshape(image.height(), image.width(), 4).astype(int)
    return pixels[:, :, 2] - pixels[:, :, 1] > RED


def bulge(name: str, target: str, spot: tuple[float, float, float], push: float = 1.0) -> str:
    """A copy of the mesh with a soft bump at `spot`, its middle vertex pushed in by `push`."""
    made = cmds.duplicate(name, name=target)[0]
    points = np.array(cmds.xform(made + ".vtx[*]", query=True, worldSpace=True, translation=True))
    points = points.reshape(-1, 3)
    gaps = np.linalg.norm(points - np.array(spot), axis=1)
    share = np.clip(1.0 - (gaps / 3.0) ** 2, 0.0, 1.0) ** 2
    for vertex in np.flatnonzero(share).tolist():
        move = points[vertex] * 0.08 * share[vertex]
        cmds.move(*move.tolist(), f"{made}.vtx[{vertex}]", relative=True)
    if push != 1.0:
        push_in(vertex_near(made, spot), push)
    return made


def grid(name: str) -> str:
    return cmds.polyPlane(
        name=name, width=10, height=10, sx=12, sy=12, axis=(0, 0, 1), constructionHistory=False
    )[0]


def ring_of_triangles(name: str) -> str:
    made = cmds.polyTorus(name=name, sx=40, sy=20, constructionHistory=False)[0]
    cmds.polyTriangulate(made, constructionHistory=False)
    return made


def harden(edges: list[str]) -> None:
    cmds.polySoftEdge(edges, angle=0, constructionHistory=False)
    cmds.select(clear=True)


def check_breaks_clean() -> str:
    """No breaks where the shape is as meant: curved, bent, open, boxy, tiny or stretched, with
    hard edges that go around it, end in the middle of it or cut single faces out."""
    made = {
        "ball": ball("breaks_ball"),
        "tiny": ball("breaks_tiny"),
        "egg": ball("breaks_egg"),
        "half": ball("breaks_half"),
        "hard ring": ball("breaks_ring"),
        "hard arc": ball("breaks_arc"),
        "hard faces": ring_of_triangles("breaks_faces"),
        "holes": ring_of_triangles("breaks_holes"),
        "bent sheet": grid("breaks_bent"),
        "cube": cmds.polyCube(constructionHistory=False)[0],
        "cylinder": cmds.polyCylinder(sx=24, sy=6, sz=2, height=4, constructionHistory=False)[0],
        "quad": cmds.polyPlane(sx=1, sy=1, constructionHistory=False)[0],
    }
    try:
        cmds.setAttr(made["tiny"] + ".scale", 0.001, 0.001, 0.001)
        cmds.setAttr(made["egg"] + ".scale", 1, 1.6, 1)
        cmds.delete(made["half"] + ".f[0:599]")
        cmds.delete([f"{made['holes']}.f[{face}]" for face in (300, 805, 1200)])
        harden([made["hard ring"] + ".e[400:439]"])
        harden([made["hard arc"] + ".e[400:410]"])
        faces = [f"{made['hard faces']}.f[{face}]" for face in range(300, 330, 3)]
        harden(cmds.polyListComponentConversion(faces, fromFace=True, toEdge=True))
        for row in range(7, 13):
            across = f"{made['bent sheet']}.vtx[{row * 13}:{row * 13 + 12}]"
            cmds.move(0, 0, -0.4 * (row - 6), across, relative=True)
        cmds.select(clear=True)
        for label, name in made.items():
            found = sheet(name, max_size=400)["breaks"]
            assert found == {"items": [], "shown": 0, "total": 0}, (label, found)
        return ", ".join(made) + ": none"
    finally:
        cmds.delete(list(made.values()))


def check_breaks_dent() -> str:
    made = ball("breaks_dent")
    try:
        cmds.setAttr(made + ".translate", 3, 0, 0)
        dent = vertex_near(made, (DENTED[0] + 3, DENTED[1], DENTED[2]))
        cmds.move(0, 0, -0.25, dent, relative=True)
        cmds.currentUnit(linear="m")
        items = breaks(made)
        first = items[0]
        spot = np.array(cmds.xform(dent, query=True, worldSpace=True, translation=True))
        assert len(items) == 1, f"one dent is {len(items)} items: {items}"
        assert first["n"] == 1 and first["mesh"] == made and "row" not in first, first
        assert first["vertex"] == number_of(dent), (first, dent)
        assert np.abs(np.array(first["at"]) - spot).max() < 1e-3, (first["at"], spot)
        assert first["off"] >= 2 and first["off"] >= 3 * first["around"], first

        cmds.currentUnit(linear="cm")
        cmds.polyAverageVertex(dent, iterations=6, constructionHistory=False)
        cmds.select(clear=True)
        left = breaks(made)
        assert left == [], f"averaging the vertex left {left}"
        return f"vertex {first['vertex']} {first['off']} deg off, none once it is averaged"
    finally:
        cmds.currentUnit(linear="cm")
        cmds.delete(made)


def check_breaks_locked_normal() -> str:
    made = ball("breaks_locked")
    try:
        turned = vertex_near(made, DENTED)
        cmds.polyNormalPerVertex(turned, xyz=(1, 0.3, 0.2))
        cmds.select(clear=True)
        first = breaks(made)[0]
        assert number_of(turned) in first["verts"], (turned, first)
        return f"a turned normal is {first['off']} deg off"
    finally:
        cmds.delete(made)


def check_breaks_rings() -> str:
    """A ring only in the views that see the place, and only on the row that has it."""
    made = ball("breaks_seen")
    shell = ball("breaks_shell")
    pit = ball("breaks_pit")
    flat = grid("breaks_flat")
    target = bulge(made, "breaks_sunk", DENTED, 0.94)
    try:
        cmds.setAttr(shell + ".scale", 1.2, 1.2, 1.2)
        shapes = cmds.blendShape(target, made, name="breaks_rows")[0]
        state = f"{shapes}.{target}=1"
        cmds.setAttr(shell + ".visibility", False)
        found = sheet(made, views="front,back", rows=["", state], max_size=1000)
        assert {each["row"] for each in found["breaks"]["items"]} == {state}, found["breaks"]
        red = ring_pixels(found["path"])
        tiles = {
            "front as is": red[:500, :500],
            "back as is": red[:500, 500:],
            "front": red[500:, :500],
            "back": red[500:, 500:],
        }
        counts = {name: int(tile.sum()) for name, tile in tiles.items()}
        assert counts.pop("front") > 40, "no ring in the view that sees the dent"
        assert not any(counts.values()), f"red where nothing is broken: {counts}"

        rows, columns = np.nonzero(tiles["front"][30:])
        per_unit = 500 / (2 * RADIUS * 1.3)
        x, y, _ = found["breaks"]["items"][0]["at"]
        away = np.hypot(columns - 250 - x * per_unit, rows + 30 - 250 + y * per_unit)
        assert away.min() < 12 and np.median(away) < 25, f"the ring is {away.min():.0f} px away"

        cmds.setAttr(shell + ".visibility", True)
        covered = sheet(f"{made},{shell}", rows=[state])
        assert covered["breaks"]["total"], "the covered dent is not listed"
        assert not ring_pixels(covered["path"]).any(), "a ring on a place the shell covers"

        # From the side the vertex hides in its own pit, and the pit still shows.
        push_in(vertex_near(pit, DENTED), 0.75)
        assert ring_pixels(sheet(pit, views="right")["path"]).any(), "no ring on a deep pit"

        cmds.move(0, 0, -0.4, vertex_near(flat, (1, 1, 0)), relative=True)
        cmds.select(clear=True)
        red = ring_pixels(sheet(flat, views="front,back")["path"])
        assert red[:, :300].any(), "no ring on a dent in a sheet"
        assert not red[:, 300:].any(), "a ring on the back of a sheet"
        return "a ring in front, none from behind, on the other row or under a shell"
    finally:
        cmds.delete(made, shell, pit, flat, target)


def check_breaks_shapes() -> str:
    """One broken target of three, on two meshes and two nodes; the scene is as before."""
    made = ball("breaks_face")
    other = ball("breaks_brow")
    push_in(vertex_near(made, SPOTS[2]), 0.94)
    own = {each["vertex"] for each in breaks(made)}
    targets = [
        bulge(made, "breaks_open", SPOTS[1]),
        bulge(made, "breaks_smile", SPOTS[0], 0.94),
        bulge(made, "breaks_blink", (0.0, 3.0, 4.0)),
    ]
    raised = bulge(other, "breaks_raise", SPOTS[0], 0.94)
    try:
        sunk = number_of(vertex_near(targets[1], SPOTS[0]))
        node = cmds.blendShape(*targets, made, name="breaks_shapes")[0]
        second = cmds.blendShape(raised, other, name="breaks_shapes_brow")[0]
        cmds.delete(targets, raised)
        cmds.setAttr(f"{node}.breaks_smile", 0.5)
        for frame, value in ((1, 0.25), (10, 1.0)):
            cmds.setKeyframe(f"{node}.breaks_open", time=frame, value=value)
        curves = cmds.listConnections(f"{node}.breaks_open", plugs=True)

        found = sheet(f"{made},{other}", shapes=True)
        smile = f"{node}.breaks_smile"
        brow = f"{second}.breaks_raise"
        report = found["shapes"]
        assert report["checked"] == 4 and report["unchecked"]["total"] == 0, report
        assert {each["shape"] for each in report["broken"]["items"]} == {smile, brow}, report
        assert "not_drawn" not in report, report
        rows = [row["label"] for row in found["rows"]]
        assert rows[0] == "base form" and set(rows[1:]) == {smile, brow}, rows

        items = found["breaks"]["items"]
        first = {each["row"]: each for each in reversed(items)}
        assert [each["row"] for each in items[:2]] == rows[1:], items
        assert first[smile]["vertex"] == sunk and first[smile]["mesh"] == made, first[smile]
        assert first[brow]["mesh"] == other, first[brow]
        assert {e["vertex"] for e in items if e["row"] == "base form"} == own, (own, items)
        assert items[-1]["row"] == "base form", "the base form's own breaks come before a shape's"

        assert cmds.getAttr(f"{node}.breaks_smile") == 0.5
        assert abs(cmds.getAttr(f"{node}.breaks_open") - 0.25) < 1e-6
        assert cmds.listConnections(f"{node}.breaks_open", plugs=True) == curves
        return f"{smile} broken at {sunk}, 2 clean targets, weights and keys as before"
    finally:
        cmds.delete(made, other)


# The recipe of `bmaya guide model` for a target whose own mesh is gone.
MEND_TARGET = """
mesh = cmds.sculptTarget("{node}", edit=True, regenerate=True, target=0)[0]
rest, shape = bm.points("{mesh}", bind=True), bm.points(mesh)
near = bm.neighbors(mesh)[{vertex}]
shape[{vertex}] = rest[{vertex}] + (shape[near] - rest[near]).mean(axis=0)
bm.set_points(mesh, shape)
cmds.delete(mesh)
"""


def check_breaks_repair() -> str:
    made = ball("breaks_mend")
    target = bulge(made, "breaks_grin", SPOTS[1])
    push_in(vertex_near(target, DENTED), 0.9)
    try:
        cmds.move(3, 1, 0, made, target)
        node = cmds.blendShape(target, made, name="breaks_mend_shapes")[0]
        cmds.setAttr(f"{node}.{target}", 0.5)
        cmds.delete(target)
        vertex = breaks(made, shapes=True)[0]["vertex"]
        code = MEND_TARGET.format(node=node, mesh=made, vertex=vertex)
        call("execute_maya_code", code=code)
        report = sheet(made, shapes=True)["shapes"]
        assert report["checked"] == 1 and report["broken"]["total"] == 0, report
        return f"vertex {vertex} follows its neighbours again and the target is clean"
    finally:
        cmds.delete(made)


def check_breaks_many() -> str:
    """More broken shapes than rows, one locked, one that moves nothing, and no time at all."""
    from bmaya_bridge.handlers import _highlight

    made = ball("breaks_many")
    targets = [bulge(made, f"breaks_t{n}", SPOTS[n % 3], 0.95 - n * 0.001) for n in range(14)]
    targets.append(cmds.duplicate(made, name="breaks_still")[0])
    budget = _highlight.SWEEP_SECONDS
    try:
        node = cmds.blendShape(*targets, made, name="breaks_all")[0]
        cmds.delete(targets)
        cmds.setAttr(f"{node}.breaks_t13", 0.5, lock=True)
        found = sheet(made, shapes=True, max_size=1000)
        report = found["shapes"]
        assert report["checked"] == 13 and report["broken"]["total"] == 13, report
        assert len(found["rows"]) == 8, found["rows"]
        offs = [each["off"] for each in report["broken"]["items"]]
        assert offs == sorted(offs, reverse=True), offs
        names = [each["shape"] for each in report["broken"]["items"]]
        assert [row["label"] for row in found["rows"][1:]] == names[:7], found["rows"]
        assert report["not_drawn"]["items"] == names[7:], report["not_drawn"]
        listed = found["breaks"]
        assert listed["shown"] == 12 < listed["total"], listed
        assert [each["row"] for each in listed["items"]] == names[:12], listed

        why = {each["shape"]: each["why"] for each in report["unchecked"]["items"]}
        assert set(why) == {f"{node}.breaks_t13", f"{node}.breaks_still"}, why
        assert "locked" in why[f"{node}.breaks_t13"] and "0.5" in why[f"{node}.breaks_t13"], why
        assert "no vertex" in why[f"{node}.breaks_still"], why

        _highlight.SWEEP_SECONDS = 0.0
        late = sheet(made, shapes=True)["shapes"]
        assert late["checked"] == 0 and late["unchecked"]["total"] == 15, late
        assert "No time left" in late["unchecked"]["items"][-1]["why"], late
        return "7 of 13 broken shapes drawn, the others, a locked and a still one named"
    finally:
        _highlight.SWEEP_SECONDS = budget
        cmds.delete(made)
        with suppress(ValueError):
            cmds.delete(targets)


def check_breaks_refusals() -> str:
    made = ball("breaks_plain")
    works = "bmaya views NAME --style zebra --shapes"
    try:
        for params in ({}, {"style": "parts"}, {"compare": made}):
            expect_error("get_model_views", works, names=made, shapes=True, **params)
        for params in ({"rows": [""]}, {"frames": "1:5"}, {"clip": "walk"}):
            options = {"names": made, "style": "zebra", "shapes": True, **params}
            expect_error("get_model_views", works, **options)
        expect_error("get_model_views", "has blend shapes", names=made, style="zebra", shapes=True)
        plain = call("get_model_views", names=made, views="front", max_size=400)
        assert "breaks" not in plain and "shapes" not in plain, plain
        return "--shapes needs zebra, takes no rows, and says when there are no shapes"
    finally:
        cmds.delete(made)


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("breaks clean", check_breaks_clean),
    ("breaks dent", check_breaks_dent),
    ("breaks locked normal", check_breaks_locked_normal),
    ("breaks rings", check_breaks_rings),
    ("breaks shapes", check_breaks_shapes),
    ("breaks repair", check_breaks_repair),
    ("breaks many", check_breaks_many),
    ("breaks refusals", check_breaks_refusals),
]
