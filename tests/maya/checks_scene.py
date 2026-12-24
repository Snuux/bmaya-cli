"""`--discard` of `stop`, `file new` and `file open`: only the caller's own scene goes."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from bmaya_bridge import lifecycle, server
from harness import WORK_DIR, call
from maya import cmds

Send = Callable[..., dict[str, Any]]


@contextlib.contextmanager
def bridge() -> Iterator[Send]:
    """A started bridge, so that Maya's scene events reach it as in a real session."""
    home = os.environ.get("BMAYA_HOME")
    os.environ["BMAYA_HOME"] = str(WORK_DIR / "home-discard")
    server.start(schedule=lambda callback: callback(), headless=True)
    running = server.current()
    assert running is not None

    def send(client: str, command: str, **params: object) -> dict[str, Any]:
        request = {"id": 1, "client": client, "command": command, "params": params}
        return running.handle(request)

    try:
        yield send
    finally:
        server.stop()
        if home is None:
            del os.environ["BMAYA_HOME"]
        else:
            os.environ["BMAYA_HOME"] = home


@contextlib.contextmanager
def with_window() -> Iterator[None]:
    about = cmds.about

    def windowed(*args: object, **flags: object) -> object:
        return False if flags.get("batch") else about(*args, **flags)

    cmds.about = windowed
    try:
        yield
    finally:
        cmds.about = about


def make(send: Send, client: str, name: str) -> None:
    reply = send(client, "execute_maya_code", code=f"cmds.polyCube(name='{name}')")
    assert reply["ok"], reply


def ok(reply: dict[str, Any]) -> dict[str, Any]:
    assert reply["ok"], reply
    return reply["result"]


def refused(reply: dict[str, Any], *parts: str) -> None:
    assert not reply["ok"], f"not refused: {reply}"
    text = f"{reply['error']['message']} {reply['error']['hint']}"
    for part in parts:
        assert part in text, f"expected {part!r} in {text!r}"


def saved_file() -> str:
    cmds.file(new=True, force=True)
    cmds.polyCube(name="kept_box")
    cmds.polySphere(name="kept_ball")
    saved = call("scene_file", action="save", path=str(WORK_DIR / "scenes" / "discard.ma"))
    return saved["scene"]


def check_discard_own() -> str:
    scene = saved_file()
    before = Path(scene).read_bytes()
    cmds.file(new=True, force=True)
    with bridge() as send:
        make(send, "me", "mine")
        refused(send("me", "scene_file", action="new"), "--discard", "file status")
        assert cmds.objExists("mine")
        fresh = ok(send("me", "scene_file", action="new", discard=True))
        gone = fresh["discarded"]
        assert fresh["scene"] == "untitled" and gone["scene"] == "untitled", fresh
        assert gone["added"] == 2 and "mine" in gone["names"], gone
        assert "discarded" not in ok(send("me", "scene_file", action="new", discard=True))

        ok(send("me", "scene_file", action="open", path=scene))
        edit = "cmds.delete('kept_ball'); cmds.rename('kept_box', 'box'); cmds.polyCube(name='x')"
        ok(send("me", "execute_maya_code", code=edit))
        gone = ok(send("me", "scene_file", action="open", path=scene, discard=True))["discarded"]
        assert gone["scene"] == scene, gone
        assert (gone["added"], gone["deleted"], gone["renamed"]) == (2, 2, 2), gone
        assert {"x", "kept_ball", "box"} <= set(gone["names"]), gone
        assert cmds.objExists("kept_ball") and not cmds.objExists("x")
        assert Path(scene).read_bytes() == before, "the file on disk changed"

        make(send, "me", "mine")
        lifecycle.set_exit(lambda: None)
        try:
            refused(send("me", "stop"), "--discard")
            stopped = ok(send("me", "stop", discard=True))
        finally:
            lifecycle.set_exit(None)
        assert stopped["stopped"] and stopped["discarded"]["added"] == 2, stopped

        from bmaya_bridge.handlers import status

        status.BASELINE.clear()
        gone = ok(send("me", "scene_file", action="new", discard=True))["discarded"]
        assert gone == {"scene": scene, "compared": False}, gone
    return "new, open and stop drop the own scene and say what went; the file is as saved"


def check_discard_refused() -> str:
    scene = saved_file()
    with bridge() as send:
        running = server.current()
        assert running is not None
        running.clients.recent_seconds = 0.0
        ok(send("other", "get_scene_info"))
        ok(send("me", "scene_file", action="open", path=scene, force=True))
        make(send, "me", "mine")
        ok(send("me", "scene_file", action="new", discard=True))

        make(send, "me", "mine")
        ok(send("other", "get_scene_info"))
        refused(send("me", "scene_file", action="new", discard=True), "'other'", "file save")
        refused(send("me", "scene_file", action="open", path=scene, discard=True), "'other'")
        refused(send("me", "scene_file", action="new"), "needs their word")
        lifecycle.set_exit(lambda: None)
        try:
            refused(send("me", "stop", discard=True), "'other'")
        finally:
            lifecycle.set_exit(None)
        assert cmds.objExists("mine")

        ok(send("me", "scene_file", action="save", path=str(WORK_DIR / "scenes" / "own.ma")))
        make(send, "me", "mine_2")
        ok(send("me", "scene_file", action="new", discard=True))

        code = "cmds.file(new=True, force=True); cmds.polyCube(name='built')"
        ok(send("other", "execute_maya_code", code=code))
        refused(send("me", "scene_file", action="new", discard=True), "'other'")
        assert cmds.objExists("built")

        ok(send("me", "scene_file", action="new", force=True))
        make(send, "me", "mine")
        with with_window():
            refused(send("me", "scene_file", action="new", discard=True), "window", "file save")
            refused(send("me", "scene_file", action="open", path=scene, discard=True), "window")
        assert cmds.objExists("mine")
    cmds.file(new=True, force=True)
    return "another client since the scene changed and a window refuse --discard"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("discard own scene", check_discard_own),
    ("discard refused", check_discard_refused),
]
