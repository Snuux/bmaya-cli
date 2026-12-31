"""The artist's own work on a skin, kept while bmaya changes the rest of it.

bmaya leaves on the skin cluster, in the string attribute `bmayaSkin`, the weights it gave last
and the steps that made them (`bmaya_bridge.skinmemory`). A vertex with other weights now was
done by hand: `--bind`, `--fix`, `--fold` and `--helpers` go round it until `--free` gives it back.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bendcheck, skincarry, skinmemory, skinweights
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _scipy
from bmaya_bridge.handlers._common import dag_path, display_name, few, listing, undo_off
from bmaya_bridge.handlers._fixzone import Asking, measured, read_subject, selected_verts
from bmaya_bridge.handlers._skin import (
    all_verts,
    influence_names,
    skin_fn,
    write_undoable,
)
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.nearest import Surface
from bmaya_bridge.skinmemory import Memory, Step
from bmaya_bridge.skinweights import Row
from bmaya_bridge.surfacegap import Mesh

ATTR = "bmayaSkin"
ALL = "all"
WHERE_SHOWN = 5
JOINTS_SHOWN = 5
STEPS_SHOWN = 3
WHOLE = 0.995
"""Weights that add up to less: a joint was deleted, and its share with it."""
GONE = "a deleted joint"
JOINT_PARAMS = ("root", "skip", "bones", "joint", "role", "zone", "pin")
TOKEN = re.compile(r"[^,+=: ]+")
ROLE_JOINT = re.compile(r"(?<==)[^,]+")


class Kept(NamedTuple):
    """A skin with what bmaya remembers of it. `joints` are the full paths of the influences, the
    columns of `weights` and of `remembered`. `lost` is the weight that went with deleted
    joints, by their names. Without a `memory` nothing can be told, and nothing is held."""

    cluster: str
    shape: str
    joints: list[str]
    weights: np.ndarray
    remembered: np.ndarray
    held: np.ndarray
    lost: dict[str, np.ndarray]
    memory: Memory | None
    why: str

    @property
    def steps(self) -> list[Step]:
        return self.memory.steps if self.memory else []

    @property
    def name(self) -> str:
        return display_name(transform_of(self.shape))

    def columns_in(self, joints: list[str]) -> list[int]:
        return [joints.index(joint) for joint in self.joints]


def full_paths(cluster: str) -> list[str]:
    return [path.fullPathName() for path in skin_fn(cluster).influenceObjects()]


def rest_points(cluster: str, shape: str) -> np.ndarray:
    """The mesh before the skin, in its own space: moving the model does not change it."""
    fn = skin_fn(cluster)
    source = om.MFnMesh(fn.inputShapeAtIndex(fn.indexForOutputShape(dag_path(shape).node())))
    return np.array(source.getPoints())[:, :3]


def edges_of(shape: str) -> tuple[np.ndarray, np.ndarray]:
    """Both ends of every edge."""
    counts, corners = (np.array(part) for part in om.MFnMesh(dag_path(shape)).getVertices())
    last = np.cumsum(counts) - 1
    after = np.arange(len(corners)) + 1
    after[last] -= counts
    pairs = np.sort(np.stack([corners, corners[after]], axis=1), axis=1)
    return tuple(np.unique(pairs, axis=0).T)


def read(cluster: str, shape: str) -> Kept:
    fn = skin_fn(cluster)
    influences = fn.influenceObjects()
    joints = [path.fullPathName() for path in influences]
    count = om.MFnMesh(dag_path(shape)).numVertices
    flat, width = fn.getWeights(dag_path(shape), all_verts(count))
    weights = np.array(flat).reshape(count, width)
    nothing = np.zeros(count, bool)
    blank = Kept(cluster, shape, joints, weights, weights.copy(), nothing, {}, None, "")

    if not cmds.attributeQuery(ATTR, node=cluster, exists=True):
        return blank._replace(why="bmaya has no record of who made this skin")
    memory = skinmemory.unpacked(cmds.getAttr(f"{cluster}.{ATTR}") or "")
    if memory is None:
        return blank._replace(why="the record that bmaya left cannot be read")
    points = rest_points(cluster, shape)
    if len(points) != count:
        return blank._replace(
            why="history after the skin made other vertices than the weights are for (bake it: "
            "Edit > Delete by Type > Non-Deformer History)"
        )
    known = np.arange(count)
    if len(memory.points) != count:
        known = skinmemory.same_vertices(memory.points, points)
        if (known >= 0).sum() < skinmemory.ALIKE * min(count, len(memory.points)):
            return blank._replace(why="the mesh is another than the one bmaya gave weights to")

    numbers = [fn.indexForInfluenceObject(path) for path in influences]
    names = [path.partialPathName() for path in influences]
    old = known >= 0
    remembered = np.where(old[:, None], 0.0, weights)
    gone: dict[int, np.ndarray] = {}
    renamed = {}
    for column, (number, name) in enumerate(memory.joints):
        rows = memory.rows[known[old], column]
        if number in numbers:
            remembered[old, numbers.index(number)] += rows
            renamed[name] = names[numbers.index(number)]
        elif name in names:
            remembered[old, names.index(name)] += rows
        else:
            gone[number] = np.zeros(count)
            gone[number][old] = rows
    called = dict(memory.joints)
    lost = lost_weights(cluster, weights, numbers, gone)
    held = np.zeros(count, bool)
    held[old] = memory.hand[known[old]]
    held |= skinmemory.changed_by_hand(remembered, weights)
    for number in gone.keys() | lost.keys():
        was, now = (part.get(number, np.zeros(count)) for part in (gone, lost))
        held |= np.abs(was - now) > skinmemory.BY_HAND
    if not old.all():
        held = skinmemory.between(old, held & old, *edges_of(shape))
    memory = memory._replace(steps=[step_renamed(step, renamed) for step in memory.steps])
    by_name = {called.get(number, GONE): share for number, share in lost.items()}
    return Kept(cluster, shape, joints, weights, remembered, held, by_name, memory, "")


def lost_weights(
    cluster: str, weights: np.ndarray, numbers: list[int], gone: dict[int, np.ndarray]
) -> dict[int, np.ndarray]:
    """Maya leaves the weight of a deleted joint in the skin cluster, where no command of its own
    reads it: by the number the joint had."""
    short = weights.sum(axis=1) < WHOLE
    for rows in gone.values():
        short |= rows > 0.0
    lost: dict[int, np.ndarray] = {}
    for vertex in np.flatnonzero(short).tolist():
        plug = f"{cluster}.weightList[{vertex}].weights"
        for number in cmds.getAttr(plug, multiIndices=True) or []:
            share = 0.0 if number in numbers else cmds.getAttr(f"{plug}[{number}]")
            if share > skinweights.NO_WEIGHT:
                lost.setdefault(number, np.zeros(len(weights)))[vertex] = share
    return lost


def step_renamed(step: Step, names: dict[str, str]) -> Step:
    """The step with the names its joints have now."""
    names = {old: new for old, new in names.items() if old != new}
    if not names:
        return step
    params = dict(step.params)
    for key in JOINT_PARAMS:
        if key in params:
            # A place of --bend and the role before "=" may be spelled like a joint.
            places = bendcheck.PLACES if key in ("zone", "pin", "joint") else ()
            new = {old: name for old, name in names.items() if old not in places}
            token = ROLE_JOINT if key == "role" else TOKEN
            params[key] = token.sub(lambda found, new=new: new.get(found[0], found[0]), params[key])
    return step._replace(params=params)


def remember(
    cluster: str,
    shape: str,
    remembered: np.ndarray,
    held: np.ndarray,
    steps: list[Step],
    whole: bool,
) -> None:
    """Part of the caller's undo step, like the weights it goes with."""
    fn = skin_fn(cluster)
    joints = [
        (fn.indexForInfluenceObject(path), path.partialPathName()) for path in fn.influenceObjects()
    ]
    points = rest_points(cluster, shape)
    text = skinmemory.packed(Memory(joints, remembered, held, points, steps, whole))
    if not cmds.attributeQuery(ATTR, node=cluster, exists=True):
        cmds.addAttr(cluster, longName=ATTR, dataType="string", hidden=True)
    cmds.setAttr(f"{cluster}.{ATTR}", text, type="string")


def asking_of(shape: str, cluster: str, spec: str) -> Asking:
    """Reads zones of --free; the places of --bend are looked for only when one is named."""
    _scipy.load(("skinning.zone",), "bmaya skin --free")
    subject = read_subject(shape, cluster)
    places = {part.strip().partition(":")[0] for part in spec.split("+")}
    with undo_off():
        before = measured(subject, "") if places & set(bendcheck.PLACES) else None
    return Asking(subject, before, selected_verts(shape))


def zone_of(asking: Asking, spec: str) -> np.ndarray:
    if spec == ALL:
        return np.ones(len(asking.subject.weights), bool)
    return asking.verts_of(spec)


def freed(kept: Kept, zone: np.ndarray) -> Kept:
    """The zone is no longer the artist's: its weights now count as given by bmaya."""
    remembered = np.where(zone[:, None], kept.weights, kept.remembered)
    return kept._replace(held=kept.held & ~zone, remembered=remembered)


def dense(rows: list[Row], names: list[str]) -> np.ndarray:
    column = {name: index for index, name in enumerate(names)}
    out = np.zeros((len(rows), len(names)))
    for vertex, row in enumerate(rows):
        for name, weight in row.items():
            out[vertex, column[name]] = weight
    return out


def sparse(rows: np.ndarray, names: list[str]) -> list[Row]:
    out: list[Row] = [{} for _ in rows]
    for vertex, column in zip(*np.nonzero(rows > skinweights.NO_WEIGHT), strict=True):
        out[vertex][names[column]] = float(rows[vertex, column])
    return out


def in_columns(rows: np.ndarray, columns: list[int], width: int) -> np.ndarray:
    out = np.zeros((len(rows), width))
    out[:, columns] = rows
    return out


def before_bind(name: str, cluster: str, shape: str, free: str) -> Kept | None:
    """The hand work that a new bind goes round; None for a mesh with no skin yet."""
    if not cluster:
        if free:
            raise BridgeError(
                f"'{name}' has no skin, so nothing of it is held.",
                hint=f"Leave --free out: bmaya skin {name} --bind ROOT",
            )
        return None
    kept = read(cluster, shape)
    if free and kept.held.any():
        kept = freed(kept, zone_of(asking_of(shape, cluster, free), free))
    return kept


def whole_rows(kept: Kept) -> np.ndarray:
    """The weights; where a joint was deleted the others have its share, each by what it holds."""
    total = kept.weights.sum(axis=1)
    short = (total < WHOLE) & (total > skinweights.NO_WEIGHT)
    return kept.weights / np.where(short, total, 1.0)[:, None]


def bind_rows(
    kept: Kept | None,
    cluster: str,
    shape: str,
    before: list[Row],
    rows: list[Row],
    most: int,
    step: Step,
) -> tuple[list[Row], dict[str, Any]]:
    """Writes the weights of a whole bind round the hand work, and remembers them."""
    names = influence_names(cluster)
    given = dense(rows, names)
    if kept is None or not kept.held.any():
        write_undoable(cluster, shape, before, rows)
        remember(cluster, shape, given, np.zeros(len(rows), bool), [step], True)
        return rows, told_bind(kept, np.zeros(len(rows), bool), {})

    columns = kept.columns_in(full_paths(cluster))
    own, remembered = (
        in_columns(part, columns, len(names)) for part in (whole_rows(kept), kept.remembered)
    )
    held = kept.held & (own.sum(axis=1) > skinweights.NO_WEIGHT)
    after = laid(given, held, own, remembered, edges_of(shape), most)
    remembered = np.where(held[:, None], remembered, after)
    rows = sparse(after, names)
    write_undoable(cluster, shape, before, rows)
    remember(cluster, shape, remembered, held, [step], True)
    return rows, told_bind(kept, held, lost_joints(kept))


def laid(
    given: np.ndarray,
    held: np.ndarray,
    own: np.ndarray,
    remembered: np.ndarray,
    ends: tuple[np.ndarray, np.ndarray],
    most: int,
) -> np.ndarray:
    """The weights given, with the artist's rows in them and the skin beside brought to those."""
    # Imported here: it needs scipy, and only the commands that have loaded it come this way.
    from bmaya_bridge.skinning.fill import tidied

    moved = np.where(held[:, None], remembered - given, 0.0)
    after, band = skincarry.eased(given, held, moved, *ends)
    if band.any():
        after[band] = tidied(after[band].clip(0.0), most)
    return np.where(held[:, None], own, after)


def round_it(kept: Kept, held: np.ndarray, rows: np.ndarray, most: int) -> np.ndarray:
    """New weights for a part of the skin, but for the hand work in it."""
    if not held.any():
        return rows
    return laid(rows, kept.held, kept.weights, kept.weights, edges_of(kept.shape), most)


def told_bind(kept: Kept | None, held: np.ndarray, lost: dict[str, int]) -> dict[str, Any]:
    if kept is None:
        return {}
    name = kept.name
    notes = []
    told: dict[str, Any] = {}
    if held.any():
        told = told_kept(kept, held)
    if kept.memory is None:
        notes.append(
            f"every vertex got new weights, hand work too if there was any: {kept.why}. "
            "`bmaya undo` brings the old weights back"
        )
    elif not kept.memory.whole:
        notes.append(
            "the skin came from elsewhere and bmaya had changed only a part of it: the rest got "
            "new weights; `bmaya undo` brings the old ones back"
        )
    if lost:
        told["lost_joints"] = lost
        notes.append(
            f"{few(list(lost), JOINTS_SHOWN)}: held some of this hand work and is not in the "
            "skin any more; what the other joints had was scaled up in its place. Look there, "
            f"or give it back: bmaya skin {name} --free ZONE"
        )
    more = kept.steps[1:] if kept.memory and kept.memory.whole else kept.steps
    # The bind gives the helpers that stand in the skeleton their share itself.
    more = [step for step in more if step.command != "helper_joints"]
    if more:
        lines = [step.line() for step in more]
        notes.append(
            f"the skin had more steps after its bind, and they are undone: "
            f"{few(lines, STEPS_SHOWN)}. To have them too: bmaya undo, then "
            f"bmaya skin {name} --replay"
        )
    if notes:
        told["notes"] = notes
    return told


def told_kept(kept: Kept, held: np.ndarray, word: str = "kept") -> dict[str, Any]:
    return {word: int(held.sum()), "where": places(kept, held)}


def places(kept: Kept, held: np.ndarray) -> dict[str, Any]:
    """The patches of these vertices, the biggest first, each by the joint that holds most."""
    found = []
    for patch in skinmemory.pieces(held, *edges_of(kept.shape)):
        entry: dict[str, Any] = {"verts": len(patch), "vertex": int(patch[len(patch) // 2])}
        hold = kept.weights[patch].sum(axis=0)
        if hold.any():
            entry["joint"] = display_name(kept.joints[int(hold.argmax())])
        found.append(entry)
    return listing(found, WHERE_SHOWN)


def lost_joints(kept: Kept) -> dict[str, int]:
    """The deleted joints that hand work was on, with its vertices."""
    counts = {name: int((share[kept.held] > 0.0).sum()) for name, share in kept.lost.items()}
    return {name: verts for name, verts in counts.items() if verts}


def report(cluster: str, shape: str) -> dict[str, Any]:
    """What `bmaya skin MESH` says of it; `by_hand` is null when nobody can tell."""
    if not cmds.attributeQuery(ATTR, node=cluster, exists=True):
        return {"by_hand": None}
    kept = read(cluster, shape)
    if kept.memory is None:
        return {"by_hand": None}
    told: dict[str, Any] = {"by_hand": told_kept(kept, kept.held, "verts")}
    lost = lost_joints(kept)
    if lost:
        told["by_hand"]["lost_joints"] = lost
    told["steps"] = [step.line() for step in kept.steps]
    return told


def changed(
    kept: Kept, touched: np.ndarray, rows: np.ndarray, step: Step, asked: np.ndarray
) -> dict[str, Any]:
    """Remembers an edit that went round the hand work; the reply for the hand work in what was
    asked for."""
    remembered = np.where(touched[:, None], rows, kept.remembered)
    remember(
        kept.cluster,
        kept.shape,
        remembered,
        kept.held,
        [*kept.steps, step],
        kept.memory is not None and kept.memory.whole,
    )
    if kept.memory is None:
        return {
            "notes": [
                f"hand work there got new weights too, if there was any: {kept.why}. From now on "
                "hand work is told apart and kept"
            ]
        }
    inside = kept.held & asked
    if not inside.any():
        return {}
    told = told_kept(kept, inside)
    told["next"] = "--free all with the same command changes them too, --free ZONE some of them"
    return told


def edited(
    kept: Kept | None,
    cluster: str,
    shape: str,
    rows: list[Row],
    touched: list[int],
    given: bool,
    step: Step,
    hand: np.ndarray | None = None,
) -> dict[str, Any]:
    """Remembers an edit of `bmaya skin` that does not look at hand work. Weights that are
    `given`, by a file or another mesh, take its place; what only trims it leaves it the
    artist's. `hand` are the vertices that got a copy of hand work."""
    names = influence_names(cluster)
    now = dense(rows, names)
    mask = np.zeros(len(rows), bool)
    mask[touched] = True
    held = np.zeros(len(rows), bool)
    remembered = now
    whole = given and bool(mask.all())
    if kept is not None:
        held = kept.held & ~mask if given else kept.held
        remembered = in_columns(kept.remembered, kept.columns_in(full_paths(cluster)), len(names))
        remembered = np.where((mask & ~held)[:, None], now, remembered)
    if hand is not None:
        held = held | hand
    first = step.params.get("load") or step.params.get("copy_from")
    steps = [step] if whole and first else [*(kept.steps if kept else []), step]
    known = kept is not None and kept.memory is not None and kept.memory.whole
    remember(cluster, shape, remembered, held, steps, whole or known)
    if kept is None or not given or not (kept.held & mask).any():
        return {}
    told = told_kept(kept, kept.held & mask, "replaced")
    told["next"] = "`bmaya undo` brings them back"
    return told


def refuse_all_held(kept: Kept, asked: np.ndarray, option: str) -> None:
    if (asked & ~kept.held).any():
        return
    where = [entry.get("joint", "no joint") for entry in places(kept, asked)["items"]]
    raise BridgeError(
        f"All {int(asked.sum())} vertices to change were done by hand "
        f"(at {few(list(dict.fromkeys(where)), JOINTS_SHOWN)}), and bmaya leaves hand work alone.",
        hint="If they may get new weights, add --free all to the same command: "
        f"bmaya skin {kept.name} {option} ... --free all",
    )


def spelled(step: Step, selected: list[int]) -> Step:
    """The step with the selection of this moment in vertex numbers."""
    params = dict(step.params)
    for key in ("zone", "pin"):
        if key in params:
            parts = [part.strip() for part in params[key].split("+")]
            params[key] = "+".join(
                ids_text(selected) if part == "selection" else part for part in parts
            )
    return step._replace(params=params)


def ids_text(verts: list[int]) -> str:
    """vtx:0:20,45"""
    verts = sorted(set(verts))
    runs: list[list[int]] = []
    for vertex in verts:
        if runs and vertex == runs[-1][1] + 1:
            runs[-1][1] = vertex
        else:
            runs.append([vertex, vertex])
    return "vtx:" + ",".join(
        str(first) if first == last else f"{first}:{last}" for first, last in runs
    )


def mesh_at_bind(cluster: str, shape: str) -> Mesh:
    """The surface in the world it was bound in, in centimeters."""
    world = np.array(cmds.getAttr(cluster + ".geomMatrix")).reshape(4, 4)
    points = rest_points(cluster, shape)
    spots = (np.column_stack([points, np.ones(len(points))]) @ world)[:, :3]
    return Mesh(spots, triangles_of(shape))


def triangles_of(shape: str) -> np.ndarray:
    counts, corners = (np.array(part) for part in om.MFnMesh(dag_path(shape)).getVertices())
    return bendcheck.triangles_of(counts, corners)


def mirrored_hand(kept: Kept, spots: np.ndarray, touched: list[int]) -> np.ndarray:
    """Which vertices take their weights from hand work on the other half. `spots` is the mesh,
    then the places on it that the touched ones look at."""
    hand = np.zeros(len(kept.held), bool)
    if kept.held.any():
        points, asked = spots[: len(hand)], spots[len(hand) :]
        triangles = triangles_of(kept.shape)
        hits = Surface(points, triangles).closest(asked)
        shares = (hits.shares * kept.held[triangles[hits.triangles]]).sum(axis=1)
        hand[np.array(touched)] = shares >= skincarry.MOSTLY
    return hand


def twinned(cluster: str, shape: str, copy_cluster: str, copy_shape: str, rows: list[Row]) -> None:
    """A mirrored copy of a skin has the hand work of its source."""
    kept = read(cluster, shape)
    if kept.memory is not None:
        given = dense(rows, influence_names(copy_cluster))
        remember(copy_cluster, copy_shape, given, kept.held, [], kept.memory.whole)
