from __future__ import annotations

import collections
import contextlib
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any

from bmaya_bridge import clients, lifecycle
from bmaya_bridge.clients import ClientTable
from bmaya_bridge.errors import (
    DIALOG_HINT,
    TIMEOUT,
    WAIT_HINT,
    BridgeError,
    error_payload,
)
from bmaya_bridge.journal import Journal

DEFAULT_TIMEOUT = 50.0
START_GRACE_SECONDS = 0.3

Handler = Callable[[dict[str, Any]], dict[str, Any]]
Scheduler = Callable[[Callable[[], None]], None]
UndoChunk = Callable[[str], AbstractContextManager[Any]]
DialogFinder = Callable[[], str]


def no_dialog() -> str:
    return ""


def maya_schedule(callback: Callable[[], None]) -> None:
    import maya.utils

    maya.utils.executeDeferred(callback)


@contextlib.contextmanager
def maya_undo_chunk(name: str) -> Iterator[None]:
    from maya import cmds

    cmds.undoInfo(openChunk=True, chunkName=name)
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)


class Job:
    def __init__(
        self,
        request_id: object,
        client: str,
        command: str,
        handler: Handler,
        params: dict[str, Any],
        undo_chunk: bool = True,
        uses: list[str] | None = None,
        agent: str = "",
    ) -> None:
        self.request_id = request_id
        self.client = client
        self.command = command
        self.handler = handler
        self.params = params
        self.undo_chunk = undo_chunk
        self.uses = uses
        self.agent = agent
        self.started = ""
        self.begun = threading.Event()
        self.done = threading.Event()
        self.ok = False
        self.result: dict[str, Any] | None = None
        self.error: dict[str, Any] | None = None


class Dispatcher:
    def __init__(
        self,
        journal: Journal,
        schedule: Scheduler = maya_schedule,
        undo_chunk: UndoChunk = maya_undo_chunk,
        timeout: float = DEFAULT_TIMEOUT,
        client_table: ClientTable | None = None,
        dialog: DialogFinder = no_dialog,
    ) -> None:
        self.journal = journal
        self.timeout = timeout
        self.clients = client_table or ClientTable()
        self._schedule = schedule
        self._undo_chunk = undo_chunk
        self._dialog = dialog
        self._queue: collections.deque[Job] = collections.deque()
        self._queue_lock = threading.Lock()
        self._run_lock = threading.RLock()
        self._running: Job | None = None
        self.late: dict[str, Job] = {}

    @property
    def busy(self) -> bool:
        return self._running is not None or bool(self._queue)

    @property
    def running(self) -> Job | None:
        """The job on the main thread now; handlers and Maya callbacks run inside it."""
        return self._running

    def submit(
        self,
        request_id: object,
        client: str,
        command: str,
        handler: Handler,
        params: dict[str, Any],
        undo_chunk: bool = True,
        wait: float | None = None,
        late_hint: str = WAIT_HINT,
        uses: list[str] | None = None,
        agent: str = "",
    ) -> Job:
        """`wait` is how long the caller will wait for the reply, when less than the timeout;
        `late_hint` is what to tell it when the reply does not come by then."""
        seconds = self.timeout if wait is None else max(0.0, min(self.timeout, wait))
        job = Job(request_id, client, command, handler, params, undo_chunk, uses, agent)
        with self._queue_lock:
            self._queue.append(job)
        self._schedule(self._run_next)
        if job.done.wait(seconds):
            return job
        if self._running is None:
            # An idle Maya is about to take it: `--wait 0` gets here before the main thread wakes.
            job.begun.wait(START_GRACE_SECONDS)
        self.journal.event("timeout", id=request_id, command=command, seconds=seconds)
        self.late[client] = job
        late = Job(request_id, client, command, handler, params)
        late.error = self.timeout_error(job, late_hint, f" after {seconds:g} seconds")
        return late

    def timeout_error(self, job: Job, hint: str, after: str = "") -> dict[str, str]:
        """The error for a job that has not ended. A dialog that holds Maya is named, and only
        the user can get past it, so it replaces the hint."""
        message = self.unfinished(job, after)
        dialog = self._dialog()
        if dialog:
            message = f"{message} Maya waits for an answer to the dialog '{dialog}'."
            hint = DIALOG_HINT
        return {"type": TIMEOUT, "message": message, "hint": hint}

    def unfinished(self, job: Job, after: str = "") -> str:
        """Says that a job has not ended, and whose command holds the main thread when that is
        what it waits for."""
        running = self._running
        if job.started:
            return f"'{job.command}' is still running in Maya{after} (since {job.started})."
        waiting = f"'{job.command}' is still waiting for Maya's main thread{after}"
        if running is None:
            return f"{waiting}."
        whose = "your own command" if running.client == job.client else "the command"
        owner = "" if running.client == job.client else f" of client '{running.client}'"
        return (
            f"{waiting}, behind {whose} '{running.command}'{owner} "
            f"(running since {running.started})."
        )

    def late_job(self, client: str, wait: float) -> Job | None:
        """The caller's last command that outran its reply, ended or still running; None when
        there is none. It is kept until `forget_late`, so a caller killed while waiting can ask
        again."""
        job = self.late.get(client)
        if job is not None:
            job.done.wait(max(0.0, wait))
        return job

    def forget_late(self, client: str) -> None:
        job = self.late.get(client)
        if job is not None and job.done.is_set():
            self.late.pop(client, None)

    def _run_next(self) -> None:
        with self._run_lock:
            if self._running is not None:
                # Re-entered by a handler pumping Maya's idle queue; the outer call keeps draining.
                return
            while True:
                with self._queue_lock:
                    if not self._queue:
                        return
                    job = self._queue.popleft()
                self._run(job)

    def _run(self, job: Job) -> None:
        job.started = datetime.now().isoformat(timespec="milliseconds")
        self._running = job
        job.begun.set()
        started = time.perf_counter()
        details = ""
        window = lifecycle.launched_window()
        try:
            self.journal.start(
                job.request_id, job.client, job.command, job.params, job.uses, job.agent
            )
            if window is not None:
                window.before_command()
            self.clients.works_in_scene(job.client)
            with clients.acting(job.client, self.clients, job.agent):
                if job.undo_chunk:
                    with self._undo_chunk(clients.chunk_name(job.client, job.command)):
                        job.result = job.handler(job.params)
                else:
                    job.result = job.handler(job.params)
            job.ok = True
        except BridgeError as exc:
            job.error = error_payload(exc)
        except BaseException as exc:
            job.error = error_payload(exc)
            details = traceback.format_exc()
            print(f"bmaya: {job.command} failed\n{details}", file=sys.stderr)
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            try:
                if window is not None:
                    window.after_command()
                self.journal.end(job.request_id, elapsed, job.ok, job.error, details)
            finally:
                self._running = None
                job.done.set()
