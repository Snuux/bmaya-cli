from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Iterable, Iterator
from typing import Any, TextIO

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.skeleton import CM_PER_UNIT

FPS_BY_UNIT = {
    "game": 15.0,
    "film": 24.0,
    "pal": 25.0,
    "ntsc": 30.0,
    "show": 48.0,
    "palf": 50.0,
    "ntscf": 60.0,
}


def cm_per_unit() -> float:
    """Centimeters per scene unit. getAttr of matrices and the API work in centimeters;
    xform and the user's numbers are in the scene unit."""
    return CM_PER_UNIT.get(cmds.currentUnit(query=True, linear=True), 1.0)


def unit_per_cm() -> float:
    return 1.0 / cm_per_unit()


def scaled(point: Iterable[float], factor: float) -> tuple[float, float, float]:
    x, y, z = point
    return (x * factor, y * factor, z * factor)


def split_by(counts: Iterable[int], flat: Iterable[Any]) -> list[list[Any]]:
    """Cut a flat array into runs of the given lengths, as getVertices returns faces."""
    items = list(flat)
    runs = []
    start = 0
    for count in counts:
        runs.append(items[start : start + count])
        start += count
    return runs


def dag_path(node: str) -> om.MDagPath:
    selection = om.MSelectionList()
    selection.add(node)
    return selection.getDagPath(0)


def plug_of(name: str) -> om.MPlug:
    return om.MSelectionList().add(name).getPlug(0)


def hex_color(color: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


def leaf(node: str) -> str:
    return node.rsplit("|", 1)[-1].rsplit(":", 1)[-1]


def source_of(plug: str) -> str:
    found = cmds.listConnections(
        plug, source=True, destination=False, plugs=True, skipConversionNodes=True
    )
    return found[0] if found else ""


@contextlib.contextmanager
def written(path: str) -> Iterator[TextIO]:
    """A text file to write to that takes the place of the one at `path` only when it is whole."""
    partial = path + ".partial"
    folder = os.path.dirname(path)
    try:
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(partial, "w", encoding="utf-8", newline="") as handle:
            yield handle
        os.replace(partial, path)
    except OSError as exc:
        raise BridgeError(
            f"Cannot write {path}: {exc.strerror}.",
            hint="The file may be open in another program or its folder may be read-only. "
            "Close it, or name another file.",
        ) from exc
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def text_param(params: dict[str, Any], key: str) -> str:
    value = params.get(key)
    if value is None:
        return ""
    return str(value).strip()


def int_param(params: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = params.get(key)
    if value in (None, "", 0):
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError) as exc:
        raise BridgeError(f"'{key}' must be a number, got {value!r}.") from exc
    return max(low, min(high, number))


def float_param(params: dict[str, Any], key: str) -> float | None:
    value = params.get(key)
    if value in (None, "", 0):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise BridgeError(f"'{key}' must be a number, got {value!r}.") from exc


def number_text(params: dict[str, Any], key: str) -> float | None:
    """A number sent as text, where "0" is a real 0 and "" is not set."""
    value = params.get(key)
    if not isinstance(value, str):
        # A number from an older command line still means "not set" when it is 0.
        return float_param(params, key)
    text = value.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise BridgeError(f"'{key}' must be a number, got {value!r}.") from exc


def bool_param(params: dict[str, Any], key: str) -> bool:
    value = params.get(key)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def rnd(value: float, digits: int = 4) -> float | int:
    rounded = round(float(value), digits)
    if rounded == int(rounded):
        return int(rounded)
    return rounded


def rnd_list(values: Iterable[float], digits: int = 4) -> list[float | int]:
    return [rnd(v, digits) for v in values]


def frame(value: float) -> float | int:
    return rnd(value, 3)


def listing(items: list[Any], limit: int) -> dict[str, Any]:
    return {"items": items[:limit], "shown": min(len(items), limit), "total": len(items)}


def split_names(raw: str) -> list[str]:
    return [name.strip() for name in raw.split(",") if name.strip()]


def few(names: list[str], limit: int) -> str:
    if len(names) <= limit:
        return ", ".join(names)
    return ", ".join(names[:limit]) + f" and {len(names) - limit} more"


def short_name(path: str) -> str:
    return path.rsplit("|", 1)[-1]


def display_name(path: str) -> str:
    names = cmds.ls(path)
    if names:
        return names[0]
    return short_name(path)


def resolve(name: str) -> str:
    if not name:
        raise BridgeError(
            "No object name given.",
            hint="Pass a node name. `bmaya scene` lists the nodes in the scene.",
        )
    matches = cmds.ls(name, long=True) or []
    if not matches:
        raise BridgeError(
            f"No object named '{name}' in the scene.",
            hint=f"`bmaya scene --query {short_name(name)}` finds similar names.",
        )
    if len(matches) > 1:
        shown = ", ".join(matches[:10])
        more = f" and {len(matches) - 10} more" if len(matches) > 10 else ""
        raise BridgeError(
            f"'{name}' matches {len(matches)} nodes.",
            hint=f"Use a full path instead: {shown}{more}.",
        )
    return matches[0]


def select_only(selection: list[str]) -> None:
    if (cmds.ls(selection=True, long=True) or []) == selection:
        return
    if selection:
        cmds.select(selection, replace=True)
    else:
        cmds.select(clear=True)


@contextlib.contextmanager
def undo_off() -> Iterator[None]:
    """Nothing done inside gets into the undo queue; what is there already stays."""
    recording = cmds.undoInfo(query=True, state=True)
    if recording:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        yield
    finally:
        if recording:
            cmds.undoInfo(stateWithoutFlush=True)


@contextlib.contextmanager
def scene_kept() -> Iterator[None]:
    """Puts back the current time, the selection and a clean scene's unmodified flag."""
    current = cmds.currentTime(query=True)
    clean = not cmds.file(query=True, modified=True)
    selection = cmds.ls(selection=True, long=True) or []
    try:
        yield
    finally:
        cmds.currentTime(current, update=True)
        select_only(selection)
        if clean:
            cmds.file(modified=False)


def top_joint(node: str) -> str:
    """The highest joint at or above the node, past plain transforms in between; "" for none."""
    top = ""
    while node:
        if cmds.nodeType(node) == "joint":
            top = node
        node = node.rpartition("|")[0]
    return top


def is_default_camera(node: str) -> bool:
    shapes = cmds.listRelatives(node, shapes=True, type="camera", fullPath=True) or []
    if cmds.nodeType(node) == "camera":
        shapes = [node]
    return any(cmds.camera(shape, query=True, startupCamera=True) for shape in shapes)


def shapes_of(transform: str, node_type: str = "") -> list[str]:
    kwargs: dict[str, Any] = {"shapes": True, "fullPath": True, "noIntermediate": True}
    if node_type:
        kwargs["type"] = node_type
    return cmds.listRelatives(transform, **kwargs) or []


def display_type(node: str) -> str:
    node_type = cmds.nodeType(node)
    if node_type != "transform":
        return node_type
    shapes = shapes_of(node)
    if shapes:
        return cmds.nodeType(shapes[0])
    if cmds.listRelatives(node, children=True):
        return "group"
    return "transform"


def fps() -> float:
    unit = cmds.currentUnit(query=True, time=True)
    if unit in FPS_BY_UNIT:
        return FPS_BY_UNIT[unit]
    match = re.match(r"^([\d.]+)fps$", unit)
    if match:
        return float(match.group(1))
    return 24.0


def time_info() -> dict[str, Any]:
    return {
        "fps": rnd(fps(), 3),
        "time_unit": cmds.currentUnit(query=True, time=True),
        "playback": [
            frame(cmds.playbackOptions(query=True, minTime=True)),
            frame(cmds.playbackOptions(query=True, maxTime=True)),
        ],
        "anim_range": [
            frame(cmds.playbackOptions(query=True, animationStartTime=True)),
            frame(cmds.playbackOptions(query=True, animationEndTime=True)),
        ],
        "frame": frame(cmds.currentTime(query=True)),
    }


def key_times(curve: str) -> list[float]:
    return cmds.keyframe(curve, query=True, timeChange=True) or []


def anim_curves(node: str) -> list[tuple[str, str]]:
    pairs = (
        cmds.listConnections(
            node,
            type="animCurve",
            source=True,
            destination=False,
            connections=True,
            plugs=False,
        )
        or []
    )
    result = []
    for index in range(0, len(pairs), 2):
        plug = pairs[index]
        attr = plug.split(".", 1)[1] if "." in plug else plug
        result.append((attr, pairs[index + 1]))
    return result
