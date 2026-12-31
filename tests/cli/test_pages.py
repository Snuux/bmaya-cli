import json
from pathlib import Path
from typing import Any

import pytest

from bmaya_cli import pages
from bmaya_cli.cli import TOPICS, build_parser, main
from bmaya_cli.execkinds import KINDS

WORKED = "2099-01-01T10:00:00.000"


@pytest.fixture(autouse=True)
def caller(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BMAYA_CLIENT", "tester")


def noted(home: Path) -> list[dict[str, Any]]:
    log = home / "logs" / "pages.log"
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def helped(*argv: str) -> None:
    with pytest.raises(SystemExit):
        main(list(argv))


def journal(home: Path, *calls: tuple[str, list[str]], at: str = WORKED) -> None:
    lines = [
        {"t": at, "event": "start", "id": n, "client": client, "command": "x", "uses": uses}
        for n, (client, uses) in enumerate(calls)
    ]
    text = "".join(json.dumps(line) + "\n" for line in lines)
    (home / "logs").mkdir(exist_ok=True)
    (home / "logs" / "20990101-100000-111.log").write_text(text, encoding="utf-8")


def test_opened_pages_are_noted_by_client(home: Path) -> None:
    main(["guide"])
    main(["--client", "claude-1", "guide", "model"])
    helped("views", "--help")
    helped("skin", "-h", "--client", "claude-2")
    helped("--help")
    assert [(record["client"], record["page"]) for record in noted(home)] == [
        ("tester", "guide"),
        ("claude-1", "guide model"),
        ("tester", "views --help"),
        ("claude-2", "skin --help"),
        ("tester", "--help"),
    ]


def test_nothing_else_the_caller_typed_is_noted(home: Path) -> None:
    helped("views", "secret_hero", "-o", "C:/secret/a.png", "--help")
    helped("guide", "secret_topic")
    helped("exec", "print('secret')", "--help")
    assert [set(record) for record in noted(home)] == [{"t", "client", "page"}] * 2
    assert "secret" not in (home / "logs" / "pages.log").read_text(encoding="utf-8")


def test_a_log_that_cannot_be_written_changes_nothing(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "logs").write_text("in the way", encoding="utf-8")
    assert main(["guide", "uv"]) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("# ") and captured.err == ""


def test_stats_say_who_worked_without_the_page(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["--client", "a", "guide", "model"])
    main(["--client", "b", "guide", "all"])
    helped("skin", "--help", "--client", "c")
    journal(
        home,
        ("a", ["audit"]),
        ("b", ["exec", "exec: mesh edits"]),
        ("c", ["skin", "skin --bind"]),
        ("d", ["views", "views --style"]),
        ("d", ["exec", "exec: skin"]),
    )
    capsys.readouterr()
    assert main(["logs", "--stats", "--days", "9999"]) == 0
    out = capsys.readouterr().out
    assert "  guide model 1, guide all 1\n  skin --help 1\n" in out
    assert "  guide model      2 of 3\n" in out
    assert "  guide skin       0 of 2\n" in out


def test_work_from_before_the_count_is_left_out(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal(home, ("a", ["audit"]), at="2020-01-01T10:00:00.000")
    main(["--client", "a", "guide"])
    capsys.readouterr()
    main(["logs", "--stats", "--days", "9999"])
    assert "worked in an area" not in capsys.readouterr().out


def test_every_command_and_kind_of_script_has_its_page() -> None:
    tool = {"guide", "install", "uninstall", "doctor", "logs"}
    for command in build_parser().commands:  # type: ignore[attr-defined]
        assert (pages.topic_of(command) in TOPICS) != (command in tool), command
    assert set(pages.EXEC_TOPICS) <= set(KINDS)
    assert set(pages.EXEC_TOPICS.values()) <= set(TOPICS)
