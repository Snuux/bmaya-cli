from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from bmaya_bridge.journal import prune

from bmaya_cli import logfile, refusals
from bmaya_cli.cli import main
from bmaya_cli.journal import find_crashes, session_logs

SECRET = "hero_secret"
SOURCE = Path(refusals.__file__).parent


@pytest.fixture(autouse=True)
def quiet_environment(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BMAYA_AUTOSTART", "off")
    monkeypatch.setenv("BMAYA_CLIENT", "tester")


def records(home: Path) -> list[dict[str, object]]:
    log = home / "logs" / "refused.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def refused(home: Path, *argv: str) -> dict[str, object]:
    before = len(records(home))
    try:
        code = main(list(argv))
    except SystemExit as exc:
        code = exc.code
    assert code != 0
    written = records(home)[before:]
    assert len(written) == 1, written
    return written[0]


@pytest.mark.parametrize(
    ("argv", "command", "kind", "message"),
    [
        (["ps"], "ps", "usage", "unknown command"),
        (["shot", "--fitt", SECRET], "shot", "usage", "unrecognized option --fitt"),
        (["shot", f"--fitt={SECRET}"], "shot", "usage", "unrecognized option --fitt"),
        (["scene", f"cmds.ls('{SECRET}')"], "scene", "usage", "unrecognized argument"),
        (["shot", "--light", SECRET], "shot", "usage", "argument --light: invalid choice"),
        (["shot", "--size", SECRET], "shot", "usage", "argument --size: invalid value"),
        (
            ["shot", "--frames", "1", "--clip", SECRET],
            "shot",
            "usage",
            "argument --clip: not allowed with argument --frames",
        ),
        (["undo", SECRET], "undo", "usage", "argument steps: invalid value"),
        (["object"], "object", "usage", "the following arguments are required: name"),
        (
            ["exec", "-c", f"print('{SECRET}')", "-f", f"C:/{SECRET}/a.py"],
            "exec",
            "usage",
            "Pass the code or -f FILE, not both.",
        ),
        (["exec", "-f", f"C:/{SECRET}/a.py"], "exec", "error", "cannot read the -f file"),
        (["shot", "--camera", f"at={SECRET}"], "shot", "usage", "bad --camera word"),
        (
            ["shot", "--camera", f"C:/{SECRET}.png"],
            "shot",
            "usage",
            "cannot read the --camera picture",
        ),
        (["inspect", f"C:/{SECRET}.fbx"], "inspect", "file", "the model file could not be read"),
        (["scene"], "scene", "session", "no Maya is running"),
        (["--session", "99999", "scene"], "scene", "session", "no Maya is running"),
    ],
)
def test_a_refusal_is_one_record_without_what_was_typed(
    home: Path, argv: list[str], command: str, kind: str, message: str
) -> None:
    record = refused(home, *argv)
    assert (record["command"], record["kind"], record["message"]) == (command, kind, message)
    assert record["client"] == "tester"
    assert SECRET not in (home / "logs" / "refused.log").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "argv",
    [
        [f"C:/{SECRET}/a.ma"],
        [f"cmds.ls('{SECRET}')"],
        ["--sesion", SECRET, "scene"],
    ],
)
def test_a_word_that_is_not_a_plain_guess_is_left_out(home: Path, argv: list[str]) -> None:
    record = refused(home, *argv)
    assert "command" not in record
    assert SECRET not in json.dumps(record)


def test_a_guessed_word_is_cut(home: Path) -> None:
    assert refused(home, "x" * 90)["command"] == "x" * 40


def test_the_client_given_on_the_line_is_the_one_recorded(home: Path) -> None:
    assert refused(home, "--client", "worker", "ps")["client"] == "worker"


def test_a_bad_batch_line_is_one_record(home: Path, tmp_path: Path) -> None:
    steps = tmp_path / "steps.txt"
    steps.write_text(f"shot --fitt {SECRET}\n", encoding="utf-8")
    record = refused(home, "batch", "-f", str(steps))
    assert (record["command"], record["message"]) == ("shot", "unrecognized option --fitt")
    steps.write_text(f"guide {SECRET}\n", encoding="utf-8")
    assert refused(home, "batch", "-f", str(steps))["message"] == "argument TOPIC: invalid choice"
    steps.write_text("doctor\n", encoding="utf-8")
    assert refused(home, "batch", "-f", str(steps))["message"] == "a batch line prints plain text"
    steps.write_text(f'exec "{SECRET}\n', encoding="utf-8")
    assert refused(home, "batch", "-f", str(steps))["message"] == "a batch line does not parse"


def test_success_and_help_write_nothing(home: Path) -> None:
    assert main(["sessions"]) == 0
    with pytest.raises(SystemExit):
        main(["shot", "--help"])
    assert records(home) == []


def test_a_log_that_cannot_be_written_changes_nothing(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["scene"]) == 1
    before = capsys.readouterr()
    log = home / "logs" / "refused.log"
    log.unlink()
    log.mkdir()
    assert main(["scene"]) == 1
    assert capsys.readouterr() == before


def test_the_log_keeps_the_newest_lines(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logfile, "KEPT", 5)
    monkeypatch.setattr(logfile, "SLACK", 2)
    log = home / "logs" / "refused.log"
    log.parent.mkdir()
    log.write_bytes(b'{"cut off')
    for number in range(20):
        refusals.note_usage("bmaya", f"ambiguous option: --o{chr(97 + number)} could", [])
    kept = records(home)
    assert 5 <= len(kept) <= 7
    assert kept[-1]["options"] == ["--ot"]


def test_writers_at_the_same_time_lose_and_break_no_line(home: Path) -> None:
    script = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from bmaya_cli import logfile, refusals\n"
        "logfile.LOCK_SECONDS = 30\n"
        "while not Path(sys.argv[1]).exists():\n"
        "    time.sleep(0.001)\n"
        "for _ in range(200):\n"
        "    refusals.note_usage('bmaya shot', 'x', [])\n"
    )
    go = home / "go"
    environment = {**os.environ, "PYTHONPATH": str(SOURCE.parent)}
    writers = [
        subprocess.Popen([sys.executable, "-c", script, str(go)], env=environment) for _ in range(4)
    ]
    time.sleep(1.0)
    go.touch()
    assert [writer.wait(90) for writer in writers] == [0, 0, 0, 0]
    assert len(records(home)) == 800


def test_the_refusal_log_is_not_taken_for_a_journal(home: Path) -> None:
    refused(home, "ps")
    logs = home / "logs"
    assert session_logs(logs) == []
    assert find_crashes(logs) == []
    prune(logs, keep=0, now=10**10)
    assert (logs / "refused.log").exists()


def test_logs_lists_and_counts_refusals(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["logs", "--refused"]) == 0
    assert "Nothing was refused" in capsys.readouterr().out
    for argv in (["ps"], ["ps"], ["shot", "--fitt"]):
        refused(home, *argv)
    capsys.readouterr()
    assert main(["logs", "--refused", "--tail", "1"]) == 0
    out = capsys.readouterr().out
    assert "(1 of 3 records)" in out
    assert "tester usage shot: unrecognized option --fitt" in out
    assert main(["logs", "--stats"]) == 0
    out = capsys.readouterr().out
    assert "3 refusals before a Maya" in out
    assert "unknown options: --fitt 1" in out
    assert "guessed commands: ps 2" in out


def test_logged_text_is_a_literal_or_built_from_our_own_names() -> None:
    """What goes into the log from a raise site is never made of what the caller typed."""
    ours = {"', '.join(given)", "' and '.join(edits)", "names"}
    for source in sorted(SOURCE.glob("*.py")):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            where = f"{source.name}:{call.lineno}"
            logged = [keyword.value for keyword in call.keywords if keyword.arg == "logged"]
            name = getattr(call.func, "id", "")
            if logged and not isinstance(logged[0], ast.Constant):
                passed_on = ast.unparse(logged[0])
                assert passed_on in ("exc.logged", "logged", "logged or message"), where
            if name != "usage" or logged:
                continue
            message = call.args[0]
            if isinstance(message, ast.JoinedStr):
                parts = [p for p in message.values if isinstance(p, ast.FormattedValue)]
                assert {ast.unparse(part.value) for part in parts} <= ours, where
            else:
                assert isinstance(message, ast.Constant), where
