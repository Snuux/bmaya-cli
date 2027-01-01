"""Clothes on a body: `bmaya skin SHIRT --copy-from BODY`, `--hard`, `--bend --over BODY`, and
clothes joined with the body for `--bind`."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import body_sample
import maya.api.OpenMaya as om
import numpy as np
from body_sample import Sample
from checks_bend import build
from checks_bind import make_mesh
from checks_fix import weights
from harness import WORK_DIR, assert_read_only, call, expect_error, pixels_of
from maya import cmds

SUIT = "suit"
OFF = 1.6
BUTTON = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
SIDES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]

MOVE = """
xyz = bm.points("suit", bind=True)
xyz[VERTS] += BY * (xyz[VERTS] - [-9, 0, 0]) * [1, 0, 1]
bm.set_points("suit", xyz, bind=True)
"""


def faces_of(sample: Sample) -> list[tuple[int, ...]]:
    ends = np.cumsum(sample.counts)
    return [tuple(face) for face in np.split(np.array(sample.corners), ends[:-1])]


def suit_of(sample: Sample) -> tuple[np.ndarray, list[tuple[int, ...]], np.ndarray]:
    """Trousers to the ankle: the legs of the body pushed out, so far that they reach into
    each other, with a button on the left knee. The last 8 vertices are the button's; last
    comes which vertices are the left leg's."""
    fn = om.MFnMesh()
    made = fn.create(om.MPointArray(sample.points.tolist()), sample.counts, sample.corners)
    out = np.array([list(way) for way in fn.getVertexNormals(True)])
    cmds.delete(om.MFnDagNode(made).fullPathName())

    legs = [sample.names.index(f"{name}_{side}") for name in ("thigh", "shin") for side in "lr"]
    worn = (sample.weights[:, legs].sum(axis=1) > 0.5) & (sample.points[:, 1] > 12.0)
    faces = [face for face in faces_of(sample) if worn[list(face)].all()]
    used = np.unique(np.concatenate(faces))
    number = np.full(len(worn), -1)
    number[used] = np.arange(len(used))
    points = (sample.points + OFF * out)[used]
    left = sample.points[used, 0] > 0.0
    knee = np.flatnonzero((points[:, 0] > 0) & (np.abs(points[:, 1] - 49.0) < 2.0))
    front = points[knee[points[knee, 2].argmax()]]
    button = front + 0.6 * BUTTON
    trousers = [tuple(number[list(face)].tolist()) for face in faces]
    studs = [tuple(corner + len(points) for corner in side) for side in SIDES]
    return np.concatenate([points, button]), trousers + studs, np.r_[left, np.ones(8, bool)]


def dress() -> tuple[np.ndarray, np.ndarray]:
    sample = body_sample.body()
    build(sample)
    points, faces, left = suit_of(sample)
    make_mesh(SUIT, points, faces)
    cmds.select(clear=True)
    return points, left


def check_clothes_from_body() -> str:
    points, left = dress()
    button = list(range(len(points) - 8, len(points)))
    cmds.flushUndo()
    reply = call("edit_skin", name=SUIT, copy_from="body")
    rows, joints = weights(SUIT, reply["bound"])
    other = {side: [i for i, name in enumerate(joints) if name.endswith(side)] for side in "lr"}
    assert rows[left][:, other["r"]].max() < 1e-6 and rows[~left][:, other["l"]].max() < 1e-6
    assert np.ptp(rows[button], axis=0).max() < 1e-9 and rows[button[0]].max() > 0.5
    assert (rows > 0.0).sum(axis=1).max() <= 4

    assert reply["verts"]["hard"] == 8 and sum(reply["verts"].values()) == len(points), reply
    item = reply["hard"]["items"][0]
    assert (item["vertex"], item["verts"]) == (button[0], 8), item
    assert "--hard none" in reply["note"] and "--over body" in reply["next"], reply
    assert "far" not in reply, reply

    cmds.undo()
    assert not cmds.ls(type="skinCluster", long=True)[1:], "undo left the skin of the clothes"
    cmds.redo()
    np.testing.assert_allclose(weights(SUIT, reply["bound"])[0], rows, atol=1e-6)
    return f"{len(points)} vertices, {reply['verts']}, the button on {item['joints']}, undo ok"


def check_clothes_hard() -> str:
    points, _ = dress()
    first = len(points) - 8
    told = []
    for hard, pieces in (("none", 0), ("all", 3), (f"vtx:{first + 3}", 1), ("vtx:0", 1)):
        reply = call("edit_skin", name=SUIT, copy_from="body", hard=hard)
        found = reply.get("hard", {}).get("total", 0)
        assert found == pieces, (hard, reply)
        told.append(f"{hard} {found}")
    rows, _ = weights(SUIT, reply["skin"])
    assert np.ptp(rows[: first // 4], axis=0).max() < 1e-9, "the trouser leg of vtx:0 has to be one"
    assert np.ptp(rows[first:], axis=0).max() > 1e-6, "the button is not named, so it bends"

    # In centimeters inside, in the scene's unit outside.
    cmds.currentUnit(linear="m")
    placed = call("edit_skin", name=SUIT, copy_from="body")["hard"]["items"][0]["at"]
    cmds.currentUnit(linear="cm")
    np.testing.assert_allclose(placed, points[first:].mean(axis=0) / 100.0, atol=1e-3)

    mirrored = call("edit_skin", name=SUIT, copy_from="body", mirror="x")["hard"]["items"][0]
    assert mirrored["at"][0] > 0 and mirrored["size"] == 1.2, mirrored
    assert set(mirrored["joints"]) == {"thigh_l", "shin_l"}, mirrored
    expect_error("edit_skin", "--hard none", name=SUIT, copy_from="body", hard="buttons")
    expect_error("edit_skin", "numbered from 0", name=SUIT, copy_from="body", hard="vtx:999999")
    return ", ".join(told)


def check_clothes_replay() -> str:
    """The steps of the clothes on another mesh: the button is found by its place, not number."""
    points, _ = dress()
    first = len(points) - 8
    was, joints = weights(
        SUIT, call("edit_skin", name=SUIT, copy_from="body", hard=f"vtx:{first + 3}")["skin"]
    )
    _, faces, _ = suit_of(body_sample.body())
    turned = [tuple((vertex + 8) % len(points) for vertex in face) for face in faces]
    make_mesh("cut", np.roll(points, 8, axis=0), turned)
    told = call("replay_skin", name="cut", source=SUIT)
    assert told["steps"][0]["step"] == f"--copy-from body --hard vtx:{first + 3}", told
    rows, names = weights("cut", told["skin"])
    rows = rows[:, [names.index(joint) for joint in joints]]
    assert np.ptp(rows[:8], axis=0).max() < 1e-9, "the button bends"
    off = float(np.abs(rows - np.roll(was, 8, axis=0)).max())
    assert off < 2e-3, f"off the weights of the old suit by {off}"
    return told["steps"][0]["step"]


def over(**params: object) -> dict[str, Any]:
    return assert_read_only("check_clothes", name=SUIT, over="body", **params)


def spoil(cluster: str, points: np.ndarray, picked: np.ndarray, joint: str) -> None:
    for vertex in np.flatnonzero(picked).tolist():
        cmds.skinPercent(cluster, f"{SUIT}.vtx[{vertex}]", transformValue=[(joint, 1.0)])


def one_joint_file(count: int) -> str:
    path = WORK_DIR / "on_pelvis.json"
    path.write_text(json.dumps([{"pelvis": 1.0}] * count), encoding="utf-8")
    return str(path)


def check_clothes_over() -> str:
    points, left = dress()
    cluster = call("edit_skin", name=SUIT, copy_from="body")["bound"]
    good = over()
    deepest = max([row["depth"] for row in good["worst"]["items"]] + [0.0])
    # The suit has no crotch: there the end of the trunk shows between the trouser legs.
    assert good["at_rest"]["body"]["total"] < 10 and good["at_rest"]["cloth"]["total"] == 0, good
    assert good["ok"] and good["watched"]["body"] > 200, good
    whole = over(image=True)
    assert np.ptp(pixels_of(whole["path"])) > 100, "nothing comes through, so nothing was drawn"

    assert 'bm.set_points("suit", xyz, bind=True)' in good["next"], good["next"]
    knee = left & (np.abs(points[:, 1] - 45.0) < 5.0)
    spoil(cluster, points, knee, "thigh_l")
    bad = over(limit=1)
    first = bad["worst"]["items"][0]
    assert not bad["ok"] and first["place"] == "knee_l", bad
    assert first["pose"] in ("squat", "knee_140") and first["depth"] > deepest + 1.0, (
        first,
        deepest,
    )
    drawn = over(limit=1, image=True, max_size=1600)
    path, size = drawn.pop("path"), (drawn.pop("width"), drawn.pop("height"))
    assert {**drawn, "seconds": 0} == {**bad, "seconds": 0}, "-o changed the reply"
    pixels = pixels_of(path)
    assert pixels.shape[:2] == size[::-1], (pixels.shape, size)
    colors = pixels[:-60, :, :3].astype(int)
    strong = np.ptp(colors, axis=2) > 90
    assert strong[size[1] // 2 :].mean() > 0.001, "no skin in color close by"
    named = first.get("cloth", {}).get("verts") or first["cloth_near"]
    assert np.abs(points[named][:, 1] - 45.0).max() < 10.0, first
    assert first["place"] in bad["issues"][0] and SUIT in bad["next"], bad

    near = ",".join(map(str, named))
    assert f"--fix vtx:{near}" in bad["next"], bad["next"]
    assert "--free all" in bad["next"], bad["next"]
    fix = {"zone": f"vtx:{near}", "grow": "8", "bones": "thigh_l,shin_l", "free": "all"}
    mended = call("fix_skin", name=SUIT, **fix)
    assert mended["changed"] > 0, mended
    fixed = [row for row in over()["worst"]["items"] if row["place"] == "knee_l"]
    assert not fixed or fixed[0]["depth"] < 0.5 * first["depth"], (first, fixed)

    # What is through at rest is counted apart: nothing of it is news in a pose.
    call("edit_skin", name=SUIT, copy_from="body")
    dent = ~left & (np.abs(points[:, 1] - 70.0) < 4.0)
    sink = MOVE.replace("VERTS", str(np.flatnonzero(dent).tolist()))
    call("execute_maya_code", code=sink.replace("BY", "-0.3"))
    dented = over()
    assert 10 < dented["at_rest"]["cloth"]["total"] <= dent.sum(), dented
    told = {
        vertex
        for row in dented["worst"]["items"]
        for vertex in row.get("cloth", {"verts": []})["verts"]
    }
    assert not told & set(np.flatnonzero(dent).tolist()), dented

    expect_error("check_clothes", "SHIRT", name="body", over="body")
    assert "under the skin" in dented["next"] or not dented["ok"], dented["next"]
    call("execute_maya_code", code=sink.replace("BY", "(1 / 0.7 - 1)"))
    assert over()["at_rest"] == good["at_rest"], "the cloth was moved back out"

    cmds.polyCube(name="crate")
    cmds.move(300.0, 0.0, 0.0, "crate")
    expect_error("check_clothes", "--copy-from", name="crate", over="body")
    cmds.select(clear=True)
    cmds.joint(name="crate_root")
    cmds.skinCluster("crate_root", "crate", toSelectedBones=True)
    expect_error("check_clothes", "share no joint", name="crate", over="body")
    call("edit_skin", name="crate", load=one_joint_file(len(BUTTON)))
    expect_error("check_clothes", "does not lie over", name="crate", over="body")
    return (
        f"clean clothes {deepest} deep at most, spoiled {first['place']} {first['pose']} "
        f"{first['depth']}, {dented['at_rest']['cloth']['total']} at rest told apart, "
        f"{good['seconds']} s"
    )


def check_clothes_take_the_shapes() -> str:
    points, left = dress()
    call("shape_skin", name="body", shape="knee_l=knee_140")
    carry = "bmaya transfer body suit --follow"
    sewn = call("edit_skin", name=SUIT, copy_from="body")
    assert carry in sewn["next"], sewn
    knee = left & (np.abs(points[:, 1] - 45.0) < 5.0)
    spoil(sewn["bound"], points, knee, "thigh_l")
    bare = over()
    assert not bare["ok"] and carry in bare["next"], bare

    call("transfer_shapes", name="body", to=SUIT, follow=True)
    dressed = over()
    assert not dressed["ok"] and carry not in dressed["next"], dressed
    return "named while the clothes lack the shape of the knee"


def check_clothes_in_one_mesh() -> str:
    sample = body_sample.body()
    build(sample)
    points, faces, _ = suit_of(sample)
    start = len(sample.points)
    joined = [tuple(corner + start for corner in face) for face in faces]
    make_mesh("joined", np.concatenate([sample.points, points]), faces_of(sample) + joined)
    reply = call("bind_skin", name="joined", root="pelvis")
    assert reply["clothes"]["first"] == start, reply
    assert reply["clothes"]["verts"] == len(points) and reply["clothes"]["hard_pieces"] == 1
    rows, _ = weights("joined", reply["skin"])
    assert np.ptp(rows[-8:], axis=0).max() < 1e-9

    alone = call("bind_skin", name="body", root="pelvis")
    assert "clothes" not in alone, alone
    return f"{reply['clothes']} in {reply['seconds']} s"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("clothes_from_body", check_clothes_from_body),
    ("clothes_hard", check_clothes_hard),
    ("clothes_replay", check_clothes_replay),
    ("check_clothes", check_clothes_over),
    ("bind_clothes", check_clothes_in_one_mesh),
    ("clothes take shapes", check_clothes_take_the_shapes),
]
