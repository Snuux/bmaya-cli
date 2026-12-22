"""Held blend shape weights, and what a refused `stop` or `file` leaves in the undo queue."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from harness import WORK_DIR, call, expect_error
from maya import cmds


def puffed(body: str, name: str, axis: int) -> str:
    target = cmds.duplicate(body, name=name)[0]
    scale = [1.0, 1.0, 1.0]
    scale[axis] = 2.0
    cmds.scale(*scale, f"{target}.vtx[*]")
    return target


def pixels(path: str) -> bytes:
    from bmaya_bridge.handlers._qt import qt_gui

    return bytes(qt_gui().QImage(path).constBits())


def differing(first: bytes, second: bytes) -> int:
    """Bytes that differ; a few do between two renders of one windowless Maya."""
    return sum(a != b for a, b in zip(first, second, strict=True))


def shot(**state: object) -> tuple[bytes, dict[str, Any]]:
    result = call("get_viewport_screenshot", camera="held_cam", max_size=200, state=state)
    return pixels(result["path"]), result


def check_state_blend_weights() -> str:
    from bmaya_bridge.handlers import _state
    from bmaya_bridge.handlers._qt import qt_gui

    cmds.file(new=True, force=True)
    body = cmds.polySphere(name="held_body")[0]
    targets = [puffed(body, "smile", 0), puffed(body, "frown", 1), puffed(body, "lean", 2)]
    cmds.blendShape(*targets, body, name="held_bs")
    cmds.delete(targets)
    camera = cmds.camera(name="held_cam")[0]
    cmds.rename(camera, "held_cam")
    cmds.setAttr("held_cam.translateZ", 8)

    def weights() -> list[float]:
        return [round(cmds.getAttr(f"held_bs.weight[{i}]"), 4) for i in (0, 1, 2)]

    # What a held value is compared against: a weight missing here would stay changed.
    read = _state.settable_values("held_bs")
    assert {"smile", "frown", "lean"} <= set(read), sorted(read)
    cmds.setAttr("held_bs.smile", 1)
    wanted = pixels(call("get_viewport_screenshot", camera="held_cam", max_size=200)["path"])
    cmds.setAttr("held_bs.smile", 0.25)
    cmds.file(modified=False)
    before, _ = shot()
    for plug in ("held_bs.smile", "held_bs.w[0]", "held_bs.weight[0]"):
        picture, result = shot(set=[f"{plug}=1"])
        assert result["state"]["set"] == {plug: [0.25, 1]}, result["state"]
        off, moved = differing(picture, wanted), differing(picture, before)
        assert off < 100 < moved, f"{plug} is not in the picture: {off} off, {moved} from before"
        assert weights() == [0.25, 0, 0], (plug, weights())
    both = call(
        "get_object_info", name="held_body", state={"set": ["held_bs.smile=1", "held_bs.w[0]=0.5"]}
    )
    assert both["state"]["set"]["held_bs.w[0]"] == [1, 0.5], both["state"]
    assert weights() == [0.25, 0, 0], weights()
    assert not cmds.file(query=True, modified=True), "the scene was marked modified"

    rows = call(
        "get_model_views",
        names="held_body",
        views="front",
        max_size=300,
        rows=["", "held_bs.frown=1"],
    )
    half = rows["width"]
    assert [row["label"] for row in rows["rows"]] == ["as is", "held_bs.frown=1"], rows
    image = qt_gui().QImage(rows["path"])
    top = bytes(image.copy(0, 0, half, half).constBits())
    bottom = bytes(image.copy(0, image.height() - half, half, half).constBits())
    assert differing(top, bottom) > 100, "the two rows are the same picture"
    assert weights() == [0.25, 0, 0], weights()

    cmds.setKeyframe("held_bs", attribute="smile", time=1, value=0.2)
    cmds.setKeyframe("held_bs", attribute="smile", time=10, value=0.8)
    cmds.currentTime(1)
    for plug in ("held_bs.smile", "held_bs.weight[0]"):
        held = call(
            "get_viewport_screenshot",
            camera="held_cam",
            max_size=200,
            frames="1,10",
            state={"set": [f"{plug}=1", "held_bs.smile=1"]},
        )
        assert held["state"]["set"][plug][0] == 0.2, held["state"]
        assert cmds.listConnections("held_bs.weight[0]", source=True), "the key curve was left off"
        cmds.currentTime(10)
        assert abs(cmds.getAttr("held_bs.smile") - 0.8) < 1e-6, "keys do not drive the weight"
        cmds.currentTime(1)

    cmds.connectAttr("held_cam.translateX", "held_bs.lean")
    expect_error(
        "get_object_info", "driven by", name="held_body", state={"set": ["held_bs.w[2]=1"]}
    )
    cmds.disconnectAttr("held_cam.translateX", "held_bs.lean")

    cmds.aliasAttr("held_bs.lean", remove=True)
    call("get_object_info", name="held_body", state={"set": ["held_bs.w[2]=1"]})
    assert cmds.getAttr("held_bs.weight[2]") == 0
    cmds.removeMultiInstance("held_bs.weight[1]", b=True)
    for plug in ("held_bs.w[1]", "held_bs.weight[7]"):
        expect_error(
            "get_object_info", "has no element", name="held_body", state={"set": [f"{plug}=1"]}
        )
    expect_error("get_object_info", "smile", name="held_body", state={"set": ["held_bs.w[1]=1"]})
    expect_error(
        "get_object_info", "several", name="held_body", state={"set": ["held_bs.w[0:2]=1"]}
    )
    assert cmds.getAttr("held_bs.weight", multiIndices=True) == [0, 2], "an element was made"
    cmds.file(new=True, force=True)
    return "weights held by name, w[i] and weight[i], keys and old values put back, rows differ"


def check_state_refused_undo() -> str:
    from bmaya_bridge import lifecycle
    from bmaya_bridge.handlers import status
    from bmaya_bridge.journal import Journal
    from bmaya_bridge.server import BridgeServer

    journal = Journal(WORK_DIR / "logs-state", crash_log=False)
    bridge = BridgeServer(journal, schedule=lambda callback: callback())

    def send(command: str, **params: object) -> dict[str, Any]:
        request = {"id": 1, "client": "claude-1", "command": command, "params": params}
        return bridge.handle(request)

    scene = str(WORK_DIR / "state_refused.ma")
    try:
        cmds.file(new=True, force=True)
        cmds.file(rename=scene)
        cmds.file(save=True, type="mayaAscii")
        status.take_baseline("check")
        cmds.flushUndo()
        status.unchanged()
        assert cmds.undoInfo(query=True, undoQueueEmpty=True), "unchanged() left an undo entry"

        lifecycle.set_exit(lambda: None)
        for command, params in (
            ("stop", {}),
            ("scene_file", {"action": "new"}),
            ("scene_file", {"action": "open", "path": scene}),
        ):
            made = send("execute_maya_code", code="cmds.polyCube(name='mine')")
            assert made["ok"], made
            entry = cmds.undoInfo(query=True, undoName=True)
            refused = send(command, **params)
            assert not refused["ok"] and "unsaved" in refused["error"]["message"], refused
            assert cmds.undoInfo(query=True, undoName=True) == entry, f"{command} added a step"
            undone = send("undo")
            assert undone["ok"] and undone["result"]["undone"] == 1, (command, undone)
            assert not cmds.objExists("mine"), f"the edit is still there after {command}"

        send("execute_maya_code", code="cmds.polyCube(name='mine')")
        cmds.polySphere(name="from_a_callback")
        blocked = send("undo")
        assert not blocked["ok"], blocked
        text = f"{blocked['error']['message']} {blocked['error']['hint']}"
        assert "not made by a bmaya command" in text and "bmaya undo --force" in text, text
        assert "UI" not in text and "Ask the user" not in text, text
        assert cmds.objExists("from_a_callback")
    finally:
        lifecycle.set_exit(None)
        status.BASELINE.clear()
        journal.close()
        cmds.file(new=True, force=True)
    return "a refused stop, new and open leave the caller's edit on top for undo"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("state blend weights", check_state_blend_weights),
    ("state refused undo", check_state_refused_undo),
]
