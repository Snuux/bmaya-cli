import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from bmaya_bridge.journal import Journal
from bmaya_bridge.server import BridgeServer

from bmaya_cli import admin
from bmaya_cli.cli import GUESSED_STYLES, STYLE_NAMES, build_parser, main
from bmaya_cli.launch import MayaInstall


@pytest.fixture
def live_bridge(home: Path) -> Iterator[BridgeServer]:
    bridge_journal = Journal(home / "logs", crash_log=False)
    bridge = BridgeServer(bridge_journal, commands=dict, maya_version="2027", scene="C:/a.ma")
    bridge.start()
    yield bridge
    bridge.stop()
    bridge_journal.close()


def test_no_command_prints_the_overview(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "bmaya COMMAND --help" in capsys.readouterr().out


def test_command_flags_parse() -> None:
    parser = build_parser()
    install = parser.parse_args(["install", "--maya-app-dir", "D:/maya"])
    assert install.maya_app_dir == Path("D:/maya")
    logs = parser.parse_args(["logs", "--session", "12", "--tail", "5", "--crashes"])
    assert (logs.session, logs.tail, logs.crashes) == (12, 5, True)
    defaults = parser.parse_args(["logs"])
    assert (defaults.session, defaults.tail, defaults.crashes) == ("", 20, False)
    before = parser.parse_args(["--session", "7", "--client", "me", "scene"])
    assert (before.session, before.client) == ("7", "me")


@pytest.mark.parametrize("spec", ["-10:5", "-10", "-10,0,5", "-10:5:3"])
def test_frames_before_zero_need_no_equals_sign(spec: str) -> None:
    parser = build_parser()
    assert parser.parse_args(["shot", "--frames", spec, "-o", "a.png"]).frames == spec
    assert parser.parse_args(["motion", "hero", f"--frames={spec}"]).frames == spec


def test_unknown_command_is_rejected() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["reinstall"])


@pytest.mark.parametrize(
    ("words", "hint"),
    [
        (["py", "print(1)"], "hint: did you mean `bmaya exec`? `bmaya --help` lists the commands."),
        (["shot", "--fitt"], "hint: did you mean `--fit`? `bmaya shot --help` lists its options"),
        (["exec", "-z", "x"], "hint: `bmaya exec --help` lists its options, with examples."),
        (
            ["ps"],
            "hint: did you mean `bmaya status` or `bmaya sessions`? "
            "`bmaya --help` lists the commands.",
        ),
        (["textures", "--missing"], "hint: did you mean `bmaya scene --textures`?"),
        (["pose", "hand", "--bind"], "hint: did you mean `bmaya bones --bind`?"),
        (
            ["look", "crate"],
            "hint: `look` is a page of the manual: `bmaya guide look`. "
            "`bmaya shot` and `bmaya views` take pictures. `bmaya --help` lists",
        ),
        (["model"], "hint: `model` is a page of the manual: `bmaya guide model`."),
        (["shot", "--style", "wire"], "hint: styles are drawn by `bmaya views NAME --style STYLE`"),
        (["shot", "--style=wire"], "hint: styles are drawn by `bmaya views NAME --style STYLE`"),
        (["diff", "a", "b"], "hint: two meshes: `bmaya diff A --against B`"),
        (["shot", "--fitt=crate"], "hint: did you mean `--fit`?"),
        (["views", "new", "old", "--compare"], "`bmaya views new --compare old`."),
        (["views", "new", "--compare"], "`bmaya views NAME --compare OTHER`."),
        (["exec", "-c", "x", "-c", "y"], "hint: `bmaya exec --help` lists"),
        (["exec", "x", "-c", "y"], "hint: `bmaya exec --help` lists"),
        (["exec", "-c", "x", "y"], "hint: `bmaya exec --help` lists"),
        (["start", "--new"], "hint: `bmaya start --help` lists its options"),
    ],
)
def test_usage_errors_name_the_nearest_command_or_option(
    words: list[str], hint: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        build_parser().parse_args(words)
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ")
    assert hint in err
    assert "usage:" not in err


def test_install_and_uninstall_report_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app_dir = tmp_path / "maya"
    assert main(["install", "--maya-app-dir", str(app_dir)]) == 0
    out = capsys.readouterr().out
    assert str(app_dir / "modules" / "bmaya.mod") in out
    assert "restart Maya" in out
    assert main(["uninstall", "--maya-app-dir", str(app_dir)]) == 0
    assert "Removed" in capsys.readouterr().out
    assert main(["uninstall", "--maya-app-dir", str(app_dir)]) == 0
    assert "not installed" in capsys.readouterr().out


def test_logs_shows_newest_session_tail(
    home: Path, logs: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["logs", "--tail", "1"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("Session 333: ")
    assert out[0].endswith("(1 of 1 records)")
    assert out[1] == "  10:00:00.000 bridge_start pid=333"


def test_logs_for_one_session(home: Path, logs: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["logs", "--session", "111", "--tail", "2"]) == 0
    out = capsys.readouterr().out
    assert "end #1 ok in 3.2 ms" in out
    assert "start #2 execute_maya_code by claude-1" in out
    assert main(["--session", "111", "logs", "--tail", "2"]) == 0
    assert capsys.readouterr().out == out
    assert main(["logs", "--session", "999"]) == 1
    assert main(["--session", "abc", "logs"]) == 2


def test_logs_crashes_lists_unfinished_command_and_crash_log(
    home: Path, logs: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["logs", "--crashes"]) == 0
    out = capsys.readouterr().out
    assert "Session 111 crashed after 2026-11-12T10:00:00.000" in out
    assert "execute_maya_code (request 2) started" in out
    assert "        import maya.cmds as cmds" in out
    assert "Fatal Python error: Segmentation fault" in out
    assert "Session 444 crashed" in out
    assert "no command was running" in out
    assert "222" not in out
    assert "333" not in out


def test_doctor_fails_only_when_no_maya_runs_and_none_can_start(
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(admin, "find_maya", lambda: None)
    assert main(["doctor", "--maya-app-dir", str(tmp_path / "maya")]) == 1
    out = capsys.readouterr().out
    assert "Module: not installed" in out
    assert "none can be started" in out
    assert f"Logs: {home / 'logs'}" in out
    monkeypatch.setattr(admin, "find_maya", lambda: MayaInstall(Path("D:/Maya2027/bin"), "2027"))
    assert main(["doctor", "--maya-app-dir", str(tmp_path / "maya")]) == 0
    assert "`bmaya start`, or any command, starts one" in capsys.readouterr().out


def test_doctor_pings_live_sessions_and_drops_stale_ones(
    home: Path,
    tmp_path: Path,
    live_bridge: BridgeServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale = home / "sessions" / "4242.json"
    stale.write_text(json.dumps({"pid": 4242, "port": 1, "token": "x"}), encoding="utf-8")
    app_dir = tmp_path / "maya"
    main(["install", "--maya-app-dir", str(app_dir)])
    capsys.readouterr()
    assert main(["doctor", "--maya-app-dir", str(app_dir)]) == 0
    out = capsys.readouterr().out
    assert "Module: installed, version" in out
    assert f"{live_bridge.pid}: Maya 2027, C:/a.ma, idle, 0 clients, ping" in out
    assert "Autostart: " in out
    assert "4242: stale entry" in out
    assert not stale.exists()


def test_doctor_reports_version_mismatch_and_last_crash(
    home: Path, logs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    app_dir = tmp_path / "maya"
    main(["install", "--maya-app-dir", str(app_dir)])
    mod_file = app_dir / "modules" / "bmaya.mod"
    mod_file.write_text("+ bmaya 0.0.1 C:/old\n", encoding="utf-8")
    capsys.readouterr()
    main(["doctor", "--maya-app-dir", str(app_dir)])
    out = capsys.readouterr().out
    assert "version 0.0.1 is installed" in out
    assert "Last crash: session 111" in out
    assert "while running execute_maya_code" in out


def test_logs_leave_out_connection_records(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    events = [
        {"event": "bridge_start", "pid": 777},
        {"event": "client_connect", "peer": 1},
        {"event": "start", "id": 1, "client": "claude-1", "command": "undo", "params": {}},
        {"event": "client_disconnect", "peer": 1},
    ]
    logs = home / "logs"
    logs.mkdir()
    lines = [json.dumps({"t": "2026-11-12T12:00:00.000", **event}) for event in events]
    text = "".join(line + "\n" for line in lines)
    (logs / "20261112-120000-777.log").write_text(text, encoding="utf-8")
    assert main(["logs", "--session", "777"]) == 0
    out = capsys.readouterr().out
    assert "(2 of 2 records)" in out
    assert "client_connect" not in out


@pytest.mark.parametrize(
    ("typed", "style"),
    [("wire", "wire"), ("wireframe", "wire"), ("Plain", "clay"), ("clay", "clay")],
)
def test_a_style_is_known_by_the_names_agents_type(typed: str, style: str) -> None:
    assert build_parser().parse_args(["views", "x", "--style", typed]).style == style


@pytest.mark.parametrize(
    ("argv", "near"),
    [
        (["views", "x", "--style", "silhouete"], "silhouette"),
        (["views", "x", "--style", "matcap"], "clay"),
        (["views", "x", "--style", "edges"], "wire"),
        (["shot", "--light", "sooft"], "soft"),
    ],
)
def test_a_wrong_choice_names_the_nearest(
    argv: list[str], near: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(argv)
    assert f"hint: did you mean `{near}`?" in capsys.readouterr().err


def test_every_guessed_style_leads_to_a_real_one() -> None:
    views = build_parser().commands["views"]  # type: ignore[attr-defined]
    choices = next(action.choices for action in views._actions if action.dest == "style")
    assert {*GUESSED_STYLES.values(), *STYLE_NAMES.values()} <= set(choices)
    assert not {*GUESSED_STYLES, *STYLE_NAMES} & set(choices)


def test_a_target_of_the_same_size_is_neither_sized_nor_left_where_it_is(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for option in (["--scale", "2"], ["--in-place"], ["--flip"]):
        assert main(["wrap", "body", "scan", "--same-size", *option]) == 2
        assert "bmaya wrap body scan --same-size" in capsys.readouterr().err
