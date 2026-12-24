from __future__ import annotations

from typing import Any

from maya import cmds

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _material, _offscreen
from bmaya_bridge.handlers._common import bool_param, int_param, listing, text_param

LIST_LIMIT = 50
MISSING_SHOWN = 5


def file_nodes(names: str) -> list[str]:
    if not names:
        return cmds.ls(type="file") or []
    found = []
    for name in filter(None, (part.strip() for part in names.split(","))):
        nodes = cmds.ls(name, type="file")
        if not nodes:
            raise BridgeError(
                f"No file texture node named '{name}'.",
                hint="`bmaya scene --textures` lists the file texture nodes and their paths.",
            )
        found += nodes
    return list(dict.fromkeys(found))


def get_textures(params: dict[str, Any]) -> dict[str, Any]:
    items = []
    missing = 0
    for node in file_nodes(text_param(params, "names")):
        found = bool(_offscreen.texture_files(node))
        missing += not found
        if found and bool_param(params, "missing"):
            continue
        items.append(
            {
                "node": node,
                "path": _material.texture_path(node),
                "found": found,
                "color_space": cmds.getAttr(node + ".colorSpace"),
            }
        )
    limit = int_param(params, "limit", LIST_LIMIT, 1, 500)
    return {"textures": listing(items, limit), "missing": missing}


def replaced(path: str, old: str, new: str) -> str:
    """The path with its leading folder, or the whole file, changed; "" when it is elsewhere."""
    if path.lower() == old.lower():
        return new
    if path.lower().startswith(old.lower() + "/"):
        return new + path[len(old) :]
    return ""


def planned(nodes: list[str], old: str, new: str) -> dict[str, tuple[str, str]]:
    moves = {}
    for node in nodes:
        path = _material.texture_path(node)
        target = replaced(path, old, new) if old else new
        if target and target != path:
            moves[node] = (path, target)
    return moves


def refuse_missing(moves: dict[str, tuple[str, str]]) -> None:
    missing = []
    for node, (_, target) in moves.items():
        tiled = bool(cmds.getAttr(node + ".uvTilingMode"))
        if not _offscreen.image_files(target, tiled) and target not in missing:
            missing.append(target)
    if missing:
        shown = ", ".join(missing[:MISSING_SHOWN])
        more = f" and {len(missing) - MISSING_SHOWN} more" if len(missing) > MISSING_SHOWN else ""
        raise BridgeError(
            f"Not on disk: {shown}{more}. No path was changed.",
            hint="Put the images there first, or name only the nodes whose images exist.",
        )


def edit_textures(params: dict[str, Any]) -> dict[str, Any]:
    names = text_param(params, "names")
    old = text_param(params, "old").replace("\\", "/").rstrip("/")
    new = text_param(params, "new").replace("\\", "/").rstrip("/")
    if not new or not (old or names):
        raise BridgeError(
            "Replacing needs a new path, and an old path or node names.",
            hint="bmaya scene --textures --from C:/old --to C:/new, or "
            "bmaya scene --textures NODE --to FILE.",
        )
    moves = planned(file_nodes(names), old, new)
    if old and not moves:
        raise BridgeError(
            f"No texture path to change from '{old}'.",
            hint="`bmaya scene --textures` lists the paths. --from takes a whole folder or a "
            "whole file.",
        )
    refuse_missing(moves)
    fixed = [node for node in moves if not cmds.getAttr(node + ".fileTextureName", settable=True)]
    if fixed:
        raise BridgeError(
            f"The path of {', '.join(fixed)} is locked or connected. No path was changed.",
            hint=f"`bmaya object {fixed[0]}` shows what drives it.",
        )
    for node, (_, target) in moves.items():
        _material.set_texture_path(node, target)
    rows = [{"node": node, "from": path, "to": target} for node, (path, target) in moves.items()]
    return {"changed": listing(rows, int_param(params, "limit", LIST_LIMIT, 1, 500))}
