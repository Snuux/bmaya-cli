from __future__ import annotations

import math
from collections import Counter
from typing import Any, NamedTuple

from maya import cmds

from bmaya_bridge import bonecheck, framespec, motioncheck, motioncompare, motionlayout
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import (
    _motionagainst,
    _motionreport,
    _motionsheet,
    _motionstage,
    _sampling,
    _sequence,
)
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    few,
    fps,
    frame,
    int_param,
    listing,
    number_text,
    resolve,
    scene_kept,
    split_names,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._drivers import driver_curves, driver_of
from bmaya_bridge.handlers._motionreport import Measured
from bmaya_bridge.handlers._timeline import clips, resolve_frames
from bmaya_bridge.handlers.animation import TIME_CURVE_TYPES
from bmaya_bridge.motioncompare import Comparison
from bmaya_bridge.motionreport import Report

MAX_NODES = 200
MAX_FRAMES = 1000
VALUE_LIMIT = 3000
DIGITS = {"doubleLinear": 2, "doubleAngle": 1}
MOTION_STEP = 2.0
NODE_LIMIT = 20
ISSUE_LIMIT = 40
ORDER = (
    "flip",
    "pop",
    "loop_pose",
    "loop_speed",
    "bone_length",
    "foot_slide",
    "below_ground",
    "euler_jump",
    "clip_edge",
    "subframe_keys",
    "stray_keys",
)


class Drawn(NamedTuple):
    """What the sheet shows, and the reply that goes with it. `folder` is that of a film."""

    folder: str
    reply: dict[str, Any]
    measured: Measured
    compared: Comparison | None
    ground: float


_film: Drawn | None = None
"""The film that is not finished. Its next chunks only draw: measuring a long clip again would take
the time each of them has."""


def unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def matching(names: list[str]) -> list[str]:
    found = []
    for name in names:
        matches = cmds.ls(name, long=True, type="transform") or []
        if not matches:
            raise BridgeError(
                f"No transform or joint matches '{name}'.",
                hint="`bmaya scene --query NAME` finds names; * and ? work in names.",
            )
        found.extend(matches)
    return unique(found)


def named_nodes(names: list[str]) -> list[str]:
    return unique([member for match in matching(names) for member in group_members(match)])


def is_top_joint(node: str) -> bool:
    if cmds.nodeType(node) != "joint":
        return False
    parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
    return not parents or cmds.nodeType(parents[0]) != "joint"


def joints_under(node: str) -> list[str]:
    below = cmds.listRelatives(node, allDescendents=True, fullPath=True, type="joint")
    return sorted(below or [])


def holds_skeleton(node: str) -> bool:
    """A locator or a control with a skeleton under it."""
    shaped = cmds.nodeType(node) == "transform" and cmds.listRelatives(node, shapes=True)
    return bool(shaped and joints_under(node))


def group_members(node: str) -> list[str]:
    """A group stands for the transforms and joints under it, a skeleton's top joint for the
    whole skeleton, a node with a shape for the skeleton under it; any other node for itself."""
    if is_top_joint(node):
        return [node, *joints_under(node)]
    if holds_skeleton(node):
        return joints_under(node)
    if cmds.nodeType(node) != "transform" or cmds.listRelatives(node, shapes=True):
        return [node]
    below = cmds.listRelatives(node, allDescendents=True, fullPath=True, type="transform")
    members = [
        path
        for path in below or []
        if cmds.nodeType(path) in ("transform", "joint") and not is_camera_or_light(path)
    ]
    return sorted(members) or [node]


def is_camera_or_light(node: str) -> bool:
    shapes = cmds.listRelatives(node, shapes=True, fullPath=True) or []
    return any(cmds.objectType(shape, isAType="camera") for shape in shapes) or bool(
        cmds.ls(shapes, lights=True)
    )


def animated_transforms() -> list[str]:
    curves = cmds.ls(type=list(TIME_CURVE_TYPES)) or []
    targets = cmds.listConnections(curves, source=False, destination=True) if curves else []
    transforms = cmds.ls(targets or [], long=True, type="transform") or []
    return [node for node in unique(transforms) if not is_camera_or_light(node)]


def pick_nodes(params: dict[str, Any]) -> tuple[list[str], str]:
    names = split_names(text_param(params, "names"))
    if names:
        return named_nodes(names), "names"
    selection = cmds.ls(selection=True, long=True, type="transform") or []
    if selection:
        return selection, "selection"
    joints = cmds.ls(type="joint", long=True) or []
    nodes = unique(joints + animated_transforms())
    if not nodes:
        raise BridgeError(
            "Nothing to check: no names given, nothing selected, no joints and no animation.",
            hint="Name the nodes to check: bmaya motion hand_r foot_l.",
        )
    return nodes, "scene"


def attr_nodes(params: dict[str, Any], nodes: list[str]) -> list[str]:
    """A named control gives its own attributes, not those of the skeleton under it."""
    names = split_names(text_param(params, "names"))
    if not names:
        return nodes
    found = []
    for match in matching(names):
        found.extend([match] if holds_skeleton(match) else group_members(match))
    return unique(found)[:MAX_NODES]


def pick_frames(params: dict[str, Any]) -> tuple[list[float], str]:
    chosen = resolve_frames(params)
    if chosen:
        frames, clip = chosen.values, chosen.clip
    else:
        start = cmds.playbackOptions(query=True, minTime=True)
        end = cmds.playbackOptions(query=True, maxTime=True)
        frames, clip = framespec.parse(f"{framespec.label(start)}:{framespec.label(end)}"), ""
    if len(frames) > MAX_FRAMES:
        raise BridgeError(
            f"{len(frames)} frames to sample; the most is {MAX_FRAMES}.",
            hint="Use a step (--frames 0:2000:4), a shorter range or --clip NAME.",
        )
    if len(frames) < 2:
        raise BridgeError(
            "Motion needs at least two frames.",
            hint="Pass a range: --frames 0:30, or --clip NAME.",
        )
    return frames, clip


def common_root(paths: list[str]) -> str:
    """The deepest node above or at every path; "" when they share none or it is the only one."""
    split = [path.split("|") for path in paths]
    shared: list[str] = []
    for index in range(min(len(parts) for parts in split)):
        if len({parts[index] for parts in split}) != 1:
            break
        shared.append(split[0][index])
    root = "|".join(shared) if len(shared) > 1 else ""
    if all(path == root for path in paths):
        return ""
    return root


def world_track(count: int) -> motioncheck.Track:
    return motioncheck.Track("", "world", [(0.0, 0.0, 0.0)] * count, [(0.0, 0.0, 0.0, 1.0)] * count)


def curve_data(curve: str) -> motioncheck.Curve | None:
    plugs = cmds.listConnections(curve + ".output", plugs=True, source=False, destination=True)
    if not plugs:
        return None
    node, _, attr = plugs[0].partition(".")
    times = cmds.keyframe(curve, query=True, timeChange=True) or []
    values = cmds.keyframe(curve, query=True, valueChange=True) or []
    angular = cmds.nodeType(curve) == "animCurveTA"
    return motioncheck.Curve(display_name(node), attr, times, values, angular)


def overlapping(
    ranges: list[tuple[float, float]], frames: list[float]
) -> list[tuple[float, float]]:
    return [(start, end) for start, end in ranges if start <= frames[-1] and end >= frames[0]]


def reference_size(tracks: list[motioncheck.Track], nodes: list[str], unit: float) -> float:
    size = motioncheck.reference_size([track.positions[0] for track in tracks])
    if size >= 1.0:
        return size
    box = cmds.exactWorldBoundingBox(nodes)
    extent = max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) / unit
    return extent if extent >= 1.0 else motioncheck.DEFAULT_SIZE


def contact_paths(params: dict[str, Any]) -> list[str]:
    return [resolve(name) for name in split_names(text_param(params, "contacts"))]


def sort_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(issue: dict[str, Any]) -> tuple[int, float]:
        frames = issue.get("frames") or [issue.get("frame", issue.get("first", 0))]
        return ORDER.index(issue["type"]), float(frames[0])

    return sorted(issues, key=key)


def attr_plugs(node: str, names: list[str]) -> list[tuple[str, str]]:
    plugs = []
    for name in names:
        if not cmds.attributeQuery(name, node=node, exists=True):
            keyable = cmds.listAttr(node, keyable=True) or []
            raise BridgeError(
                f"'{display_name(node)}' has no attribute '{name}'.",
                hint="Its keyable attributes: " + ", ".join(keyable[:15]) + ".",
            )
        long_name = cmds.attributeQuery(name, node=node, longName=True)
        children = cmds.attributeQuery(long_name, node=node, listChildren=True) or []
        for attr in children or [long_name]:
            plugs.append((attr, f"{node}.{attr}"))
    return plugs


def stride_for(count: int, columns: int) -> int:
    if columns * 2 > VALUE_LIMIT:
        raise BridgeError(
            f"{columns} value columns are too many to list.",
            hint="Name fewer nodes, or fewer attributes in --attrs.",
        )
    return max(1, math.ceil(count * columns / VALUE_LIMIT))


def world_values(
    nodes: list[str], tracks: dict[str, motioncheck.Track], frames: list[float], unit: float
) -> dict[str, Any]:
    stride = stride_for(len(frames), len(nodes) * 3)
    picked = range(0, len(frames), stride)
    table = {}
    for path in nodes:
        positions = tracks[path].positions
        table[tracks[path].name] = {
            axis: [motioncheck.in_scene(positions[i][index], unit) for i in picked]
            for index, axis in enumerate("xyz")
        }
    return {"frames": framespec.as_spec([frames[i] for i in picked]), "nodes": table}


def attr_values(nodes: list[str], frames: list[float], attrs: list[str]) -> dict[str, Any]:
    columns = [(path, attr, plug) for path in nodes for attr, plug in attr_plugs(path, attrs)]
    picked = frames[:: stride_for(len(frames), len(columns))]
    samples = _sampling.sample_plugs(
        [plug for _, _, plug in columns], picked, _sampling.deadline_after()
    )
    table: dict[str, dict[str, list[float | int]]] = {}
    for index, (path, attr, plug) in enumerate(columns):
        digits = DIGITS.get(cmds.getAttr(plug, type=True), 3)
        rounded = [motioncheck.rnd(value, digits) for value in samples[index]]
        table.setdefault(display_name(path), {})[attr] = rounded
    return {"frames": framespec.as_spec(picked), "nodes": table}


def sampled_tracks(
    paths: list[str], frames: list[float], deadline: float
) -> dict[str, motioncheck.Track]:
    poses = _sampling.sample_poses(paths, frames, deadline)
    return {
        path: motioncheck.Track(
            path,
            display_name(path),
            [pose.position for pose in poses[index]],
            [pose.rotation for pose in poses[index]],
        )
        for index, path in enumerate(paths)
    }


def animation_range() -> tuple[float, float]:
    return (
        cmds.playbackOptions(query=True, animationStartTime=True),
        cmds.playbackOptions(query=True, animationEndTime=True),
    )


def bone_issues(
    groups: list[_motionreport.Group],
    nodes: list[str],
    tracks: dict[str, motioncheck.Track],
    setup: motioncheck.Setup,
) -> list[dict[str, Any]]:
    """Joints that slide on their parents. One that only a scale over it moves is left out."""
    found = []
    for group in groups:
        if not group.loose:
            joints = {
                path: up for path, up in group.parents.items() if _motionreport.is_joint(path)
            }
            found += bonecheck.slides(joints, tracks, setup.size)
    found = [each for each in found if each.bone.joint in nodes]
    if not found:
        return []
    plugs = [f"{each.bone.joint}.translate{axis}" for each in found for axis in "XYZ"]
    with scene_kept():
        values = _sampling.sample_plugs(plugs, setup.frames, _sampling.deadline_after())
    issues = []
    for index, each in enumerate(found):
        places = zip(*values[index * 3 : index * 3 + 3], strict=True)
        if not bonecheck.slid([math.hypot(*place) / setup.unit for place in places], setup.size):
            continue
        driver = driver_of(each.bone.joint, "translate")
        why = f"moved by {driver}" if driver else "its translate has keys"
        issues.append(bonecheck.issue_of(each, tracks, setup, why))
    return issues


def head(
    setup: motioncheck.Setup, clip: str, step: float, near: list[tuple[float, float]]
) -> dict[str, Any]:
    """What the numbers of a reply are about and how they were judged."""
    first, last = setup.frames[0], setup.frames[-1]
    result: dict[str, Any] = {"range": [frame(first), frame(last)]}
    if clip:
        result["clip"] = clip
    result.update(
        {
            "step": frame(step) if step else "uneven",
            "fps": frame(setup.fps),
            "unit": cmds.currentUnit(query=True, linear=True),
            "up": "z" if setup.up == 2 else "y",
            "size": motioncheck.in_scene(setup.size, setup.unit),
            "limits": motioncheck.limits(setup.size, setup.unit),
        }
    )
    if len(near) > 1:
        result["clips_checked"] = [[frame(a), frame(b)] for a, b in near]
    return result


def node_stats(
    tracks: list[motioncheck.Track], setup: motioncheck.Setup, total: int
) -> dict[str, Any]:
    stats = [motioncheck.track_stats(track, setup) for track in tracks]
    stats.sort(key=lambda entry: -entry["path"])
    found = listing(stats, NODE_LIMIT)
    if total > MAX_NODES:
        found.update({"sampled": MAX_NODES, "total": total})
    return found


def nothing_to_draw(report: Report, names: list[str]) -> BridgeError:
    first, last = frame(report.frames[0]), frame(report.frames[-1])
    return BridgeError(
        f"No joint turns in frames {first}:{last}, so the sheet has nothing to draw.",
        hint=f"Name joints to draw with --joints (checked here: {few(names, 5)}), or what "
        "touches the ground with --contacts. The numbers need no -o.",
    )


def sheet(params: dict[str, Any], drawn: Drawn) -> dict[str, Any]:
    _, _, measured, compared, ground = drawn
    report = measured.report
    at = _motionstage.frame_index(report, text_param(params, "at"))
    width = sheet_width(params)
    with _motionstage.sheets(measured, compared, ground, [at], width) as paint:
        return {"at": frame(report.frames[at]), **_motionsheet.write(paint(at))}


def film_chunk(params: dict[str, Any], drawn: Drawn, until: float) -> dict[str, Any]:
    global _film
    _, _, measured, compared, ground = drawn
    frames = measured.report.frames
    chunk = _sequence.chunk_of(params, frames, until)
    everything = list(range(len(frames)))
    width = sheet_width(params)
    with _motionstage.sheets(measured, compared, ground, everything, width) as paint:
        written = _sequence.write_chunk(chunk, lambda place, _: paint(place))
    finished = written["offset"] + written["rendered"] == written["total"]
    _film = None if finished else drawn
    return {**drawn.reply, **written}


def sheet_width(params: dict[str, Any]) -> int:
    return int_param(params, "max_size", motionlayout.WIDTH, 1280, 3840)


def get_motion(params: dict[str, Any]) -> dict[str, Any]:
    until = _sequence.deadline()
    folder = text_param(params, "folder")
    if _film and _film.folder == folder and params.get("offset"):
        return film_chunk(params, _film, until)

    target = text_param(params, "save")
    image = bool_param(params, "image") or bool(folder)
    nodes, source = pick_nodes(params)
    sampled_total = len(nodes)
    nodes = nodes[:MAX_NODES]
    named = matching(split_names(text_param(params, "names")))
    holders = [node for node in named if node not in nodes and holds_skeleton(node)]
    frames, clip = pick_frames(params)
    contacts = contact_paths(params)
    asked = matching(split_names(text_param(params, "joints")))
    loop = bool_param(params, "loop")
    unit = unit_per_cm()
    ground = (number_text(params, "ground") or 0.0) / unit

    root = common_root(nodes + contacts) if loop else ""
    hidden = [path for path in [root] + contacts if path and path not in nodes]
    step = framespec.uniform_step(frames)
    even = bool(step) and step <= MOTION_STEP
    against = split_names(text_param(params, "against"))
    samples = _motionagainst.named(against, clip, step, MAX_FRAMES)
    if not even and (asked or target or image or samples):
        raise BridgeError(
            "Joint angles need evenly spaced frames at most 2 apart.",
            hint="Use --frames A:B, --frames A:B:2 or --clip NAME.",
        )
    groups = _motionreport.groups_of(contacts, asked, nodes) if even else []
    parts = [path for group in groups for path in group.parents]
    paths = unique(nodes + hidden + holders + parts)
    attrs = split_names(text_param(params, "attrs"))
    with scene_kept():
        tracks = sampled_tracks(paths, frames, _sampling.deadline_after())
        table = attr_values(attr_nodes(params, nodes), frames, attrs) if attrs else None
    size = _motionreport.body_size(groups, tracks, contacts)
    if size < 1.0:
        size = reference_size([tracks[path] for path in nodes], nodes, unit)
    nodes += [path for path in holders if motioncheck.moves(tracks[path])]
    shown = [tracks[path] for path in nodes]

    all_clips = [(float(c["range"][0]), float(c["range"][1])) for c in clips()]
    near = overlapping(all_clips, frames)
    setup = motioncheck.Setup(
        frames, motioncheck.spans(frames, near), size, unit, _sampling.up_index(), fps()
    )

    result = head(setup, clip, step, near)
    result["nodes"] = {**node_stats(shown, setup, sampled_total), "source": source}

    issues: list[dict[str, Any]] = []
    if even:
        measured = _motionreport.measure(clip, groups, tracks, asked, contacts, nodes, setup, loop)
        found = _motionreport.summary(measured)
        if contacts:
            result["contacts"] = found.pop("contacts")
        issues.extend(motioncheck.pop_issues(shown, setup))
        issues.extend(bone_issues(groups, nodes, tracks, setup))
        issues.extend(measured.slides)
        issues.extend(motioncheck.sunk_issues([tracks[path] for path in contacts], setup, ground))
        if loop:
            anchor = tracks[root] if root else world_track(len(frames))
            info, seams = motioncheck.loop_report(shown, anchor, setup, set(contacts))
            result["loop"] = info
            issues.extend(seams)
    else:
        result["note"] = (
            "Motion checks need evenly spaced frames at most 2 apart, so only the keys were "
            "checked. Use --frames A:B or A:B:2."
        )

    curves = [data for data in map(curve_data, driver_curves(nodes, source)) if data]
    window = (frames[0], frames[-1])
    issues.extend(motioncheck.key_issues(curves, window, all_clips or [animation_range()], near))
    known = [tracks[path] for path in nodes + hidden]
    issues = sort_issues(motioncheck.fold_children(issues, known))

    compared = None
    if even:
        report = measured.report._replace(issues=issues)
        result.update(found)
        if samples:

            def measure_clip(name: str, at: list[float], deadline: float) -> Report:
                with scene_kept():
                    moves = sampled_tracks(parts, at, deadline)
                whole = setup._replace(
                    frames=at,
                    spans=[(0, len(at) - 1)],
                    size=_motionreport.body_size(groups, moves, contacts) or setup.size,
                )
                return _motionreport.measure(
                    name, groups, moves, measured.picked, contacts, nodes, whole, loop
                ).report

            reports = _motionagainst.reports(samples, measure_clip)
            compared = motioncompare.compare(report, reports)
            result["against"] = motioncompare.summary(report, compared)
    counts = Counter(issue["type"] for issue in issues)
    result["issues"] = {**listing(issues, ISSUE_LIMIT), "counts": dict(counts)}
    if image:
        if not report.joints:
            raise nothing_to_draw(report, [tracks[path].name for path in nodes])
        whole = measured._replace(report=report)
        drawn = Drawn(folder, dict(result), whole, compared, ground)
        result.update(film_chunk(params, drawn, until) if folder else sheet(params, drawn))
    if target:
        result["saved"] = _motionreport.save(report, target)
    if table:
        result["values"] = table
    elif bool_param(params, "values"):
        result["values"] = world_values(nodes, tracks, frames, unit)
    return result
