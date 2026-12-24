import json
from datetime import date
from pathlib import Path

import pytest
from bmaya_bridge.journal import prune
from bmaya_bridge.usage import ms_bucket as bridge_bucket

from bmaya_cli import journal, stats
from bmaya_cli.cli import main
from bmaya_cli.journal import bucket_ms, command_stats, ms_bucket

from .conftest import record


def write_journal(logs: Path, name: str, records: list[dict]) -> None:
    """Compact, as the bridge writes it: `prune` looks for the bytes of a start record."""
    logs.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(item, separators=(",", ":")) for item in records]
    (logs / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def ran(
    day: str,
    command: str,
    ms: float,
    ok: bool = True,
    uses: list[str] | None = None,
    request_id: int = 1,
) -> list[dict]:
    stamp = f"{day}T12:00:00.000"
    start = record("start", t=stamp, id=request_id, client="a", command=command, params={})
    if uses:
        start["uses"] = uses
    error = None if ok else {"message": "boom"}
    return [start, record("end", t=stamp, id=request_id, ms=ms, ok=ok, error=error)]


class Today(date):
    @classmethod
    def today(cls) -> date:
        return date(2026, 12, 24)


@pytest.fixture(autouse=True)
def today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stats, "date", Today)


def report(capsys: pytest.CaptureFixture[str], *options: str) -> str:
    assert main(["logs", "--stats", *options]) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize("ms", [0, 0.4, 1, 1.5, 44, 999.9, 1024, 3_600_000])
def test_both_sides_put_a_time_in_the_same_bucket(ms: float) -> None:
    assert ms_bucket(ms) == bridge_bucket(ms)
    assert bucket_ms(ms_bucket(ms)) == pytest.approx(max(ms, 1), rel=0.1)


def test_stats_add_the_usage_file_to_the_kept_journals(tmp_path: Path) -> None:
    write_journal(tmp_path, "20261222-090000-1.log", ran("2026-12-22", "exec", 16, ok=False))
    write_journal(tmp_path, "20261223-090000-2.log", ran("2026-12-23", "exec", 64))
    write_journal(tmp_path, "20261224-090000-3.log", ran("2026-12-24", "exec", 64))
    before = command_stats(tmp_path)

    prune(tmp_path, keep=1)
    after = command_stats(tmp_path)

    assert after.sessions == 1
    assert after.commands() == before.commands()
    assert after.days == before.days
    assert after.commands()["exec"].runs == 3
    assert after.commands()["exec"].failed == 1
    assert after.commands()["exec"].median_ms() == 64
    assert after.clients == {"a": 1} and not after.errors


def test_stats_skip_a_journal_that_is_already_in_the_usage_file(tmp_path: Path) -> None:
    write_journal(tmp_path, "20261224-090000-1.log", ran("2026-12-24", "exec", 16))
    (tmp_path / "usage.json").write_text(
        '{"days":{"2026-12-24":{"exec":{"runs":1,"failed":0,"ms":{"16":1}}}},'
        '"folded":["20261224-090000-1.log"]}',
        encoding="utf-8",
    )
    assert command_stats(tmp_path).commands()["exec"].runs == 1


def test_logs_stats_prints_totals_and_days(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    logs = home / "logs"
    for number in range(1, 17):
        day = f"2026-12-{number:02d}"
        write_journal(logs, f"202612{number:02d}-090000-1.log", ran(day, "exec", 16))
    prune(logs, keep=2)

    out = report(capsys, "--days", "24")
    assert f"last 24 days: 16 commands, 0 failed, 16 Maya crashes, 2 journals kept in {logs}" in out
    days = out.split("by day:\n")[1].split("\n\n")[0].splitlines()[1:]
    assert len(days) == 7
    assert days[0].split() == ["2026-12-16", "1", "0", "exec", "1"]
    assert "clients in the kept journals: a 2" in out


def test_logs_stats_says_that_the_usage_file_is_unreadable(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = home / "logs"
    write_journal(logs, "20261224-090000-1.log", ran("2026-12-24", "exec", 16))
    (logs / "usage.json").write_text("{", encoding="utf-8")
    assert main(["logs", "--stats"]) == 0
    out = capsys.readouterr().out
    assert "could not be read" in out
    assert "1 command, 0 failed" in out


def test_days_leave_out_older_counts(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    logs = home / "logs"
    write_journal(logs, "20261201-090000-1.log", ran("2026-12-10", "shot", 16, ok=False))
    write_journal(logs, "20261202-090000-2.log", ran("2026-12-11", "exec", 16))
    write_journal(logs, "20261203-090000-3.log", ran("2026-12-24", "scene", 16))
    prune(logs, keep=2)
    (logs / "refused.log").write_text(
        '{"t":"2026-12-10T12:00:00","command":"views","kind":"usage","message":"old"}\n',
        encoding="utf-8",
    )

    out = report(capsys)
    assert "last 14 days: 2 commands, 0 failed" in out
    assert "shot" not in out and "refusal" not in out
    out = report(capsys, "--days", "15")
    assert "last 15 days: 3 commands, 1 failed" in out
    assert "1 refusal before a Maya" in out
    assert "last 1 day: 1 command," in report(capsys, "--days", "1")


def test_folding_a_journal_changes_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(journal, "pid_alive", lambda pid: False)
    tags = ["shot", "shot --camera"]
    records = [
        record("bridge_start", t="2026-12-23T10:00:00"),
        *ran("2026-12-23", "shot", 16, ok=False, uses=tags, request_id=1),
        *ran("2026-12-23", "shot", 16, ok=False, uses=tags, request_id=2),
        *ran("2026-12-23", "shot", 16, ok=False, uses=["shot"], request_id=3),
        *ran("2026-12-23", "shot", 16, uses=["shot"], request_id=4),
        *ran("2026-12-23", "shot", 16, ok=False, uses=["shot"], request_id=5),
        record("bridge_stop", t="2026-12-23T11:00:00"),
        record("bridge_start", t="2026-12-24T10:00:00"),
    ]
    write_journal(tmp_path, "20261223-090000-1.log", records)
    before = command_stats(tmp_path)

    prune(tmp_path, keep=0)
    after = command_stats(tmp_path)

    assert after.sessions == 0
    assert after.days == before.days
    assert before.days["2026-12-23"].again == 2
    assert before.days["2026-12-23"].uses == {"shot": 5, "shot --camera": 2}
    assert before.days["2026-12-24"].crashes == 1


def test_a_crash_of_a_maya_that_ran_nothing_stays_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(journal, "pid_alive", lambda pid: False)
    write_journal(tmp_path, "20261223-090000-1.log", [record("bridge_start", t="2026-12-23T10:00")])
    before = command_stats(tmp_path)
    prune(tmp_path, keep=0, now=4_000_000_000)
    assert not list(tmp_path.glob("*.log"))
    assert command_stats(tmp_path).days == before.days
    assert before.days["2026-12-23"].crashes == 1


def test_the_report_starts_with_what_is_worth_fixing(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records = [record("bridge_start", t="2026-12-24T09:00:00")]
    for number in range(5):
        ok = number > 2
        uses = ["shot", "shot --camera", "exec: uv", "exec: build mesh"]
        records += ran("2026-12-24", "shot", 60_000, ok=ok, uses=uses, request_id=number)
    records.append(record("bridge_stop", t="2026-12-24T11:00:00"))
    write_journal(home / "logs", "20261224-090000-1.log", records)

    out = report(capsys)
    worth = out.split("worth a look:\n")[1].split("\n\n")[0]
    assert "shot fails often: 3 of 5 (60%): boom" in worth
    assert "2 failures were repeated right after the same failure" in worth
    assert "exec did uv work in 5 scripts: see bmaya uv" in worth
    assert "build mesh" not in worth
    assert "slowest: shot up to 55 s" in worth
    assert "exec by kind: uv 5, build mesh 5" in out
    unused = next(line for line in worth.splitlines() if "never used:" in line)
    names = unused.split("never used: ")[1].split(" (")[0].split(", ")
    assert "views" in names and "shot" not in names
    uncounted = {"guide", "status", "sessions", "use", "start", "wait", "batch", "inspect"}
    assert not uncounted & set(names)
    assert not {"logs", "doctor", "install", "uninstall", "demo"} & set(names)
    options = next(line for line in worth.splitlines() if "options never used:" in line)
    assert "shot --output" in options and "--camera" not in options


def test_commands_without_uses_are_not_called_unused(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = home / "logs"
    write_journal(logs, "20261224-090000-1.log", ran("2026-12-24", "shot", 16))
    out = report(capsys)
    assert "never used" not in out and "worth a look" not in out and "uses are" not in out

    write_journal(logs, "20261201-090000-2.log", ran("2026-12-01", "shot", 16, uses=["shot"]))
    out = report(capsys)
    assert "uses are counted since 2026-12-01" in out and "never used" not in out


def test_a_few_calls_with_uses_among_many_without_say_nothing_about_unused(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = [item for number in range(3) for item in ran("2026-12-24", "shot", 16, request_id=number)]
    tagged = [
        item
        for number in range(3)
        for item in ran("2026-12-24", "views", 16, uses=["views"], request_id=number)
    ]
    write_journal(home / "logs", "20261224-090000-1.log", old)
    write_journal(home / "logs", "20261224-100000-2.log", tagged[:4])
    out = report(capsys)
    assert "too few yet" in out and "never used" not in out

    write_journal(home / "logs", "20261224-100000-2.log", tagged)
    out = report(capsys)
    assert "never used" in out and "too few yet" not in out
