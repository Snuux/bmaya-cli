"""`object` with several names or a wildcard: a short entry per node."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from harness import assert_read_only, call, expect_error
from maya import cmds

CUBE = {"type": "mesh", "verts": 8, "tris": 12}


def scene() -> None:
    """crate and barrel in the root, three cubes in group_a, one of them hidden by itself,
    two under a hidden group, one on a hidden layer."""
    cmds.file(new=True, force=True)
    cmds.polyCube(name="crate", width=2, height=2, depth=2)
    cmds.polyCube(name="barrel")
    parts = [cmds.polyCube(name=f"part{number}")[0] for number in (1, 2, 3)]
    cmds.setAttr("part2.translateX", 4)
    cmds.group(parts, name="group_a")
    cmds.setAttr("part3.visibility", False)
    cmds.polyCube(name="deep")
    cmds.group(cmds.group("deep", name="inner"), name="off_group")
    cmds.setAttr("off_group.visibility", False)
    cmds.polyCube(name="layered")
    cmds.group("layered", name="layered_group")
    cmds.createDisplayLayer("layered_group", name="props_layer", noRecurse=True)
    cmds.setAttr("props_layer.visibility", False)
    cmds.select("crate")


def entries(*names: str, **params: object) -> dict[str, dict[str, Any]]:
    reply = assert_read_only("get_object_info", names=list(names), **params)
    return {entry["name"]: entry for entry in reply["nodes"]}


def check_several() -> str:
    scene()
    reply = assert_read_only("get_object_info", names=["crate", "barrel", "group_a", "persp"])
    assert (reply["shown"], reply["total"]) == (4, 4), reply
    assert list(reply) == ["shown", "total", "nodes"], list(reply)
    crate, barrel, group, camera = reply["nodes"]
    assert crate == {"name": "crate", **CUBE, "bbox": [-1, -1, -1, 1, 1, 1]}, crate
    assert barrel["name"] == "barrel", barrel
    assert group == {
        "name": "group_a",
        "type": "group",
        "meshes": 3,
        "verts": 24,
        "tris": 36,
        "bbox": [-0.5, -0.5, -0.5, 4.5, 0.5, 0.5],
    }, group
    assert camera["type"] == "camera" and "verts" not in camera, camera

    instance = cmds.instance("crate", name="crate_again")[0]
    cmds.group("crate", instance, name="pair")
    found = entries("pair", "|pair|crate")
    assert (found["pair"]["meshes"], found["pair"]["verts"]) == (2, 16), found
    assert found["crate"]["verts"] == 8, found
    return "an entry per name, in the asked order; a group sums its meshes, instances each"


def check_hidden() -> str:
    scene()
    found = entries("part1", "part3", "deep", "deepShape", "layered", "layered_group")
    assert "visible" not in found["part1"] and "hidden_by" not in found["part1"], found
    assert found["part3"]["visible"] is False and "hidden_by" not in found["part3"], found
    assert found["deep"]["hidden_by"] == "parent off_group", found["deep"]
    assert "visible" not in found["deep"], found["deep"]
    assert found["deepShape"]["hidden_by"] == "parent off_group", found["deepShape"]
    assert found["layered"]["hidden_by"] == "layer props_layer", found["layered"]
    assert found["layered_group"]["hidden_by"] == "layer props_layer", found["layered_group"]

    cmds.setAttr("crateShape.visibility", False)
    cmds.setAttr("barrel.overrideEnabled", True)
    cmds.setAttr("barrel.overrideVisibility", False)
    cmds.setAttr("part1.lodVisibility", False)
    found = entries("crate", "barrel", "part1")
    assert found["crate"]["hidden_by"] == "shape crateShape", found
    assert found["barrel"]["hidden_by"] == "drawing override", found
    assert found["part1"]["hidden_by"] == "lodVisibility", found
    return "own visibility, a parent, a layer, the shape, overrides"


def check_wildcards() -> str:
    scene()
    reply = assert_read_only("get_object_info", names=["part*", "crate"])
    assert [entry["name"] for entry in reply["nodes"]] == [
        "part1",
        "part2",
        "part3",
        "crate",
    ], reply

    full = call("get_object_info", name="crate")
    one = assert_read_only("get_object_info", names=["crat?"])
    assert one == full, one
    assert assert_read_only("get_object_info", names=["crate*", "crate"]) == full

    cmds.shadingNode("lambert", asShader=True, name="part_paint")
    reply = assert_read_only("get_object_info", names=["part*"])
    assert reply["total"] == 3 and "outside the hierarchy" in reply["note"], reply
    only = assert_read_only("get_object_info", names=["part_paint*"])
    assert only["name"] == "part_paint", only
    return "shapes not listed twice; one match gives the full reply; materials left out"


def check_missing_and_limit() -> str:
    scene()
    reply = assert_read_only("get_object_info", names=["crate", "nope", "barrel", "gone*"])
    assert reply["missing"] == ["nope", "gone*"] and reply["total"] == 2, reply

    reply = assert_read_only("get_object_info", names=["part1", "nope"])
    assert reply["missing"] == ["nope"] and reply["mesh"]["verts"] == 8, reply

    reply = assert_read_only("get_object_info", names=["part*", "crate"], limit=2)
    assert (reply["shown"], reply["total"], len(reply["nodes"])) == (2, 4, 2), reply

    expect_error("get_object_info", "bmaya scene --query nope", names=["nope*", "gone"])

    cmds.polyCube(name="part1")
    assert len(entries("part1", "crate")) == 3
    expect_error("get_object_info", "full path", name="part1")
    return "missing names are listed, the rest stays; limit; nothing matched is refused"


def check_held() -> str:
    scene()
    held = {"set": ["crate.translateY=5", "off_group.visibility=on"]}
    found = entries("crate", "deep", state=held)
    assert found["crate"]["bbox"][1] == 4 and "hidden_by" not in found["deep"], found
    assert cmds.getAttr("crate.translateY") == 0
    assert not cmds.getAttr("off_group.visibility")
    return "--with holds its values for several nodes"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("object several", check_several),
    ("object hidden", check_hidden),
    ("object wildcards", check_wildcards),
    ("object missing and limit", check_missing_and_limit),
    ("object held", check_held),
]
