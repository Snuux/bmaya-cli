"""What a caller must not miss stands before the lists that grow with the model: agents cut
a long reply by its length."""

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import BridgeFactory
from test_commands import PNG, one_maya

from bmaya_cli.cli import main
from bmaya_cli.replies import lead_first

LISTED = {"items": [{"name": f"part{number}"} for number in range(12)], "shown": 12, "total": 12}
ISSUES = ["3 faces have no UVs"]
WORST = [{"place": "knee_l", "score": 41}]

# Replies as the bridge sends them, in its own order: argv, wire command, reply, what leads.
REPLIES: list[tuple[list[str], str, dict[str, Any], list[str]]] = [
    (
        ["views", "body"],
        "get_model_views",
        {"width": 4, "parts": LISTED, "breaks": {"items": WORST}, "note": "one part is hidden"},
        ["path", "note", "breaks"],
    ),
    (
        ["audit"],
        "audit_mesh",
        {
            "source": "scene",
            "meshes": [{"name": "body", "verts": 8, "materials": LISTED, "issues": ISSUES}],
            "shown": 1,
            "total": 1,
            "totals": {"with_issues": 1},
            "next": "bmaya cleanup body",
        },
        ["totals", "next"],
    ),
    (
        ["skin", "body"],
        "get_skin_info",
        {
            "source": "names",
            "meshes": [{"name": "body", "influences": LISTED, "issues": ISSUES}],
            "issues": ISSUES,
            "next": "bmaya skin body --prune 0.01",
        },
        ["issues", "next"],
    ),
    (
        ["skin", "body", "--check"],
        "check_skin",
        {"name": "body", "joints": 46, "worst": WORST, "next": "fix", "issues": ISSUES},
        ["name", "issues", "next", "worst"],
    ),
    (
        ["skin", "body", "--bend"],
        "get_skin_bend",
        {"name": "body", "joints": LISTED, "places": LISTED, "worst": WORST, "next": "fix"},
        ["name", "next", "worst"],
    ),
    (
        ["skin", "shirt", "--bend", "--over", "body"],
        "check_clothes",
        {"name": "shirt", "worst": WORST, "watched": {}, "next": "fix", "issues": ISSUES},
        ["name", "issues", "next", "worst"],
    ),
    (
        ["uv", "body"],
        "get_uv",
        {"name": "body", "sets": [], "shells": LISTED, "textures": LISTED, "issues": ISSUES},
        ["name", "issues"],
    ),
    (
        ["diff", "body"],
        "diff_mesh",
        {"name": "body", "before": {}, "moved_box": {}, "uv": LISTED, "note": "n", "next": "undo"},
        ["name", "note", "next"],
    ),
    (
        ["topo", "body"],
        "get_topology",
        {"name": "body", "loops": LISTED, "tubes": LISTED, "issues": ISSUES, "note": "cut"},
        ["name", "issues", "note"],
    ),
    (
        ["lod", "body"],
        "check_lods",
        {
            "source": {"name": "body"},
            "levels": [{"name": "body_LOD1", "shift": {"front": 3}, "worst": "front"}],
            "issues": ISSUES,
            "note": "n",
            "next": "look",
        },
        ["path", "issues", "note", "next"],
    ),
    (
        ["wrap", "base", "scan"],
        "wrap_mesh",
        {
            "seconds": 2,
            "quality": {"far": LISTED},
            "ok": False,
            "problems": WORST,
            "fixes": [{"kind": "far", "do": "pin it"}],
            "riding": LISTED,
            "hint": "look at the picture",
        },
        ["ok", "problems", "fixes", "hint"],
    ),
]


@pytest.mark.parametrize(("argv", "command", "reply", "lead"), REPLIES)
def test_what_matters_stands_before_the_lists(
    home: Path,
    make_bridge: BridgeFactory,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argv: list[str],
    command: str,
    reply: dict[str, Any],
    lead: list[str],
) -> None:
    monkeypatch.setenv("BMAYA_AUTOSTART", "off")
    if "path" in lead:
        drawn = tmp_path / "from-maya.png"
        drawn.write_bytes(PNG)
        reply = {**reply, "path": str(drawn)}
    one_maya(home, make_bridge, {command: lambda params: reply})
    assert main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    assert list(printed)[: len(lead)] == lead
    assert {**printed, "path": ""} == {**reply, "path": ""}
    for entry in [*printed.get("meshes", []), *printed.get("levels", [])]:
        assert list(entry)[:2] in (["name", "issues"], ["name", "worst"])


def test_a_reply_keeps_its_values_and_what_a_script_returned() -> None:
    script = {"stdout": "", "result": {"verts": 8, "name": "crate", "issues": []}}
    assert json.dumps(lead_first(script)) == json.dumps(script)
    assert lead_first([{"b": 1, "issues": [3, 1, 2]}]) == [{"issues": [3, 1, 2], "b": 1}]
