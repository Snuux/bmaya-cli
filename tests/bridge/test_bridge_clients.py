from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from bmaya_bridge import clients
from bmaya_bridge.clients import MAYA_UI, ClientTable
from bmaya_bridge.server import BridgeServer

from .conftest import Client, UndoRecorder, read_journal


def echo(params: dict[str, Any]) -> dict[str, Any]:
    return {"echo": params}


def test_chunk_name_carries_its_owner() -> None:
    name = clients.chunk_name("claude-12", "execute_maya_code")
    assert name == "bmaya claude-12: execute_maya_code"
    assert clients.chunk_owner(name) == "claude-12"


def test_entries_from_the_maya_ui_have_no_owner() -> None:
    assert clients.chunk_owner("polyCube") == ""
    assert clients.chunk_owner("") == ""
    assert clients.chunk_owner(clients.chunk_name("", "execute_maya_code")) == ""


def test_undo_is_allowed_only_on_own_entries() -> None:
    mine = clients.chunk_name("claude-12", "execute_maya_code")
    theirs = clients.chunk_name("codex-7", "execute_maya_code")
    assert clients.undo_blocker(mine, "claude-12") == ""
    assert clients.undo_blocker(theirs, "claude-12") == "codex-7"
    assert clients.undo_blocker("polyCube", "claude-12") == MAYA_UI


def test_selections_and_callbacks_do_not_block_undo() -> None:
    assert clients.is_incidental("select -r pCube1 ;", "claude-12")
    assert clients.is_incidental("selectionMaskResetAll", "claude-12")
    assert clients.is_incidental("hikDefinitionPostSceneReadCallback;", "claude-12")
    assert not clients.is_incidental("move -r 1 0 0", "claude-12")
    assert not clients.is_incidental("", "claude-12")
    assert not clients.is_incidental(clients.chunk_name("select-7", "undo"), "claude-12")
    assert not clients.is_incidental(clients.chunk_name("a", "myCallback"), "claude-12")
    assert not clients.is_incidental("select -r pCube1 ;", "")


def test_caller_without_a_label_is_never_blocked() -> None:
    theirs = clients.chunk_name("codex-7", "execute_maya_code")
    assert clients.undo_blocker(theirs, "") == ""
    assert clients.undo_blocker("polyCube", "") == ""


def test_labels_that_ran_a_command_lately_are_counted() -> None:
    table = ClientTable(recent_seconds=0.2)
    assert table.count() == 0
    table.touch("")
    assert table.count() == 0
    table.touch("worker")
    table.touch("worker")
    table.touch("other")
    assert table.count() == 2
    time.sleep(0.3)
    table.touch("other")
    assert table.count() == 1


def test_others_recent_leaves_out_the_caller_and_old_clients() -> None:
    table = ClientTable(recent_seconds=0.2)
    table.touch("old")
    time.sleep(0.3)
    table.touch("first")
    table.touch("second")
    assert [label for label, _ in table.others_recent("first")] == ["second"]
    assert table.others_recent("nobody")[0][1] < 0.2


def test_handler_sees_the_acting_client_and_its_neighbours(
    make_bridge: Callable[..., BridgeServer],
) -> None:
    def who(params: dict[str, Any]) -> dict[str, Any]:
        others = [label for label, _ in clients.other_recent_clients()]
        return {"client": clients.acting_client(), "others": others}

    bridge = make_bridge({"who": who})
    first = Client(bridge.port, bridge.token, name="first")
    second = Client(bridge.port, bridge.token, name="second")
    assert first.call("who")["result"] == {"client": "first", "others": []}
    assert second.call("who")["result"] == {"client": "second", "others": ["first"]}
    first.close()
    second.close()
    assert clients.acting_client() == ""


def test_ping_counts_clients_that_ran_commands(make_bridge: Callable[..., BridgeServer]) -> None:
    bridge = make_bridge({"echo": echo})
    first = Client(bridge.port, bridge.token, name="first")
    second = Client(bridge.port, bridge.token, name="second")
    watcher = Client(bridge.port, bridge.token, name="watcher")
    assert watcher.call("ping")["result"]["clients"] == 0
    first.call("echo")
    second.call("echo")
    assert watcher.call("ping")["result"]["clients"] == 2
    first.close()
    second.close()
    # A command line client hangs up after every command and still counts.
    assert watcher.call("ping")["result"]["clients"] == 2
    watcher.close()


def test_undo_chunk_is_named_after_the_client(make_bridge: Callable[..., BridgeServer]) -> None:
    undo = UndoRecorder()
    bridge = make_bridge({"echo": echo}, undo_chunk=undo)
    client = Client(bridge.port, bridge.token, name="codex-7")
    client.call("echo")
    client.close()
    assert undo.events == ["open bmaya codex-7: echo", "close bmaya codex-7: echo"]


def test_who_worked_in_the_scene_is_kept_until_it_changes() -> None:
    table = ClientTable(recent_seconds=0.0)
    table.works_in_scene("")
    table.works_in_scene("claude-1")
    table.works_in_scene("codex-2")
    assert table.others_in_scene("claude-1") == ["codex-2"]
    table.scene_changed("claude-1", "scene_file")
    assert table.others_in_scene("claude-1") == []
    assert table.others_in_scene("codex-2") == []


def test_a_command_that_opens_and_goes_on_keeps_its_client() -> None:
    table = ClientTable()
    table.works_in_scene("claude-1")
    table.scene_changed("codex-2", "execute_maya_code")
    assert table.others_in_scene("claude-1") == ["codex-2"]
    assert table.others_in_scene("codex-2") == []
    table.scene_changed("", "")
    assert table.others_in_scene("claude-1") == []


def test_a_command_counts_as_work_in_the_scene_once_it_runs(
    make_bridge: Callable[..., BridgeServer],
) -> None:
    def who(params: dict[str, Any]) -> dict[str, Any]:
        return {"others": clients.other_scene_clients()}

    bridge = make_bridge({"who": who})
    first = Client(bridge.port, bridge.token, name="first")
    second = Client(bridge.port, bridge.token, name="second")
    first.call("ping")
    assert second.call("who")["result"] == {"others": []}
    assert first.call("who")["result"] == {"others": ["second"]}
    first.close()
    second.close()
    assert clients.other_scene_clients() == []


def test_another_label_of_the_same_agent_session_is_the_caller() -> None:
    table = ClientTable()
    for label, agent in (("claude-1", "5e55"), ("second-name", "5e55"), ("codex-2", "")):
        table.touch(label, agent)
        table.works_in_scene(label)
    assert [label for label, _ in table.others_recent("claude-1", "5e55")] == ["codex-2"]
    assert table.others_in_scene("second-name", "5e55") == ["codex-2"]
    assert table.others_in_scene("codex-2", "") == ["claude-1", "second-name"]


def test_a_label_that_two_agent_sessions_used_stays_another_client() -> None:
    table = ClientTable()
    table.touch("artist", "0ther")
    table.touch("artist", "5e55")
    table.works_in_scene("artist")
    assert [label for label, _ in table.others_recent("claude-1", "5e55")] == ["artist"]
    assert table.others_in_scene("claude-1", "5e55") == ["artist"]


def test_the_agent_session_comes_with_each_request(
    make_bridge: Callable[..., BridgeServer],
) -> None:
    def who(params: dict[str, Any]) -> dict[str, Any]:
        others = [label for label, _ in clients.other_recent_clients()]
        return {"agent": clients.acting_agent(), "others": others}

    bridge = make_bridge({"who": who})
    first = Client(bridge.port, bridge.token, name="first", agent="5e55")
    second = Client(bridge.port, bridge.token, name="second", agent="5e55")
    old = Client(bridge.port, bridge.token, name="old-cli")
    first.call("who")
    assert second.call("who")["result"] == {"agent": "5e55", "others": []}
    assert old.call("who")["result"] == {"agent": "", "others": ["second", "first"]}
    for client in (first, second, old):
        client.close()

    starts = [record for record in read_journal(bridge.journal.path) if record["event"] == "start"]
    assert [record.get("agent") for record in starts] == ["5e55", "5e55", None]
