"""The mesh data file: `export FILE.json`."""

from __future__ import annotations

from collections.abc import Callable

from harness import WORK_DIR, call, expect_error
from maya import cmds


def cleared(*patterns: str) -> None:
    found = cmds.ls(*patterns)
    if found:
        cmds.delete(found)


def check_refusals() -> str:
    cube = cmds.polyCube(name="meshfile_cube")[0]
    try:
        cmds.select(clear=True)
        expect_error(
            "export_mesh",
            "Nothing is selected",
            path=str(WORK_DIR / "no.json"),
            selection_only=True,
        )
        expect_error("export_mesh", "No meshes", path=str(WORK_DIR / "no.json"), names="persp")
        assert not (WORK_DIR / "no.json").exists()
        group = cmds.group(cube, name="meshfile_group")
        other = cmds.polyCube(name="meshfile_other")[0]
        cmds.parent(other, group)
        reply = call("export_mesh", path=str(WORK_DIR / "two.json"), names=group)
        assert reply["meshes"]["total"] == 2, reply
        return "a group saves both meshes; nothing to save is refused"
    finally:
        cleared("meshfile_*")


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("export_mesh", check_refusals),
]
