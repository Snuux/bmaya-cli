import io
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import BridgeFactory
from fake_bridge import FakeError
from test_commands import PNG, echo, one_maya

from bmaya_cli import commands
from bmaya_cli.cli import main

Output = pytest.CaptureFixture[str]


@pytest.fixture(autouse=True)
def caller(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BMAYA_CLIENT", "tester")
    monkeypatch.setenv("BMAYA_AUTOSTART", "off")


def batch(capsys: Output, tmp_path: Path, steps: str, *flags: str) -> tuple[int, list[Any], str]:
    path = tmp_path / "steps.txt"
    path.write_text(steps, encoding="utf-8")
    code = main(["batch", "-f", str(path), *flags])
    captured = capsys.readouterr()
    return code, [json.loads(line) for line in captured.out.splitlines()], captured.err


def test_lines_run_in_order_and_each_prints_its_own_json(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    bridge = one_maya(home, make_bridge, {**echo("execute_maya_code"), **echo("get_object_info")})
    steps = (
        "# build, then look\n"
        "\n"
        "exec \"result = 'it is'\"\n"
        "bmaya object C:\\props\\crate --session 111\n"
    )
    code, out, err = batch(capsys, tmp_path, steps)
    assert (code, err) == (0, "")
    assert out == [{"got": {"code": "result = 'it is'"}}, {"got": {"name": "C:\\props\\crate"}}]
    assert [r["command"] for r in bridge.requests if r["command"] != "ping"] == [
        "execute_maya_code",
        "get_object_info",
    ]


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("scene --no-such-flag", "does not parse"),
        ('exec "unclosed', "does not parse"),
        ("guide", "plain text"),
        ("--client x logs", "plain text"),
        ("batch -f more.txt", "batch inside a batch"),
        ("--session 111 batch -f more.txt", "batch inside a batch"),
        ("exec", "stdin"),
        ("bmaya", "names no command"),
    ],
)
def test_a_bad_line_stops_the_batch_before_anything_runs(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path, line: str, why: str
) -> None:
    bridge = one_maya(home, make_bridge, echo("get_scene_info"))
    code, out, err = batch(capsys, tmp_path, f"scene\nscene\n{line}\n")
    assert (code, out) == (commands.EXIT_USAGE, [])
    assert f"Line 3 ({line}) " in err and why in err and "nothing was run" in err
    assert not bridge.requests


def test_the_first_failure_stops_the_batch_with_its_exit_code(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def fail(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BridgeError", "No object named 'x' in the scene.")

    one_maya(home, make_bridge, {**echo("get_scene_info"), "get_object_info": fail})
    code, out, err = batch(capsys, tmp_path, "scene\nobject x\nscene\n\nscene\n")
    assert code == commands.EXIT_ERROR
    assert len(out) == 1
    assert err.startswith("error: No object named 'x' in the scene.\n")
    assert "batch: stopped at line 2 (object x); not run: 2 lines, 3 to 5." in err


def test_a_line_still_running_says_wait_then_the_rest(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def slow(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("Timeout", "'execute_maya_code' is still running.", "Do not resend.")

    one_maya(home, make_bridge, {"execute_maya_code": slow, **echo("get_scene_info")})
    code, _, err = batch(capsys, tmp_path, "exec x=1\nscene\n", "--wait", "0")
    assert code == commands.EXIT_RETRY
    assert "line 1 (exec x=1) is still running in Maya: `bmaya wait`" in err
    assert "then run the rest (line 2) as a new batch" in err


def test_wait_running_out_between_lines_runs_nothing_more(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    bridge = one_maya(home, make_bridge, echo("get_scene_info"))
    code, out, err = batch(capsys, tmp_path, "scene\nscene\nscene\n", "--wait", "0")
    assert (code, len(out)) == (commands.EXIT_RETRY, 1)
    assert "nothing of this batch is running in Maya now" in err
    assert "Run the rest (2 lines, 2 to 3) as a new batch" in err
    assert len([r for r in bridge.requests if r["command"] == "get_scene_info"]) == 1


def test_steps_come_from_stdin_and_shots_get_their_own_files(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def shot(params: dict[str, Any]) -> dict[str, Any]:
        made = tmp_path / f"made-{len(list(tmp_path.glob('made-*')))}.png"
        made.write_bytes(PNG)
        return {"path": str(made)}

    one_maya(home, make_bridge, {"get_viewport_screenshot": shot})
    monkeypatch.setattr("sys.stdin", io.StringIO("shot\nshot\n"))
    assert main(["batch"]) == 0
    paths = [json.loads(line)["path"] for line in capsys.readouterr().out.splitlines()]
    assert len(set(paths)) == 2 and all(Path(path).is_file() for path in paths)
