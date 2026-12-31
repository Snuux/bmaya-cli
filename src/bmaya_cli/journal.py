import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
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
USAGE_FILE = "usage.json"
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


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


@dataclass
class Tally:
    runs: int = 0
    failed: int = 0
    ms: Counter[int] = field(default_factory=Counter)

    def add(self, other: "Tally") -> None:
        self.runs += other.runs
        self.failed += other.failed
        self.ms.update(other.ms)

    def longest_ms(self) -> float:
        return bucket_ms(max(self.ms)) if self.ms else 0.0

    def median_ms(self) -> float:
        middle = self.ms.total() // 2
        passed = 0
        for bucket in sorted(self.ms):
            passed += self.ms[bucket]
            if passed > middle:
                return bucket_ms(bucket)
        return 0.0


@dataclass
class Day:
    commands: dict[str, Tally] = field(default_factory=dict)
    uses: Counter[str] = field(default_factory=Counter)
    again: int = 0
    crashes: int = 0


class CommandStats(NamedTuple):
    sessions: int
    days: dict[str, Day]
    clients: Counter[str]
    errors: Counter[tuple[str, str]]
    unreadable_usage: bool
    # The first day of all that has the tags of `uses`, "" when none has.
    uses_since: str
    # Kept journals only: client, tag of `uses`, when that client last left it.
    work: dict[str, dict[str, str]]

    def commands(self) -> dict[str, Tally]:
        totals: dict[str, Tally] = {}
        for day in self.days.values():
            for command, tally in day.commands.items():
                totals.setdefault(command, Tally()).add(tally)
        return totals

    def uses(self) -> Counter[str]:
        return sum((day.uses for day in self.days.values()), Counter())


def ms_bucket(ms: float) -> int:
    """The same as in `bmaya_bridge.usage`, which writes the usage file."""
    return round(4 * math.log2(max(ms, 1)))


def bucket_ms(bucket: int) -> float:
    return 2 ** (bucket / 4)


def command_stats(directory: Path, since: str = "") -> CommandStats:
    """What the usage file and the kept journals hold of the days from `since` on: every
    command with its failures and times, uses, repeated failures and crashes per day; who sent
    the commands and the errors, from the kept journals only."""
    # Before the journals: one that is folded meanwhile is then missed once, not counted twice.
    days, folded, unreadable = _read_usage(directory / USAGE_FILE)
    clients: Counter[str] = Counter()
    errors: Counter[tuple[str, str]] = Counter()
    work: dict[str, dict[str, str]] = {}
    logs = session_logs(directory)
    for log in logs:
        if log.path.name not in folded:
            _count_journal(read_records(log.path), since, days, clients, errors, work)
    for crash in find_crashes(directory):
        day = crash.last_time[:10]
        if crash.log.path.name not in folded and DAY.fullmatch(day):
            days.setdefault(day, Day()).crashes += 1
    uses_since = min((day for day, counts in days.items() if counts.uses), default="")
    days = {day: counts for day, counts in days.items() if day >= since}
    return CommandStats(len(logs), days, clients, errors, unreadable, uses_since, work)


def _count_journal(
    records: list[dict[str, Any]],
    since: str,
    days: dict[str, Day],
    clients: Counter[str],
    errors: Counter[tuple[str, str]],
    work: dict[str, dict[str, str]],
) -> None:
    """Adds one journal. The counts per day are the same as `bmaya_bridge.usage` takes from a
    journal before it deletes it."""
    started: dict[str, tuple[str, str, str]] = {}
    failed: dict[str, tuple[str, bool]] = {}
    for record in records:
        key = repr(record.get("id"))
        day = str(record.get("t", ""))[:10]
        if record.get("event") == "start" and DAY.fullmatch(day):
            command = str(record.get("command"))
            client = str(record.get("client") or "")
            counts = days.setdefault(day, Day())
            counts.commands.setdefault(command, Tally()).runs += 1
            counts.uses.update(record.get("uses") or [])
            started[key] = (day, client, command)
            if day >= since:
                clients[client] += 1
                last = dict.fromkeys(record.get("uses") or [], str(record["t"]))
                work.setdefault(client, {}).update(last)
        elif record.get("event") == "end" and key in started:
            day, client, command = started.pop(key)
            tally = days[day].commands[command]
            tally.ms[ms_bucket(float(record.get("ms") or 0))] += 1
            ok = bool(record.get("ok"))
            if not ok:
                tally.failed += 1
                if failed.get(client) == (command, True):
                    days[day].again += 1
                if day >= since:
                    errors[(command, _first_line(record.get("error")))] += 1
            failed[client] = (command, not ok)


def _first_line(error: object) -> str:
    message = str(error.get("message", "")) if isinstance(error, dict) else str(error or "")
    return message.splitlines()[0][:100] if message else ""


def _read_usage(path: Path) -> tuple[dict[str, Day], set[str], bool]:
    """Days, the journals already in them, and whether the file is there but unreadable."""
    try:
        data = json.loads(path.read_bytes())
        days = {
            day: Day(
                {
                    command: Tally(
                        int(count["runs"]),
                        int(count["failed"]),
                        Counter({int(key): int(times) for key, times in count["ms"].items()}),
                    )
                    for command, count in counts["commands"].items()
                },
                Counter({str(tag): int(times) for tag, times in counts["uses"].items()}),
                int(counts["again"]),
                int(counts["crashes"]),
            )
            for day, counts in data["days"].items()
        }
        return days, set(data["folded"]), False
    except FileNotFoundError:
        return {}, set(), False
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return {}, set(), True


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
