from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Iterator

RECENT_CLIENT_SECONDS = 600.0
CHUNK_PREFIX = "bmaya "
OWNER_SEPARATOR = ": "
MAYA_UI = "maya-ui"
SELECTION_PREFIX = "select"
# hikDefinitionPostSceneReadCallback lands on top of the import that set it off.
CALLBACK_SUFFIX = "Callback"


def chunk_name(client: str, command: str) -> str:
    if client:
        return f"{CHUNK_PREFIX}{client}{OWNER_SEPARATOR}{command}"
    return f"{CHUNK_PREFIX}{command}"


def chunk_owner(name: str) -> str:
    if not name.startswith(CHUNK_PREFIX):
        return ""
    owner, separator, _ = name[len(CHUNK_PREFIX) :].rpartition(OWNER_SEPARATOR)
    return owner if separator else ""


def undo_blocker(top_name: str, caller: str) -> str:
    """Owner of the top undo entry when it is not the caller's; empty when undo is allowed."""
    if not caller:
        return ""
    owner = chunk_owner(top_name)
    if owner == caller:
        return ""
    return owner or MAYA_UI


def is_incidental(top_name: str, caller: str) -> bool:
    """A selection change, or a callback Maya ran by itself; undo steps over it instead of
    stopping."""
    if not caller or top_name.startswith(CHUNK_PREFIX):
        return False
    return top_name.startswith(SELECTION_PREFIX) or top_name.rstrip("; ").endswith(CALLBACK_SUFFIX)


class ClientTable:
    """Clients are labels that ran a command lately. Every command comes over its own short
    connection, so open connections say nothing; pings do not count either."""

    def __init__(self, recent_seconds: float = RECENT_CLIENT_SECONDS) -> None:
        self.recent_seconds = recent_seconds
        self._lock = threading.Lock()
        self._last_command: dict[str, float] = {}
        self._in_scene: set[str] = set()
        self._agents: dict[str, set[str]] = {}

    def touch(self, label: str, agent: str = "") -> None:
        if not label:
            return
        with self._lock:
            self._last_command[label] = time.monotonic()
            self._agents.setdefault(label, set()).add(agent)

    def _is_caller(self, other: str, label: str, agent: str) -> bool:
        """Another label is the caller too when only the caller's agent session has used it."""
        return other == label or (bool(agent) and self._agents.get(other) == {agent})

    def count(self) -> int:
        now = time.monotonic()
        with self._lock:
            return sum(
                1 for seen in self._last_command.values() if now - seen <= self.recent_seconds
            )

    def others_recent(self, label: str, agent: str = "") -> list[tuple[str, float]]:
        now = time.monotonic()
        with self._lock:
            ages = [
                (other, now - seen)
                for other, seen in self._last_command.items()
                if not self._is_caller(other, label, agent)
            ]
        recent = [(other, age) for other, age in ages if age <= self.recent_seconds]
        return sorted(recent, key=lambda item: item[1])

    def works_in_scene(self, label: str) -> None:
        if not label:
            return
        with self._lock:
            self._in_scene.add(label)

    def scene_changed(self, client: str, command: str) -> None:
        """The scene was opened, made new or saved while `client` ran `command`. After
        `bmaya file` nobody has worked in it; another command may go on editing it."""
        with self._lock:
            self._in_scene = {client} if client and command != "scene_file" else set()

    def others_in_scene(self, label: str, agent: str = "") -> list[str]:
        with self._lock:
            return sorted(
                other for other in self._in_scene if not self._is_caller(other, label, agent)
            )


_acting_client = ""
_acting_agent = ""
_acting_table: ClientTable | None = None


@contextlib.contextmanager
def acting(client: str, table: ClientTable | None, agent: str = "") -> Iterator[None]:
    """Marks whose command the main thread is running, for handlers that need to know."""
    global _acting_client, _acting_agent, _acting_table
    previous = (_acting_client, _acting_agent, _acting_table)
    _acting_client = client
    _acting_agent = agent
    _acting_table = table
    try:
        yield
    finally:
        _acting_client, _acting_agent, _acting_table = previous


def acting_client() -> str:
    return _acting_client


def acting_agent() -> str:
    """The caller's agent session, the same for every label it uses; empty when unknown."""
    return _acting_agent


def other_recent_clients() -> list[tuple[str, float]]:
    if _acting_table is None or not _acting_client:
        return []
    return _acting_table.others_recent(_acting_client, _acting_agent)


def other_scene_clients() -> list[str]:
    """Other clients that ran a command since the scene was opened, made new or saved."""
    if _acting_table is None:
        return []
    return _acting_table.others_in_scene(_acting_client, _acting_agent)
