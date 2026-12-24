"""What `bmaya file status` sees of an edit that moves nothing, so that `stop` does not drop it."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from bmaya_bridge import lifecycle
from bmaya_bridge.handlers import status
from harness import assert_read_only, call, expect_error
from maya import cmds


def changed() -> dict[str, list[str]]:
    found = assert_read_only("scene_status")
    assert found["same"] == (not found["changed"]["total"]), found
    return {each["name"]: each["what"] for each in found["changed"]["items"]}


def fresh() -> None:
    cmds.file(new=True, force=True)
    status.BASELINE.clear()


def head_with_shapes(live: bool = False) -> tuple[str, str]:
    """A ball with the shapes `open` and `smile`; both are only stored in the node unless `live`."""
    ball = cmds.polySphere(name="sts_ball", constructionHistory=False)[0]
    targets = [cmds.duplicate(ball, name=name)[0] for name in ("open", "smile")]
    for target in targets:
        cmds.move(0, 0.3, 0, target + ".vtx[100:140]", relative=True)
    node = cmds.blendShape(*targets, ball, name="sts_face")[0]
    if not live:
        cmds.delete(targets)
    cmds.select(clear=True)
    return ball, node


def move_target_vertex(node: str, target: int, vertex: int) -> None:
    mesh = cmds.sculptTarget(node, edit=True, regenerate=True, target=target)[0]
    cmds.move(0, 0.1, 0, f"{mesh}.vtx[{vertex}]", relative=True)
    cmds.delete(mesh)
    cmds.select(clear=True)


def check_status_shapes() -> str:
    """Every kind of blend shape edit is named while all weights are 0."""
    fresh()
    ball, node = head_with_shapes()

    def paint() -> None:
        cmds.setAttr(f"{node}.inputTarget[0].inputTargetGroup[1].targetWeights[120]", 0.25)

    edits: dict[str, Callable[[], object]] = {
        "targets": lambda: move_target_vertex(node, 1, 120),
        "painted": paint,
        "names": lambda: cmds.aliasAttr("grin", f"{node}.w[1]"),
        "settings": lambda: cmds.setAttr(f"{node}.envelope", 0.5),
    }
    try:
        for what, edit in edits.items():
            status.take_baseline("check")
            assert changed() == {}, "a fresh baseline differs"
            edit()
            assert changed() == {node: [what]}, (what, changed())

        cmds.setAttr(f"{node}.envelope", 1)
        status.take_baseline("check")
        cmds.setAttr(f"{node}.open", 0.5)
        assert "weights" in changed()[node], changed()
        cmds.setAttr(f"{node}.open", 0)
        assert changed() == {}, "a weight put back counts as a change"
        call("get_model_views", names=ball, style="zebra", shapes=True, views="front", max_size=400)
        assert changed() == {}, "checking the shapes counts as a change"
        return "stored points, painted map, names, envelope, weight; a weight put back is none"
    finally:
        fresh()


def check_status_live_target() -> str:
    """A target still in the scene is one change, on its own mesh."""
    fresh()
    _, node = head_with_shapes(live=True)
    try:
        status.take_baseline("check")
        cmds.move(0, 0.1, 0, "smile.vtx[120]", relative=True)
        cmds.setAttr(f"{node}.smile", 1)
        cmds.setAttr(f"{node}.smile", 0)
        assert changed() == {"smileShape": ["points"]}, changed()
        return "the target's mesh only"
    finally:
        fresh()


def check_status_settings() -> str:
    """Settings that move nothing, and a scrubbed rig that has none of them changed."""
    fresh()
    light = cmds.spotLight(name="sts_sun")
    lens = cmds.camera(name="sts_cam")[1]
    held = cmds.spaceLocator(name="sts_held")[0]
    ends = [cmds.spaceLocator(name=f"sts_{side}")[0] for side in "ab"]
    for frame, value in ((1, 0), (10, 170), (20, 400)):
        cmds.setKeyframe(ends[0], attribute=("translateX", "rotateX", "rotateY"), t=frame, v=value)
    joined = cmds.parentConstraint(*ends, held, name="sts_join")[0]
    cmds.setAttr(joined + ".interpType", 2)
    tag = cmds.group(empty=True, name="sts_ctrl")
    cmds.addAttr(tag, longName="switch", attributeType="enum", enumName="ik:fk", keyable=True)
    cmds.addAttr(tag, longName="role", dataType="string")
    cmds.setAttr(joined + ".sts_bW1", 0)
    cmds.currentTime(1)
    edits: dict[str, tuple[str, Callable[[], object]]] = {
        light: ("settings", lambda: cmds.setAttr(light + ".intensity", 7)),
        light + " cone": ("settings", lambda: cmds.setAttr(light + ".coneAngle", 12)),
        light + " decay": ("settings", lambda: cmds.setAttr(light + ".decayRate", 2)),
        lens: ("settings", lambda: cmds.setAttr(lens + ".focalLength", 90)),
        joined: ("attributes", lambda: cmds.setAttr(joined + ".sts_aW0", 0.5)),
        tag: ("attributes", lambda: cmds.setAttr(tag + ".switch", 1)),
        tag + " role": ("attributes", lambda: cmds.setAttr(tag + ".role", "arm", type="string")),
    }
    try:
        status.take_baseline("check")
        for frame in (20, 7, 13, 1):
            cmds.currentTime(frame)
            cmds.xform(held, query=True, matrix=True, worldSpace=True)
        assert changed() == {}, changed()
        for name, (what, edit) in edits.items():
            status.take_baseline("check")
            edit()
            assert changed() == {name.split(" ")[0]: [what]}, (name, changed())
        return ", ".join(edits)
    finally:
        fresh()


def check_status_guards() -> str:
    """Leaving a scene with a mended shape in it is refused."""
    fresh()
    _, node = head_with_shapes()
    asked: list[bool] = []
    lifecycle.set_exit(lambda: asked.append(True))
    try:
        status.take_baseline("check")
        move_target_vertex(node, 0, 110)
        assert cmds.file(query=True, modified=True)
        for command, params in (("scene_file", {"action": "new"}), ("stop", {})):
            refused = expect_error(command, "file status", **params)
            assert "unsaved changes" in refused.message, refused
        assert cmds.objExists(node) and not asked, "the scene was left"
        return "file new and stop refuse"
    finally:
        lifecycle.set_exit(None)
        fresh()


def check_status_many_shapes() -> str:
    """A face with many shapes is read in a moment; past the limit a part of it is."""
    fresh()
    ball = cmds.polySphere(name="sts_dense", sx=60, sy=60, constructionHistory=False)[0]
    targets = []
    for number in range(50):
        targets.append(cmds.duplicate(ball, name=f"sts_t{number}")[0])
        cmds.move(0, 0.1, 0, targets[-1] + ".vtx[*]", relative=True)
    cmds.blendShape(*targets, ball, name="sts_many")
    cmds.delete(targets)
    usual = status.SAMPLED_OVER
    try:
        started = time.perf_counter()
        nodes = status.snapshot()
        seconds = time.perf_counter() - started
        assert seconds < 1.0, f"{seconds:.2f} s"
        exact = [node for node in nodes.values() if node.name == "sts_many"][0]
        assert "sampled" not in exact.sig, exact.sig.keys()

        status.SAMPLED_OVER = 100_000
        status.take_baseline("check")
        cmds.file(modified=True)
        found: dict[str, Any] = call("scene_status")
        assert found["same"] and "sampled" in found, found
        assert not status.unchanged(), "a scene read in part counts as unchanged"
        return f"50 shapes of 3542 vertices in {seconds:.2f} s"
    finally:
        status.SAMPLED_OVER = usual
        fresh()


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("status shapes", check_status_shapes),
    ("status live target", check_status_live_target),
    ("status settings", check_status_settings),
    ("status guards", check_status_guards),
    ("status many shapes", check_status_many_shapes),
]
