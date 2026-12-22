from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest
from bmaya_bridge.dialogs import UNTITLED, Window, blocking_title
from bmaya_bridge.errors import WAIT_HINT
from bmaya_bridge.server import BridgeServer

from .conftest import Client

QT = "Qt683QWindowIcon"
MAIN = Window("untitled - Autodesk Maya", QT, enabled=True)
BLOCKED = Window("untitled - Autodesk Maya", QT, enabled=False)
CONSOLE = Window("Output Window", "ConsoleWindowClass", enabled=True)
TOOLTIP = Window("maya", "Qt683QWindowToolTipSaveBits", enabled=True)


@pytest.mark.parametrize(
    ("windows", "title"),
    [
        ([Window("Save changes?", QT, True), BLOCKED], "Save changes?"),
        ([TOOLTIP, CONSOLE, Window("Pick a file", QT, True), BLOCKED], "Pick a file"),
        ([Window("", QT, True), BLOCKED], UNTITLED),
        ([Window("Working", QT, True), MAIN], ""),
        ([MAIN, CONSOLE, TOOLTIP], ""),
        ([BLOCKED, CONSOLE, TOOLTIP], ""),
        ([], ""),
    ],
)
def test_a_dialog_is_what_stays_enabled_beside_a_disabled_window(
    windows: list[Window], title: str
) -> None:
    assert blocking_title(windows) == title


class Held:
    """A bridge whose `slow` command holds the main thread until released."""

    def __init__(self, make_bridge: Callable[..., BridgeServer], headless: bool = False) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.dialog = "Save changes?"
        self.bridge = make_bridge(
            {"slow": self.slow},
            timeout=0.2,
            find_dialog=lambda: self.dialog,
            headless=headless,
        )
        self.client = Client(self.bridge.port, self.bridge.token)

    def slow(self, params: dict[str, Any]) -> dict[str, Any]:
        self.started.set()
        self.release.wait(10)
        return {}


def test_a_command_stopped_by_a_dialog_names_it(make_bridge: Callable[..., BridgeServer]) -> None:
    held = Held(make_bridge)
    assert "dialog" not in held.client.call("ping")["result"]
    replies = [held.client.call("slow"), held.client.call("late_result", {"wait": 0})]
    for reply in replies:
        error = reply["error"]
        assert error["type"] == "Timeout"
        assert "still running" in error["message"]
        assert "waits for an answer to the dialog 'Save changes?'" in error["message"]
        assert "Ask the user" in error["hint"] and "`bmaya wait`" in error["hint"]
        assert "do not send it again" in error["hint"]
    assert held.client.call("ping")["result"]["dialog"] == "Save changes?"
    held.release.set()
    held.client.call("late_result", {"wait": 5})
    assert "dialog" not in held.client.call("ping")["result"]
    held.client.close()


def test_a_command_queued_behind_a_dialog_names_both(
    make_bridge: Callable[..., BridgeServer],
) -> None:
    held = Held(make_bridge)
    first = Client(held.bridge.port, held.bridge.token, name="first")
    first.call("slow")
    error = held.client.call("slow")["error"]
    assert "behind the command 'slow' of client 'first'" in error["message"]
    assert "dialog 'Save changes?'" in error["message"]
    held.release.set()
    first.close()
    held.client.close()


@pytest.mark.parametrize(("dialog", "headless"), [("", False), ("Save changes?", True)])
def test_a_busy_maya_or_one_without_a_window_says_nothing_of_dialogs(
    make_bridge: Callable[..., BridgeServer], dialog: str, headless: bool
) -> None:
    held = Held(make_bridge, headless=headless)
    held.dialog = dialog
    error = held.client.call("slow")["error"]
    assert "dialog" not in error["message"]
    assert error["hint"] == WAIT_HINT
    assert "dialog" not in held.client.call("ping")["result"]
    held.release.set()
    held.client.close()
