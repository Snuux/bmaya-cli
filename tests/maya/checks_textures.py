"""Texture paths: listing them and moving them to another folder."""

from __future__ import annotations

import os
from collections.abc import Callable

from harness import WORK_DIR, assert_read_only, call, expect_error
from maya import cmds


def texture(name: str, path: str) -> str:
    node = cmds.shadingNode("file", asTexture=True, name=name)
    cmds.setAttr(node + ".fileTextureName", path, type="string")
    return node


def paths() -> dict[str, str]:
    items = call("get_textures")["textures"]["items"]
    return {item["node"]: item["path"] for item in items}


def check_get_textures() -> str:
    cmds.file(new=True, force=True)
    here = WORK_DIR / "here.png"
    here.write_bytes(b"x")
    texture("one", here.as_posix())
    texture("gone", "C:/nowhere/x.png")
    os.environ["BMAYA_CHECK_TEX"] = WORK_DIR.as_posix()
    texture("variable", "$BMAYA_CHECK_TEX/here.png")
    try:
        whole = assert_read_only("get_textures")
        assert whole["textures"]["total"] == 3 and whole["missing"] == 1, whole
        report = assert_read_only("get_textures", missing=True)
        items = report["textures"]["items"]
        assert [item["node"] for item in items] == ["gone"] and not items[0]["found"], report
        expect_error("get_textures", "No file texture node", names="lambert1")
    finally:
        del os.environ["BMAYA_CHECK_TEX"]
        cmds.file(new=True, force=True)
    return "3 nodes, 1 not on disk, a path with a variable found"


def check_edit_textures() -> str:
    from bmaya_bridge.handlers._qt import qt_gui

    cmds.file(new=True, force=True)
    old = (WORK_DIR / "Tex").as_posix()
    new = (WORK_DIR / "tex_new").as_posix()
    for folder, names in (("Tex", ("a", "b.1001")), ("Tex_2", ("c",)), ("tex_new", ("a",))):
        (WORK_DIR / folder).mkdir()
        for name in names:
            image = qt_gui().QImage(4, 4, qt_gui().QImage.Format_RGB32)
            image.fill(0)
            assert image.save(str(WORK_DIR / folder / f"{name}.png"))
    texture("one", f"{old}/a.png")
    texture("tiles", f"{old}/b.<UDIM>.png")
    texture("near", f"{old}_2/c.png")
    texture("gone", "C:/nowhere/x.png")
    cmds.setAttr("one.colorSpace", "Raw", type="string")
    before = paths()
    try:
        expect_error("edit_textures", "b.<UDIM>.png", old=old, new=new)
        assert paths() == before

        (WORK_DIR / "tex_new" / "b.1001.png").write_bytes(b"x")
        backslashes = old.lower().replace("/", "\\") + "\\"
        changed = call("edit_textures", old=backslashes, new=new)["changed"]
        assert changed["total"] == 2, changed
        moved = {**before, "one": f"{new}/a.png", "tiles": f"{new}/b.<UDIM>.png"}
        assert paths() == moved, paths()
        assert cmds.getAttr("one.colorSpace") == "Raw"
        cmds.undo()
        assert paths() == before and cmds.getAttr("one.colorSpace") == "Raw"

        held = {"set": [f"one.fileTextureName={new}/a.png"]}
        call("get_object_info", name="near", state=held)
        assert paths() == before and cmds.getAttr("one.colorSpace") == "Raw"

        call("edit_textures", names="gone", new=f"{new}/a.png")
        assert paths() == {**before, "gone": f"{new}/a.png"}, paths()

        cmds.setAttr("one.fileTextureName", lock=True)
        expect_error("edit_textures", "locked", old=old, new=new)
        assert paths()["tiles"] == before["tiles"]
        expect_error("edit_textures", "No texture path", old="C:/other", new=new)
    finally:
        cmds.file(new=True, force=True)
    return "folder moved with tiles, neighbour folder kept, missing and locked refused, undo"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("get_textures", check_get_textures),
    ("edit_textures", check_edit_textures),
]
