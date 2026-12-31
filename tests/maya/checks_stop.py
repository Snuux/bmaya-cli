"""`stop` of a Maya with a window that `bmaya start --gui` started: who may, and when not."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from bmaya_bridge import dialogs, lifecycle, ownership
from bmaya_bridge.ownership import LaunchedWindow
from checks_scene import bridge, make, ok, refused, with_window
from maya import cmds

FIXTURES = Path(__file__).parents[1] / "fixtures"
FLAGS: tuple[dict[str, Any], ...] = ({}, {"discard": True}, {"force": True})


@contextlib.contextmanager
def launched(client: str) -> Iterator[list[bool]]:
    asked: list[bool] = []
    cmds.file(new=True, force=True)
    window = LaunchedWindow(client, "", ownership.undo_steps)
    lifecycle.set_exit(lambda: asked.append(True), window)
    try:
        yield asked
    finally:
        lifecycle.set_exit(None)
        cmds.file(new=True, force=True)


def check_stop_own_window() -> str:
    with bridge() as send, with_window(), launched("me") as asked:
        make(send, "me", "mine")
        refused(send("me", "stop"), "unsaved changes", "2 added: mine, mineShape", "--discard")
        assert not asked
        gone = ok(send("me", "stop", discard=True))["discarded"]
        assert gone["names"] == ["mine", "mineShape"] and asked == [True], (gone, asked)

        # The flag alone holds: a Maya with a window has changes that nothing here compares.
        ok(send("me", "scene_file", action="new", force=True))
        cmds.file(modified=True)
        refused(send("me", "stop"), "does not compare")
        cmds.file(modified=False)
        assert ok(send("me", "stop"))["stopped"] and asked == [True, True]
    return "closed when saved or with --discard, unsaved changes named"


def check_stop_others_window() -> str:
    with bridge() as send, with_window():
        lifecycle.set_exit(None)
        for flags in FLAGS:
            refused(send("me", "stop", **flags), "not started by `bmaya start --gui`")

        with launched("other") as asked:
            for flags in FLAGS:
                refused(send("me", "stop", **flags), "'other' started it")
            assert not asked
    return "a Maya opened by hand or started by another client stays with every option"


def check_stop_worked_by_hand() -> str:
    def edit() -> None:
        cmds.polyCube(name="by_hand")

    def undo() -> None:
        cmds.undo()

    def open_new() -> None:
        cmds.file(new=True, force=True)

    def import_file() -> None:
        cmds.file(str(FIXTURES / "crate.fbx"), i=True, type="FBX", ignoreVersion=True)

    cmds.loadPlugin("fbxmaya", quiet=True)
    signs = []
    for by_hand, sign in (
        (edit, "was done"),
        (undo, "undone"),
        (open_new, "new scene was made"),
        (import_file, "a file was imported"),
    ):
        with bridge() as send, with_window(), launched("me") as asked:
            make(send, "me", "mine")
            by_hand()
            ok(send("me", "scene_file", action="new", force=True))
            for flags in FLAGS:
                refused(send("me", "stop", **flags), sign, "by hand", "the user's now")
            assert not asked
        signs.append(sign)
    return f"stays once somebody worked in it: {len(signs)} signs, after a new scene too"


def check_stop_dialog() -> str:
    with bridge() as send, with_window(), launched("me") as asked:
        with mock.patch.object(dialogs, "blocking_dialog", return_value="Save Changes"):
            refused(send("me", "stop", force=True), "'Save Changes'")
        assert not asked
    return "a dialog is named and Maya stays"


CHECKS = [
    ("stop_own_window", check_stop_own_window),
    ("stop_others_window", check_stop_others_window),
    ("stop_worked_by_hand", check_stop_worked_by_hand),
    ("stop_dialog", check_stop_dialog),
]
