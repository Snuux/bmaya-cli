"""What every Maya check uses. Checks live in `check_handlers.py` and in `checks_<area>.py`
files beside it; each of those has its own `CHECKS` list, which `check_handlers.py` runs too."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from maya import cmds

REPO = Path(__file__).resolve().parents[2]
BRIDGE_PATH = REPO / "src" / "bmaya_cli" / "maya" / "python"
WORK_DIR = Path(tempfile.mkdtemp(prefix="bmaya-check-"))

sys.path[:0] = [str(REPO / "src"), str(BRIDGE_PATH)]
sys.path.append(str(REPO / "tests"))

from bmaya_bridge import power  # noqa: E402

power.full_speed()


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


def pixels_of(path: str) -> np.ndarray:
    """Red, green and blue of a picture from 0 to 255, rows by columns by 3."""
    from bmaya_bridge.handlers._qt import qt_gui

    gui = qt_gui()
    image = gui.QImage(path).convertToFormat(gui.QImage.Format_RGB32)
    data = np.frombuffer(image.constBits(), dtype=np.uint8)
    return data.reshape(image.height(), image.width(), 4)[:, :, 2::-1].astype(int)
