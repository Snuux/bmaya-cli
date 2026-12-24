import pytest

from bmaya_cli.batch import parse_steps
from bmaya_cli.cli import build_parser
from bmaya_cli.execkinds import KINDS, kinds

SECRET = "secret-hero"


@pytest.mark.parametrize(
    ("argv", "uses"),
    [
        (["shot"], ["shot"]),
        (
            ["shot", f"--camera={SECRET}", "-o", f"C:/{SECRET}.png", "--size", "640x480"],
            ["shot", "shot --camera", "shot --output", "shot --size"],
        ),
        (["shot", "--cam", SECRET, f"-o{SECRET}.png"], ["shot", "shot --camera", "shot --output"]),
        (
            ["--client", SECRET, "--wait=5", "views", "--no-w", SECRET, "--sess", "1"],
            ["views", "views --no-wire"],
        ),
        (["exec", "-c", f"-{SECRET} = 1"], ["exec"]),
        (["exec", f"--fi={SECRET}.py"], ["exec", "exec --file"]),
        (["object", "--", f"--{SECRET}"], ["object"]),
        (
            ["motion", "hips", "--frames=-5:5"],
            ["motion", "motion --frames"],
        ),
        (["status"], []),
        (["logs", "--stats"], []),
    ],
)
def test_uses_hold_the_command_and_option_names_of_the_parser_only(
    argv: list[str], uses: list[str]
) -> None:
    found = build_parser().parse_args(argv).uses
    assert found == uses
    assert not any(SECRET in tag for tag in found)


def test_each_line_of_a_batch_has_its_own_uses() -> None:
    steps = parse_steps(f"scene --query {SECRET}\nshot --fit={SECRET}\n", ["--wait", "5"])
    assert [step.args.uses for step in steps] == [
        ["scene", "scene --query"],
        ["shot", "shot --fit"],
    ]


@pytest.mark.parametrize(
    ("code", "found"),
    [
        (f"cmds.polyAutoProjection('{SECRET}.f[*]')\ncmds.polyEditUV(u=1)", ["uv"]),
        (
            f"m = cmds.shadingNode('lambert', asShader=True, n='{SECRET}')\n"
            "cmds.sets(e=True, forceElement=sg)",
            ["materials"],
        ),
        ("mc.skinPercent(skin, vtx, tv=[(j, 1)])\ncmds.setAttr(j + '.rx', 1)", ["skin"]),
        ("cube = cmds.polyCube()[0]\ncmds.polyExtrudeFacet(cube)", ["mesh edits", "build mesh"]),
        ("cmds.setKeyframe('a.tx')\ncmds.file(save=True)", ["keys", "files"]),
        ("cmds.playblast(f='x')\ncmds.joint(p=(0, 0, 0))", ["joints", "pictures"]),
        ("cmds.blendShape(a, b)", ["blend shapes"]),
        ("fn = om.MFnMesh(path)\nresult = len(fn.getPoints())", ["mesh reading"]),
        (f"result = cmds.ls('{SECRET}')", ["attributes and names"]),
        (f"result = {SECRET!r}", []),
    ],
)
def test_exec_kinds_are_names_from_the_table(code: str, found: list[str]) -> None:
    assert kinds(code) == found
    assert set(found) <= set(KINDS)


def test_every_command_of_an_exec_kind_exists() -> None:
    commands = build_parser().commands
    for _, command in KINDS.values():
        if command:
            name, _, option = command.partition(" ")
            assert name in commands
            assert not option or option in commands[name]._option_string_actions
