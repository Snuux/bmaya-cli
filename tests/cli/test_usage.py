import json
from pathlib import Path

import pytest
from bmaya_bridge.journal import prune
from bmaya_bridge.usage import ms_bucket as bridge_bucket

from bmaya_cli.cli import main
from bmaya_cli.journal import bucket_ms, command_stats, ms_bucket

from .conftest import record


def write_journal(logs: Path, name: str, records: list[dict]) -> None:
    """Compact, as the bridge writes it: `prune` looks for the bytes of a start record."""
    logs.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(item, separators=(",", ":")) for item in records]
    (logs / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def ran(day: str, command: str, ms: float, ok: bool = True) -> list[dict]:
    stamp = f"{day}T12:00:00.000"
    return [
        record("start", t=stamp, id=1, client="a", command=command, params={}),
        record("end", t=stamp, id=1, ms=ms, ok=ok, error=None if ok else {"message": "boom"}),
    ]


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

    assert main(["logs", "--stats"]) == 0
    out = capsys.readouterr().out
    assert f"16 commands since 2026-12-01, 2 journals kept in {logs}" in out
    days = out.split("by day:\n")[1].split("\n\n")[0].splitlines()[1:]
    assert len(days) == 14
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
    assert "1 commands since 2026-12-24" in out
