"""`bmaya skin MESH --free ZONE`: hand work given back to bmaya. `bmaya skin NEW --replay OLD`: the
steps that made a skin done again on a changed mesh, with the hand work put where it was.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import skincarry, skinmemory, skinweights
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _dress, _keep, _scipy, _shapenodes, helpers
from bmaya_bridge.handlers._common import (
    dag_path,
    few,
    select_only,
    text_param,
)
from bmaya_bridge.handlers._keep import Kept
from bmaya_bridge.handlers._skin import (
    BUDGET,
    bind_pose,
    clusters_of,
    influence_names,
    write_undoable,
)
from bmaya_bridge.handlers.bind import bind_skin
from bmaya_bridge.handlers.fix import fix_skin
from bmaya_bridge.handlers.fold import fold_skin
from bmaya_bridge.handlers.mesh import single_mesh
from bmaya_bridge.handlers.shape import shape_skin
from bmaya_bridge.handlers.skin import edit_skin, skinned_mesh
from bmaya_bridge.skinmemory import AUTO, Step
from bmaya_bridge.surfacegap import Mesh
from bmaya_bridge.zonespec import IDS, parse_ids

RUN: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "bind_skin": bind_skin,
    "fix_skin": fix_skin,
    "fold_skin": fold_skin,
    "helper_joints": helpers.helper_joints,
    "shape_skin": shape_skin,
    "edit_skin": edit_skin,
}
JOINTS_SHOWN = 5


def free_skin(params: dict[str, Any]) -> dict[str, Any]:
    name, spec = text_param(params, "name"), text_param(params, "zone")
    shape, cluster = skinned_mesh(name)
    kept = _keep.read(cluster, shape)
    if kept.memory is None:
        raise BridgeError(
            f"No vertex of '{name}' is held: {kept.why}.",
            hint=f"bmaya remembers a skin from its next edit on, like bmaya skin {name} --bind "
            "ROOT, which gives every vertex new weights.",
        )
    if spec == _keep.ALL:
        zone = np.ones(len(kept.held), bool)
    else:
        zone = _keep.zone_of(_keep.asking_of(shape, cluster, spec), spec)
    back = kept.held & zone
    if back.any():
        left, memory = _keep.freed(kept, zone), kept.memory
        _keep.remember(cluster, shape, left.remembered, left.held, memory.steps, memory.whole)
    return {
        "name": kept.name,
        "skin": cluster,
        "zone": spec,
        **_keep.told_kept(kept, back, "freed"),
        "still_held": int((kept.held & ~zone).sum()),
        "next": "no weight changed; the next --bind, --fix or --fold may change these vertices. "
        "`bmaya undo` holds them again"
        if back.any()
        else f"no hand work there; `bmaya skin {name}` says where it is",
    }


def replay_skin(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    source = text_param(params, "source") or name
    shape = single_mesh(name)
    old_shape, old_cluster = skinned_mesh(source)
    same = old_shape == shape
    old = _keep.read(old_cluster, old_shape)
    refuse_unknown(name, source, old, same)
    old_mesh = _keep.mesh_at_bind(old_cluster, old_shape)

    told: list[dict[str, Any]] = []
    issues: list[str] = []
    steps: list[Step] = []
    hand: dict[str, Any] = {}
    for number, step in enumerate(old.steps):
        line = step.line()
        try:
            ready = step if same else moved_step(step, old_mesh, name, shape)
            own = {"name": name}
            if step.command == "bind_skin":
                own["later"] = kinds_put_in(old.steps)
            elif step.command == "helper_joints":
                own["again"] = old.memory.whole
            if not same and step.params.get("root") == AUTO:
                own["like"] = source
            reply = RUN[step.command]({**ready.params, **own})
        except BridgeError as error:
            if not number:
                raise
            told.append({"step": line, "error": error.message})
            issues.append(f"`{line}` was not done: {error.message}")
            if same or IDS not in line:
                steps.append(step)
            continue
        steps.append(ready)
        entry = {"step": line, "changed": reply["changed"]}
        if "poses" in reply:
            entry["verdict"] = reply["poses"]["verdict"]
        told.append(entry)
        if not number:
            issues += reply["issues"]
        if step.command == "edit_skin" or (not number and not same):
            hand = put_back(old, old_mesh, name) or hand

    new_shape, new_cluster = skinned_mesh(name)
    now = _keep.read(new_cluster, new_shape)
    if len(steps) != len(now.steps):
        _keep.remember(new_cluster, new_shape, now.remembered, now.held, steps, True)
    result: dict[str, Any] = {"name": now.name, "skin": new_cluster}
    if not same:
        result["from"] = old.name
    result["steps"] = told
    if now.held.any() or hand:
        result["by_hand"] = _keep.told_kept(now, now.held) | hand
        issues += hand_issues(name, source, result["by_hand"])
    if not same:
        issues += shape_issues(name, source, old)
    result["issues"] = issues
    result["next"] = (
        f"`bmaya skin {name} --bend` measures how it bends; `bmaya undo` takes all of it back"
    )
    return result


def kinds_put_in(steps: list[Step]) -> str:
    """The helper joints that steps after the bind share the skin out to. They stand in the
    skeleton already, and the bind would do it before those steps."""
    kinds = [step.params["kinds"] for step in steps if step.command == "helper_joints"]
    return ",".join(kind for kind in kinds if kind != helpers.OFF)


def refuse_unknown(name: str, source: str, old: Kept, same: bool) -> None:
    bind = f"Bind it anew: bmaya skin {name} --bind ROOT"
    copy = (
        f"Take its weights as they are, hand work and all: bmaya skin {name} --copy-from {source}"
    )
    if old.memory is None:
        raise BridgeError(
            f"The steps of '{source}' are not known: {old.why}.", hint=bind if same else copy
        )
    if not old.steps:
        raise BridgeError(
            f"'{source}' has no steps to do again: its weights are a mirrored copy.",
            hint=bind if same else copy,
        )
    if same:
        return
    if not old.memory.whole:
        raise BridgeError(
            f"The skin of '{source}' came from elsewhere, so its steps do not start with a bind.",
            hint=copy,
        )
    moved = bind_pose(old.cluster)
    if moved:
        raise BridgeError(
            f"The skeleton of '{source}' is not at its bind pose "
            f"({len(moved)} joints moved: {few(moved, JOINTS_SHOWN)}), so '{name}' would be bound "
            "in a different pose.",
            hint=f"Put the skeleton back at its bind pose first: bmaya bones {source} --bind",
        )


def moved_step(step: Step, old: Mesh, name: str, shape: str) -> Step:
    """Vertex numbers of the old mesh as those of the new one, by their place on the surface."""
    params = dict(step.params)
    for key in ("zone", "pin"):
        parts = [part.strip() for part in params.get(key, "").split("+")]
        for index, part in enumerate(parts):
            if not part.startswith(IDS):
                continue
            mask = np.zeros(len(old.points), bool)
            ids = np.array(parse_ids(part[len(IDS) :]))
            mask[ids[ids < len(mask)]] = True
            cluster = skinned_mesh(name)[1]
            there = skincarry.across(old, mask, _keep.mesh_at_bind(cluster, shape))
            if not there.any():
                raise BridgeError(
                    f"No vertex of '{name}' lies where the vertices of this step were.",
                    hint="Put the meshes on top of each other.",
                )
            parts[index] = _keep.ids_text(np.flatnonzero(there).tolist())
        if key in params:
            params[key] = "+".join(parts)
    if params.get("hard", "").startswith(IDS):
        params["hard"] = moved_pieces(params["hard"], old, name, shape)
    return step._replace(params=params)


def moved_pieces(hard: str, old: Mesh, name: str, shape: str) -> str:
    """The pieces of --hard as whole ones, each by a vertex: the cloth under a button lies at the
    place of the button too."""
    _scipy.load(("skinning.worn",), "bmaya skin --copy-from")
    from bmaya_bridge.wrapping.mesh import Mesh as Whole

    clusters = clusters_of(shape)
    if clusters:
        new = _keep.mesh_at_bind(clusters[0], shape)
    else:
        spots = om.MFnMesh(dag_path(shape)).getPoints(om.MSpace.kWorld)
        new = Mesh(np.array(spots)[:, :3], _keep.triangles_of(shape))
    mask = np.zeros(len(old.points), bool)
    for verts in _dress.hard_pieces(hard, Whole.of(*old)) or []:
        mask[verts] = True
    there = skincarry.across(old, mask, new)
    pieces = _dress.hard_pieces(_dress.ALL_HARD, Whole.of(*new)) or []
    found = [int(verts[0]) for verts in pieces if there[verts].mean() > 0.5]
    if not found:
        raise BridgeError(
            f"No piece of '{name}' lies where the pieces of --hard were.",
            hint=f"Name them anew: bmaya skin {name} --copy-from BODY --hard vtx:12,300",
        )
    return _keep.ids_text(found)


def put_back(old: Kept, old_mesh: Mesh, name: str) -> dict[str, Any]:
    """The hand work of the old skin on the new one, at the same places of the surface."""
    if not old.held.any():
        return {}
    shape, cluster = skinned_mesh(name)
    old = helpers.without(old, set(old.joints).difference(_keep.full_paths(cluster)))
    add_joints(old, cluster)
    now = _keep.read(cluster, shape)
    width = len(now.joints)
    here = [column for column, joint in enumerate(old.joints) if joint in now.joints]
    columns = [now.joints.index(old.joints[column]) for column in here]
    rows, remembered = (
        _keep.in_columns(part[:, here], columns, width)
        for part in (_keep.whole_rows(old), old.remembered)
    )
    found = skincarry.carried(
        old_mesh, old.held, rows, remembered, _keep.mesh_at_bind(cluster, shape)
    )
    empty = found.rows.sum(axis=1) <= skinweights.NO_WEIGHT
    taken = (found.share >= skincarry.MOSTLY) & ~now.held & ~empty
    partly = (found.share > 0.0) & ~taken & ~now.held
    given = now.weights.copy()
    given[partly] = (given + found.added)[partly].clip(0.0)
    given[partly] /= given[partly].sum(axis=1, keepdims=True).clip(1e-12)
    own = np.where(taken[:, None], found.rows, now.weights)
    before = np.where(taken[:, None], found.remembered, now.weights)
    held = now.held | taken
    most = max(BUDGET, int((now.weights > 0.0).sum(axis=1).max()))
    after = _keep.laid(given, held, own, before, _keep.edges_of(shape), most)
    names = influence_names(cluster)
    write_undoable(cluster, shape, _keep.sparse(now.weights, names), _keep.sparse(after, names))
    remembered = np.where(now.held[:, None], now.remembered, after)
    remembered[taken] = found.remembered[taken]
    _keep.remember(cluster, shape, remembered, held, now.steps, True)

    told: dict[str, Any] = {"taken_over": int(old.held.sum())}
    if found.missed.any():
        # A lone vertex between those of a coarser mesh is no loss: its patch was taken.
        whole = [
            patch
            for patch in skinmemory.pieces(old.held, *_keep.edges_of(old.shape))
            if found.missed[patch].all()
        ]
        if whole:
            mask = np.zeros(len(old.held), bool)
            mask[np.concatenate(whole)] = True
            told["no_place"] = _keep.told_kept(old, mask, "verts")
    lost = _keep.lost_joints(old)
    if lost:
        told["lost_joints"] = lost
    return told


def add_joints(old: Kept, cluster: str) -> None:
    """The joints that only the artist used."""
    have = set(_keep.full_paths(cluster))
    used = (old.weights[old.held] > skinweights.NO_WEIGHT).any(axis=0)
    missing = [j for j, holds in zip(old.joints, used, strict=True) if holds and j not in have]
    if missing:
        selection = cmds.ls(selection=True, long=True) or []
        cmds.skinCluster(cluster, edit=True, addInfluence=missing, weight=0.0, lockWeights=False)
        select_only([node for node in selection if cmds.objExists(node)])


def hand_issues(name: str, source: str, told: dict[str, Any]) -> list[str]:
    said = []
    if "no_place" in told:
        said.append(
            f"{told['no_place']['verts']} vertices of hand work on {source} have no place on "
            f"{name}: `by_hand.no_place` says where they were"
        )
    if "lost_joints" in told:
        said.append(
            f"hand work was held by {few(list(told['lost_joints']), JOINTS_SHOWN)}, not in the "
            "skin any more: the other joints had what they have there scaled up"
        )
    return said


def shape_issues(name: str, source: str, old: Kept) -> list[str]:
    made = _shapenodes.made_shapes(old.shape)
    count = len(old.weights)
    sculpted = [one.name for one in made if _shapenodes.sculpted(one, count)]
    if not sculpted:
        return []
    return [
        f"{few(sculpted, JOINTS_SHOWN)} was sculpted by hand on {source}; {name} has it as bmaya "
        "makes it"
    ]
