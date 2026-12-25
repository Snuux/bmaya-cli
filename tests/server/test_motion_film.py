from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import BridgeFactory
from test_commands import Output, one_maya, run
from test_playblast import Renderer

from bmaya_cli import commands, sequence


@pytest.fixture(autouse=True)
def caller(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BMAYA_CLIENT", "tester")
    monkeypatch.setenv("BMAYA_AUTOSTART", "off")


class Film(Renderer):
    """Stands in for get_motion: the numbers of the motion and the frames of one chunk."""

    def __call__(self, params: dict[str, Any]) -> dict[str, Any]:
        reply = {**super().__call__(params), "issues": {"counts": {}}, "last_frame": 7}
        if params.get("save"):
            reply["saved"] = params["save"]
        if params.get("values"):
            reply["values"] = {"frames": "0:39"}
        return reply


def with_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    ran: list[list[str]] = []

    def fake_run(command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        ran.append(command)
        Path(command[-1]).write_bytes(b"film")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(sequence.shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr(sequence.subprocess, "run", fake_run)
    return ran


def test_a_film_has_every_frame_and_the_numbers_of_the_sheet(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    film = Film(total=40, ms=1000)
    one_maya(home, make_bridge, {"get_motion": film})
    ran = with_ffmpeg(monkeypatch)
    target = tmp_path / "out" / "walk.mp4"
    argv = ["motion", "root", "--loop", "-o", str(target), "--save", str(tmp_path / "walk.json")]
    code, out, err = run(capsys, *argv, "--values", "--size", "1280")
    assert code == 0, err
    assert [(call["offset"], call["count"]) for call in film.calls] == [(0, 12), (12, 20), (32, 20)]
    assert {(call["names"], call["loop"], call["max_size"]) for call in film.calls} == {
        ("root", True, 1280)
    }
    assert not any(call["image"] for call in film.calls)
    assert [call for call in film.calls if call.get("save") or call.get("values")] == film.calls[:1]

    assert ran[0][ran[0].index("-framerate") + 1] == "30"
    assert out["path"] == target.resolve().as_posix() and target.read_bytes() == b"film"
    assert (out["width"], out["height"], out["fps"]) == (640, 360, 30)
    assert {**out["film"], "seconds": 0} == {"frames": 40, "fps": 30, "calls": 3, "seconds": 0}
    assert out["saved"].endswith("walk.json") and out["values"] and "issues" in out
    assert "rendered" not in out and "ms_per_frame" not in out
    assert "-o walk.png" in out["next"]


def test_a_film_without_ffmpeg_leaves_its_frames_and_says_where(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, {"get_motion": Film(total=14)})
    monkeypatch.setattr(sequence.shutil, "which", lambda name: None)
    code, out, _ = run(capsys, "motion", "root", "-o", str(tmp_path / "walk.gif"))
    frames = tmp_path / "walk_frames"
    assert code == 0 and out["encoded"] is False
    assert out["path"] == frames.resolve().as_posix() and "ffmpeg is not on PATH" in out["note"]
    assert len(list(frames.glob("frame_*.png"))) == 14


def test_a_film_that_maya_did_not_finish_keeps_its_frames(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, {"get_motion": Film(total=40, fail_on_call=2)})
    ran = with_ffmpeg(monkeypatch)
    argv = ["motion", "root", "-o", str(tmp_path / "walk.mp4"), "--wait", "0"]
    code, out, err = run(capsys, *argv)
    assert code == commands.EXIT_RETRY and out is None and ran == []
    assert "after the first 12" in err and "Do not resend" in err


def test_a_film_shows_no_single_frame(tmp_path: Path, capsys: Output) -> None:
    code, _, err = run(capsys, "motion", "root", "-o", str(tmp_path / "walk.mp4"), "--at", "12")
    assert code == commands.EXIT_USAGE and "-o walk.png --at 12" in err


def test_an_older_bridge_that_makes_no_film_is_named(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    one_maya(home, make_bridge, {"get_motion": lambda params: {"issues": {}}})
    code, _, err = run(capsys, "motion", "root", "-o", str(tmp_path / "walk.mp4"))
    assert code == commands.EXIT_ERROR and "-o FILE.mp4" in err
