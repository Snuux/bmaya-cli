from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from bmaya_bridge import lifecycle, ownership, server
from bmaya_bridge.ownership import LAUNCHED_BY_ENV, LaunchedWindow, launched_by, top_entry
from bmaya_bridge.server import BridgeServer

from .conftest import Client

CHUNK = "bmaya claude-1: execute_maya_code"


class UndoQueue:
    def __init__(self) -> None:
        self.steps = ("", "")

    def read(self) -> tuple[str, str]:
        return self.steps


@pytest.fixture
def queue() -> UndoQueue:
    return UndoQueue()


@pytest.fixture
def window(queue: UndoQueue) -> Iterator[LaunchedWindow]:
    window = LaunchedWindow("claude-1", "5e55", queue.read)
    lifecycle.set_exit(lambda: None, window)
    yield window
    lifecycle.set_exit(None)


def test_the_starter_is_known_only_to_the_process_it_started() -> None:
    assert launched_by({LAUNCHED_BY_ENV: "70:5e55:claude-1"}, 70) == ("claude-1", "5e55")
    assert launched_by({LAUNCHED_BY_ENV: "70::code-12"}, 70) == ("code-12", "")
    assert launched_by({LAUNCHED_BY_ENV: "70:5e55:claude-1"}, 71) is None


def test_a_maya_opened_by_hand_has_no_starter() -> None:
    assert launched_by({}, 70) is None
    assert launched_by({LAUNCHED_BY_ENV: ""}, 70) is None
    assert launched_by({"BMAYA_LAUNCH": "t0ken"}, 70) is None


def test_what_this_maya_starts_does_not_inherit_the_starter() -> None:
    environ = {LAUNCHED_BY_ENV: "70:5e55:claude-1", "PATH": "x"}
    launched_by(environ, 70)
    assert environ == {"PATH": "x"}


def test_the_starter_is_the_same_label_or_the_same_agent_session(window: LaunchedWindow) -> None:
    assert window.started_by("claude-1", "")
    assert window.started_by("second-name", "5e55")
    assert not window.started_by("codex-2", "0ther")
    assert not LaunchedWindow("claude-1", "", window._read_steps).started_by("codex-2", "")


def test_steps_of_commands_are_no_work_by_hand(window: LaunchedWindow, queue: UndoQueue) -> None:
    for steps in ((CHUNK, ""), ("file -import", ""), ("", CHUNK)):
        window.before_command()
        queue.steps = steps
        window.after_command()
    window.before_command()
    assert window.by_hand == ""


@pytest.mark.parametrize(
    ("steps", "sign"),
    [
        (("select -r pCube1 ", ""), "'select -r pCube1' was done"),
        (("", CHUNK), "a step was undone or redone"),
        (("bmaya claude-1: reduce_mesh", ""), "a step was undone or redone"),
    ],
)
def test_a_step_between_two_commands_was_made_by_hand(
    window: LaunchedWindow, queue: UndoQueue, steps: tuple[str, str], sign: str
) -> None:
    queue.steps = (CHUNK, "")
    window.after_command()
    queue.steps = steps
    window.before_command()
    assert window.by_hand == sign

    queue.steps = (CHUNK, "")
    window.after_command()
    window.before_command()
    assert window.by_hand == sign, "a later command made it the agent's again"


def test_an_undo_queue_that_maya_cleared_is_no_work_by_hand(
    window: LaunchedWindow, queue: UndoQueue
) -> None:
    queue.steps = (CHUNK, "")
    window.after_command()
    queue.steps = ("", "")
    window.before_command()
    assert window.by_hand == ""


def test_entries_maya_makes_by_itself_are_looked_past() -> None:
    assert top_entry(["selectionMaskResetAll", "selectionMaskResetAll"]) == ""
    assert top_entry([CHUNK, "selectionMaskResetAll"]) == CHUNK
    assert top_entry(["polyCube", "hikDefinitionPostSceneReadCallback;"]) == "polyCube"


def test_the_bridge_looks_before_each_command(
    window: LaunchedWindow, queue: UndoQueue, make_bridge: Callable[..., BridgeServer]
) -> None:
    def edit(params: dict[str, Any]) -> dict[str, Any]:
        queue.steps = (CHUNK, "")
        return {"by_hand": window.by_hand}

    bridge = make_bridge({"edit": edit})
    client = Client(bridge.port, bridge.token, name="claude-1")
    assert client.call("edit")["result"] == {"by_hand": ""}
    assert client.call("edit")["result"] == {"by_hand": ""}
    queue.steps = ("polyCube", "")
    assert client.call("edit")["result"] == {"by_hand": "'polyCube' was done"}
    client.close()


def test_a_scene_opened_while_no_command_runs_was_opened_by_hand(
    window: LaunchedWindow,
    make_bridge: Callable[..., BridgeServer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "_scene_name", lambda: "C:/a.ma")

    def open_scene(params: dict[str, Any]) -> dict[str, Any]:
        server._note_scene("scene_opened")
        return {}

    bridge = make_bridge({"open": open_scene})
    monkeypatch.setattr(server, "_bridge", bridge)
    client = Client(bridge.port, bridge.token, name="claude-1")
    assert client.call("open")["ok"]
    client.close()
    assert window.by_hand == ""
    server._note_scene("scene_opened")
    assert window.by_hand == "a scene was opened"


def test_stop_does_not_queue_up_behind_a_dialog(
    window: LaunchedWindow, make_bridge: Callable[..., BridgeServer]
) -> None:
    stopped: list[bool] = []

    def stop(params: dict[str, Any]) -> dict[str, Any]:
        stopped.append(True)
        return {}

    dialogs = ["Save Changes"]
    bridge = make_bridge({"stop": stop}, find_dialog=lambda: dialogs[0])
    client = Client(bridge.port, bridge.token, name="claude-1")
    error = client.call("stop")["error"]
    assert error["type"] == "BridgeError" and "'Save Changes'" in error["message"]
    dialogs[0] = ""
    assert not stopped
    assert client.call("stop")["ok"] and stopped == [True]
    client.close()


def test_the_starter_variable_has_one_name_on_both_sides() -> None:
    from bmaya_cli import launch

    assert launch.LAUNCHED_BY_ENV == ownership.LAUNCHED_BY_ENV
