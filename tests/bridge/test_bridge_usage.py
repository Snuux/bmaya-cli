from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from bmaya_bridge import usage
from bmaya_bridge.journal import Journal, prune

SECRET = "secret-hero"


def write(logs: Path, stem: str, records: list[dict[str, Any]]) -> Path:
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / f"{stem}.log"
    lines = [json.dumps(item, separators=(",", ":")) for item in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def ran(
    day: str, request_id: int, command: str, ms: float = 10, ok: bool = True
) -> list[dict[str, Any]]:
    start = {
        "t": f"{day}T12:00:00.000",
        "event": "start",
        "id": request_id,
        "client": SECRET,
        "command": command,
        "params": {"code": SECRET, "path": f"C:/{SECRET}.ma"},
    }
    error = None if ok else {"type": f"{SECRET}Error", "message": f"no node {SECRET}"}
    end = {
        "t": f"{day}T12:00:01.000",
        "event": "end",
        "id": request_id,
        "ms": ms,
        "ok": ok,
        "error": error,
        "traceback": SECRET,
    }
    return [start, end]


def day(commands: dict[str, Any], crashes: int = 0) -> dict[str, Any]:
    return {"commands": commands, "uses": {}, "again": 0, "crashes": crashes}


def read_usage(logs: Path) -> dict[str, Any]:
    return json.loads((logs / "usage.json").read_text(encoding="utf-8"))


def test_counts_survive_pruning_and_go_to_the_day_of_each_command(tmp_path: Path) -> None:
    unfinished = ran("2026-12-24", 3, "exec")[:1]
    old = write(
        tmp_path,
        "20261223-235900-1",
        [
            {"t": "2026-12-23T23:59:00.000", "event": "bridge_start", "scene": SECRET},
            *ran("2026-12-23", 1, "exec", ms=1000),
            *ran("2026-12-24", 2, "exec", ms=0.2, ok=False),
            *unfinished,
        ],
    )
    crash = tmp_path / "20261223-235900-1.crash.log"
    crash.write_text("", encoding="utf-8")

    prune(tmp_path, keep=0)

    assert not old.exists() and not crash.exists()
    assert read_usage(tmp_path) == {
        "days": {
            "2026-12-23": day({"exec": {"runs": 1, "failed": 0, "ms": {"40": 1}}}),
            "2026-12-24": day({"exec": {"runs": 2, "failed": 1, "ms": {"0": 1}}}, crashes=1),
        },
        "folded": [],
    }


def test_a_journal_that_cannot_be_deleted_is_counted_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "shot"))
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path == held:
            raise PermissionError("in use")
        unlink(path, missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)
    prune(tmp_path, keep=0)
    prune(tmp_path, keep=0)
    assert held.exists()
    assert read_usage(tmp_path)["days"]["2026-12-23"]["commands"]["shot"]["runs"] == 1
    assert read_usage(tmp_path)["folded"] == [held.name]

    monkeypatch.undo()
    prune(tmp_path, keep=0)
    assert not held.exists()
    assert read_usage(tmp_path)["days"]["2026-12-23"]["commands"]["shot"]["runs"] == 1
    assert read_usage(tmp_path)["folded"] == []


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows guards an open file")
def test_a_journal_a_maya_still_writes_is_not_counted_yet(tmp_path: Path) -> None:
    path = write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "shot"))
    with path.open("a", encoding="utf-8") as live:
        prune(tmp_path, keep=0)
        assert read_usage(tmp_path) == {"days": {}, "folded": []}
        for record in ran("2026-12-24", 2, "shot"):
            live.write(json.dumps(record, separators=(",", ":")) + "\n")

    prune(tmp_path, keep=0)
    assert not path.exists()
    days = read_usage(tmp_path)["days"]
    assert [days[day]["commands"]["shot"]["runs"] for day in ("2026-12-23", "2026-12-24")] == [1, 1]


def test_nothing_the_caller_sent_reaches_the_usage_file(tmp_path: Path) -> None:
    write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "exec", ok=False))
    prune(tmp_path, keep=0)
    text = (tmp_path / "usage.json").read_text(encoding="utf-8")
    assert "exec" in text
    assert SECRET not in text


def test_a_usage_file_that_cannot_be_written_keeps_the_journals(tmp_path: Path) -> None:
    old = write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "exec"))
    (tmp_path / "usage.json").mkdir()
    for _ in range(2):
        Journal(tmp_path, keep=0, crash_log=False).close()
    assert old.exists()


def test_a_failed_replace_keeps_the_journals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "exec"))

    def refuse(source: Path, target: Path) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(usage.os, "replace", refuse)
    Journal(tmp_path, keep=0, crash_log=False).close()
    assert old.exists()
    assert not (tmp_path / "usage.json").exists()


def test_a_held_lock_keeps_the_journals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "exec"))
    monkeypatch.setattr(usage, "LOCK_SECONDS", 0.05)
    with usage._locked(tmp_path / usage.LOCK_FILE):
        Journal(tmp_path, keep=0, crash_log=False).close()
    assert old.exists()


@pytest.mark.parametrize(
    "damaged",
    [
        "{",
        "[]",
        '{"days":[],"folded":[]}',
        '{"days":{},"folded":"x"}',
        '{"days":{"d":{"c":1}},"folded":[]}',
        '{"days":{"d":{"commands":{},"uses":1,"again":0,"crashes":0}},"folded":[]}',
    ],
)
def test_a_damaged_usage_file_is_put_aside(tmp_path: Path, damaged: str) -> None:
    old = write(tmp_path, "20261223-090000-1", ran("2026-12-23", 1, "exec"))
    (tmp_path / "usage.json").write_text(damaged, encoding="utf-8")
    Journal(tmp_path, keep=0, crash_log=False).close()
    assert not old.exists()
    assert (tmp_path / "usage.damaged.json").read_text(encoding="utf-8") == damaged
    assert read_usage(tmp_path)["days"]["2026-12-23"]["commands"]["exec"]["runs"] == 1


def test_only_the_newest_365_days_are_kept(tmp_path: Path) -> None:
    days = [f"{year}-{number:03d}" for year in (2025, 2026) for number in range(200)]
    dated = [f"{day[:4]}-{int(day[5:]) // 28 + 1:02d}-{int(day[5:]) % 28 + 1:02d}" for day in days]
    records = [item for index, day in enumerate(dated) for item in ran(day, index, "scene")]
    write(tmp_path, "20261223-090000-1", records)
    prune(tmp_path, keep=0)
    assert sorted(read_usage(tmp_path)["days"]) == sorted(dated)[-365:]
