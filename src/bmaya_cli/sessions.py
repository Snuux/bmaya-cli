import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from bmaya_cli.client import (
    BridgeClient,
    BridgeCommandError,
    BridgeConnectionError,
    default_client_label,
)
from bmaya_cli.identity import agent_session
from bmaya_cli.journal import (
    KILLED,
    append_record,
    ending,
    find_session_log,
    last_scene,
    pending_command,
    read_records,
)
from bmaya_cli.launch import Launch, Launcher, LaunchError
from bmaya_cli.processes import PidReused, end_process
from bmaya_cli.state import ClientState, StateStore

logger = logging.getLogger(__name__)

PING_TIMEOUT = 3.0
LAUNCH_WAIT = 40.0
LAUNCH_POLL = 0.5
LATE_STEP = 40.0
# How long a client counts as working in a Maya; bmaya_bridge.clients has the same number.
RECENT_CLIENT_SECONDS = 600.0
KILL_RECORD_WAIT = 0.5
KILL_RECORD_POLL = 0.05
DYING_SECONDS = 2.0
DYING_POLL = 0.05
# A path of only these characters needs no quotes in any shell.
PLAIN_PATH = re.compile(r"[\w./:~+-]+")
COMMAND_LATER = "Run the command again in about 15 seconds; `bmaya sessions` shows when it is up."
START_LATER = (
    "Do not run `bmaya start` again: it would start one more Maya. `bmaya sessions` shows "
    "this one once it is up; make it yours with `bmaya use ID`."
)


def quoted(text: str) -> str:
    """The text as one word of a command that is printed for the caller to run."""
    return text if PLAIN_PATH.fullmatch(text) else f'"{text}"'


class SessionError(Exception):
    def __init__(self, message: str, logged: str = "no usable session") -> None:
        """`logged` is what logs/refused.log may hold: a literal, without scene names."""
        super().__init__(message)
        self.logged = logged


class MayaStarting(SessionError):
    """Maya was started and is not up yet; the same command works a little later."""


@contextmanager
def launching() -> Iterator[None]:
    try:
        yield
    except LaunchError as exc:
        raise SessionError(str(exc), logged=exc.logged) from exc


def bmaya_home() -> Path:
    override = os.environ.get("BMAYA_HOME")
    if override:
        return Path(override)
    return Path.home() / ".bmaya"


@dataclass(frozen=True)
class Session:
    id: str
    port: int
    token: str
    maya_version: str
    scene: str
    busy: bool
    clients: int = 0
    headless: bool = False
    started: str = ""
    dialog: str = ""
    # The token of the `bmaya` launch that started this Maya; empty when the user opened it.
    launch: str = ""

    @property
    def scene_name(self) -> str:
        if not self.scene:
            return "untitled"
        return self.scene.replace("\\", "/").rsplit("/", 1)[-1]

    def describe(self) -> str:
        return f"{self.id} ({self.scene_name}, Maya {self.maya_version})"

    def to_dict(self, current: bool = False) -> dict[str, Any]:
        info: dict[str, Any] = {
            "id": self.id,
            "scene": self.scene,
            "maya_version": self.maya_version,
            "busy": self.busy,
            "clients": self.clients,
            "current": current,
            "headless": self.headless,
        }
        if self.dialog:
            info["dialog"] = self.dialog
        return info


class SessionManager:
    def __init__(
        self,
        home: Path | None = None,
        label: str | None = None,
        ping_timeout: float = PING_TIMEOUT,
        launcher: Launcher | None = None,
        launch_wait: float | None = None,
        store: StateStore | None = None,
        override: str = "",
        deadline: float | None = None,
        reply_wait: float | None = None,
        uses: list[str] | None = None,
    ) -> None:
        self.home = home or bmaya_home()
        self.label = label
        self.ping_timeout = ping_timeout
        self.launcher = launcher
        self.launch_wait = LAUNCH_WAIT if launch_wait is None else launch_wait
        self.override = override.strip()
        self.deadline = deadline
        self.reply_wait = reply_wait
        # The list of the parsed command line itself: emptied once sent, so a command that
        # asks Maya several times, through one manager or more, counts once.
        self.uses = [] if uses is None else uses
        self._late_client: BridgeClient | None = None
        # A command went to a Maya, so its journal has it.
        self.sent = False
        # Where the picture of the next command is to land, should the bridge time out.
        self.picture: dict[str, object] | None = None
        self.autostarted: Session | None = None
        self._store = store
        # Each command is its own process, so what a long-lived server would keep in memory
        # is read from the client's state file and written back.
        state = store.load() if store is not None else ClientState()
        self.current = state.current
        self._last_used = state.last_used
        self._last_command = state.last_command
        self._told = state.told
        self._clients: dict[str, BridgeClient] = {}
        self._lock = threading.Lock()

    @property
    def sessions_dir(self) -> Path:
        return self.home / "sessions"

    def discover(self) -> list[Session]:
        entries = self.read_entries()
        if not entries:
            return []
        with ThreadPoolExecutor(max_workers=min(len(entries), 8)) as pool:
            probed = list(pool.map(self.probe, entries))
        return sorted((s for s in probed if s is not None), key=lambda s: int(s.id))

    def list_sessions(self) -> dict[str, Any]:
        sessions = self.discover()
        return {
            "sessions": [s.to_dict(s.id == self.current) for s in sessions],
            "current": self.current,
        }

    def use_session(self, session_id: str) -> Session:
        session = self._pick(session_id.strip(), self.discover())
        self.current = session.id
        self._remember()
        return session

    def forget(self, session_id: str) -> None:
        if self.current == session_id:
            self.current = None
        if self._last_used == session_id:
            self._last_used = None
        self._last_command.pop(session_id, None)
        self._told.pop(session_id, None)
        self._remember()

    def resolve(self) -> Session:
        sessions = self.discover()
        if self.override:
            return self._pick(self.override, sessions)
        alive = {session.id for session in sessions}
        lost = self.current or self._last_used
        if lost is not None and lost not in alive:
            message = self._lost_message(lost)
            # Saved before raising, or every later command would report the same loss.
            self.forget(lost)
            raise SessionError(
                message,
                logged="the session is gone",
            )
        if self.current is not None:
            return next(session for session in sessions if session.id == self.current)
        if not sessions:
            sessions = self._autostart()
        if len(sessions) > 1:
            raise SessionError(
                "Several Maya sessions are running: "
                + "; ".join(s.describe() for s in sessions)
                + ". Pick one with `bmaya use ID`, or pass --session ID.",
                logged="several Maya sessions, none picked",
            )
        return sessions[0]

    def start(self, wait: float) -> Session:
        """Starts one more Maya and makes it the caller's current session."""
        if self.launcher is None:
            raise SessionError(
                "Starting Maya is not set up for this command.",
                logged="starting Maya is not set up",
            )
        label = self.label or default_client_label()
        with launching():
            launch = self.launcher.start_own(label)
        session = self._await(launch, wait, START_LATER)[0]
        self.current = session.id
        self._remember()
        return session

    def _autostart(self) -> list[Session]:
        if self.launcher is None:
            raise SessionError(
                self._no_session_message(),
                logged="no Maya is running",
            )
        with launching(), self.launcher.alone():
            # The Maya of another command may have come up, and its launch ended, since this
            # one looked.
            sessions = self.discover()
            if sessions:
                return sessions
            launch = self.launcher.start()
        sessions = self._await(launch, self.launch_wait, COMMAND_LATER)
        self.autostarted = sessions[0]
        return sessions

    def _await(self, launch: Launch, wait: float, later: str) -> list[Session]:
        assert self.launcher is not None
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            started = self._started(launch)
            if started:
                self.launcher.release(launch)
                return started
            if not launch.alive():
                self.launcher.release(launch)
                raise SessionError(
                    f"Maya ({launch.describe()}) was started but exited before the bridge came "
                    f"up. Its output is in {launch.log}. Run `bmaya doctor`.",
                    logged="Maya exited before the bridge came up",
                )
            time.sleep(LAUNCH_POLL)
        raise MayaStarting(f"Maya is starting ({launch.describe()}) and is not ready yet. {later}")

    def _started(self, launch: Launch) -> list[Session]:
        """The Maya of this launch, by the token it was started with: not by the launched pid,
        `maya` is a wrapper script on some systems, and not any new one, another caller's
        `bmaya start` may come up meanwhile."""
        return [session for session in self.discover() if session.launch == launch.token]

    def call(self, command: str, params: dict[str, Any]) -> dict[str, Any]:
        return self.call_session(command, params)[1]

    def call_session(self, command: str, params: dict[str, Any]) -> tuple[Session, dict[str, Any]]:
        """With a deadline, a command that outruns the bridge's reply is waited for until then;
        `late_result` itself only waits."""
        session = self.resolve()
        client = self._client_for(session)
        self._last_used = session.id
        if command != "late_result":
            self._last_command[session.id] = command
        self._remember()
        try:
            if command == "late_result":
                return session, self._late_reply(client)
            self.sent = True
            uses = self.uses.copy()
            self.uses.clear()
            try:
                return session, client.request(command, params, wait=self.reply_wait, uses=uses)
            except BridgeCommandError as error:
                if error.type != "Timeout" or self._seconds_left() <= 0:
                    raise
                return session, self._late_reply(client)
        except BridgeConnectionError as exc:
            if exc.timed_out:
                self._keep_picture(session, command)
            raise self._explain_failure(session, exc) from exc
        except BridgeCommandError as error:
            if error.type == "Timeout":
                self._keep_picture(session, command)
            raise

    def _keep_picture(self, session: Session, command: str) -> None:
        if command != "late_result" and self._store is not None:
            self._store.keep_picture(session.id, self.picture)

    def late_picture(self, session: Session) -> dict[str, object] | None:
        return None if self._store is None else self._store.late_picture(session.id)

    def drop_picture(self, session: Session) -> None:
        if self._store is not None:
            self._store.keep_picture(session.id, None)

    def kill(self, force: bool, wait: float) -> dict[str, Any]:
        """Ends a windowless Maya from outside. Nothing here waits for a reply: a C++ command
        that hangs may hold the GIL, and then the bridge cannot answer at all."""
        session = self.resolve()
        if not session.headless:
            raise SessionError(
                f"Maya {session.describe()} has a window, so --kill does not end it: the user may "
                "have work in it. `bmaya stop` closes one that you started with `bmaya start "
                "--gui`; any other is the user's to close.",
                logged="not ended: Maya has a window",
            )
        log = find_session_log(self.home / "logs", int(session.id))
        records = read_records(log.path) if log is not None else []
        label = self.label or default_client_label()
        running = pending_command(records)
        if not force:
            self._refuse_shared_kill(session, records, label)
            if running is None:
                raise SessionError(
                    f"No command is running in Maya session {session.id}, so it was not killed: "
                    "`bmaya stop` ends it and guards unsaved changes. If it does not answer "
                    "`bmaya stop`, use `bmaya stop --kill --force`.",
                    logged="not ended: no command is running",
                )
        try:
            running_at = datetime.fromisoformat(session.started).timestamp()
            gone = end_process(int(session.id), running_at, wait)
        except PidReused as exc:
            raise SessionError(
                f"Process {session.id} started after this Maya did, so it is another program "
                "now and was left alone. That Maya is gone: delete "
                f"{self.sessions_dir / f'{session.id}.json'}.",
                logged="not ended: the pid is another program now",
            ) from exc
        if not gone:
            raise SessionError(
                f"The process of Maya session {session.id} was told to end but is still there "
                f"after {wait:g} seconds. Run `bmaya stop --kill {session.id}` again; if that "
                f"does not help, ask the user to end process {session.id}.",
                logged="told to end but still there",
            )
        command = running.get("command") if running is not None else None
        if log is not None:
            # Before the registry file goes, so that whoever finds this Maya gone also finds why.
            append_record(log.path, KILLED, client=label, command=command)
        self._prune(self.sessions_dir / f"{session.id}.json", session.id)
        self.forget(session.id)
        return {
            "stopped": session.id,
            "scene": session.scene,
            "exited": True,
            "killed": True,
            "interrupted": command,
        }

    def _refuse_shared_kill(
        self, session: Session, records: list[dict[str, Any]], label: str
    ) -> None:
        if not records:
            raise SessionError(
                f"Maya session {session.id} has no journal, so nothing says whether another "
                "client works in it. Repeat with --force if nobody does.",
                logged="not ended: no journal",
            )
        agent = agent_session()
        running = pending_command(records)
        starts = [record for record in records if record.get("event") == "start"]
        for record in reversed(starts):
            client = str(record.get("client") or "")
            if client in ("", label) or (agent and record.get("agent") == agent):
                continue
            age = (datetime.now() - datetime.fromisoformat(str(record["t"]))).total_seconds()
            if record is running:
                did = f"is running {record.get('command')} in this Maya, for {int(age)} seconds now"
            elif age <= RECENT_CLIENT_SECONDS:
                did = f"ran {record.get('command')} in this Maya {int(age)} seconds ago"
            else:
                continue
            raise SessionError(
                f"Client '{client}' {did}, so that Maya was not ended: they would lose their work. "
                "Repeat with --force only if the user asked for it.",
                logged="not ended: another client works there",
            )

    def _seconds_left(self) -> float:
        if self.deadline is None:
            return 0.0
        return self.deadline - time.monotonic()

    def _late_reply(self, client: BridgeClient) -> dict[str, Any]:
        while True:
            wait = max(0.0, min(LATE_STEP, self._seconds_left()))
            try:
                reply = client.request("late_result", {"wait": wait})
            except BridgeCommandError as error:
                if error.type != "Timeout":
                    self._late_client = client
                    raise
                if self._seconds_left() <= 0:
                    raise
            else:
                self._late_client = client
                return reply

    def confirm_late(self) -> None:
        """Called once the caller has printed a late reply: until then the bridge keeps it, so
        a caller killed meanwhile can ask again. The bridge keeps a job that still runs, and an
        older bridge has dropped it already and answers with an error, which is fine."""
        client, self._late_client = self._late_client, None
        if client is None:
            return
        try:
            client.request("late_result", {"forget": True})
        except (BridgeCommandError, BridgeConnectionError):
            pass

    def _pick(self, session_id: str, sessions: list[Session]) -> Session:
        for session in sessions:
            if session.id == session_id:
                return session
        if not sessions:
            raise SessionError(
                self._no_session_message(),
                logged="no Maya is running",
            )
        raise SessionError(
            f"No live session {session_id!r}. Available: "
            + "; ".join(s.describe() for s in sessions)
            + ".",
            logged="no live session with that id",
        )

    def _remember(self) -> None:
        if self._store is not None:
            state = ClientState(self.current, self._last_used, self._last_command, self._told)
            self._store.save(state)

    def read_entries(self) -> list[tuple[Path, dict[str, Any]]]:
        entries: list[tuple[Path, dict[str, Any]]] = []
        if not self.sessions_dir.is_dir():
            return entries
        for path in sorted(self.sessions_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                int(data["pid"])
                int(data["port"])
                str(data["token"])
            except (OSError, ValueError, KeyError, TypeError):
                logger.warning("skipping unreadable registry file %s", path)
                continue
            entries.append((path, data))
        return entries

    def probe(self, entry: tuple[Path, dict[str, Any]]) -> Session | None:
        path, data = entry
        session_id = str(int(data["pid"]))
        port = int(data["port"])
        token = str(data["token"])
        session = Session(
            id=session_id,
            port=port,
            token=token,
            maya_version=str(data.get("maya_version", "")),
            scene=str(data.get("scene", "")),
            busy=False,
            headless=bool(data.get("headless", False)),
            started=str(data.get("started", "")),
            launch=str(data.get("launch", "")),
        )
        probe = self._ping_client(port, token)
        try:
            info = probe.request("ping")
        except BridgeConnectionError as exc:
            if exc.refused:
                self._prune(path, session_id)
                return None
            logger.info("session %s did not answer ping (%s), keeping it", session_id, exc)
            return replace(session, busy=True)
        except BridgeCommandError as exc:
            logger.info("session %s rejected ping (%s), pruning", session_id, exc.type)
            self._prune(path, session_id)
            return None
        finally:
            probe.close()
        return replace(
            session,
            maya_version=str(info.get("maya_version", session.maya_version)),
            scene=str(info.get("scene", session.scene)),
            busy=bool(info.get("busy", False)),
            clients=int(info.get("clients", 0)),
            headless=bool(info.get("headless", False)),
            dialog=str(info.get("dialog", "")),
        )

    def _prune(self, path: Path, session_id: str) -> None:
        logger.info("removing registry file of dead session %s", session_id)
        try:
            path.unlink()
        except OSError:
            pass
        with self._lock:
            client = self._clients.pop(session_id, None)
        if client is not None:
            client.close()

    def _ping_client(self, port: int, token: str) -> BridgeClient:
        return BridgeClient(
            port,
            token,
            self.label,
            connect_timeout=self.ping_timeout,
            read_timeout=self.ping_timeout,
        )

    def _client_for(self, session: Session) -> BridgeClient:
        with self._lock:
            client = self._clients.get(session.id)
            if client is None or client.port != session.port or client.token != session.token:
                if client is not None:
                    client.close()
                client = BridgeClient(session.port, session.token, self.label)
                self._clients[session.id] = client
            return client

    def _explain_failure(self, session: Session, error: BridgeConnectionError) -> Exception:
        last = self._last_command.get(session.id, "unknown")
        logger.warning("session %s failed during %s: %s", session.id, last, error)
        path = self.sessions_dir / f"{session.id}.json"
        if self._is_gone(session):
            self._prune(path, session.id)
            logger.warning("session %s is lost", session.id)
            self._await_ending(session.id)
            message = self._lost_message(session.id)
            self.forget(session.id)
            return SessionError(message)
        if error.timed_out:
            kill = ""
            if last == "stop" and session.headless:
                kill = (
                    f" `bmaya stop --kill {session.id}` ends this Maya now; its unsaved work is "
                    "lost."
                )
            return BridgeConnectionError(
                f"Maya session {session.id} did not reply in time to {last}. The command was "
                "sent and may still be running, so do not send it again: `bmaya wait` prints its "
                "result when it ends. It waits up to --wait seconds (default 100); repeat it "
                f"while it exits with code 3.{kill}",
                timed_out=True,
            )
        return BridgeConnectionError(
            f"The connection to Maya session {session.id} broke during {last}, but Maya is "
            "still running. The command may or may not have run; inspect the scene, then retry."
        )

    def _is_gone(self, session: Session) -> bool:
        """A process that is dying still takes connections for a moment and drops them, so a
        ping that broke is sent again until the bridge answers or nobody is there."""
        deadline = time.monotonic() + DYING_SECONDS
        while True:
            probe = self._ping_client(session.port, session.token)
            try:
                probe.request("ping")
                return False
            except BridgeConnectionError as exc:
                if exc.refused:
                    return True
                if exc.timed_out or time.monotonic() >= deadline:
                    return False
            except BridgeCommandError:
                return False
            finally:
                probe.close()
            time.sleep(DYING_POLL)

    def _no_session_message(self) -> str:
        return (
            "No Maya with the bmaya bridge is running. `bmaya start` starts one without a "
            "window and `bmaya start --gui` one with it; a Maya the user opens also works once "
            "`bmaya install` has been run."
        )

    def _lost_message(self, session_id: str) -> str:
        records = self._records(session_id)
        end = ending(records)
        scene = self._scene_note(records)
        if end is not None and end["event"] != KILLED:
            return f"Maya session {session_id} was stopped or closed. {scene}{self._next_step()}"
        if end is not None:
            doing = f" while it ran {end['command']}" if end.get("command") else ""
            what = (
                f"Maya session {session_id} was ended by client '{end.get('client')}' with "
                f"`bmaya stop --kill`{doing}."
            )
        else:
            last = self._last_command.get(session_id)
            sent = f" The last command sent to it was {last}." if last else ""
            what = (
                f"Maya session {session_id} exited or crashed.{sent} "
                f"{self._journal_note(session_id)}"
            )
        return f"{what} Unsaved work in it is gone; tell the user. {scene}{self._next_step()}"

    def _records(self, session_id: str) -> list[dict[str, Any]]:
        log = find_session_log(self.home / "logs", int(session_id))
        return read_records(log.path) if log is not None else []

    def _await_ending(self, session_id: str) -> None:
        """`stop --kill` writes its record right after the process is gone, and the caller whose
        command it interrupted can get here first."""
        deadline = time.monotonic() + KILL_RECORD_WAIT
        while ending(self._records(session_id)) is None and time.monotonic() < deadline:
            time.sleep(KILL_RECORD_POLL)

    def _scene_note(self, records: list[dict[str, Any]]) -> str:
        scene = last_scene(records)
        if scene is None:
            return ""
        if not scene:
            return "Its scene was never saved to a file. "
        return f"Its scene was {scene}; `bmaya file open {quoted(scene)}` opens it as last saved. "

    def _next_step(self) -> str:
        if self.launcher is None:
            return "`bmaya sessions` lists what is running and `bmaya start` starts a new Maya."
        return (
            "The next command uses another running Maya or starts a new empty one "
            f"({self.launcher.mode})."
        )

    def _journal_note(self, session_id: str) -> str:
        logs = self.home / "logs"
        log = find_session_log(logs, int(session_id))
        if log is None:
            return f"Its journal would be {logs / f'*-{session_id}.log'}."
        note = f"Its journal is {log.path}"
        try:
            crashed = log.crash_path.stat().st_size > 0
        except OSError:
            crashed = False
        if crashed:
            note += f" and the crash log is {log.crash_path}"
        return note + "."
