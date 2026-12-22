"""What every Maya check uses. Checks live in `check_handlers.py` and in `checks_<area>.py`
files beside it; each of those has its own `CHECKS` list, which `check_handlers.py` runs too."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from maya import cmds

REPO = Path(__file__).resolve().parents[2]
BRIDGE_PATH = REPO / "src" / "bmaya_cli" / "maya" / "python"
WORK_DIR = Path(tempfile.mkdtemp(prefix="bmaya-check-"))

sys.path[:0] = [str(REPO / "src"), str(BRIDGE_PATH)]


def call(command: str, **params: object) -> dict[str, Any]:
    from bmaya_bridge.handlers import COMMANDS, NO_UNDO_CHUNK

    if command in NO_UNDO_CHUNK:
        result = COMMANDS[command](params)
    else:
        cmds.undoInfo(openChunk=True)
        try:
            result = COMMANDS[command](params)
        finally:
            cmds.undoInfo(closeChunk=True)
    json.dumps(result, allow_nan=False)
    return result


def expect_error(command: str, contains: str = "", **params: object) -> Exception:
    from bmaya_bridge.errors import BridgeError

    try:
        call(command, **params)
    except BridgeError as exc:
        text = f"{exc.message} {exc.hint}"
        assert exc.hint, f"{command} raised BridgeError without a hint: {exc.message}"
        assert contains in text, f"expected {contains!r} in {text!r}"
        return exc
    raise AssertionError(f"{command}({params}) did not raise BridgeError")


def assert_read_only(command: str, **params: object) -> dict[str, Any]:
    selection = cmds.ls(selection=True, long=True)
    cmds.flushUndo()
    result = call(command, **params)
    assert cmds.undoInfo(query=True, undoQueueEmpty=True), f"{command} left an undo entry"
    assert cmds.ls(selection=True, long=True) == selection, f"{command} changed the selection"
    return result
