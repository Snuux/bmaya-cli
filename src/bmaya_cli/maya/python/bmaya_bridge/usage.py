"""logs/usage.json: command counts per day from the journals that were deleted.

No caller data goes in: command names, the tags of `uses`, counts and times only.
`bmaya logs --stats` reads it with its own code in `bmaya_cli.journal`.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

USAGE_FILE = "usage.json"
DAMAGED_FILE = "usage.damaged.json"
LOCK_FILE = "usage.lock"
KEPT_DAYS = 365
LOCK_SECONDS = 1.0
LOCK_POLL = 0.01
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
ENDINGS = ("bridge_stop", "killed")


def ms_bucket(ms: float) -> int:
    return round(4 * math.log2(max(ms, 1)))


def retire(journals: list[Path]) -> None:
    """Adds the journals of one folder to its usage file, then deletes them. A journal that
    cannot be counted stays for the next time, and nothing is raised: Maya is starting."""
    if not journals:
        return
    directory = journals[0].parent
    with contextlib.suppress(OSError), _locked(directory / LOCK_FILE):
        usage = _load(directory)
        folded = usage["folded"]
        counted = []
        for path in journals:
            if path.name not in folded:
                try:
                    # Windows refuses this while a Maya still writes the journal: it stays live.
                    os.rename(path, path)
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                _add(usage["days"], text)
                folded.append(path.name)
            counted.append(path)

        for day in sorted(usage["days"])[:-KEPT_DAYS]:
            del usage["days"][day]
        _save(directory, usage)

        for path in counted:
            for each in (path, path.with_name(f"{path.stem}.crash.log")):
                with contextlib.suppress(OSError):
                    each.unlink()

        usage["folded"] = [name for name in folded if (directory / name).exists()]
        _save(directory, usage)


def _add(days: dict[str, Any], journal: str) -> None:
    """The counts are the same as `bmaya_cli.journal` takes from a journal that is kept."""
    started: dict[str, tuple[dict[str, Any], str, str]] = {}
    failed: dict[str, tuple[str, bool]] = {}
    ended = False
    last_day = ""
    for line in journal.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue

        key = repr(record.get("id"))
        event = record.get("event")
        last_day = str(record.get("t", ""))[:10]
        if event == "bridge_start":
            ended = False
        elif event in ENDINGS:
            ended = True
        elif event == "start" and DAY.fullmatch(last_day):
            command = str(record.get("command"))
            day = _day(days, last_day)
            empty = {"runs": 0, "failed": 0, "ms": {}}
            count = day["commands"].setdefault(command, empty)
            count["runs"] += 1
            for tag in record.get("uses") or []:
                day["uses"][tag] = day["uses"].get(tag, 0) + 1
            started[key] = (day, str(record.get("client") or ""), command)
        elif event == "end" and key in started:
            day, client, command = started.pop(key)
            count = day["commands"][command]
            bucket = str(ms_bucket(float(record.get("ms") or 0)))
            count["ms"][bucket] = count["ms"].get(bucket, 0) + 1
            ok = bool(record.get("ok"))
            if not ok:
                count["failed"] += 1
                if failed.get(client) == (command, True):
                    day["again"] += 1
            failed[client] = (command, not ok)

    if not ended and DAY.fullmatch(last_day):
        _day(days, last_day)["crashes"] += 1


def _day(days: dict[str, Any], day: str) -> dict[str, Any]:
    return days.setdefault(day, {"commands": {}, "uses": {}, "again": 0, "crashes": 0})


def _load(directory: Path) -> dict[str, Any]:
    target = directory / USAGE_FILE
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        return {"days": {}, "folded": []}
    try:
        return _checked(json.loads(raw))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        os.replace(target, directory / DAMAGED_FILE)
        return {"days": {}, "folded": []}


def _checked(data: dict[str, Any]) -> dict[str, Any]:
    days = {
        day: {
            "commands": {
                command: {
                    "runs": int(count["runs"]),
                    "failed": int(count["failed"]),
                    "ms": {str(int(key)): int(times) for key, times in count["ms"].items()},
                }
                for command, count in counts["commands"].items()
            },
            "uses": {str(tag): int(times) for tag, times in counts["uses"].items()},
            "again": int(counts["again"]),
            "crashes": int(counts["crashes"]),
        }
        for day, counts in data["days"].items()
    }
    if not isinstance(data["folded"], list):
        raise TypeError("folded is not a list")
    return {"days": days, "folded": [str(name) for name in data["folded"]]}


def _save(directory: Path, usage: dict[str, Any]) -> None:
    written = directory / "usage.tmp"
    written.write_text(json.dumps(usage, separators=(",", ":")), encoding="utf-8")
    os.replace(written, directory / USAGE_FILE)


@contextlib.contextmanager
def _locked(lock: Path) -> Iterator[None]:
    """One Maya at a time; the system drops the lock of a process that dies."""
    with open(lock, "a+b") as handle:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                _lock(handle.fileno(), True)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(LOCK_POLL)
        try:
            yield
        finally:
            _lock(handle.fileno(), False)


def _lock(descriptor: int, take: bool) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB if take else fcntl.LOCK_UN)
