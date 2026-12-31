"""`bmaya diff --save` and `--against FILE`: the skin of two scenes compared over the same frames
and held poses."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import poseskin, statespec, surfacegap
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _gapsheet, _sampling, _skin, _state, _timeline
from bmaya_bridge.handlers._common import (
    bool_param,
    dag_path,
    few,
    fps,
    int_param,
    leaf,
    listing,
    rnd,
    rnd_list,
    scene_kept,
    split_names,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._heat import Painted
from bmaya_bridge.handlers._rows import Box, plan_rows
from bmaya_bridge.handlers.mesh import has_geometry, meshes_under, name_alone, target_meshes
from bmaya_bridge.handlers.views import MAX_WORK
from bmaya_bridge.nearest import Surface
from bmaya_bridge.poseskin import Saved, SavedMesh, State

SAVE_SECONDS = 70.0
COMPARE_SECONDS = 35.0
"""The poses are thinned to about this long; the command line waits 100, and a comparison has to
look at the worst poses again and draw them."""
WORST_SHOWN = 10
PER_MESH = 3
ISSUES_SHOWN = 5
NAMES_SHOWN = 20
DRAWN = 3
SURFACE_POINTS = 10_000
OTHER_TOPOLOGY = 1e-3
"""Meshes with other faces never lie on each other: less than this share of their size is not
listed."""


class Pair(NamedTuple):
    """A mesh of the file and the same one here. `same` is true when their faces are the same."""

    old: SavedMesh
    shape: str
    name: str
    same: bool
    triangles: np.ndarray


class Most(NamedTuple):
    """The largest distance met at every point of a pair, and the state it was met in. Points of
    the mesh here come first, then those of the file when the faces differ."""

    spots: np.ndarray
    values: np.ndarray
    states: np.ndarray


class Found(NamedTuple):
    """A place that is off, looked at again in the pose where it is most."""

    pair: Pair
    index: int
    state: State
    vertex: int
    distance: float
    was: np.ndarray
    at: np.ndarray
    span: float
    whole: bool


def read_points(shape: str) -> np.ndarray:
    points = om.MFnMesh(dag_path(shape)).getPoints(om.MSpace.kWorld)
    return np.array([(point.x, point.y, point.z) for point in points]).reshape(-1, 3)


def read_faces(shape: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mesh = om.MFnMesh(dag_path(shape))
    counts, corners = mesh.getVertices()
    triangles = np.array(mesh.getTriangles()[1], dtype=np.int64).reshape(-1, 3)
    return np.array(counts), np.array(corners), triangles


def scene_meshes(visible: bool) -> list[str]:
    """Every mesh of the scene, whatever is selected."""
    meshes = cmds.ls(type="mesh", long=True, noIntermediate=True) or []
    if visible:
        meshes = [mesh for mesh in meshes if _sampling.dag_path(mesh).isVisible()]
    return [mesh for mesh in meshes if has_geometry(mesh)]


def named_meshes(names: str) -> list[str]:
    if names:
        found = [mesh for mesh in target_meshes(names)[0] if has_geometry(mesh)]
    else:
        found = scene_meshes(visible=True)
    if not found:
        raise BridgeError(
            "No mesh to compare.", hint="`bmaya scene --type mesh` lists the meshes of the scene."
        )
    return found


def path_name(shape: str) -> str:
    """The path of the mesh without namespaces: its transform's, or its own beside others."""
    node = shape.rpartition("|")[0]
    if meshes_under(node) != [shape]:
        node = shape
    return "|".join(leaf(part) for part in node.strip("|").split("|"))


def planned(params: dict[str, Any]) -> tuple[list[State], dict[str, tuple[float, float]]]:
    """The poses `--clip`, `--frames` and `--row` name, or the one the scene stands in."""
    here = cmds.currentTime(query=True)
    states: list[State] = []
    clips = {}
    if text_param(params, "frames") and text_param(params, "clip"):
        raise BridgeError(
            "Pass --frames or --clip, not both.", hint="--clip A,B takes several whole clips."
        )
    for name in split_names(text_param(params, "clip")):
        chosen = _timeline.resolve_frames({"clip": name})
        frames = chosen.values
        clips[name] = (frames[0], frames[-1])
        states += [state._replace(start=frames[0]) for state in poseskin.clip_states(name, frames)]
    chosen = _timeline.resolve_frames({"frames": text_param(params, "frames")})
    if chosen:
        states += poseskin.clip_states("", chosen.values)
    for text in params.get("poses") or []:
        row = plan_rows({"rows": [str(text)]})[0]
        states.append(State(row.label, here, sets=tuple(str(text).split())))
    return states or poseskin.clip_states("", [here]), clips


def look(state: State, shapes: list[str]) -> list[np.ndarray]:
    """The points of the meshes in a pose. The caller puts the frame back."""
    if not state.sets:
        cmds.currentTime(state.frame, update=True)
        return [read_points(shape) for shape in shapes]
    with _state.holding(statespec.parse_sets(list(state.sets)), state.frame):
        return [read_points(shape) for shape in shapes]


def as_many_as_fit(
    states: list[State], work: Callable[[State], object], seconds: float, room: int
) -> list[State]:
    """The poses, thinned to what the file has room for and the work on each has time for."""
    if len(states) < 2:
        return states
    started = time.perf_counter()
    work(states[len(states) // 2])
    work(states[0])
    each = (time.perf_counter() - started) / 2.0
    return poseskin.thinned(states, min(room, max(2, int(seconds / max(each, 1e-6)))))


def parents_of(shapes: list[str]) -> dict[str, str]:
    """The parent of every joint that moves these meshes."""
    found = {}
    for shape in shapes:
        for cluster in _skin.clusters_of(shape):
            for path in _skin.skin_fn(cluster).influenceObjects():
                node = path.fullPathName()
                found[leaf(node)] = leaf(node.rpartition("|")[0])
    return found


def save_skin_poses(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    path = text_param(params, "path")
    shapes = named_meshes(text_param(params, "names"))
    states, clips = planned(params)
    faces = [read_faces(shape) for shape in shapes]
    counts = [om.MFnMesh(dag_path(shape)).numVertices for shape in shapes]
    with scene_kept():
        kept = as_many_as_fit(
            states, lambda state: look(state, shapes), SAVE_SECONDS, poseskin.room_for(sum(counts))
        )
        points = [np.empty((len(kept), count, 3), dtype=np.float32) for count in counts]
        for index, state in enumerate(kept):
            for shape, own, now in zip(shapes, points, look(state, shapes), strict=True):
                if len(now) != own.shape[1]:
                    raise BridgeError(
                        f"{name_alone(shape)} has another vertex count at {state.label}.",
                        hint="Name the meshes that keep theirs: bmaya diff A,B --save FILE.npz",
                    )
                own[index] = now
    held = tuple(str(item) for item in (params.get("state") or {}).get("set") or [])
    meshes = [
        SavedMesh(path_name(shape), *own_faces, own)
        for shape, own_faces, own in zip(shapes, faces, points, strict=True)
    ]
    saved = Saved(
        cmds.file(query=True, sceneName=True, shortName=True) or "untitled",
        cmds.currentUnit(query=True, linear=True),
        cmds.upAxis(query=True, axis=True),
        fps(),
        [state._replace(sets=(*held, *state.sets)) for state in kept],
        clips,
        parents_of(shapes),
        meshes,
    )
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        poseskin.write(path, saved)
    except OSError as exc:
        raise BridgeError(
            f"Cannot write {path}: {exc.strerror}.", hint="Name a file in a folder you can write."
        ) from exc
    result: dict[str, Any] = {
        "path": path,
        "size": os.path.getsize(path),
        "scene": saved.scene,
        "meshes": listing([name_alone(shape) for shape in shapes], NAMES_SHOWN),
        "verts": sum(counts),
        "states": len(kept),
        "next": f"open the other scene, then `bmaya diff --against {path} -o worst.png`",
    }
    if len(kept) < len(states):
        result["thinned"] = {"kept": len(kept), "of": len(states)}
    if not text_param(params, "clip") and len(states) == 1:
        result["note"] = "one pose only; --clip A,B, --frames 0:30 or --row save more"
    result["seconds"] = rnd(time.perf_counter() - started, 1)
    return result


def read_saved(path: str) -> Saved:
    if not os.path.isfile(path):
        raise BridgeError(
            f"There is no file {path}.",
            hint="Save one in the other scene: `bmaya diff --clip walk --save before.npz`.",
        )
    try:
        return poseskin.read(path)
    except (ValueError, OSError) as exc:
        raise BridgeError(
            f"Cannot read {path}: {exc}.",
            hint="Save it again in the other scene: `bmaya diff --clip walk --save before.npz`.",
        ) from exc


def paired(saved: Saved, names: str) -> tuple[list[Pair], dict[str, list[str]]]:
    """The meshes of the file with those here, and the names that have no pair."""
    shapes = named_meshes(names) if names else scene_meshes(visible=False)
    here = [path_name(shape) for shape in shapes]
    before = [mesh.name for mesh in saved.meshes]
    pairs, several = poseskin.pair_names(before, here)
    if names and not pairs and len(before) == len(here) == 1:
        pairs = [(0, 0)]
    found = []
    for one, two in pairs:
        old, shape = saved.meshes[one], shapes[two]
        counts, corners, triangles = read_faces(shape)
        same = np.array_equal(old.counts, counts) and np.array_equal(old.corners, corners)
        found.append(Pair(old, shape, name_alone(shape), same, triangles))
    left = {one for one, _ in pairs}
    unpaired: dict[str, list[str]] = {}
    if not names:
        only_file = [leaf(name) for index, name in enumerate(before) if index not in left]
        shown = {pair.shape for pair in found}
        only_here = [
            name_alone(shape) for shape in scene_meshes(visible=True) if shape not in shown
        ]
        unpaired = {"file": only_file, "here": only_here}
    unpaired["several"] = [leaf(name) for name in several]
    if not found:
        raise BridgeError(
            f"No mesh here has the name of one in the file: {few(before, 8)}.",
            hint="Name one mesh here to compare it with a file that holds one: "
            "bmaya diff NAME --against FILE.npz",
        )
    return found, {kind: listed for kind, listed in unpaired.items() if listed}


def renamed(sets: tuple[str, ...]) -> tuple[str, ...]:
    """The held values with the names their nodes have here: a node may be in another namespace."""
    out = []
    for item in sets:
        plug, equals, value = item.partition("=")
        node, dot, attr = plug.partition(".")
        if not cmds.ls(node):
            close = cmds.ls(leaf(node), recursive=True) or []
            node = close[0] if len(close) == 1 else node
        out.append(node + dot + attr + equals + value)
    return tuple(out)


def why_not(state: State) -> str:
    """Why the values of a pose cannot be held here; empty when they can."""
    try:
        for plug, _ in statespec.parse_sets(list(state.sets)):
            for each in _state.matching(plug):
                _state.check(each)
    except BridgeError as error:
        return error.message
    return ""


def apart(pair: Pair, before: np.ndarray, now: np.ndarray) -> np.ndarray:
    """How far each point is off: from its own old place, or from the other surface when the faces
    differ, points of the mesh here first."""
    if pair.same:
        return np.linalg.norm(now - before, axis=1)
    before = before.astype(np.float64)
    old = Surface(before, pair.old.triangles)
    there = spread(old, now)
    back = spread(Surface(now, pair.triangles), before)
    return np.concatenate([there, back])


def stride_of(count: int) -> int:
    return max(1, count // SURFACE_POINTS)


def spread(surface: Surface, points: np.ndarray) -> np.ndarray:
    """The distances of the points, 0 for those left out of a very dense mesh."""
    stride = stride_of(len(points))
    out = np.zeros(len(points))
    out[::stride] = surface.closest(points[::stride]).distances
    return out


def scan(pairs: list[Pair], states: list[tuple[int, State]]) -> list[Most]:
    found: list[Most] = []
    shapes = [pair.shape for pair in pairs]
    for index, state in states:
        for number, (pair, now) in enumerate(zip(pairs, look(state, shapes), strict=True)):
            before = pair.old.points[index]
            off = apart(pair, before, now)
            if len(found) <= number:
                spots = now if pair.same else np.concatenate([now, before])
                found.append(Most(spots, off, np.full(len(off), index)))
                continue
            most = found[number]
            higher = off > most.values
            most.values[higher] = off[higher]
            most.states[higher] = index
    return found


def worst_places(
    pairs: list[Pair], most: list[Most], least: float
) -> list[tuple[Pair, int, surfacegap.Place, int]]:
    """Per place: the pair, the state, the place, and its point, below zero for one of the file."""
    found = []
    for pair, each in zip(pairs, most, strict=True):
        count = len(each.values) if pair.same else len(each.values) - pair.old.points.shape[1]
        size = surfacegap.diagonal(each.spots)
        edges = surfacegap.longest_edges(surfacegap.Mesh(each.spots[:count], pair.triangles))
        own_least = least if pair.same else max(least, OTHER_TOPOLOGY * size)
        for place in surfacegap.places(
            each.spots, each.values, own_least, size, PER_MESH, float(np.median(edges)) * 1.5
        ):
            point = place.sample if place.sample < count else count - place.sample - 1
            found.append((pair, int(each.states[place.sample]), place, point))
    return sorted(found, key=lambda row: -row[2].value)


def look_again(
    row: tuple[Pair, int, surfacegap.Place, int], state: State, now: np.ndarray
) -> Found:
    pair, index, place, point = row
    before = pair.old.points[index].astype(np.float64)
    whole = False
    if pair.same:
        was, at, vertex = before[point], now[point], point
        whole = poseskin.moved_whole(before, now)
    elif point >= 0:
        at, vertex = now[point], point
        was = Surface(before, pair.old.triangles).closest(at[None]).points[0]
    else:
        was = before[-point - 1]
        at = Surface(now, pair.triangles).closest(was[None]).points[0]
        vertex = int(np.linalg.norm(now - at, axis=1).argmin())
    return Found(pair, index, state, vertex, place.value, was, at, place.span, whole)


def joint_of(shape: str, vertex: int) -> str:
    """The joint that moves the vertex most."""
    clusters = _skin.clusters_of(shape)
    if not clusters:
        return ""
    component = om.MFnSingleIndexedComponent()
    one = component.create(om.MFn.kMeshVertComponent)
    component.addElement(vertex)
    skin = _skin.skin_fn(clusters[0])
    weights, _ = skin.getWeights(dag_path(shape), one)
    if not len(weights):
        return ""
    return skin.influenceObjects()[int(np.argmax(np.array(weights)))].partialPathName()


def row_of(found: Found, saved: Saved) -> dict[str, Any]:
    per_cm = unit_per_cm()
    row: dict[str, Any] = {
        "mesh": found.pair.name,
        "state": found.state.label,
        "distance": rnd(found.distance * per_cm),
        "vertex": found.vertex,
        "at": rnd_list(found.at * per_cm),
        "was": rnd_list(found.was * per_cm),
        "span": rnd(found.span * per_cm, 2),
    }
    joint = joint_of(found.pair.shape, found.vertex)
    if joint:
        row["near"] = joint
        now = parents_of([found.pair.shape]).get(leaf(joint), "")
        was = saved.parents.get(leaf(joint))
        if was is None:
            row["joint_is_new"] = True
        elif was != now:
            row["parent"] = {"was": was, "now": now}
    if found.whole:
        row["whole"] = True
    return row


def said(row: dict[str, Any], unit: str) -> str:
    text = f"{row['mesh']} is {row['distance']} {unit} off at {row['state']}"
    if row.get("whole"):
        return f"{text}: the mesh moved as a whole"
    text += f", vertex {row['vertex']}"
    if "near" in row:
        text += f" near {row['near']}"
    if "parent" in row:
        parent = row["parent"]
        text += f", which hangs under {parent['now'] or 'nothing'}, was under "
        text += f"{parent['was'] or 'nothing'}"
    elif "joint_is_new" in row:
        text += ", which did not move the skin before"
    return text


def compare_skin_poses(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    path = text_param(params, "path")
    names = text_param(params, "names")
    limit = int_param(params, "limit", WORST_SHOWN, 1, 200)
    longest = int_param(params, "max_size", 1600, 400, 4000)
    saved = read_saved(path)
    pairs, unpaired = paired(saved, names)
    ranges: dict[str, list[tuple[float, float]]] = {}
    for clip in _timeline.clips():
        ranges.setdefault(clip["name"], []).append((clip["range"][0], clip["range"][1]))
    plan = poseskin.pair_states(saved, ranges)
    missing = list(plan.missing)
    states = []
    for index, state in plan.states:
        state = state._replace(sets=renamed(state.sets))
        why = why_not(state) if state.sets else ""
        if why:
            missing.append({"state": state.label, "why": why})
        else:
            states.append((index, state))
    if not states:
        raise BridgeError(
            f"None of the poses of the file can be held here. {missing[0]['why']}",
            hint="`bmaya rig` lists the controls here; save poses both scenes can take.",
        )

    least = poseskin.tolerance([pair.old for pair in pairs])
    unit = cmds.currentUnit(query=True, linear=True)
    result: dict[str, Any] = {}
    with scene_kept():
        number_of = {state: index for index, state in states}
        fitting = as_many_as_fit(
            [state for _, state in states],
            lambda state: scan(pairs, [(number_of[state], state)]),
            COMPARE_SECONDS,
            len(states),
        )
        scanned = [(number_of[state], state) for state in fitting]
        most = scan(pairs, scanned)
        by_number = dict(scanned)
        found = []
        places = worst_places(pairs, most, least)
        for row in places[:limit]:
            state = by_number[row[1]]
            found.append(look_again(row, state, look(state, [row[0].shape])[0]))
        if bool_param(params, "image"):
            result.update(draw(found, pairs, longest))
    rows = [row_of(each, saved) for each in found]

    issues = [said(row, unit) for row in rows[:ISSUES_SHOWN]]
    for kind, where in (("file", "only in the file"), ("here", "only here")):
        if unpaired.get(kind):
            issues.append(f"meshes {where}: {few(unpaired[kind], 8)}")
    if unpaired.get("several"):
        issues.append(
            f"several meshes here have the name of one in the file, not compared: "
            f"{few(unpaired['several'], 8)}"
        )
    if missing:
        first = missing[0]
        issues.append(f"poses not compared: {len(missing)}, first {first['state']}: {first['why']}")
    result["ok"] = not issues
    result["issues"] = issues
    result["next"] = next_step(rows, path, names, bool_param(params, "image"))
    result["worst"] = {"items": rows, "shown": len(rows), "total": len(places)}
    result["meshes"] = listing(mesh_rows(pairs, most, by_number), NAMES_SHOWN)
    result["states"] = {"compared": len(scanned), "of": len(saved.states)}
    if missing:
        result["missing"] = listing(missing, NAMES_SHOWN)
    if plan.clips:
        result["clips"] = plan.clips
    if unpaired:
        result["unpaired"] = {
            kind: listing(listed, NAMES_SHOWN) for kind, listed in unpaired.items()
        }
    result["against"] = {"path": path, "scene": saved.scene}
    notes = [each for each in (result.get("note"), scene_note(saved)) if each]
    if notes:
        result["note"] = "; ".join(notes)
    result["tolerance"] = rnd(least * unit_per_cm(), 6)
    result["unit"] = unit
    result["seconds"] = rnd(time.perf_counter() - started, 1)
    return result


def mesh_rows(
    pairs: list[Pair], most: list[Most], states: dict[int, State]
) -> list[dict[str, Any]]:
    """Every mesh compared, the most different first."""
    rows = []
    for pair, each in zip(pairs, most, strict=True):
        worst = int(each.values.argmax())
        row = {
            "name": pair.name,
            "by": "vertices" if pair.same else "surface",
            "largest": rnd(float(each.values[worst]) * unit_per_cm()),
            "state": states[int(each.states[worst])].label,
        }
        stride = stride_of(max(len(each.values) - pair.old.points.shape[1], 0))
        if not pair.same and stride > 1:
            row["measured"] = f"every {stride}th vertex"
        rows.append(row)
    return sorted(rows, key=lambda row: -row["largest"])


def scene_note(saved: Saved) -> str:
    notes = []
    up = cmds.upAxis(query=True, axis=True)
    if saved.up != up:
        notes.append(f"the file has {saved.up} up and this scene {up}: the poses lie apart")
    if abs(saved.fps - fps()) > 1e-3:
        notes.append(
            f"the file has {rnd(saved.fps, 3)} fps and this scene {rnd(fps(), 3)}: frames are "
            "compared by number"
        )
    return "; ".join(notes)


def next_step(rows: list[dict[str, Any]], path: str, names: str, drawn: bool) -> str:
    if not rows:
        return "The skin is the same in every pose compared."
    row = rows[0]
    if not drawn:
        call = " ".join(["bmaya diff", *([names] if names else []), "--against", path])
        return f"`{call} -o worst.png` draws the worst places in both scenes."
    if "near" in row:
        return (
            f"`bmaya bones {row['near']}` shows the joint and its parent; `bmaya skin "
            f"{row['mesh']} --verts {row['vertex']}` the weights there."
        )
    return f"`bmaya object {row['mesh']}` shows what drives the mesh."


class Shown(NamedTuple):
    """A pose as the picture draws it: the old skin, the new one, and how far each point is off."""

    old: list[Painted]
    new: list[Painted]
    offs: list[np.ndarray]
    whole: Box


def shown_pose(pairs: list[Pair], index: int, state: State, largest: float) -> Shown:
    """With other faces the old skin is colored too: a place may be off from one side only."""
    old = []
    new = []
    offs = []
    for pair, now in zip(pairs, look(state, [pair.shape for pair in pairs]), strict=True):
        before = pair.old.points[index].astype(np.float64)
        back = None
        if pair.same:
            off = np.linalg.norm(now - before, axis=1)
        else:
            off = Surface(before, pair.old.triangles).closest(now).distances
            back = Surface(now, pair.triangles).closest(before).distances / largest
        old.append(Painted(before, pair.old.triangles, back))
        new.append(Painted(now, pair.triangles, off / largest))
        offs.append(off)
    return Shown(old, new, offs, _gapsheet.box_of([*old, *new]))


def tiles(title: str, each: Found, own: int, shown: Shown) -> list[_gapsheet.Picture]:
    """The place in both scenes from one camera, and where it is on the figure."""
    old, new, offs, whole = shown
    spots = np.stack([each.was, each.at])
    box = _gapsheet.box_around(spots, 0.0, whole)
    points = new[own].points
    close = np.linalg.norm(points - each.at, axis=1) <= each.span
    around = points[close & (offs[own] >= 0.5 * each.distance)]
    around = around if len(around) else each.at[None]
    view = _gapsheet.best_view(around, each.at - each.was, new, box)

    unit = cmds.currentUnit(query=True, linear=True)
    size = f"{_gapsheet.short(each.distance * unit_per_cm())} {unit} off"
    near = joint_of(each.pair.shape, each.vertex)
    where = f"vertex {each.vertex}" + (f" near {near}" if near else "")
    before = [_gapsheet.Ring(each.was)]
    after = [_gapsheet.Ring(each.at, start=each.was)]
    return [
        _gapsheet.Picture(old, box, view, title, "in the file", before),
        _gapsheet.Picture(new, box, view, f"here: {size}", where, after),
        _gapsheet.Picture(new, whole, view, "the whole figure here", view, after),
    ]


def draw(found: list[Found], pairs: list[Pair], longest: int) -> dict[str, Any]:
    """A line per place: the old skin and the new one from one camera, and the whole figure."""
    if not found:
        return {"note": "no picture: nothing is off"}
    chosen = found[:DRAWN]
    triangles = sum(len(pair.triangles) for pair in pairs)
    note = ""
    if triangles * 3 * len(chosen) > MAX_WORK:
        kept = [each.pair.shape for each in chosen]
        fewer = [pair for pair in pairs if pair.shape in kept]
        if len(fewer) < len(pairs):
            note = "the picture has the meshes that are off, the others are too many to draw"
        pairs = fewer
    largest = chosen[0].distance
    poses: dict[int, Shown] = {}
    pictures = []
    for number, each in enumerate(chosen):
        if each.index not in poses:
            poses[each.index] = shown_pose(pairs, each.index, each.state, largest)
        title = f"{number + 1}  {each.pair.name}, {each.state.label}"
        own = [pair.shape for pair in pairs].index(each.pair.shape)
        pictures += tiles(title, each, own, poses[each.index])
    legend = _gapsheet.heat_legend(largest * unit_per_cm(), "same place")
    drawn = _gapsheet.draw("diff", pictures, 3, longest, legend)
    if note:
        drawn["note"] = note
    return drawn
