import io
import json
import re
import struct
import time
from pathlib import Path
from typing import Any

import pytest
from bmaya_bridge.errors import BRIDGE_ERROR_TYPES
from conftest import BridgeFactory
from fake_bridge import FakeBridge, FakeError
from test_launch import FakeLauncher

from bmaya_cli import commands, pngtext, sessions
from bmaya_cli.cli import TOPICS, build_parser, main

HEADER = pngtext.SIGNATURE + pngtext.chunk(b"IHDR", struct.pack(">II", 640, 360) + bytes(5))
PNG = HEADER + pngtext.chunk(b"IEND", b"")
Output = pytest.CaptureFixture[str]


def is_picture(path: Path) -> bool:
    """The PNG Maya wrote, with bmaya's block after the header."""
    raw = path.read_bytes()
    return pngtext.read(path) is not None and raw.startswith(HEADER) and raw.endswith(PNG[33:])


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture(autouse=True)
def caller(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BMAYA_CLIENT", "tester")
    monkeypatch.setenv("BMAYA_AUTOSTART", "off")


def echoed(params: dict[str, Any]) -> dict[str, Any]:
    """What a current bridge adds for the parameters it took."""
    result: dict[str, Any] = {"got": params}
    for key, answer in (
        ("state", "state"),
        ("rows", "rows"),
        ("shapes", "shapes"),
        ("zone", "zone"),
        ("fit", "fitted"),
        ("namespace", "namespace"),
        ("joints", "joints"),
        ("save", "saved"),
        ("against", "against"),
    ):
        if params.get(key):
            result[answer] = params[key]
    if params.get("frames") or params.get("clip"):
        result.setdefault("rows", [])
    return result


def echo(command: str) -> dict[str, Any]:
    return {command: echoed}


def written_crate(params: dict[str, Any]) -> dict[str, Any]:
    target = Path(params["path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((Path(__file__).parents[1] / "fixtures" / "crate.fbx").read_bytes())
    return {"path": params["path"], "got": params}


def one_maya(home: Path, make_bridge: BridgeFactory, handlers: dict[str, Any]) -> FakeBridge:
    bridge = make_bridge(handlers)
    bridge.write_registry(home, 111)
    return bridge


def run(capsys: Output, *argv: str) -> tuple[int, Any, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    out = captured.out.strip()
    return code, json.loads(out) if out else None, captured.err


def test_result_is_one_line_of_compact_json(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, {"get_scene_info": lambda params: {"file": "ящик.ma", "total": 2}})
    assert main(["scene"]) == 0
    captured = capsys.readouterr()
    assert captured.out == '{"file":"ящик.ma","total":2}\n'
    assert captured.err == ""


def test_scene_flags_become_command_params(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    bridge = one_maya(home, make_bridge, echo("get_scene_info"))
    code, out, _ = run(capsys, "scene", "-q", "barrel", "--type", "mesh", "-n", "5")
    assert code == 0
    assert out == {"got": {"query": "barrel", "node_type": "mesh", "limit": 5, "materials": False}}
    assert bridge.requests[-1]["client"] == "tester"
    code, out, _ = run(capsys, "scene", "--materials")
    assert code == 0 and out["got"]["materials"] is True


@pytest.mark.parametrize(
    "argv", [["--client", "codex 7", "scene"], ["scene", "--client", "codex 7"]]
)
def test_client_flag_works_on_either_side_of_the_command(
    home: Path, make_bridge: BridgeFactory, capsys: Output, argv: list[str]
) -> None:
    bridge = one_maya(home, make_bridge, echo("get_scene_info"))
    assert run(capsys, *argv)[0] == 0
    assert bridge.requests[-1]["client"] == "codex-7"
    assert (home / "clients" / "codex-7.json").is_file()


def test_object_sends_one_name_as_before_and_several_as_a_list(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("get_object_info"))

    def sent(*argv: str) -> object:
        return run(capsys, "object", *argv)[1]["got"]

    assert sent("crate", "--limit", "5") == {"name": "crate"}
    assert sent("crate,barrel", "lid") == {"names": ["crate", "barrel", "lid"], "limit": 0}
    assert sent("wall_*", "-n", "5") == {"names": ["wall_*"], "limit": 5}
    assert sent("wall_?") == {"names": ["wall_?"], "limit": 0}


def test_simple_commands_map_their_arguments(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    handlers = {
        **echo("get_object_info"),
        **echo("audit_mesh"),
        **echo("get_animation_info"),
        **echo("get_rig_info"),
        **echo("undo"),
    }
    one_maya(home, make_bridge, handlers)
    assert run(capsys, "object", "|props|crate")[1] == {"got": {"name": "|props|crate"}}
    assert run(capsys, "audit", "barrel", "crate")[1] == {
        "got": {"names": "barrel,crate", "symmetry": "", "inside": False}
    }
    assert run(capsys, "audit", "--symmetry", "x")[1] == {
        "got": {"names": "", "symmetry": "x", "inside": False}
    }
    assert run(capsys, "anim")[1] == {"got": {"name": ""}}
    assert run(capsys, "rig", "rig_ctrls")[1] == {"got": {"root": "rig_ctrls", "limit": 0}}
    listed = run(capsys, "rig", "rig_ctrls", "--limit", "90")[1]
    assert listed == {"got": {"root": "rig_ctrls", "limit": 90}}
    assert run(capsys, "undo")[1] == {"got": {"steps": 1, "force": False}}
    assert run(capsys, "undo", "3", "--force")[1] == {"got": {"steps": 3, "force": True}}


def test_motion_maps_names_frames_and_checks(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("get_motion"))
    argv = ["motion", "hand_r", "foot_*", "--frames", "0:30", "--loop", "--contacts", "foot_l"]
    assert run(capsys, *argv)[1]["got"] == {
        "names": "hand_r,foot_*",
        "frames": "0:30",
        "clip": "",
        "loop": True,
        "contacts": "foot_l",
        "ground": "",
        "values": False,
        "attrs": "",
        "joints": "",
        "save": "",
        "against": "",
        "image": False,
        "at": "",
        "max_size": 0,
    }
    clip = run(capsys, "motion", "--clip", "walk", "--ground", "0")[1]["got"]
    assert (clip["names"], clip["clip"], clip["ground"]) == ("", "walk", "0")
    listed = run(capsys, "motion", "hand", "--values", "--attrs", "rx,ik")[1]["got"]
    assert (listed["values"], listed["attrs"]) == (True, "rx,ik")


def test_motion_saves_where_the_caller_stands(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, echo("get_motion"))
    monkeypatch.chdir(tmp_path)
    got = run(capsys, "motion", "--joints", "knee_l", "--save", "out/walk.csv")[1]["got"]
    assert got["joints"] == "knee_l"
    assert got["save"] == str(tmp_path.resolve() / "out" / "walk.csv").replace("\\", "/")
    code, _, err = run(capsys, "motion", "--save", "walk.xlsx")
    assert code == 2 and ".json or .csv" in err


def test_motion_is_compared_only_with_what_was_named(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, echo("get_motion"))
    monkeypatch.chdir(tmp_path)
    here = tmp_path.resolve().as_posix()
    got = run(capsys, "motion", "--clip", "walk", "--against", "run, old/before.json")[1]["got"]
    assert got["against"] == f"run,{here}/old/before.json"
    code, _, err = run(capsys, "motion", "--against", "walk.csv")
    assert code == 2 and ".json" in err

    one_maya(home, make_bridge, {"get_motion": lambda params: {"issues": {}}})
    code, _, err = run(capsys, "motion", "--against", "run")
    assert code == 1 and "--against" in err and "bmaya install" in err


def test_motion_draws_its_sheet_and_keeps_every_number(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    temp = tmp_path / "motion-from-maya.png"

    def draw(params: dict[str, Any]) -> dict[str, Any]:
        temp.write_bytes(PNG)
        numbers = {"cycle": {"frames": 32}, "issues": {"items": [], "total": 0}}
        return {**numbers, "path": str(temp), "width": 2880, "height": 1620, "got": params}

    one_maya(home, make_bridge, {"get_motion": draw})
    target = tmp_path / "sheets" / "walk.png"
    code, out, err = run(capsys, "motion", "root", "--loop", "-o", str(target), "--size", "2880")
    assert code == 0, err
    assert is_picture(target) and not temp.exists()
    assert (out["got"]["image"], out["got"]["max_size"]) == (True, 2880)
    assert (out["path"], out["width"]) == (target.resolve().as_posix(), 2880)
    assert out["cycle"] == {"frames": 32} and out["issues"]["total"] == 0
    code, _, err = run(capsys, "motion", "root", "--size", "2880")
    assert code == 2 and "--size goes with -o" in err


def test_motion_shows_the_frame_it_is_asked_for(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    temp = tmp_path / "motion-from-maya.png"

    def draw(params: dict[str, Any]) -> dict[str, Any]:
        temp.write_bytes(PNG)
        picture = {"path": str(temp), "width": 1920, "height": 1080, "got": params}
        return {**picture, "at": float(params["at"])} if params["at"] != "7" else picture

    one_maya(home, make_bridge, {"get_motion": draw})
    argv = ["motion", "root", "-o", str(tmp_path / "walk.png"), "--at"]
    code, out, err = run(capsys, *argv, "12")
    assert code == 0, err
    assert out["at"] == 12 and "state" not in out["got"], out["got"]
    code, _, err = run(capsys, *argv, "7")
    assert code == 1 and "older bmaya bridge, which ignored --at" in err
    code, _, err = run(capsys, "motion", "root", "--at", "12")
    assert code == 2 and "--at goes with -o" in err


def test_motion_says_when_an_older_bridge_draws_no_sheet(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    one_maya(home, make_bridge, echo("get_motion"))
    code, _, err = run(capsys, "motion", "root", "-o", str(tmp_path / "walk.png"))
    assert code == 1 and "older bmaya bridge, which ignored -o" in err


def test_anim_plot_moves_the_png_and_needs_a_name(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    temp = tmp_path / "curves-from-maya.png"

    def plot(params: dict[str, Any]) -> dict[str, Any]:
        temp.write_bytes(PNG)
        return {"path": str(temp), "width": 1000, "height": 400, "got": params}

    one_maya(home, make_bridge, {"plot_animation": plot})
    target = tmp_path / "curves.png"
    argv = ["anim", "hips", "--plot", "-o", str(target), "--attrs", "ty,rx", "--frames", "0:30"]
    code, out, _ = run(capsys, *argv)
    assert code == 0 and is_picture(target)
    assert out["got"] == {
        "name": "hips",
        "attrs": "ty,rx",
        "frames": "0:30",
        "clip": "",
        "max_size": 0,
    }
    assert run(capsys, "anim", "--plot")[0] == commands.EXIT_USAGE
    assert run(capsys, "anim", "hips", "--attrs", "rx")[0] == commands.EXIT_USAGE


def test_relative_paths_are_resolved_where_the_command_runs(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, {**echo("scene_file"), "export_fbx": written_crate})
    monkeypatch.chdir(tmp_path)
    here = tmp_path.resolve().as_posix()
    saved = run(capsys, "file", "save", "scenes/a.ma")[1]["got"]
    assert saved == {
        "action": "save",
        "path": f"{here}/scenes/a.ma",
        "force": False,
        "discard": False,
        "namespace": "",
    }
    assert run(capsys, "file", "new", "--force")[1]["got"] == {
        "action": "new",
        "path": "",
        "force": True,
        "discard": False,
        "namespace": "",
    }
    assert run(capsys, "file", "new", "--discard")[1]["got"]["discard"] is True
    imported = run(capsys, "file", "import", "in/hero.fbx", "--namespace", "src")[1]["got"]
    assert (imported["path"], imported["namespace"]) == (f"{here}/in/hero.fbx", "src")
    for argv in (["save", "--namespace", "src"], ["import", "a.glb", "--namespace", "src"]):
        code, _, err = run(capsys, "file", *argv)
        assert code == commands.EXIT_USAGE and "namespace" in err
    exported = run(capsys, "export", "out/hero.fbx", "--preset", "unreal", "--selection")[1]["got"]
    assert exported == {
        "path": f"{here}/out/hero.fbx",
        "names": "",
        "preset": "unreal",
        "selection_only": True,
        "animation": False,
        "start": "",
        "end": "",
        "clip": "",
        "ignore_checks": False,
    }
    exported = run(capsys, "export", "walk.fbx", "--animation", "--start", "0", "--end", "30")[1]
    assert (exported["got"]["start"], exported["got"]["end"]) == ("0", "30")
    one_maya(home, make_bridge, {"scene_file": lambda params: {"imported": {}}})
    code, _, err = run(capsys, "file", "import", "in/hero.fbx", "--namespace", "src")
    assert code == commands.EXIT_ERROR and "older bmaya bridge" in err


def test_a_json_file_is_a_mesh_file(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, {**echo("export_mesh"), **echo("import_mesh")})
    monkeypatch.chdir(tmp_path)
    here = tmp_path.resolve().as_posix()
    saved = run(capsys, "export", "body.json", "body", "head")[1]["got"]
    assert saved == {"path": f"{here}/body.json", "names": "body,head", "selection_only": False}
    loaded = run(capsys, "file", "import", "body.json", "--onto", "body")[1]["got"]
    assert loaded == {"path": f"{here}/body.json", "onto": "body"}
    for argv in (
        ["export", "body.json", "--preset", "godot"],
        ["export", "body.json", "--clips"],
        ["file", "import", "a.fbx", "--onto", "body"],
        ["file", "open", "body.json", "--onto", "body"],
        ["file", "import", "body.json", "--namespace", "src"],
    ):
        code, _, err = run(capsys, *argv)
        assert code == commands.EXIT_USAGE and "error:" in err, argv


def test_exec_takes_code_from_argument_file_or_stdin(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_maya(home, make_bridge, echo("execute_maya_code"))
    assert run(capsys, "exec", "result = 1")[1] == {"got": {"code": "result = 1"}}
    script = tmp_path / "build.py"
    script.write_text('print("it\'s")\nresult = 2\n', encoding="utf-8")
    assert (
        run(capsys, "exec", "-f", str(script))[1]["got"]["code"] == 'print("it\'s")\nresult = 2\n'
    )
    piped = "name = 'ящик'\nresult = name\n"
    monkeypatch.setattr("sys.stdin", io.StringIO("﻿" + piped))
    assert run(capsys, "exec")[1]["got"]["code"] == piped
    monkeypatch.setattr("sys.stdin", io.StringIO(piped))
    assert run(capsys, "exec", "-")[1]["got"]["code"] == piped


def test_exec_takes_code_after_dash_c_like_python(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    bridge = one_maya(home, make_bridge, echo("execute_maya_code"))
    assert run(capsys, "exec", "-c", "result = 1")[1] == {"got": {"code": "result = 1"}}
    assert run(capsys, "exec", "-c", "x = 1", "-f", "a.py")[0] == commands.EXIT_USAGE
    steps = tmp_path / "steps.txt"
    steps.write_text('exec -c "result = 2"\n', encoding="utf-8")
    assert run(capsys, "batch", "-f", str(steps))[1] == {"got": {"code": "result = 2"}}
    sent = [r for r in bridge.requests if r["command"] == "execute_maya_code"]
    assert len(sent) == 2


def test_exec_without_code_does_not_wait_for_a_keyboard(
    home: Path, make_bridge: BridgeFactory, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = one_maya(home, make_bridge, echo("execute_maya_code"))
    monkeypatch.setattr("sys.stdin", Terminal())
    code, out, err = run(capsys, "exec")
    assert code == commands.EXIT_USAGE
    assert out is None
    assert "error: No code to run." in err
    assert "bmaya exec < script.py" in err
    assert run(capsys, "exec", "x = 1", "-f", "a.py")[0] == commands.EXIT_USAGE
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    code, out, err = run(capsys, "exec")
    assert code == commands.EXIT_USAGE
    assert "error: stdin was empty" in err
    assert "-f FILE" in err
    assert not [r for r in bridge.requests if r["command"] == "execute_maya_code"]


def test_shot_moves_the_png_to_the_asked_place(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    temp = tmp_path / "from-maya.png"

    def screenshot(params: dict[str, Any]) -> dict[str, Any]:
        temp.write_bytes(PNG)
        return {"path": str(temp), "width": 800, "height": 450, "frames": [1], "got": params}

    one_maya(home, make_bridge, {"get_viewport_screenshot": screenshot})
    target = tmp_path / "out" / "shot.png"
    code, out, _ = run(
        capsys,
        "shot",
        "-o",
        str(target),
        "--camera",
        "top",
        "--frames",
        "1,12",
        "--aspect",
        "1:1",
        "--light",
        "unlit",
    )
    assert code == 0
    assert out["path"] == target.resolve().as_posix()
    assert out["got"] == {
        "max_size": 0,
        "camera": "top",
        "frames": "1,12",
        "clip": "",
        "aspect": "1:1",
        "light": "unlit",
        "trail": "",
        "fit": "",
        "only": "",
    }
    assert is_picture(target)
    assert not temp.exists()

    default = Path(run(capsys, "shot")[1]["path"])
    assert default.parent == home / "shots"
    assert is_picture(default)

    wide = run(capsys, "shot", "--size", "720x1280")[1]["got"]
    assert (wide["max_size"], wide["aspect"]) == (1280, "720:1280")
    square = run(capsys, "shot", "--size", "1280x720", "--aspect", "1:1")[1]["got"]
    assert (square["max_size"], square["aspect"]) == (1280, "1:1")
    with pytest.raises(SystemExit):
        main(["shot", "--size", "1280x"])
    assert "1280x720" in capsys.readouterr().err


def test_a_picture_remembers_its_camera_and_gives_it_back(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    camera = {
        "name": "persp",
        "position": [95.0, 70.0, 95.0],
        "rotation": [-20.0, 45.0, 0.0],
        "target": [0.0, 8.0, 0.0],
        "fov": 50.0,
        "near": 1.5,
        "far": 600.0,
    }

    def screenshot(params: dict[str, Any]) -> dict[str, Any]:
        made = tmp_path / "from-maya.png"
        made.write_bytes(PNG)
        reply = {"path": str(made), "frames": [1], "unit": "m", "up": "y", "camera": camera}
        return {**reply, "view": "ACES", "got": params, "state": params.get("state")}

    one_maya(home, make_bridge, {"get_viewport_screenshot": screenshot})
    first = tmp_path / "hall.png"
    run(capsys, "shot", "-o", str(first), "--with", "roof_*.visibility=off")
    block = pngtext.read(first)
    assert block == {
        "tool": f"bmaya {commands.__version__}",
        "command": "shot",
        "scene": "hero.ma",
        "frames": [1],
        "unit": "m",
        "up": "y",
        "camera": camera,
        "view": "ACES",
        "with": ["roof_*.visibility=off"],
    }
    code, out, _ = run(capsys, "inspect", str(first))
    assert code == 0
    assert out == {"path": first.as_posix(), "width": 640, "height": 360, "picture": block}

    _, again, _ = run(capsys, "shot", "-o", str(tmp_path / "again.png"), "--camera", str(first))
    assert again["got"]["camera"] == {
        "at": [95.0, 70.0, 95.0],
        "to": [0.0, 8.0, 0.0],
        "rotation": [-20.0, 45.0, 0.0],
        "fov": 50.0,
        "near": 1.5,
        "far": 600.0,
    }

    plain = tmp_path / "plain.png"
    plain.write_bytes(PNG)
    code, _, err = run(capsys, "inspect", str(plain))
    assert code == 1 and "no bmaya block" in err and "hint:" in err
    code, _, err = run(capsys, "shot", "--camera", str(plain))
    assert code == commands.EXIT_USAGE and "holds no camera" in err


def test_a_picture_block_holds_no_folder(tmp_path: Path) -> None:
    args = build_parser().parse_args(
        ["shot", "-o", "C:/Users/someone/out.png", "--with", "tex.fileTextureName=C:/Users/x.png"]
    )
    session = sessions.Session(
        id="1",
        port=1,
        token="",
        maya_version="2027",
        scene="C:\\Users\\someone\\hall.ma",
        busy=False,
    )
    reply = {"path": "C:/Users/someone/AppData/Local/Temp/bmaya/viewport.png", "frames": [1]}
    target = tmp_path / "picture.png"
    target.write_bytes(PNG)
    pngtext.stamp(target, commands.picture_block(args, session.scene_name, reply))
    text = json.dumps(pngtext.read(target))
    assert "hall.ma" in text and "/" not in text and "\\" not in text, text
    assert not re.search(r"[A-Za-z]:", text), text


def test_camera_by_place_is_parsed_before_maya() -> None:
    assert commands.camera_param("ns:cam") == "ns:cam"
    assert commands.camera_param("at=95,70,95 to=0,8,0 fov=50") == {
        "at": [95.0, 70.0, 95.0],
        "to": [0.0, 8.0, 0.0],
        "fov": 50.0,
    }
    assert commands.camera_param(" to=0,0,0  at=0,100,0 width=40 ")["width"] == 40.0
    for bad in (
        "at=1,2,3",
        "at=1,2,3 to=0,0,0 lens=35",
        "at=1,2 to=0,0,0",
        "at=1,2,3 to=0,0,0 fov=50 width=4",
        "at=1,2,3 at=1,2,3 to=0,0,0",
        "at=1,2,3 to=1,2,3",
        "at=1,2,3 to=0,0,0 fov=180",
        "at=nan,0,0 to=0,0,0",
        '{"at":[30,-55,160],"to":[0,-70,55]}',
    ):
        with pytest.raises(commands.CommandFailed) as caught:
            commands.camera_param(bad)
        assert caught.value.code == commands.EXIT_USAGE and "width" in caught.value.hint


def test_views_maps_its_flags_and_moves_the_png(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    temp = tmp_path / "from-maya.png"

    def views(params: dict[str, Any]) -> dict[str, Any]:
        temp.write_bytes(PNG)
        return {"path": str(temp), "width": 1600, "height": 1600, **echoed(params)}

    one_maya(home, make_bridge, {"get_model_views": views})
    target = tmp_path / "hand.png"
    code, out, _ = run(
        capsys,
        "views",
        "hand",
        "glove",
        "-o",
        str(target),
        "--views",
        "front,persp",
        "--style",
        "xray",
        "--section",
        "x=0.5",
        "--no-wire",
        "--size",
        "1200",
    )
    assert code == 0
    assert out["path"] == target.resolve().as_posix()
    assert out["got"] == {
        "names": "hand,glove",
        "views": "front,persp",
        "style": "xray",
        "joint": "",
        "no_wire": True,
        "section": "x=0.5",
        "light": "",
        "max_size": 1200,
        "compare": "",
        "rows": [],
        "shapes": False,
        "frames": "",
        "clip": "",
        "fit": "",
    }
    assert is_picture(target)
    assert run(capsys, "views")[1]["got"]["names"] == ""
    assert run(capsys, "views", "a", "--compare", "mark")[1]["got"]["compare"] == "mark"
    rows = run(capsys, "views", "a", "--row", "", "--row", "k.rz=90 h.rx=5", "--fit", "k")[1]["got"]
    assert rows["rows"] == ["", "k.rz=90 h.rx=5"] and rows["fit"] == "k"
    assert run(capsys, "views", "a", "--style", "zebra", "--shapes")[1]["got"]["shapes"] is True
    assert run(capsys, "views", "a", "--clip", "walk")[1]["got"]["clip"] == "walk"
    assert run(capsys, "views", "a", "--size", "1280x720")[1]["got"]["max_size"] == 1280


def test_textures_lists_without_a_new_path_and_edits_with_one(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, {**echo("get_textures"), **echo("edit_textures")})
    assert run(capsys, "scene", "--textures", "a", "b", "--missing")[1] == {
        "got": {"names": "a,b", "missing": True, "limit": 0}
    }
    whole = run(capsys, "scene", "--textures", "-n", "5")[1]["got"]
    assert whole == {"names": "", "missing": False, "limit": 5}
    moves = ["--from", "old/tex", "--to", "new/<UDIM>.png"]
    moved = run(capsys, "scene", "--textures", *moves)[1]["got"]
    assert moved["old"] == "old/tex"
    assert moved["new"] == (Path.cwd() / "new/<UDIM>.png").as_posix()
    wrongs = (["--from", "a"], ["--to", "b"], ["x", "--to", "b", "--missing"], ["-q", "x"])
    for wrong in wrongs:
        assert run(capsys, "scene", "--textures", *wrong)[0] == 2
    for wrong in (["--missing"], ["--from", "a"], ["--to", "b"]):
        code, _, err = run(capsys, "scene", *wrong)
        assert code == 2 and "--textures" in err


def test_mesh_edits_map_their_arguments(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    handlers = {
        **echo("diff_mesh"),
        **echo("remesh_mesh"),
        **echo("reduce_mesh"),
        **echo("cleanup_mesh"),
        **echo("bake_occlusion"),
    }
    one_maya(home, make_bridge, handlers)
    assert run(capsys, "diff", "crate", "--mark")[1] == {
        "got": {
            "name": "crate",
            "mark": True,
            "against": "",
            "image": False,
            "views": "",
            "max_size": 0,
            "zone": "",
            "limit": 0,
        }
    }
    assert run(capsys, "diff", "crate", "--zone", "vtx:0:3+arm")[1]["got"]["zone"] == "vtx:0:3+arm"
    assert run(capsys, "diff", "crate", "--against", "old")[1]["got"]["against"] == "old"
    assert run(capsys, "diff", "crate", "--against", "old", "--limit", "2")[1]["got"]["limit"] == 2
    assert run(capsys, "remesh", "rock", "--to", "quads", "--faces", "800")[1] == {
        "got": {"name": "rock", "to": "quads", "edge": 0, "faces": 800, "keep_hard_edges": False}
    }
    assert run(capsys, "remesh", "rock", "--edge", "0.5")[1]["got"]["edge"] == 0.5
    assert run(capsys, "reduce", "statue", "--tris", "5000", "--keep-uvs")[1] == {
        "got": {
            "name": "statue",
            "tris": 5000,
            "percent": 0,
            "keep_borders": False,
            "keep_uvs": True,
            "keep_hard_edges": False,
            "keep_quads": False,
        }
    }
    assert run(capsys, "cleanup", "scan", "--merge", "0.01", "--ngons")[1] == {
        "got": {"name": "scan", "merge": 0.01, "ngons": True}
    }
    assert run(capsys, "ao", "wall", "column", "--by", "wall,floor", "--reach", "0.5")[1] == {
        "got": {
            "names": "wall,column",
            "by": "wall,floor",
            "reach": 0.5,
            "rays": 0,
            "set": "",
            "limit": 0,
        }
    }


def test_skin_reports_saves_and_edits(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    handlers = {**echo("get_skin_info"), **echo("save_skin_weights"), **echo("edit_skin")}
    one_maya(home, make_bridge, handlers)
    assert run(capsys, "skin", "hand", "glove", "--max", "8")[1] == {
        "got": {"names": "hand,glove", "max": 8, "verts": "", "limit": 0}
    }
    saved = run(capsys, "skin", "hand", "--save", str(tmp_path / "w.json"))[1]
    assert saved == {"got": {"name": "hand", "path": (tmp_path / "w.json").resolve().as_posix()}}
    loaded = run(capsys, "skin", "hand", "--load", "fit.json", "--rename", "{}_r", "--prune")
    assert loaded[1]["got"] == {
        "name": "hand",
        "load": (Path.cwd() / "fit.json").resolve().as_posix(),
        "copy_from": "",
        "hard": "",
        "mirror": "",
        "rename": "{}_r",
        "prune": "0.01",
        "normalize": False,
        "max": 0,
    }
    mirrored = run(capsys, "skin", "hand_l", "--copy-from", "hand_r", "--mirror", "x")[1]["got"]
    assert (mirrored["copy_from"], mirrored["mirror"], mirrored["load"]) == ("hand_r", "x", "")
    clothes = run(capsys, "skin", "shirt", "--copy-from", "body", "--hard", "vtx:3")[1]["got"]
    assert (clothes["copy_from"], clothes["hard"]) == ("body", "vtx:3")
    capped = run(capsys, "skin", "body", "--normalize", "--max", "4")[1]["got"]
    assert capped["normalize"] is True and capped["max"] == 4


@pytest.mark.parametrize(
    "argv",
    [
        ["skin", "a", "b", "--prune"],
        ["skin", "--save", "w.json"],
        ["skin", "a", "--save", "w.json", "--prune"],
        ["skin", "a", "--save", "w.json", "--max", "4"],
        ["skin", "a", "--normalize", "--verts", "0"],
        ["skin", "a", "--rename", "{}_r"],
        ["skin", "a", "--load", "w.json", "--mirror", "x"],
        ["skin", "a", "--load", "w.json", "--copy-from", "b"],
        ["skin", "a", "--against", "before.json"],
        ["skin", "a", "--role", "hand_l=bone"],
        ["skin", "a", "--over", "body"],
        ["skin", "a", "--fix", "elbow_l", "--over", "body"],
        ["skin", "--bend", "--over", "body"],
        ["skin", "a", "--bend", "--over", "body", "--save", "f.json"],
        ["skin", "a", "--hard", "all"],
        ["skin", "a", "--load", "w.json", "--hard", "all"],
        ["skin", "a", "b", "--bend"],
        ["skin", "a", "--bend", "--prune"],
        ["skin", "a", "--bend", "--verts", "0"],
        ["skin", "a", "--bend", "--rebind"],
        ["skin", "a", "--bend", "--size", "2880"],
        ["skin", "a", "--bend", "--poses", "squat"],
        ["skin", "a", "--poses", "squat", "-o", "sheet.png"],
        ["skin", "a", "--bend", "--poses", "a,b,c,d,e", "-o", "sheet.png"],
        ["skin", "a", "--bend", "--over", "body", "--poses", "squat"],
        ["skin", "a", "--mend"],
        ["skin", "a", "--bind", "hips", "--mend"],
        ["skin", "a", "--check", "hips", "--mend", "-o", "joints.png"],
        ["skin", "a", "--check", "hips", "--mend", "--limit", "3"],
        ["skin", "a", "-o", "sheet.png"],
        ["skin", "a", "--prune", "-o", "sheet.png"],
        ["skin", "a", "--fix", "elbow_l", "--bend"],
        ["skin", "a", "--fix", "elbow_l", "-o", "sheet.png"],
        ["skin", "a", "--fix", "elbow_l", "--prune"],
        ["skin", "a", "b", "--fix", "elbow_l"],
        ["skin", "--fix", "elbow_l"],
        ["skin", "a", "--bones", "arm"],
        ["skin", "a", "--grow", "6"],
        ["skin", "a", "--pin", "vtx:1"],
        ["skin", "--bind", "hips"],
        ["skin", "a", "b", "--bind", "hips"],
        ["skin", "a", "--bind", "hips", "--load", "w.json"],
        ["skin", "a", "--bind", "hips", "--save", "w.json"],
        ["skin", "a", "--bind", "hips", "--prune"],
        ["skin", "a", "--bind", "hips", "--verts", "0"],
        ["skin", "a", "--bind", "hips", "--rebind"],
        ["skin", "a", "--skip", "gun"],
        ["skin", "a", "--bind", "hips", "--bend"],
        ["skin", "a", "--bend", "--skip", "gun"],
        ["skin", "a", "--bind", "hips", "--fix", "elbow_l"],
        ["skin", "a", "--fix", "elbow_l", "--skip", "gun"],
        ["skin", "a", "--width", "1,1"],
        ["skin", "a", "--shift", "0.2"],
        ["skin", "a", "b", "--fold", "knee_l"],
        ["skin", "a", "--fold", "knee_l", "--free", "all"],
        ["skin", "a", "--free", "all", "--prune"],
        ["skin", "a", "--free", "all", "--bend"],
        ["skin", "a", "b", "--free", "all"],
        ["skin", "--replay", "old"],
        ["skin", "a", "--replay", "old", "--free", "all"],
        ["skin", "a", "--replay", "old", "--bind", "hips"],
        ["skin", "a", "--replay", "old", "--fix", "knee_l"],
        ["skin", "a", "--replay", "old", "--mirror", "x"],
        ["skin", "--fold", "knee_l"],
        ["skin", "a", "--fold", "knee_l", "--mirror", "x"],
        ["skin", "a", "--fold", "knee_l", "--width", "1", "--prune"],
        ["skin", "a", "--fold", "knee_l", "--width", "1", "--fix", "knee_l"],
        ["skin", "a", "--fold", "knee_l", "--helpers", "knee"],
        ["skin", "a", "--fold", "knee_l", "--save", "w.json"],
        ["skin", "a", "--fold", "knee_l", "-o", "w.png"],
        ["skin", "--helpers", "elbow"],
        ["skin", "a", "b", "--helpers", "elbow"],
        ["skin", "a", "--helpers", "elbow", "--bend"],
        ["skin", "a", "--helpers", "elbow", "--bind", "hips"],
        ["skin", "a", "--helpers", "off", "--prune"],
        ["skin", "a", "--helpers", "off", "--fix", "elbow_l"],
        ["skin", "a", "--helpers", "off", "--check", "hips"],
        ["skin", "a", "--helpers", "elbow", "-o", "a.png"],
        ["skin", "a", "--helpers", "elbow", "--size", "900"],
        ["skin", "a", "--helpers", "elbow", "--replay"],
        ["skin", "a", "--helpers", "off", "--free", "all"],
        ["skin", "--shape", "knee_l"],
        ["skin", "a", "b", "--shape", "knee_l"],
        ["skin", "a", "--shape", "knee_l", "--fold", "knee_l"],
        ["skin", "a", "--shape", "knee_l", "--max", "4"],
        ["skin", "a", "--shape", "knee_l", "--replay"],
    ],
)
def test_skin_refuses_flags_that_do_not_go_together(
    home: Path, make_bridge: BridgeFactory, capsys: Output, argv: list[str]
) -> None:
    bridge = one_maya(home, make_bridge, {**echo("edit_skin"), **echo("bind_skin")})
    try:
        code = main(argv)
    except SystemExit as exit_info:
        code = exit_info.code
    assert code == commands.EXIT_USAGE
    assert bridge.requests == []
    capsys.readouterr()


def test_reports_take_a_held_state_and_edits_refuse_it(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    bridge = one_maya(home, make_bridge, {**echo("diff_mesh"), **echo("edit_skin")})
    code, out, _ = run(capsys, "diff", "arm", "--at", "0", "--with", "lo.rz=90", "--with", "a.b=1")
    assert code == 0
    assert out["got"]["state"] == {"at": "0", "set": ["lo.rz=90", "a.b=1"]}
    code, out, _ = run(capsys, "diff", "arm")
    assert "state" not in out["got"]

    asked = len(bridge.requests)
    code, out, err = run(capsys, "skin", "arm", "--prune", "0.01", "--with", "lo.rz=90")
    assert code == commands.EXIT_USAGE and "only with reports" in err
    assert len(bridge.requests) == asked


def test_bones_sends_the_skeleton_of_a_file(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("get_bones"))
    plain = run(capsys, "bones", "hand_r", "--axes", "--mirror", "x=2")[1]["got"]
    assert plain == {"names": "hand_r", "axes": True, "limit": 0, "mirror": "x=2", "rename": ""}
    fixture = Path(__file__).parents[1] / "fixtures" / "bones.fbx"
    sent = run(capsys, "bones", "arm_r", "--against", str(fixture), "--rename", "{}_r")[1]["got"]
    against = sent["against"]
    assert against["unit_scale"] == 1.0 and sent["rename"] == "{}_r"
    assert [joint["name"] for joint in against["joints"]] == ["arm", "elbow", "wrist"]
    assert against["joints"][1]["parent"] == "arm" and len(against["joints"][1]["axes"]) == 3


def test_bones_against_a_file_without_joints_fails_before_maya(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    bridge = one_maya(home, make_bridge, echo("get_bones"))
    crate = Path(__file__).parents[1] / "fixtures" / "crate.fbx"
    code, out, err = run(capsys, "bones", "--against", str(crate))
    assert code == commands.EXIT_ERROR and out is None
    assert "has no skeleton" in err and "bmaya inspect" in err
    assert bridge.requests == []


def test_skin_bend_sends_its_params_and_wants_the_file_told(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def bend(params: dict[str, Any]) -> dict[str, Any]:
        return {"got": params, **({"saved": {}} if params["name"] == "body" else {})}

    one_maya(home, make_bridge, {"get_skin_bend": bend})
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    files = ["--save", str(new), "--against", str(old)]
    assert run(capsys, "skin", "body", "--bend", "--role", "hand_l=bone", *files)[1]["got"] == {
        "name": "body",
        "role": "hand_l=bone",
        "save": new.resolve().as_posix(),
        "against": old.resolve().as_posix(),
        "poses": "",
        "limit": 0,
        "image": False,
        "max_size": 0,
    }
    assert main(["skin", "other", "--bend", *files]) != 0
    assert "--save" in capsys.readouterr().err


def test_skin_bend_over_a_body_asks_about_the_clothes(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("check_clothes"))
    asked = ["--bend", "--over", "body", "--role", "hand_l=bone", "--limit", "3"]
    assert run(capsys, "skin", "shirt", *asked)[1]["got"] == {
        "name": "shirt",
        "over": "body",
        "role": "hand_l=bone",
        "limit": 3,
        "image": False,
        "max_size": 0,
    }


def test_skin_check_sends_its_params_and_takes_no_edit(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    bridge = one_maya(home, make_bridge, echo("check_skin"))
    flags = ["--skip", "weapon_r", "--role", "hand_l=bone", "--limit", "3"]
    run(capsys, "skin", "body", "--check", "hips", *flags)
    assert bridge.requests[-1]["params"] == {
        "name": "body",
        "root": "hips",
        "skip": "weapon_r",
        "role": "hand_l=bone",
        "limit": 3,
        "image": False,
    }
    sent = len(bridge.requests)
    for wrong in (["--check", "hips", "--max", "3"], ["--check", "--rebind"], ["-o", "a.png"]):
        code, _, err = run(capsys, "skin", "body", *wrong)
        assert code == commands.EXIT_USAGE and "bmaya skin body --" in err
    assert len(bridge.requests) == sent


def test_skin_check_with_mend_moves_the_joints(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("mend_joints"))
    asked = ["--check", "hips", "--mend", "--skip", "weapon_r", "--role", "hand_l=bone"]
    assert run(capsys, "skin", "body", *asked)[1]["got"] == {
        "name": "body",
        "root": "hips",
        "skip": "weapon_r",
        "role": "hand_l=bone",
    }


def test_skin_bend_moves_the_sheet_where_it_is_wanted(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    drawn = tmp_path / "drawn.png"
    drawn.write_bytes(PNG)
    asked = []

    def bend(params: dict[str, Any]) -> dict[str, Any]:
        asked.append(params)
        return {"path": str(drawn), "width": 2880, "height": 1620, "pictured": [1]}

    one_maya(home, make_bridge, {"get_skin_bend": bend})
    target = tmp_path / "out" / "sheet.png"
    sheet = ["-o", str(target), "--size", "2880"]
    code, out, _ = run(capsys, "skin", "body", "--bend", *sheet)
    assert code == 0 and out["path"] == target.as_posix() and out["pictured"] == [1]
    assert asked[0]["image"] is True and asked[0]["max_size"] == 2880
    assert target.is_file() and not drawn.exists()


def test_skin_helpers_sends_the_kinds(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("helper_joints"))
    asked = run(capsys, "skin", "body", "--helpers", "elbow,twist", "--max", "5")[1]["got"]
    assert asked == {"name": "body", "kinds": "elbow,twist", "role": "", "max": 5, "free": ""}
    freed = run(capsys, "skin", "body", "--helpers", "twist", "--free", "wrist_l")[1]["got"]
    assert freed["free"] == "wrist_l"
    assert run(capsys, "skin", "body", "--helpers")[1]["got"]["kinds"] == "elbow,knee,twist"
    assert run(capsys, "skin", "body", "--helpers", "off")[1]["got"]["kinds"] == "off"


def test_skin_fix_sends_the_zone_and_what_may_pull_it(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("fix_skin"))
    asked = ["--fix", "shoulder_l:under+vtx:3", "--bones", "arm,chest", "--grow", "6", "--pin"]
    rest = ["vtx:1:2", "--mirror", "x", "--max", "4", "--role", "hand_l=bone", "--limit", "2"]
    assert run(capsys, "skin", "body", *asked, *rest)[1]["got"] == {
        "name": "body",
        "zone": "shoulder_l:under+vtx:3",
        "bones": "arm,chest",
        "grow": "6",
        "pin": "vtx:1:2",
        "free": "",
        "mirror": "x",
        "max": 4,
        "role": "hand_l=bone",
        "limit": 2,
    }


def test_skin_fold_reads_without_numbers_and_edits_with_them(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, {**echo("get_skin_fold"), **echo("fold_skin")})
    read = run(capsys, "skin", "body", "--fold", "knee_l", "--limit", "2")[1]["got"]
    assert read == {"name": "body", "joint": "knee_l", "role": "", "limit": 2}
    asked = ["--fold", "shin_l,shin_r", "--width", "1.2,0.8", "--inside", "0.5", "--shift=-0.2,0"]
    assert run(capsys, "skin", "body", *asked, "--mirror", "x", "--max", "6")[1]["got"] == {
        "name": "body",
        "joint": "shin_l,shin_r",
        "role": "",
        "limit": 0,
        "width": "1.2,0.8",
        "inside": "0.5",
        "shift": "-0.2,0",
        "mirror": "x",
        "max": 6,
        "free": "",
    }
    # A middle at the joint is a number too.
    assert run(capsys, "skin", "body", "--fold", "knee_l", "--shift", "0")[1]["got"]["shift"] == "0"


def test_skin_shape_takes_a_side_and_roles(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("shape_skin"))
    asked = ["--shape", "hip_l=squat", "--mirror", "x", "--role", "thigh_l=j3", "--limit", "4"]
    assert run(capsys, "skin", "body", *asked)[1]["got"] == {
        "name": "body",
        "shape": "hip_l=squat",
        "mirror": "x",
        "role": "thigh_l=j3",
        "limit": 4,
    }


def test_hand_work_is_freed_and_steps_are_done_again(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    edits = {**echo("bind_skin"), **echo("fix_skin"), **echo("fold_skin")}
    one_maya(home, make_bridge, {**edits, **echo("free_skin"), **echo("replay_skin")})
    free = ["--free", "shoulder_l"]
    assert run(capsys, "skin", "body", *free)[1]["got"] == {"name": "body", "zone": "shoulder_l"}
    for edit in (["--bind", "hips"], ["--fix", "knee_l"], ["--fold", "knee_l", "--width", "1"]):
        assert run(capsys, "skin", "body", *edit, *free)[1]["got"]["free"] == "shoulder_l"
    again = run(capsys, "skin", "new", "--replay", "body")[1]["got"]
    assert again == {"name": "new", "source": "body"}
    assert run(capsys, "skin", "new", "--replay")[1]["got"] == {"name": "new", "source": ""}


def test_bind_mirror_and_rebind_send_their_params(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    handlers = {**echo("set_pose"), **echo("mirror_node"), **echo("rebind_skin")}
    one_maya(home, make_bridge, {**handlers, **echo("orient_joints"), **echo("bind_skin")})
    assert run(capsys, "bones", "hand", "--orient=-zy", "--up", "z")[1] == {
        "got": {"names": "hand", "orient": "-zy", "up": "z"}
    }
    assert run(capsys, "bones", "fp_root", "--bind")[1] == {"got": {"names": "fp_root"}}
    assert run(capsys, "mirror", "hand_r", "--axis", "x=2", "--name", "left")[1] == {
        "got": {"name": "hand_r", "axis": "x=2", "new_name": "left"}
    }
    assert run(capsys, "skin", "body", "shirt", "--rebind", "--keep-shape")[1] == {
        "got": {"names": "body,shirt", "keep_shape": True}
    }
    assert run(capsys, "skin", "body", "--bind", "hips", "--skip", "gun,eye", "--max", "8")[1] == {
        "got": {"name": "body", "root": "hips", "skip": "gun,eye", "max": 8, "free": ""}
    }
    assert run(capsys, "skin", "body", "--bind")[1]["got"]["root"] == "auto"


@pytest.mark.parametrize(
    "argv",
    [
        ["bones", "hand", "--bind", "--axes"],
        ["bones", "hand", "--bind", "--orient", "world"],
        ["bones", "--rename", "{}_r"],
        ["skin", "hand", "--keep-shape"],
        ["skin", "--rebind"],
        ["skin", "hand", "--rebind", "--prune"],
        ["skin", "hand", "--rebind", "--max", "4"],
        ["bones", "hand", "--up", "z"],
        ["bones", "hand", "--orient", "world", "--axes"],
    ],
)
def test_skeleton_commands_refuse_flags_that_do_not_go_together(
    home: Path, make_bridge: BridgeFactory, capsys: Output, argv: list[str]
) -> None:
    bridge = one_maya(home, make_bridge, {**echo("set_pose"), **echo("rebind_skin")})
    assert main(argv) == commands.EXIT_USAGE
    assert bridge.requests == []
    capsys.readouterr()


def test_diff_draws_the_moves_or_says_why_not(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def picture(params: dict[str, Any]) -> dict[str, Any]:
        if params["name"] == "remeshed":
            return {"topology_changed": True, "note": "no picture"}
        made = tmp_path / "maya_diff.png"
        made.write_bytes(PNG)
        return {"path": str(made), "got": params}

    one_maya(home, make_bridge, {"diff_mesh": picture})
    target = tmp_path / "moved.png"
    drawn = run(capsys, "diff", "crate", "-o", str(target), "--views", "front")[1]
    assert drawn["got"]["image"] is True and drawn["got"]["views"] == "front"
    assert is_picture(target) and drawn["path"] == target.resolve().as_posix()
    assert run(capsys, "diff", "remeshed", "-o", str(tmp_path / "no.png"))[1]["note"]
    assert not (tmp_path / "no.png").exists()
    assert main(["diff", "crate", "--views", "front"]) == commands.EXIT_USAGE
    assert main(["diff", "crate", "--mark", "-o", str(target)]) == commands.EXIT_USAGE
    capsys.readouterr()


def test_diff_saves_the_skin_of_a_scene_and_compares_another(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    handlers = {**echo("save_skin_poses"), **echo("compare_skin_poses")}
    one_maya(home, make_bridge, handlers)
    path = str(tmp_path / "old.npz").replace("\\", "/")
    _, out, _ = run(
        capsys,
        "diff",
        "--save",
        "old.npz",
        "--clip",
        "walk,run",
        "--row",
        "a.tx=1",
        "--row",
        "b.tx=2",
    )
    assert out["got"] == {
        "names": "",
        "path": path,
        "frames": "",
        "clip": "walk,run",
        "poses": ["a.tx=1", "b.tx=2"],
    }
    _, out, _ = run(capsys, "diff", "body", "--against", "old.npz", "--limit", "3")
    assert out["got"] == {"names": "body", "path": path, "limit": 3, "image": False, "max_size": 0}


@pytest.mark.parametrize(
    "argv",
    [
        ("diff",),
        ("diff", "body", "--frames", "0:3"),
        ("diff", "body", "--row", "a.tx=1"),
        ("diff", "body", "--save", "old.json"),
        ("diff", "body", "--save", "old.npz", "-o", "x.png"),
        ("diff", "body", "--save", "old.npz", "--mark"),
        ("diff", "body", "--against", "old.npz", "--clip", "walk"),
        ("diff", "body", "--against", "old.npz", "--with", "a.tx=1"),
        ("diff", "body", "--against", "old.npz", "--views", "front"),
    ],
)
def test_diff_refuses_flags_that_do_not_go_together(argv: tuple[str, ...], capsys: Output) -> None:
    code, _, err = run(capsys, *argv)
    assert code == 2
    assert "hint: bmaya diff" in err


def test_clip_lists_or_edits(home: Path, make_bridge: BridgeFactory, capsys: Output) -> None:
    bridge = one_maya(home, make_bridge, {**echo("get_clips"), **echo("edit_clip")})
    assert run(capsys, "clip")[1] == {"got": {"name": "", "limit": 0}}
    assert run(capsys, "clip", "walk", "--add", "30", "--gap", "40")[1] == {
        "got": {
            "name": "walk",
            "add": "30",
            "set": "",
            "remove": False,
            "keys": False,
            "node": "",
            "gap": "40",
        }
    }
    assert run(capsys, "clip", "walk", "--add", "30", "--gap", "0")[1]["got"]["gap"] == "0"
    assert run(capsys, "clip", "walk", "--remove", "--keys")[1]["got"]["keys"] is True
    requests = len(bridge.requests)
    for argv in (
        ["clip", "walk", "--add", "30", "--remove"],
        ["clip", "walk", "--keys"],
        ["clip", "walk", "--set", "0:9", "--node", "x"],
        ["clip", "--add", "30"],
    ):
        assert main(argv) == commands.EXIT_USAGE, argv
    assert len(bridge.requests) == requests
    capsys.readouterr()


def test_topo_report_and_picture(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def picture(params: dict[str, Any]) -> dict[str, Any]:
        made = tmp_path / "maya_topo.png"
        made.write_bytes(PNG)
        return {"path": str(made), "got": params}

    one_maya(home, make_bridge, {"get_topology": picture})
    reply = run(capsys, "topo", "hand_r", "--ids", "--gap", "1.5")[1]
    assert reply["got"] == {
        "name": "hand_r",
        "ids": True,
        "gap": 1.5,
        "limit": 0,
        "image": False,
        "views": "",
        "max_size": 0,
        "tubes": "",
    }
    target = tmp_path / "out" / "loops.png"
    drawn = run(capsys, "topo", "hand_r", "-o", str(target), "--views", "front")[1]
    assert drawn["got"]["image"] is True and drawn["got"]["views"] == "front"
    assert is_picture(target) and drawn["path"] == target.resolve().as_posix()
    assert main(["topo", "hand_r", "--views", "front"]) == commands.EXIT_USAGE
    capsys.readouterr()


def test_lod_check_sends_levels_and_moves_the_sheet(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def picture(params: dict[str, Any]) -> dict[str, Any]:
        made = tmp_path / "maya_lod.png"
        made.write_bytes(PNG)
        return {"path": str(made), "got": params}

    one_maya(home, make_bridge, {"check_lods": picture})
    found = run(capsys, "lod", "rock_lod0")[1]
    assert found["got"] == {
        "name": "rock_lod0",
        "levels": "",
        "views": "",
        "limit": 0,
        "max_size": 0,
    }
    target = tmp_path / "out" / "lods.png"
    argv = ["lod", "rock", "rock_low", "rock_far", "-o", str(target), "--limit", "2"]
    named = run(capsys, *argv, "--views", "front,top", "--size", "900")[1]
    assert named["got"] == {
        "name": "rock",
        "levels": "rock_low,rock_far",
        "views": "front,top",
        "limit": 2.0,
        "max_size": 900,
    }
    assert is_picture(target) and named["path"] == target.resolve().as_posix()


def test_lod_make_sends_the_budget(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def picture(params: dict[str, Any]) -> dict[str, Any]:
        made = tmp_path / "maya_lod.png"
        made.write_bytes(PNG)
        return {"path": str(made), "got": params}

    bridge = one_maya(home, make_bridge, {"make_lods": picture})
    argv = ["lod", "rock", "--make", "--screens", "0.2,0.1", "--bones", "4,2", "--replace"]
    made = run(capsys, *argv)[1]["got"]
    assert made == {
        "name": "rock",
        "views": "",
        "limit": 0,
        "max_size": 0,
        "percent": "",
        "tris": "",
        "screens": "0.2,0.1",
        "bones": "4,2",
        "replace": True,
    }
    requests = len(bridge.requests)
    for wrong in (["lod", "rock", "rock_low", "--make"], ["lod", "rock", "--tris", "500"]):
        assert main(wrong) == commands.EXIT_USAGE, wrong
    assert main(["lod", "rock", "--make", "--with", "rock.tx=1"]) == commands.EXIT_USAGE
    assert len(bridge.requests) == requests
    capsys.readouterr()


def test_uv_report_compare_and_bake(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    one_maya(home, make_bridge, {**echo("get_uv"), **echo("bake_uv")})
    paint = tmp_path / "paint.png"
    report = run(capsys, "uv", "crate", "--texture", str(paint), "--size", "512")[1]["got"]
    assert report == {
        "name": "crate",
        "uv_set": "",
        "size": 512,
        "textures": [paint.resolve().as_posix()],
        "image": False,
    }
    fixture = Path(__file__).parents[1] / "fixtures" / "crate.fbx"
    filed = run(capsys, "uv", "crate", "--against", str(fixture))[1]["got"]
    assert filed["against"]["name"] == "crate" and len(filed["against"]["faces"]) == 6
    meshed = run(capsys, "uv", "crate", "--against", "crate_old")[1]["got"]
    assert meshed["against_mesh"] == "crate_old" and "against" not in meshed
    baked = run(capsys, "uv", "crate", "--bake", "position", "-o", str(tmp_path / "maps"))[1]
    assert baked["got"]["maps"] == "position"
    assert baked["got"]["folder"] == (tmp_path / "maps").resolve().as_posix()


def test_uv_unwrap_sends_the_seams(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    one_maya(home, make_bridge, echo("unwrap_uv"))
    plain = run(capsys, "uv", "crate", "--unwrap", "--set", "light")[1]["got"]
    assert plain == {
        "name": "crate",
        "seams": "",
        "uv_set": "light",
        "size": 0,
        "padding": None,
        "upright": False,
        "image": False,
    }
    typed = run(capsys, "uv", "crate", "--unwrap", "--seams", "e:1,4-9")[1]["got"]
    assert typed["seams"] == "e:1,4-9"
    listed = tmp_path / "seams.json"
    listed.write_text("[[0, 1], [1, 5]]", encoding="utf-8-sig")
    filed = run(capsys, "uv", "crate", "--unwrap", "--seams", str(listed))[1]["got"]
    assert filed["seams"] == [[0, 1], [1, 5]]
    roomy = run(capsys, "uv", "crate", "--unwrap", "--padding", "8", "--upright")[1]["got"]
    assert (roomy["padding"], roomy["upright"]) == (8, True)


def test_uv_pack_sends_the_meshes_and_factors(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("pack_uv"))
    plain = run(capsys, "uv", "crate", "--pack")[1]["got"]
    assert plain == {
        "names": "crate",
        "uv_set": "",
        "size": 0,
        "padding": None,
        "scale": [],
        "upright": False,
        "image": False,
    }
    options = ["--scale", "head=1.5", "--scale", "body:3=2", "--padding", "0.5", "--upright"]
    several = run(capsys, "uv", "head", "body", "--pack", *options)[1]["got"]
    assert several["names"] == "head,body"
    assert several["scale"] == ["head=1.5", "body:3=2"]
    assert (several["padding"], several["upright"]) == (0.5, True)


@pytest.mark.parametrize("text", [None, "[1, 2", '{"edges": [1]}'])
def test_uv_unwrap_refuses_a_bad_seams_file(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path, text: str | None
) -> None:
    bridge = one_maya(home, make_bridge, echo("unwrap_uv"))
    listed = tmp_path / "seams.json"
    if text is not None:
        listed.write_text(text, encoding="utf-8")
    assert main(["uv", "crate", "--unwrap", "--seams", str(listed)]) == commands.EXIT_ERROR
    assert "seams.json" in capsys.readouterr().err
    assert bridge.requests == []


@pytest.mark.parametrize(
    "argv",
    [
        ["uv", "crate", "--bake", "position"],
        ["uv", "crate", "--pose", "bind"],
        ["uv", "crate", "--bake", "position", "-o", "maps", "--texture", "a.png"],
        ["uv", "crate", "--seams", "auto"],
        ["uv", "crate", "--unwrap", "--bake", "position", "-o", "maps"],
        ["uv", "crate", "--unwrap", "--texture", "a.png"],
        ["uv", "crate", "--unwrap", "--against", "crate_old"],
        ["uv", "crate", "--unwrap", "--pose", "bind"],
        ["uv", "crate", "mug"],
        ["uv", "crate", "mug", "--unwrap"],
        ["uv", "crate", "--pack", "--unwrap"],
        ["uv", "crate", "--pack", "--seams", "auto"],
        ["uv", "crate", "--pack", "--bake", "position", "-o", "maps"],
        ["uv", "crate", "--pack", "--texture", "a.png"],
        ["uv", "crate", "--pack", "--against", "crate_old"],
        ["uv", "crate", "--pack", "--padding", "0"],
        ["uv", "crate", "--pack", "--padding", "nan"],
        ["uv", "crate", "--unwrap", "--scale", "3=2"],
        ["uv", "crate", "--padding", "8"],
        ["uv", "crate", "--scale", "3=2"],
        ["uv", "crate", "--upright"],
    ],
)
def test_uv_refuses_flags_that_do_not_go_together(
    home: Path, make_bridge: BridgeFactory, capsys: Output, argv: list[str]
) -> None:
    wire = ("get_uv", "bake_uv", "unwrap_uv", "pack_uv")
    bridge = one_maya(home, make_bridge, {name: echo(name)[name] for name in wire})
    assert main(argv) == commands.EXIT_USAGE
    assert bridge.requests == []
    capsys.readouterr()


def test_wrap_sends_free_and_symmetry(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("wrap_mesh"))
    plain = run(capsys, "wrap", "body", "scan")[1]["got"]
    assert plain["free"] == [] and plain["symmetry"] is False
    argv = ["wrap", "body", "scan", "--free", "a", "--free", "b", "--symmetry"]
    got = run(capsys, *argv)[1]["got"]
    assert got["free"] == ["a", "b"] and got["symmetry"] is True


def test_wrap_refuses_a_sheet_of_nothing_kept(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    bridge = one_maya(home, make_bridge, echo("wrap_mesh"))
    assert main(["wrap", "body", "scan", "--keep", "none", "-o", "x.png"]) == commands.EXIT_USAGE
    assert "--keep none gives numbers only" in capsys.readouterr().err
    assert bridge.requests == []


@pytest.mark.parametrize("flag", [["--free", "a"], ["--symmetry"], ["--feather", "5"]])
def test_wrap_points_refuse_wrap_only_flags(
    home: Path, make_bridge: BridgeFactory, capsys: Output, flag: list[str]
) -> None:
    bridge = one_maya(home, make_bridge, echo("wrap_points"))
    assert main(["wrap", "body", "scan", "--points", *flag]) == commands.EXIT_USAGE
    assert bridge.requests == []
    capsys.readouterr()


def test_file_status_asks_the_scene(home: Path, make_bridge: BridgeFactory, capsys: Output) -> None:
    bridge = one_maya(home, make_bridge, echo("scene_status"))
    assert run(capsys, "file", "status")[1] == {"got": {}}
    assert main(["file", "status", "x.ma"]) == commands.EXIT_USAGE
    assert [request["command"] for request in bridge.requests].count("scene_status") == 1
    capsys.readouterr()


def test_a_command_the_maya_module_lacks_asks_for_an_install(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, {})
    code, _, err = run(capsys, "skin")
    assert code == commands.EXIT_ERROR
    assert "run `bmaya install` and restart that Maya" in err


def test_expected_failure_goes_to_stderr_with_its_hint(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    def missing(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BridgeError", "No object named 'x' in the scene.", "Try `bmaya scene`.")

    one_maya(home, make_bridge, {"get_object_info": missing})
    code, out, err = run(capsys, "object", "x")
    assert code == commands.EXIT_ERROR
    assert out is None
    assert err == "error: No object named 'x' in the scene.\nhint: Try `bmaya scene`.\n"


def test_python_error_names_the_exception_and_what_was_printed(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    def fail(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("NameError", "name 'x' is not defined", "Line 2.", "made 2 cubes\n")

    one_maya(home, make_bridge, {"execute_maya_code": fail})
    code, _, err = run(capsys, "exec", "x")
    assert code == commands.EXIT_ERROR
    assert err == (
        "error: NameError: name 'x' is not defined\n"
        "hint: Line 2.\n"
        "printed before the error:\n"
        "made 2 cubes\n"
    )


def test_command_still_running_in_maya_exits_with_retry_code(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    def slow(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("Timeout", "'execute_maya_code' is still running.", "Do not resend.")

    one_maya(home, make_bridge, {"execute_maya_code": slow})
    code, _, err = run(capsys, "exec", "--wait", "0", "x")
    assert code == commands.EXIT_RETRY
    assert "hint: Do not resend." in err


def test_wait_tells_the_bridge_how_long_the_caller_waits(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    bridge = one_maya(home, make_bridge, {"get_scene_info": lambda params: {}})
    run(capsys, "scene", "--wait", "5")
    run(capsys, "scene")
    asked = [request for request in bridge.requests if request["command"] == "get_scene_info"]
    assert [request["wait"] for request in asked] == [5.0, 100.0]


def test_no_maya_and_no_autostart_explains_how_to_start_one(home: Path, capsys: Output) -> None:
    code, out, err = run(capsys, "scene")
    assert code == commands.EXIT_ERROR
    assert out is None
    assert err.startswith("error: No Maya with the bmaya bridge is running.")
    assert "bmaya start" in err


def test_maya_that_is_still_starting_exits_with_retry_code(
    home: Path, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BMAYA_AUTOSTART", "headless")
    monkeypatch.setattr(sessions, "LAUNCH_WAIT", 0.2)
    monkeypatch.setattr(commands, "Launcher", lambda *args, **options: FakeLauncher())
    code, _, err = run(capsys, "scene")
    assert code == commands.EXIT_RETRY
    assert "Run the command again in about 15 seconds" in err


def test_an_old_bridge_that_ignores_new_flags_is_named(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, {"get_model_views": lambda params: {"got": params}})
    code, _, err = run(capsys, "views", "a", "--with", "k.rz=9", "--row", "", "--fit", "k")
    assert code == commands.EXIT_ERROR
    assert "--at/--with, --row, --fit" in err and "bmaya install" in err


def test_wait_prints_the_late_result_and_keeps_asking_while_it_runs(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    answers = [FakeError("Timeout", "'x' is still running", "wait"), {"done": 1}]
    forgotten = []

    def late(params: dict[str, Any]) -> dict[str, Any]:
        if params.get("forget"):
            forgotten.append(True)
            return {}
        assert 0 <= params["wait"] <= sessions.LATE_STEP
        answer = answers.pop(0)
        if isinstance(answer, FakeError):
            raise answer
        return answer

    one_maya(home, make_bridge, {"late_result": late, "get_scene_info": lambda params: {}})
    run(capsys, "scene")
    code, out, _ = run(capsys, "wait", "--seconds", "5")
    assert (code, out, answers, forgotten) == (0, {"done": 1}, [], [True])
    state = json.loads((home / "clients" / "tester.json").read_text(encoding="utf-8"))
    assert list(state["last_command"].values()) == ["get_scene_info"]


def test_a_command_that_outruns_the_bridge_is_waited_for_until_wait(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    still = FakeError("Timeout", "'execute_maya_code' is still running", "wait")
    answers: list[Any] = [still, {"stdout": "built"}]
    asked: list[dict[str, Any]] = []

    def build(params: dict[str, Any]) -> dict[str, Any]:
        raise still

    def late(params: dict[str, Any]) -> dict[str, Any]:
        asked.append(params)
        if params.get("forget"):
            return {}
        answer = answers.pop(0)
        if isinstance(answer, FakeError):
            raise answer
        return answer

    one_maya(home, make_bridge, {"execute_maya_code": build, "late_result": late})
    code, out, _ = run(capsys, "exec", "--wait", "5", "build()")
    assert (code, out) == (0, {"stdout": "built"})
    assert asked[-1] == {"forget": True} and len(asked) == 3

    code, out, err = run(capsys, "exec", "--wait", "0", "build()")
    assert (code, out) == (commands.EXIT_RETRY, None)
    assert "still running" in err and len(asked) == 3


def test_a_command_still_running_when_the_wait_ends_is_not_forgotten(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    still = FakeError("Timeout", "'execute_maya_code' is still running", "wait")
    asked: list[dict[str, Any]] = []

    def build(params: dict[str, Any]) -> dict[str, Any]:
        raise still

    def late(params: dict[str, Any]) -> dict[str, Any]:
        asked.append(params)
        time.sleep(params.get("wait", 0))
        raise still

    one_maya(home, make_bridge, {"execute_maya_code": build, "late_result": late})
    code, _, err = run(capsys, "exec", "--wait", "0.3", "build()")
    assert code == commands.EXIT_RETRY and "still running" in err
    assert asked and not any(params.get("forget") for params in asked)


def test_sessions_never_starts_maya_and_names_the_caller(
    home: Path, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BMAYA_AUTOSTART", "headless")
    monkeypatch.setattr(commands, "Launcher", None)
    assert run(capsys, "sessions")[1] == {"sessions": [], "current": None, "client": "tester"}


def test_status_is_sessions_and_the_scene_of_the_picked_maya(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    assert "no Maya runs" in run(capsys, "status")[1]["note"]
    first = one_maya(home, make_bridge, {"scene_status": lambda params: {"same": True}})
    out = run(capsys, "status")[1]
    assert out["scene"] == {"same": True} and out["sessions"][0]["id"] == "111"
    make_bridge({"scene_status": lambda params: {"same": False}}).write_registry(home, 222)
    assert "several Mayas" in run(capsys, "status")[1]["note"]
    assert run(capsys, "status", "--session", "222")[1]["scene"] == {"same": False}
    first.busy = True
    busy = run(capsys, "status", "--session", "111")[1]
    assert "scene" not in busy and "bmaya wait" in busy["note"]
    assert "dialog" not in busy["sessions"][0]
    first.dialog = "Save changes?"
    assert run(capsys, "status", "--session", "111")[1]["sessions"][0]["dialog"] == "Save changes?"
    assert run(capsys, "sessions")[1]["sessions"][0]["dialog"] == "Save changes?"


def test_use_is_remembered_by_later_commands(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    make_bridge({"get_scene_info": lambda params: {"who": "a"}}).write_registry(home, 111)
    make_bridge({"get_scene_info": lambda params: {"who": "b"}}).write_registry(home, 222)
    code, _, err = run(capsys, "scene")
    assert code == commands.EXIT_ERROR
    assert "bmaya use ID" in err
    chosen = run(capsys, "use", "222")[1]
    assert (chosen["id"], chosen["current"]) == ("222", True)
    assert run(capsys, "scene")[1] == {"who": "b"}
    assert run(capsys, "scene", "--session", "111")[1] == {"who": "a"}
    assert run(capsys, "--session", "111", "scene")[1] == {"who": "a"}
    assert run(capsys, "sessions")[1]["current"] == "222"
    assert run(capsys, "scene", "--client", "someone-else")[0] == commands.EXIT_ERROR


def test_start_waits_for_the_new_maya_and_makes_it_current(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: Output,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[tuple[str, str]] = []

    def launcher(launcher_home: Path, mode: str, scene: str = "") -> FakeLauncher:
        made.append((mode, scene))
        fake = FakeLauncher()
        fake.bridge = make_bridge({"get_scene_info": lambda params: {"who": "new"}})
        fake.home = launcher_home
        return fake

    monkeypatch.setattr(commands, "Launcher", launcher)
    make_bridge().write_registry(home, 111)
    scene = tmp_path / "barrel.ma"
    scene.write_text("", encoding="utf-8")
    code, out, _ = run(capsys, "start", "--scene", str(scene))
    assert code == 0
    assert (out["id"], out["current"]) == ("555", True)
    assert made == [("headless", scene.resolve().as_posix())]
    monkeypatch.setattr(commands, "Launcher", None)
    assert run(capsys, "scene")[1] == {"who": "new"}

    code, _, err = run(capsys, "start", "--gui", "--scene", str(tmp_path / "missing.ma"))
    assert code == commands.EXIT_ERROR
    assert "Scene file not found" in err


def test_stop_ends_the_maya_and_forgets_it(
    home: Path, make_bridge: BridgeFactory, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    reply = {"stopped": True, "scene": "untitled", "modified": True}
    bridge = one_maya(home, make_bridge, {"stop": lambda params: reply})
    monkeypatch.setattr(commands, "pid_alive", lambda pid: False)
    run(capsys, "use", "111")
    code, out, _ = run(capsys, "stop", "--force")
    assert code == 0
    assert out == {"stopped": "111", "scene": "untitled", "modified": True, "exited": True}
    assert bridge.requests[-1]["params"] == {"force": True, "discard": False}
    assert json.loads((home / "clients" / "tester.json").read_text(encoding="utf-8")) == {
        "current": None,
        "last_used": None,
        "last_command": {},
        "told": {},
    }


def test_stop_passes_discard_on(
    home: Path, make_bridge: BridgeFactory, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = {"scene": "untitled", "compared": False}
    reply = {"stopped": True, "scene": "untitled", "modified": True, "discarded": gone}
    bridge = one_maya(home, make_bridge, {"stop": lambda params: reply})
    monkeypatch.setattr(commands, "pid_alive", lambda pid: False)
    code, out, _ = run(capsys, "stop", "111", "--discard")
    assert code == 0 and out["discarded"] == gone
    assert bridge.requests[-1]["params"] == {"force": False, "discard": True}


@pytest.mark.parametrize(
    "argv",
    [
        ["stop", "--discard", "--force"],
        ["stop", "--discard", "--kill"],
        ["file", "new", "--discard", "--force"],
        ["file", "status", "--discard"],
    ],
)
def test_discard_takes_no_second_way_out(
    home: Path, make_bridge: BridgeFactory, capsys: Output, argv: list[str]
) -> None:
    bridge = one_maya(home, make_bridge, {"stop": lambda params: {}})
    try:
        code = main(argv)
    except SystemExit as exit_:
        code = exit_.code
    assert code == commands.EXIT_USAGE
    assert "--discard" in capsys.readouterr().err
    assert not [request for request in bridge.requests if request["command"] != "ping"]


def test_stop_refusal_is_passed_on(home: Path, make_bridge: BridgeFactory, capsys: Output) -> None:
    def refuse(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BridgeError", "This Maya has a window.", "Ask the user to close it.")

    one_maya(home, make_bridge, {"stop": refuse})
    code, out, err = run(capsys, "stop", "111")
    assert code == commands.EXIT_ERROR
    assert out is None
    assert "hint: Ask the user to close it." in err


def test_guide_and_help_cover_every_command(capsys: Output) -> None:
    assert main(["guide"]) == 0
    core = capsys.readouterr().out
    assert core.startswith("# Driving Maya with bmaya")
    assert len(core) < 7000
    for topic in TOPICS:
        assert f"- `{topic}`:" in core
    assert main(["guide", "all"]) == 0
    guide = capsys.readouterr().out
    assert guide.startswith(core)
    assert main([]) == 0
    overview = capsys.readouterr().out
    assert "bmaya guide" in overview
    assert "exit codes" in overview
    actions = build_parser()._subparsers._group_actions[0]  # type: ignore[union-attr]
    for name, command in actions.choices.items():  # type: ignore[union-attr]
        assert f"    {name} " in overview
        if command.epilog:
            assert f"bmaya {name}" in command.epilog
    for name in ("scene", "object", "exec", "shot", "audit", "anim", "export", "inspect", "file"):
        assert f"bmaya {name}" in guide
    for name in ("undo", "motion", "rig", "playblast", "skin", "bones", "mirror", "clip"):
        assert f"bmaya {name}" in guide
    for name in ("views", "diff", "remesh", "reduce", "cleanup", "topo", "uv", "ao"):
        assert f"bmaya {name}" in guide
    for usage in ("bmaya file status", "--compare mark", "bmaya diff crate -o"):
        assert usage in guide
    for name in ("status", "sessions", "use", "start", "stop"):
        assert f"bmaya {name}" in guide


def test_bad_arguments_exit_with_usage_code() -> None:
    for argv in (
        ["reinstall"],
        ["file", "rename"],
        ["undo", "many"],
        ["object"],
        ["shot", "--frames", "1", "--clip", "walk"],
    ):
        with pytest.raises(SystemExit) as info:
            main(argv)
        assert info.value.code == commands.EXIT_USAGE


def test_bridge_error_types_match_the_bridge() -> None:
    assert commands.BRIDGE_ERROR_TYPES == BRIDGE_ERROR_TYPES


def test_caller_is_told_when_its_command_started_maya(
    home: Path, make_bridge: BridgeFactory, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    def launcher(launcher_home: Path, mode: str) -> FakeLauncher:
        fake = FakeLauncher()
        fake.bridge = make_bridge({"get_scene_info": lambda params: {"total": 0}})
        fake.home = launcher_home
        return fake

    monkeypatch.setenv("BMAYA_AUTOSTART", "headless")
    monkeypatch.setattr(commands, "Launcher", launcher)
    code, out, err = run(capsys, "scene")
    assert (code, out) == (0, {"total": 0})
    assert err.startswith("note: no Maya was running, so session 555 was started")
    assert "bmaya stop" in err
    assert run(capsys, "scene") == (0, {"total": 0}, "")


def refusal_log(home: Path) -> list[dict[str, Any]]:
    log = home / "logs" / "refused.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_what_maya_was_sent_is_not_logged_as_refused(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def fail(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("BridgeError", "No node 'hero_secret'.")

    def old_bridge(params: dict[str, Any]) -> dict[str, Any]:
        return {"imported": {}}

    one_maya(home, make_bridge, {"get_object_info": fail, "scene_file": old_bridge})
    steps = tmp_path / "steps.txt"
    steps.write_text("object hero_secret\n", encoding="utf-8")
    assert run(capsys, "object", "hero_secret")[0] == commands.EXIT_ERROR
    assert run(capsys, "batch", "-f", str(steps))[0] == commands.EXIT_ERROR
    # Maya ran the import; only the command line is unhappy with its reply.
    assert run(capsys, "file", "import", "a.fbx", "--namespace", "src")[0] == commands.EXIT_ERROR
    assert refusal_log(home) == []


def test_refusals_around_a_live_maya_are_logged_without_its_scene(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, {})
    assert run(capsys, "scene")[0] == commands.EXIT_ERROR
    make_bridge({}).write_registry(home, 222)
    assert run(capsys, "scene")[0] == commands.EXIT_ERROR
    assert [(r["command"], r["kind"], r["message"]) for r in refusal_log(home)] == [
        ("scene", "bridge", "UnknownCommand"),
        ("scene", "session", "several Maya sessions, none picked"),
    ]
    assert "hero" not in (home / "logs" / "refused.log").read_text(encoding="utf-8")


def sent_uses(bridge: FakeBridge) -> list[list[str] | None]:
    return [request.get("uses") for request in bridge.requests if request["command"] != "ping"]


def test_exec_sends_its_options_and_kinds_but_none_of_the_code(
    home: Path, make_bridge: BridgeFactory, tmp_path: Path
) -> None:
    bridge = one_maya(home, make_bridge, echo("execute_maya_code"))
    script = tmp_path / "secret.py"
    script.write_text("cmds.polyAutoProjection('secret')", encoding="utf-8")
    assert main(["exec", "-f", str(script)]) == 0
    assert sent_uses(bridge) == [["exec", "exec --file", "exec: uv"]]


def test_a_command_that_asks_maya_twice_counts_once(home: Path, make_bridge: BridgeFactory) -> None:
    bridge = one_maya(home, make_bridge, echo("get_scene_info"))
    args = build_parser().parse_args(["scene"])
    args.started = time.monotonic()
    commands.call(args, "get_scene_info", {})
    commands.call(args, "get_scene_info", {})
    assert sent_uses(bridge) == [["scene"], None]


OPENING = "cmds.file('secret.ma', open=True, force=True)\ncmds.viewFit()"


def test_exec_notes_the_ready_command_once_per_kind_and_maya(
    home: Path, make_bridge: BridgeFactory, capsys: Output
) -> None:
    one_maya(home, make_bridge, echo("execute_maya_code"))
    plain = run(capsys, "exec", "result = 1")
    first = run(capsys, "exec", OPENING)
    second = run(capsys, "exec", OPENING)
    third = run(capsys, "exec", OPENING)
    assert [code for code, _, _ in (plain, first, second, third)] == [0, 0, 0, 0]
    assert plain[2] == "" and third[2] == ""
    assert first[2].startswith("note: `bmaya file open PATH`") and first[2].count("\n") == 1
    assert second[2].startswith("note: `bmaya shot --camera") and second[2].count("\n") == 1
    assert first[1] == second[1] == third[1]
    assert first[1] == {"got": {"code": OPENING}}
    assert "secret" not in first[2] + second[2]
    assert "secret" not in (home / "clients" / "tester.json").read_text(encoding="utf-8")


def test_another_maya_is_told_again_and_a_failed_script_is_not(
    home: Path, make_bridge: BridgeFactory, capsys: Output, tmp_path: Path
) -> None:
    def fail(params: dict[str, Any]) -> dict[str, Any]:
        raise FakeError("RuntimeError", "boom")

    one_maya(home, make_bridge, {"execute_maya_code": fail})
    make_bridge(echo("execute_maya_code")).write_registry(home, 222)
    make_bridge(echo("execute_maya_code")).write_registry(home, 333)
    script = tmp_path / "open.py"
    script.write_text(OPENING, encoding="utf-8")

    failed = run(capsys, "exec", "--session", "111", OPENING)
    assert failed[0] == commands.EXIT_ERROR and "note:" not in failed[2]
    for session in ("222", "333"):
        told = run(capsys, "exec", "--session", session, "-f", str(script))
        assert told[2].startswith("note: `bmaya file open PATH`")
