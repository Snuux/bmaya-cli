from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from typing import Any

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import statespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _material
from bmaya_bridge.handlers._common import plug_of, scene_kept, source_of, text_param

TIME_CURVES = ("animCurveTL", "animCurveTA", "animCurveTU", "animCurveTT")
INDEX = re.compile(r"\[(\d+)\]")
SOLVER_NOISE = 1e-7
"""Radians by which IK that solves one pose twice may differ."""
ALONE = "visibility"
"""Setting it moves nothing else on its node, and a scene may have hundreds of nodes to hide."""


def parse_frame(text: str) -> float:
    value = statespec.number(text)
    if value is None:
        raise BridgeError(f"Bad --at '{text}'.", hint="Give one frame number, like --at 14.")
    return value


def child_plugs(plug: str) -> list[str]:
    node = plug.split(".", 1)[0]
    name = cmds.attributeName(plug, long=True)
    attr = INDEX.sub("", name)
    # A blend shape weight with no target name: attributeQuery does not know `weight`.
    if attr != name and not cmds.attributeQuery(attr, node=node, exists=True):
        return []
    children = cmds.attributeQuery(attr, node=node, listChildren=True) or []
    return [f"{node}.{child}" for child in children]


def full_plug(plug: str) -> str:
    """One spelling per plug, whether it was named by alias, short name or parent path."""
    selection = om.MSelectionList()
    selection.add(plug)
    name = selection.getPlug(0).partialName(False, False, False, False, True, True)
    return f"{plug.split('.', 1)[0]}.{name}"


def refuse_missing_element(plug: str) -> None:
    """Setting an element a multi attribute does not have would create it for good."""
    node, attr = plug.split(".", 1)
    for found in INDEX.finditer(attr):
        array = f"{node}.{attr[: found.start()]}"
        if int(found[1]) in (cmds.getAttr(array, multiIndices=True) or []):
            continue
        names = ", ".join((cmds.listAttr(array, multi=True) or [])[:20])
        raise BridgeError(
            f"'{array}' has no element {found[1]}.",
            hint=f"It has: {names}. Write one of those as {node}.NAME=VALUE."
            if names
            else f"It has no elements yet; `bmaya object {node}` shows the node.",
        )


def check(plug: str) -> list[tuple[str, str]]:
    """Refuses what cannot be set for a moment; returns the key curves to lift off."""
    node, attr = plug.split(".", 1)
    if not cmds.objExists(node):
        raise BridgeError(f"No node named '{node}'.", hint="`bmaya scene --query NAME` finds it.")
    if ":" in attr.rpartition("[")[2]:
        raise BridgeError(f"'{plug}' names several elements.", hint=statespec.SET_HINT)
    try:
        children = child_plugs(plug) if cmds.objExists(plug) else None
    except RuntimeError:
        children = None
    if children is None:
        shapes = cmds.listRelatives(node, shapes=True) or []
        owners = [shape for shape in shapes if cmds.attributeQuery(attr, node=shape, exists=True)]
        raise BridgeError(
            f"'{node}' has no attribute '{attr}'.",
            hint=f"Its shape '{owners[0]}' has it: write {owners[0]}.{attr}."
            if owners
            else f"bmaya exec \"result = cmds.listAttr('{node}', keyable=True)\" lists them.",
        )
    refuse_missing_element(plug)
    curves = []
    for each in [plug, *children]:
        if cmds.getAttr(each, lock=True):
            raise BridgeError(
                f"'{each}' is locked.", hint="Unlock it first if it really should move."
            )
        source = source_of(each)
        if not source:
            continue
        if cmds.nodeType(source.split(".", 1)[0]) not in TIME_CURVES:
            raise BridgeError(
                f"'{each}' is driven by '{source}', so it cannot be set.",
                hint=f"Set what drives it instead: `bmaya object {node}` lists its drivers.",
            )
        curves.append((source, full_plug(each)))
    return curves


def enum_index(plug: str, name: str) -> int:
    node, attr = plug.split(".", 1)
    fields = (cmds.attributeQuery(attr, node=node, listEnum=True) or [""])[0].split(":")
    index = -1
    for field in fields:
        label, _, number = field.partition("=")
        index = int(number) if number else index + 1
        if label == name:
            return index
    raise BridgeError(
        f"'{plug}' has no option '{name}'.",
        hint="Options: " + ", ".join(field.partition("=")[0] for field in fields),
    )


def read(plug: str) -> object:
    value = cmds.getAttr(plug)
    if isinstance(value, list) and value and isinstance(value[0], tuple):
        value = list(value[0])
    return value


def write(plug: str, value: object) -> None:
    kind = cmds.getAttr(plug, type=True)
    try:
        node, _, attr = plug.partition(".")
        if attr in ("fileTextureName", "ftn") and cmds.nodeType(node) == "file":
            _material.set_texture_path(node, str(value))
        elif kind == "string":
            cmds.setAttr(plug, str(value), type="string")
        elif kind == "enum" and isinstance(value, str):
            cmds.setAttr(plug, enum_index(plug, value))
        elif isinstance(value, list):
            cmds.setAttr(plug, *value)
        elif isinstance(value, str):
            raise BridgeError(f"'{plug}' takes a number, not '{value}'.", hint=statespec.SET_HINT)
        else:
            cmds.setAttr(plug, value)
    except RuntimeError as exc:
        raise BridgeError(
            f"Could not set '{plug}': {str(exc).strip()}", hint=statespec.SET_HINT
        ) from None


def settable_values(node: str) -> dict[str, object]:
    values = {}
    for attr in cmds.listAttr(node, settable=True, scalar=True) or []:
        names = [attr]
        # listAttr gives a blend shape's weight array as `.weight`, which cannot be read.
        if attr.startswith("."):
            array = f"{node}{attr}"
            names = [
                cmds.attributeName(f"{array}[{index}]", long=True)
                for index in cmds.getAttr(array, multiIndices=True) or []
            ]
        for name in names:
            with contextlib.suppress(RuntimeError, ValueError):
                values[name] = read(f"{node}.{name}")
    return values


def side_effects(plug: str, before: dict[str, object]) -> list[tuple[str, object]]:
    """What else on the node changed since `before`, to put back; the plug itself is left out."""
    node = plug.split(".", 1)[0]
    own = {cmds.attributeName(each, long=True) for each in [plug, *child_plugs(plug)]}
    now = settable_values(node)
    return [
        (f"{node}.{attr}", was)
        for attr, was in before.items()
        if attr not in own and now.get(attr, was) != was
    ]


def shown(value: object) -> object:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [shown(each) for each in value]
    return value


def matching(item: str) -> list[str]:
    """The plugs a `--with` plug names: itself, or every plug its * or ? pattern matches.
    `wall_*` matches `wall_1Shape` too; a shape whose transform matched is left out."""
    if "*" not in item and "?" not in item:
        return [item]
    found = cmds.ls(item, long=True) or []
    if not found:
        node, _, attr = item.partition(".")
        raise BridgeError(
            f"No node matching '{node}' has the attribute '{attr}'.",
            hint=f"`bmaya scene --query {node}` lists the names the pattern matches.",
        )
    plugs = set(found)
    return [plug for plug in found if not parent_matched(plug, plugs)]


def parent_matched(plug: str, plugs: set[str]) -> bool:
    node, _, attr = plug.partition(".")
    parent = node.rpartition("|")[0]
    if not parent or f"{parent}.{attr}" not in plugs:
        return False
    return bool(cmds.ls(node, shapes=True))


@contextlib.contextmanager
def solved_kept() -> Iterator[None]:
    """Puts back the angles IK wrote on the joints: with a handle that is off again, or with some
    solvers, they do not come back by themselves."""
    joints = []
    for handle in cmds.ls(type="ikHandle") or []:
        joints += cmds.ls(cmds.ikHandle(handle, query=True, jointList=True) or [], long=True)
    plugs = [plug_of(f"{joint}.rotate{axis}") for joint in dict.fromkeys(joints) for axis in "XYZ"]
    was = [plug.asDouble() for plug in plugs]
    try:
        yield
    finally:
        changed = [
            (plug, value)
            for plug, value in zip(plugs, was, strict=True)
            if abs(plug.asDouble() - value) > SOLVER_NOISE and not plug.isDestination
        ]
        if changed:
            solving = cmds.ikSystem(query=True, solve=True)
            cmds.ikSystem(edit=True, solve=False)
            for plug, value in changed:
                plug.setDouble(value)
            cmds.ikSystem(edit=True, solve=solving)


@contextlib.contextmanager
def holding(sets: list[tuple[str, object]], frame: float | None) -> Iterator[dict[str, Any]]:
    """Goes to the frame and holds the values, then puts the time and every value back.

    Key curves are disconnected while a keyed plug is set, so the value survives the time
    changes a handler makes. The caller keeps undo off.
    """
    items = [(item, value, matching(item)) for item, value in sets]
    lifted = {plug: check(plug) for _, _, plugs in items for plug in plugs}
    report: dict[str, Any] = {}
    restore: list[tuple[str, object]] = []
    detached: list[tuple[str, str]] = []
    with scene_kept(), solved_kept() if items else contextlib.nullcontext():
        try:
            if frame is not None:
                cmds.currentTime(frame, update=True)
                report["at"] = shown(frame)
            changed: dict[str, Any] = {}
            for item, value, plugs in items:
                for plug in plugs:
                    was = read(plug)
                    for link in lifted[plug]:
                        if link not in detached:
                            cmds.disconnectAttr(*link)
                            detached.append(link)
                    at = len(restore)
                    restore.append((plug, was))
                    node, _, attr = plug.partition(".")
                    before = {} if attr == ALONE else settable_values(node)
                    write(plug, value)
                    if before:
                        restore[at:at] = side_effects(plug, before)
                if plugs == [item]:
                    changed[item] = [shown(was), shown(read(item))]
                else:
                    changed[item] = {"matched": len(plugs), "now": shown(read(plugs[0]))}
            if changed:
                report["set"] = changed
            yield report
        finally:
            # Keys first: with undo off, a curve left off could not be got back.
            for curve, target in detached:
                cmds.connectAttr(curve, target)
            for plug, was in reversed(restore):
                write(plug, was)


@contextlib.contextmanager
def held(params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Puts the scene in the state `params["state"]` asks for and back afterwards."""
    state = params.get("state") or {}
    at = text_param(state, "at")
    sets = statespec.parse_sets([str(item) for item in state.get("set") or []])
    if not at and not sets:
        yield {}
        return
    if at and (text_param(params, "frames") or text_param(params, "clip")):
        raise BridgeError(
            "--at picks one frame, and --frames or --clip pick others.",
            hint="Leave out --at; --with holds its values on every frame.",
        )
    with holding(sets, parse_frame(at) if at else None) as report:
        yield report
