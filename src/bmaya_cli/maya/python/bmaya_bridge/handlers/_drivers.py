"""What drives a node's attributes, and which deformers shape a mesh, in plain words."""

from __future__ import annotations

from typing import Any

from maya import cmds

from bmaya_bridge.handlers._common import few, listing, rnd, source_of

TIME_CURVES = ("animCurveTL", "animCurveTA", "animCurveTU", "animCurveTT")
DRIVEN_CURVES = ("animCurveUL", "animCurveUA", "animCurveUU", "animCurveUT")
IGNORED = {"inverseScale", "drawOverride", "inMesh", "create", "instObjGroups", "message"}
MAX_DEPTH = 8
MAX_SOURCES = 8
DRIVER_LIMIT = 30
TARGET_LIMIT = 60
UPSTREAM_LIMIT = 5000


def short(plug: str) -> str:
    node, _, attr = plug.partition(".")
    return f"{(cmds.ls(node) or [node])[0]}.{attr}"


def is_leaf(node: str) -> bool:
    return cmds.objectType(node, isAType="dagNode") and not cmds.objectType(
        node, isAType="constraint"
    )


def is_control(plug: str) -> bool:
    """A value someone sets by hand: a channel of a DAG node, or a keyable attribute of any
    node, like another blend shape's weight. A utility node's output is neither."""
    owner = plug.split(".", 1)[0]
    if is_leaf(owner):
        return True
    try:
        return bool(cmds.getAttr(plug, keyable=True))
    except (RuntimeError, ValueError):
        return False


def leaf_sources(node: str) -> tuple[list[str], list[str]]:
    """The plugs on DAG nodes a network of utility nodes reads, and the node types passed."""
    found: list[str] = []
    through: list[str] = []
    seen = {node}
    frontier = [node]
    for _ in range(MAX_DEPTH):
        following = []
        for current in frontier:
            kind = cmds.nodeType(current)
            if kind not in through:
                through.append(kind)
            pairs = (
                cmds.listConnections(
                    current,
                    source=True,
                    destination=False,
                    plugs=True,
                    connections=True,
                    skipConversionNodes=True,
                )
                or []
            )
            for index in range(1, len(pairs), 2):
                upstream = pairs[index]
                owner = upstream.split(".", 1)[0]
                if is_control(upstream) or cmds.nodeType(owner) == "time":
                    name = short(upstream)
                    if name not in found:
                        found.append(name)
                elif owner not in seen:
                    seen.add(owner)
                    following.append(owner)
        frontier = following
        if not frontier or len(found) >= MAX_SOURCES:
            break
    return found[:MAX_SOURCES], through


def describe(plug: str) -> dict[str, Any] | None:
    """What sets this plug, or None when nothing is connected to it."""
    source = source_of(plug)
    if not source:
        return None
    node = source.split(".", 1)[0]
    kind = cmds.nodeType(node)
    if kind in TIME_CURVES:
        return {
            "kind": "keys",
            "curve": node,
            "keys": cmds.keyframe(node, query=True, keyframeCount=True),
        }
    if kind in DRIVEN_CURVES:
        drivers = (
            cmds.listConnections(
                node + ".input",
                source=True,
                destination=False,
                plugs=True,
                skipConversionNodes=True,
            )
            or []
        )
        entry: dict[str, Any] = {"kind": "driven key", "curve": node}
        if drivers:
            owner = drivers[0].split(".", 1)[0]
            entry["by"] = [short(drivers[0])] if is_control(drivers[0]) else leaf_sources(owner)[0]
        return entry
    if cmds.objectType(node, isAType="constraint"):
        targets = cmds.listConnections(node + ".target", source=True, destination=False) or []
        owner = plug.split(".", 1)[0]
        names = []
        for target in cmds.ls(targets) or []:
            if target not in names and target != node and target != (cmds.ls(owner) or [""])[0]:
                names.append(target)
        return {"kind": "constraint", "node": node, "type": kind, "targets": names}
    if kind == "expression":
        return {"kind": "expression", "node": node}
    if is_control(source):
        return {"kind": "connection", "from": short(source)}
    sources, through = leaf_sources(node)
    entry = {"kind": "network", "node": node, "through": through}
    if sources:
        entry["from"] = sources
    return entry


def driven_attributes(node: str) -> dict[str, Any] | None:
    """The node's attributes something other than its own keys sets, grouped by driver."""
    pairs = (
        cmds.listConnections(
            node,
            source=True,
            destination=False,
            plugs=True,
            connections=True,
            skipConversionNodes=True,
        )
        or []
    )
    groups: dict[str, dict[str, Any]] = {}
    for index in range(0, len(pairs), 2):
        plug = pairs[index]
        attr = plug.split(".", 1)[1]
        if attr.split("[")[0] in IGNORED:
            continue
        found = describe(plug)
        if not found or found["kind"] == "keys":
            continue
        key = repr(sorted(found.items()))
        group = groups.setdefault(key, {"attrs": [], **found})
        if attr not in group["attrs"]:
            group["attrs"].append(attr)
    if not groups:
        return None
    return listing(list(groups.values()), DRIVER_LIMIT)


def blend_targets(node: str) -> dict[str, Any]:
    aliases = cmds.aliasAttr(node, query=True) or []
    entries = []
    for index in range(0, len(aliases), 2):
        alias = aliases[index]
        if not aliases[index + 1].startswith("weight["):
            continue
        plug = f"{node}.{alias}"
        entry: dict[str, Any] = {"target": alias, "weight": rnd(cmds.getAttr(plug))}
        found = describe(plug)
        if found:
            entry["driven"] = found
        entries.append(entry)
    return listing(entries, TARGET_LIMIT)


def deformers(shape: str) -> dict[str, Any] | None:
    """The deformers of a mesh in the order they run, first one first."""
    history = cmds.listHistory(shape, pruneDagObjects=True) or []
    found = [
        node for node in history if "geometryFilter" in (cmds.nodeType(node, inherited=True) or [])
    ]
    if not found:
        return None
    entries = []
    for node in reversed(found):
        entry: dict[str, Any] = {"name": node, "type": cmds.nodeType(node)}
        if cmds.attributeQuery("envelope", node=node, exists=True):
            entry["envelope"] = rnd(cmds.getAttr(node + ".envelope"))
        if entry["type"] == "blendShape":
            entry["targets"] = blend_targets(node)
        elif entry["type"] == "skinCluster":
            entry["method"] = ("linear", "dual quaternion", "blended")[
                cmds.getAttr(node + ".skinningMethod")
            ]
            entry["influences"] = len(cmds.skinCluster(node, query=True, influence=True) or [])
        entries.append(entry)
    return {"items": entries, "shown": len(entries), "total": len(entries)}


def said(found: dict[str, Any]) -> str:
    if found["kind"] == "driven key":
        return "a driven key on " + ", ".join(found.get("by") or [found["curve"]])
    if found["kind"] == "constraint":
        article = "an" if found["type"][0] in "aeiou" else "a"
        return f"{article} {found['type']}"
    if found["kind"] == "network":
        reads = found.get("from")
        return "a node network" + (" reading " + ", ".join(reads[:2]) if reads else "")
    if found["kind"] == "connection":
        return found["from"]
    return f"an {found['kind']}"


def driver_of(path: str, kind: str) -> str:
    """What sets a node's translate, rotate or scale, other than keys of its own; "" for nothing."""
    for plug in (f"{path}.{kind}", *(f"{path}.{kind}{axis}" for axis in "XYZ")):
        found = describe(plug) if cmds.objExists(plug) else None
        if found and found["kind"] != "keys":
            text = said(found)
            if found["kind"] == "constraint":
                text += " to " + few(found["targets"], 3)
            return text
    return ""


def sources_of(path: str, kind: str) -> list[str]:
    """The plugs that a node's translate, rotate or scale is counted from by a network, driven
    keys or a direct connection."""
    found: list[str] = []
    for plug in (f"{path}.{kind}", *(f"{path}.{kind}{axis}" for axis in "XYZ")):
        told = describe(plug)
        if told:
            read = told.get("from") or told.get("by") or []
            found += [read] if isinstance(read, str) else read
    return found


def export_losses(meshes: list[str], joints: list[str], animation: bool) -> list[str]:
    """What a game file cannot carry: blend shape weights and joints that Maya nodes drive."""
    issues = []
    left = (
        "the clip has their curves, but a pose made in the engine needs a driver there"
        if animation
        else "the file keeps the targets but not what drives them, so drive them in the engine"
    )
    for transform in meshes:
        shapes = cmds.listRelatives(transform, shapes=True, type="mesh", fullPath=True) or []
        nodes = cmds.ls(cmds.listHistory(shapes, pruneDagObjects=True) or [], type="blendShape")
        for node in nodes:
            driven = []
            for item in blend_targets(node)["items"]:
                found = item.get("driven")
                if found and found["kind"] != "keys":
                    driven.append(f"{item['target']} by {said(found)}")
            if driven:
                issues.append(
                    f"{(cmds.ls(transform) or [transform])[0]}: {len(driven)} blend shape weights "
                    f"of {node} are driven in Maya ({'; '.join(driven[:3])}"
                    f"{'; ...' if len(driven) > 3 else ''}); {left}"
                )
    if not animation:
        moved = []
        for joint in joints:
            found = driven_attributes(joint)
            if found:
                moved.append(f"{(cmds.ls(joint) or [joint])[0]} by {said(found['items'][0])}")
        if moved:
            issues.append(
                f"{len(moved)} joints are set by Maya nodes ({'; '.join(moved[:3])}"
                f"{'; ...' if len(moved) > 3 else ''}); without --animation the file holds only "
                "the pose they have now, so drive them in the engine"
            )
    return issues


def ancestors(path: str) -> list[str]:
    parts = path.split("|")
    return ["|".join(parts[:index]) for index in range(2, len(parts))]


def driver_curves(paths: list[str], source: str) -> list[str]:
    if source == "scene":
        return cmds.ls(type=list(TIME_CURVES)) or []
    nodes = set(paths)
    for path in paths:
        nodes.update(ancestors(path))
    for handle in cmds.ls(type="ikHandle", long=True) or []:
        chain = cmds.ls(cmds.ikHandle(handle, query=True, jointList=True) or [], long=True)
        if nodes.intersection(chain or []):
            nodes.add(handle)
            nodes.update(ancestors(handle))
    return upstream_curves(nodes)


def upstream_curves(start: set[str]) -> list[str]:
    """Time curves feeding the nodes through any chain of connections (constraints, IK).

    listHistory is no use here: on a transform it returns only its shape's history.
    """
    seen = set(start)
    level = sorted(start)
    curves = []
    while level and len(seen) < UPSTREAM_LIMIT:
        sources = cmds.listConnections(level, source=True, destination=False) or []
        level = []
        for node in cmds.ls(list(dict.fromkeys(sources)), long=True) or []:
            if node in seen:
                continue
            seen.add(node)
            if cmds.nodeType(node) in TIME_CURVES:
                curves.append(node)
            else:
                level.append(node)
    return curves
