import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

from bmaya_cli.processes import pid_alive

SESSION_LOG = re.compile(r"^(\d{8}-\d{6})-(\d+)\.log$")
KILLED = "killed"
ENDINGS = ("bridge_stop", KILLED)
SCENE_EVENTS = ("bridge_start", "scene_opened", "scene_new", "scene_saved")
PARAMS_WIDTH = 100
CODE_LINES = 5


@dataclass(frozen=True)
class SessionLog:
    path: Path
    pid: int
    stamp: str

    @property
    def crash_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.crash.log")


@dataclass(frozen=True)
class Crash:
    log: SessionLog
    pending: dict[str, Any] | None
    last_time: str
    crash_tail: list[str]


def session_logs(directory: Path) -> list[SessionLog]:
    if not directory.is_dir():
        return []
    logs = []
    for path in directory.iterdir():
        match = SESSION_LOG.match(path.name)
        if match:
            logs.append(SessionLog(path, int(match.group(2)), match.group(1)))
    return sorted(logs, key=lambda log: (log.stamp, log.pid))


def find_session_log(directory: Path, pid: int) -> SessionLog | None:
    matching = [log for log in session_logs(directory) if log.pid == pid]
    return matching[-1] if matching else None


class CommandStats(NamedTuple):
    sessions: int
    runs: Counter[str]
    failed: Counter[str]
    times: dict[str, list[float]]
    clients: Counter[str]
    errors: Counter[tuple[str, str]]


def command_stats(directory: Path) -> CommandStats:
    """Every journaled command: how often each ran and failed, how long it took, who sent it,
    and the errors that came back most."""
    runs: Counter[str] = Counter()
    failed: Counter[str] = Counter()
    times: dict[str, list[float]] = {}
    clients: Counter[str] = Counter()
    errors: Counter[tuple[str, str]] = Counter()
    logs = session_logs(directory)
    for log in logs:
        started: dict[Any, dict[str, Any]] = {}
        for record in read_records(log.path):
            if record.get("event") == "start":
                started[record.get("id")] = record
                runs[str(record.get("command"))] += 1
                clients[str(record.get("client") or "")] += 1
            elif record.get("event") == "end" and record.get("id") in started:
                command = str(started.pop(record.get("id")).get("command"))
                times.setdefault(command, []).append(float(record.get("ms") or 0))
                if not record.get("ok"):
                    failed[command] += 1
                    error = record.get("error") or {}
                    message = (
                        str(error.get("message", "")) if isinstance(error, dict) else str(error)
                    )
                    errors[(command, message.splitlines()[0][:100] if message else "")] += 1
    return CommandStats(len(logs), runs, failed, times, clients, errors)


def read_records(path: Path) -> list[dict[str, Any]]:
    records = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def pending_command(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    pending = None
    for record in records:
        if record.get("event") == "start":
            pending = record
        elif record.get("event") == "end":
            pending = None
    return pending


def ending(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The record that says the session was ended on purpose; None while it runs and after a
    crash. A bridge can be stopped and started again in one Maya, so the last one counts."""
    last = None
    for record in records:
        if record.get("event") == "bridge_start":
            last = None
        elif record.get("event") in ENDINGS:
            last = record
    return last


def last_scene(records: list[dict[str, Any]]) -> str | None:
    """The scene file open at the end of the journal: "" for one never saved, None when the
    journal does not say."""
    scenes = [record.get("scene") for record in records if record.get("event") in SCENE_EVENTS]
    return scenes[-1] if scenes else None


def append_record(path: Path, event: str, **fields: object) -> None:
    """Only for the journal of a Maya that is gone: a live one writes its own."""
    stamp = datetime.now().isoformat(timespec="milliseconds")
    line = json.dumps({"t": stamp, "event": event, **fields}, ensure_ascii=False)
    # The process may have died in the middle of a line.
    cut = not path.read_bytes().endswith(b"\n")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"\n{line}\n" if cut else f"{line}\n")


def find_crashes(directory: Path) -> list[Crash]:
    crashes = []
    for log in session_logs(directory):
        records = read_records(log.path)
        if not records or ending(records) or pid_alive(log.pid):
            continue
        crashes.append(
            Crash(
                log=log,
                pending=pending_command(records),
                last_time=str(records[-1].get("t", "")),
                crash_tail=tail_lines(log.crash_path, 15),
            )
        )
    return crashes


def tail_lines(path: Path, count: int) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    lines = [line for line in lines if line.strip()]
    return lines[-count:]


def clock(record: dict[str, Any]) -> str:
    stamp = str(record.get("t", ""))
    return stamp.split("T", 1)[-1]


def shorten(text: str, width: int = PARAMS_WIDTH) -> str:
    text = " ".join(text.split())
    if len(text) <= width:
        return text
    return text[: width - 3] + "..."


def format_record(record: dict[str, Any]) -> str:
    event = record.get("event", "?")
    head = f"{clock(record)} {event}"
    if event == "start":
        params = json.dumps(record.get("params") or {}, ensure_ascii=False)
        return (
            f"{head} #{record.get('id')} {record.get('command')} "
            f"by {record.get('client') or '?'} {shorten(params)}"
        )
    if event == "end":
        outcome = "ok" if record.get("ok") else "failed"
        line = f"{head} #{record.get('id')} {outcome} in {record.get('ms')} ms"
        error = record.get("error") or {}
        if error:
            line += f": {error.get('type')}: {shorten(str(error.get('message', '')))}"
        details = str(record.get("traceback") or "").rstrip()
        if details:
            line += "".join(f"\n    {text}" for text in details.splitlines())
        return line
    extras = {key: value for key, value in record.items() if key not in ("t", "event")}
    details = " ".join(f"{key}={value}" for key, value in extras.items())
    return f"{head} {details}".rstrip()


def describe_pending(record: dict[str, Any]) -> list[str]:
    lines = [f"{record.get('command')} (request {record.get('id')}) started {record.get('t')}"]
    code = (record.get("params") or {}).get("code")
    if record.get("command") == "execute_maya_code" and isinstance(code, str):
        code_lines = code.strip("\n").splitlines()
        lines.extend(f"    {line}" for line in code_lines[:CODE_LINES])
        if len(code_lines) > CODE_LINES:
            lines.append(f"    ... {len(code_lines) - CODE_LINES} more lines")
    return lines
