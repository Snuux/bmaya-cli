import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

STATE_DIR = "clients"
KEEP_SECONDS = 7 * 24 * 3600


@dataclass
class ClientState:
    """What one agent has to remember between two commands, since each is a new process."""

    current: str | None = None
    last_used: str | None = None
    last_command: dict[str, str] = field(default_factory=dict)
    # Per Maya session: the kinds of `exec` hints it has been told.
    told: dict[str, list[str]] = field(default_factory=dict)


class StateStore:
    def __init__(self, home: Path, label: str) -> None:
        self.directory = home / STATE_DIR
        self.path = self.directory / f"{label}.json"
        self.late_path = self.directory / f"{label}.late"

    def load(self) -> ClientState:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ClientState()
        if not isinstance(data, dict):
            return ClientState()
        commands = data.get("last_command")
        told = data.get("told")
        return ClientState(
            current=_session_id(data.get("current")),
            last_used=_session_id(data.get("last_used")),
            last_command=dict(commands) if isinstance(commands, dict) else {},
            told=dict(told) if isinstance(told, dict) else {},
        )

    def save(self, state: ClientState) -> None:
        payload = {
            "current": state.current,
            "last_used": state.last_used,
            "last_command": state.last_command,
            "told": state.told,
        }
        temp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            # Two commands of one agent can write at once, and on Windows the loser of that
            # race gets an error. A lost state write must not fail a command.
            logger.info("could not save client state to %s", self.path)
            try:
                temp.unlink()
            except OSError:
                pass

    def tell(self, session_id: str, kinds: list[str]) -> str | None:
        """The first of `kinds` this Maya session has not been told, marked as told now."""
        state = self.load()
        told = state.told.get(session_id, [])
        kind = next((kind for kind in kinds if kind not in told), None)
        if kind is not None:
            state.told[session_id] = [*told, kind]
            self.save(state)
        return kind

    def keep_picture(self, session_id: str, picture: dict[str, object] | None) -> None:
        """Where the picture of a command still running is to land, for `bmaya wait`; the
        bridge holds one late job per client, so one note per session is enough."""
        notes = self._pictures()
        if picture is None and notes.pop(session_id, None) is None:
            return
        if picture is not None:
            notes[session_id] = picture
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            self.late_path.write_text(json.dumps(notes, separators=(",", ":")), encoding="utf-8")
        except OSError:
            logger.info("could not save the late picture to %s", self.late_path)

    def late_picture(self, session_id: str) -> dict[str, object] | None:
        return self._pictures().get(session_id)

    def _pictures(self) -> dict[str, dict[str, object]]:
        try:
            data = json.loads(self.late_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def prune(self) -> None:
        cutoff = time.time() - KEEP_SECONDS
        try:
            entries = [*self.directory.glob("*.json"), *self.directory.glob("*.late")]
        except OSError:
            return
        for entry in entries:
            try:
                if entry != self.path and entry.stat().st_mtime < cutoff:
                    entry.unlink()
            except OSError:
                continue


def _session_id(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
