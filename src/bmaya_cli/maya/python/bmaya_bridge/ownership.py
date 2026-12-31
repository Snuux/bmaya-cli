"""Whose a Maya with a window is. A command may close only one that `bmaya start --gui`
started, for the same agent, and that nobody has worked in by hand since."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, MutableMapping

from bmaya_bridge.clients import CALLBACK_SUFFIX, CHUNK_PREFIX

# Set by `bmaya start --gui`: PID:AGENT:CLIENT, the pid being that of the command itself.
LAUNCHED_BY_ENV = "BMAYA_LAUNCHED_BY"

# Maya puts this into the undo queue by itself, a moment after a scene is opened or made new.
STARTUP_ENTRY = "selectionMaskResetAll"
UNNAMED = "(no name)"

SCENE_EVENTS = {
    "scene_opened": "a scene was opened",
    "scene_new": "a new scene was made",
    "scene_saved": "the scene was saved",
    "file_added": "a file was imported or referenced",
}

# The names of the entries that undo and redo would take next, those Maya made left out.
Steps = tuple[str, str]


class LaunchedWindow:
    """Who started this Maya, and the first sign that somebody works in its window. Commands run
    one at a time on the main thread, so what changes between two of them was done by hand."""

    def __init__(self, client: str, agent: str, read_steps: Callable[[], Steps]) -> None:
        self.client = client
        self.agent = agent
        self.by_hand = ""
        self._read_steps = read_steps
        self._seen = read_steps()

    def started_by(self, client: str, agent: str) -> bool:
        return client == self.client or bool(agent and agent == self.agent)

    def before_command(self) -> None:
        steps = self._read_steps()
        self._note(work_by_hand(self._seen, steps))
        self._seen = steps

    def after_command(self) -> None:
        self._seen = self._read_steps()

    def scene_event(self, event: str) -> None:
        """One of SCENE_EVENTS while no command ran."""
        self._note(SCENE_EVENTS[event])
        self._seen = self._read_steps()

    def _note(self, sign: str) -> None:
        self.by_hand = self.by_hand or sign


def work_by_hand(seen: Steps, steps: Steps) -> str:
    """What was done between two commands, or "". An undo queue that is only empty now says
    nothing: Maya clears it by itself too, some 20 seconds after it has shown its window."""
    if steps == seen or not any(steps):
        return ""

    entry, redo = steps
    newly_undone = redo and redo != seen[1]
    if newly_undone or not entry or entry.startswith(CHUNK_PREFIX):
        return "a step was undone or redone"
    return f"'{entry.strip()}' was done"


def made_by_maya(entry: str) -> bool:
    entry = entry.rstrip("; ")
    return entry == STARTUP_ENTRY or entry.endswith(CALLBACK_SUFFIX)


def top_entry(queue: Iterable[str]) -> str:
    """The newest entry that Maya did not make; `queue` is oldest first."""
    kept = [entry for entry in queue if not made_by_maya(entry)]
    return kept[-1] if kept else ""


def launched_by(environ: MutableMapping[str, str], parent_pid: int) -> tuple[str, str] | None:
    """Client and agent of the `bmaya start --gui` that started this process, or None. A Maya
    that was started from another one inherits the variable, but not the parent. The variable is
    taken out, so what this Maya starts does not get it at all."""
    pid, _, rest = environ.pop(LAUNCHED_BY_ENV, "").partition(":")
    agent, _, client = rest.partition(":")
    if not client or pid != str(parent_pid):
        return None
    return client, agent


def undo_steps() -> Steps:
    from maya import cmds

    redo = cmds.undoInfo(query=True, redoName=True) or ""
    if cmds.undoInfo(query=True, undoQueueEmpty=True):
        return "", redo
    entry = cmds.undoInfo(query=True, undoName=True) or UNNAMED
    if made_by_maya(entry):
        entry = top_entry(undo_queue())
    return entry, redo


def undo_queue() -> list[str]:
    """Names of all undo entries, oldest first. Maya can only print them, so the lines are
    caught on their way to the Script Editor and kept out of it."""
    from maya import OpenMaya, cmds

    lines: list[str] = []

    def catch(line: str, kind: int, hide: object, data: object) -> None:
        lines.append(line)
        OpenMaya.MScriptUtil.setBool(hide, True)

    callback = OpenMaya.MCommandMessage.addCommandOutputFilterCallback(catch)
    try:
        cmds.undoInfo(query=True, printQueue=True)
    finally:
        OpenMaya.MMessage.removeCallback(callback)
    # A line is "3: select -r pCube1".
    return [line.partition(": ")[2].strip() or UNNAMED for line in lines]


def launched_window() -> LaunchedWindow | None:
    starter = launched_by(os.environ, os.getppid())
    return LaunchedWindow(*starter, undo_steps) if starter else None
