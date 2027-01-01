"""`bmaya skin MESH --helpers`: joints that take half of a bend or share out a roll, made for a
skin that is there, and taken out again. The math is in `helperjoints`, the nodes in `_helperrig`.
"""

from __future__ import annotations

import base64
import io
import re
from collections.abc import Collection, Sequence
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import helperjoints, skinmemory, skinweights
from bmaya_bridge.bendcheck import Skin
from bmaya_bridge.bodyroles import Body
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _helperrig, _keep, _scipy
from bmaya_bridge.handlers._common import (
    bool_param,
    dag_path,
    display_name,
    few,
    int_param,
    listing,
    rnd,
    select_only,
    split_names,
    text_param,
)
from bmaya_bridge.handlers._fixzone import component_of
from bmaya_bridge.handlers._keep import Kept
from bmaya_bridge.handlers._skin import (
    BUDGET,
    influence_names,
    load_undoable,
    read_skin,
    run_undoable,
    skin_fn,
    skin_issues,
)
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.skin import MOST_BUDGET, NAMES_SHOWN, bind_points, skinned_mesh
from bmaya_bridge.helperjoints import BENDS, KINDS, PALM, USUAL, WORDS, Helper, Shared
from bmaya_bridge.undoable import Step

OFF = "off"
RECORD = "bmayaBeforeHelpers"
"""On the skin cluster: the weights the helpers took their share from."""


def helper_joints(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    kinds = read_kinds(text_param(params, "kinds"))
    shape, cluster = skinned_mesh(name)
    load_undoable()
    selection = cmds.ls(selection=True, long=True) or []
    if not kinds:
        result = take_out(name, shape, cluster)
    else:
        most = int_param(params, "max", 0, 1, MOST_BUDGET)
        result = put_in(name, shape, cluster, kinds, most, params)
    select_only([node for node in selection if cmds.objExists(node)])
    return result


def read_kinds(text: str) -> list[str]:
    """None of them for `off`."""
    words = split_names(text.lower())
    if words == [OFF]:
        return []
    if not words:
        return list(USUAL)
    strange = [word for word in words if re.sub("_[lr]$", "", word) not in WORDS]
    if strange:
        raise BridgeError(
            f"--helpers does not know '{few(strange, NAMES_SHOWN)}'.",
            hint=f"It takes {', '.join(WORDS)}, any of them with commas, or off; elbow_l is one "
            f"side alone; without a word {', '.join(USUAL)}.",
        )
    return words


def put_in(
    name: str, shape: str, cluster: str, kinds: list[str], most: int, params: dict[str, Any]
) -> dict[str, Any]:
    """With `again` the joints that stand there take their share anew: a replay has just given
    the skin the weights of a bind without them."""
    rig = _bend.read_rig(cluster)
    body = _bend.find_body(rig, text_param(params, "role"))
    kept = _keep.read(cluster, shape)
    weights = _bend.dense_weights(cluster, shape, rig, len(kept.weights))
    again = bool_param(params, "again")
    own = [index for index, path in enumerate(rig.paths) if _helperrig.read(path)]
    planned = helperjoints.plan(body, kinds, own, _helperrig.brought_along(rig, body))
    skipped = list(planned.skipped)
    fresh: list[tuple[Helper, str]] = []
    for helper in planned.helpers:
        there = stands_at(helper, rig.paths)
        if not again and there in kept.joints and holds(weights, rig.paths.index(there), kept):
            skipped.append(f"{helper.place}: {display_name(there)} is there already")
        else:
            fresh.append((helper, there))

    spots = bind_points(cluster, shape)
    points = np.array([[spot.x, spot.y, spot.z] for spot in spots])
    bends = {helper.kind for helper, there in fresh if helper.kind in BENDS and not there}
    if bends:
        counts, corners = om.MFnMesh(dag_path(shape)).getVertices()
        skin = Skin(body, points, np.array(counts), np.array(corners))
        full = helperjoints.full_bends(skin, weights, sorted(bends))
        skipped += [f"{kind}: {why}" for kind, why in full.items()]
        fresh = [(helper, there) for helper, there in fresh if there or helper.kind not in full]
    used = int((weights > skinweights.NO_WEIGHT).sum(axis=1).max())
    most = most or max(BUDGET, used)
    shared = helperjoints.shared_out(body, points, weights, [one for one, _ in fresh], most)
    column_of = {path: index for index, path in enumerate(rig.paths)}
    for number, (_, there) in enumerate(fresh, len(rig.paths)):
        if there in kept.joints:
            shared[:, column_of[there]] += shared[:, number]
            shared[:, number] = 0.0
            # Hand work that has this helper in it was painted with its share there.
            painted = kept.held & (weights[:, column_of[there]] > skinweights.NO_WEIGHT)
            shared[painted, : len(rig.paths)] = weights[painted]
            shared[painted, len(rig.paths) :] = 0.0
    kept, shared, asked = round_hand_work(kept, rig.paths, shared, most, params)

    made, done = [], set()
    for number, (helper, there) in enumerate(fresh, len(rig.paths)):
        number = column_of[there] if there in kept.joints else number
        verts = int((shared[:, number] > skinweights.NO_WEIGHT).sum())
        if not verts:
            skipped.append(f"{helper.place}: no skin of this mesh between its bones, or hand work")
            continue
        joint = there if there in kept.joints else add(cluster, helper, there, rig)
        column_of[joint] = number
        done.update(word for word in kinds if helperjoints.asked_for(helper.place, [word]))
        made.append(told(helper, joint, rig.paths, verts))
    if not made:
        raise BridgeError(
            f"'{name}' gets no helper joints: {few(skipped, NAMES_SHOWN)}.",
            hint=f"`bmaya skin {name} --bend` shows what it made of the skeleton; --role names a "
            f"joint it did not recognise. `bmaya skin {name} --helpers off` takes the helper "
            "joints made here out.",
        )

    paths, before = read_weights(cluster, shape)
    columns = [column_of[path] for path in paths]
    after = shared[:, columns]
    write(cluster, shape, before, after)
    plain, _ = helperjoints.given_back(before, bones_of(paths), recall(cluster, paths, len(before)))
    remember(cluster, paths, plain, after)
    kept = kept._replace(
        joints=paths, weights=kept.weights[:, columns], remembered=kept.remembered[:, columns]
    )
    asking = {**params, "kinds": ",".join(word for word in kinds if word in done)}
    step = skinmemory.Step.of("helper_joints", asking)
    by_hand = _keep.changed(kept, differ(before, after), after, step, asked)

    result = {"name": display_name(transform_of(shape)), "skin": cluster}
    result["helpers"] = listing(made, len(made))
    if skipped:
        result["skipped"] = listing(skipped, len(skipped))
    result.update(outcome(cluster, shape, before, after, most))
    if by_hand:
        result["by_hand"] = by_hand
    result["next"] = (
        f"measure how it bends with `bmaya skin {name} --bend`; the joints follow by themselves, "
        f"so do not key them. `bmaya skin {name} --helpers off` takes them out again"
    )
    return result


def stands_at(helper: Helper, paths: list[str]) -> str:
    """The joint that is there for this already: the rig's own, or one made here."""
    return paths[helper.stands] if helper.stands >= 0 else _helperrig.standing(helper, paths)


def holds(weights: np.ndarray, column: int, kept: Kept) -> bool:
    """Whether the skin that is not the artist's follows this joint."""
    return bool((weights[~kept.held, column] > skinweights.NO_WEIGHT).any())


def differ(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    return np.abs(one - other).max(axis=1) > skinweights.CHANGE_TOLERANCE


def round_hand_work(
    kept: Kept, paths: list[str], shared: np.ndarray, most: int, params: dict[str, Any]
) -> tuple[Kept, np.ndarray, np.ndarray]:
    """The new weights but for what the artist painted, and which vertices were to change.
    `paths` are the first columns of `shared`; what is kept comes back with those of all."""
    columns = kept.columns_in(paths)
    kept = kept._replace(
        weights=_keep.in_columns(kept.weights, columns, shared.shape[1]),
        remembered=_keep.in_columns(kept.remembered, columns, shared.shape[1]),
    )
    asked = differ(kept.weights, shared)
    free = text_param(params, "free")
    if free:
        asking = _keep.asking_of(kept.shape, kept.cluster, free)
        kept = _keep.freed(kept, asked & _keep.zone_of(asking, free))
    if (asked & kept.held).any():
        _keep.refuse_all_held(kept, asked, f"--helpers {text_param(params, 'kinds')}")
        _scipy.load(("skinning.fill",), "bmaya skin --helpers")
        shared = _keep.round_it(kept, asked & kept.held, shared, most)
    return kept, shared, asked


def told(helper: Helper, joint: str, paths: Sequence[str], verts: int) -> dict[str, Any]:
    return {
        "joint": display_name(joint),
        "parent": display_name(paths[helper.parent]),
        "share": rnd(helper.share, 2),
        "verts": verts,
    }


def add(cluster: str, helper: Helper, there: str, rig: _bend.Rig) -> str:
    """The helper joint, made or already standing there for another mesh, in the skin with no
    weight yet and at its place in the bind pose."""
    if helper.stands >= 0:
        joint, rest = there, rig.rest[helper.stands]
    elif there:
        joint, rest = there, _helperrig.rest_of(there, helper, rig.paths, rig.rest)
    else:
        joint, rest = _helperrig.make(helper, rig.paths, rig.rest)
    cmds.skinCluster(cluster, edit=True, addInfluence=joint, weight=0.0, lockWeights=False)
    index = skin_fn(cluster).indexForInfluenceObject(dag_path(joint))
    cmds.setAttr(f"{cluster}.bindPreMatrix[{index}]", list(rest.inverse()), type="matrix")
    return joint


def take_out(name: str, shape: str, cluster: str) -> dict[str, Any]:
    paths, weights = read_weights(cluster, shape)
    helpers = bones_of(paths)
    if not helpers:
        raise BridgeError(
            f"'{name}' has no helper joints made by --helpers.",
            hint=f"`bmaya skin {name}` lists its joints. Helpers from elsewhere stay as they are.",
        )
    kept, record = _keep.read(cluster, shape), recall(cluster, paths, len(weights))
    after, exact = helperjoints.given_back(weights, helpers, record)
    remembered, _ = helperjoints.given_back(kept.remembered, helpers, record)
    write(cluster, shape, weights, after)
    joints = [paths[column] for column, _, _ in helpers]
    if cmds.attributeQuery(RECORD, node=cluster, exists=True):
        cmds.deleteAttr(cluster, attribute=RECORD)
    cmds.skinCluster(cluster, edit=True, removeInfluence=joints)

    removed, left = [], []
    for joint in joints:
        shown = display_name(joint)
        others = _helperrig.used_by(joint)
        if others or cmds.listRelatives(joint, children=True):
            left.append(f"{shown}: {'also skins ' + others[0] if others else 'has children'}")
        else:
            _helperrig.delete(joint)
            removed.append(shown)
    result = {"name": display_name(transform_of(shape)), "skin": cluster}
    result["removed"] = listing(removed, len(removed))
    if left:
        result["kept"] = listing(left, len(left))
    result["exact"] = exact
    bones, now = read_weights(cluster, shape)
    changed = differ(weights, after)
    result.update(outcome(cluster, shape, now, now, BUDGET), changed=int(changed.sum()))
    remembered = np.where(kept.held[:, None], remembered, after)
    remembered = remembered[:, [paths.index(path) for path in bones]]
    steps = [*kept.steps, skinmemory.Step.of("helper_joints", {"kinds": OFF})]
    whole = kept.memory is not None and kept.memory.whole
    _keep.remember(cluster, shape, remembered, kept.held, steps, whole)
    if (kept.held & changed).any():
        result["by_hand"] = _keep.told_kept(kept, kept.held & changed, "given_back")
    result["next"] = f"`bmaya skin {name} --bend` measures the skin without them"
    return result


def outcome(
    cluster: str, shape: str, before: np.ndarray, after: np.ndarray, most: int
) -> dict[str, Any]:
    names = influence_names(cluster)
    found = skinweights.survey(read_skin(cluster, shape).rows, names, most)
    return {
        "changed": int(differ(before, after).sum()),
        "after": {"influences": len(names), "most_per_vertex": found.most},
        "issues": skin_issues(cluster, shape, found, most),
    }


def read_weights(cluster: str, shape: str) -> tuple[list[str], np.ndarray]:
    """The joints of the skin and a row per vertex with a column for each of them."""
    fn = skin_fn(cluster)
    paths = [path.fullPathName() for path in fn.influenceObjects()]
    count = om.MFnMesh(dag_path(shape)).numVertices
    flat, width = fn.getWeights(dag_path(shape), component_of(np.arange(count)))
    return paths, np.array(flat).reshape(count, width)


def write(cluster: str, shape: str, before: np.ndarray, after: np.ndarray) -> None:
    """Touches only the vertices that differ; undo gives them back every digit they had."""
    verts = np.flatnonzero((before != after).any(axis=1))
    if not len(verts):
        return

    def put(weights: np.ndarray) -> None:
        columns = om.MIntArray(list(range(weights.shape[1])))
        values = om.MDoubleArray(weights[verts].ravel().tolist())
        skin_fn(cluster).setWeights(dag_path(shape), component_of(verts), columns, values, False)

    run_undoable(Step(do=lambda: put(after), undo=lambda: put(before)))


def bones_of(paths: list[str]) -> list[tuple[int, int, int]]:
    """Our helpers among the joints of a skin, each with the columns of its two bones. A bone
    that is no longer in the skin leaves its share to the other one."""
    found = []
    for column, path in enumerate(paths):
        made = _helperrig.read(path)
        bones = [paths.index(bone) for bone in made.bones if bone in paths] if made else []
        if bones:
            found.append((column, bones[0], bones[-1]))
    return found


def without(kept: Kept, joints: Collection[str]) -> Kept:
    """What bmaya gave this skin last, as it was before these helpers took their share."""
    ours = [bone for bone in bones_of(kept.joints) if kept.joints[bone[0]] in joints]
    if not ours:
        return kept
    record = recall(kept.cluster, kept.joints, len(kept.weights))
    return kept._replace(remembered=helperjoints.given_back(kept.remembered, ours, record)[0])


def of_kinds(joints: Sequence[str], kinds: Collection[str]) -> list[str]:
    """Our helpers of these kinds, as `--helpers` is asked for them, among the joints."""
    made = {joint: _helperrig.read(joint) for joint in joints}
    return [
        joint for joint, one in made.items() if one and helperjoints.asked_for(one.place, kinds)
    ]


def remember(cluster: str, paths: list[str], before: np.ndarray, after: np.ndarray) -> None:
    fn = skin_fn(cluster)
    verts = np.flatnonzero(differ(before, after))
    packed = io.BytesIO()
    np.savez_compressed(
        packed,
        count=len(before),
        joints=[fn.indexForInfluenceObject(dag_path(path)) for path in paths],
        verts=verts.astype(np.int32),
        before=before[verts],
        after=after[verts].astype(np.float32),
    )
    if not cmds.attributeQuery(RECORD, node=cluster, exists=True):
        cmds.addAttr(cluster, longName=RECORD, dataType="string")
    text = base64.b64encode(packed.getvalue()).decode("ascii")
    cmds.setAttr(f"{cluster}.{RECORD}", text, type="string")


def recall(cluster: str, paths: list[str], count: int) -> Shared | None:
    if not cmds.attributeQuery(RECORD, node=cluster, exists=True):
        return None
    with np.load(io.BytesIO(base64.b64decode(cmds.getAttr(f"{cluster}.{RECORD}")))) as packed:
        kept = {key: packed[key] for key in packed.files}
    fn = skin_fn(cluster)
    now = {fn.indexForInfluenceObject(dag_path(path)): index for index, path in enumerate(paths)}
    lost = [number for number, joint in enumerate(kept["joints"]) if int(joint) not in now]
    if int(kept["count"]) != count or kept["before"][:, lost].any():
        return None
    columns = [now.get(int(joint), 0) for joint in kept["joints"]]
    held = [number for number in range(len(columns)) if number not in lost]
    rows = []
    for key in ("before", "after"):
        whole = np.zeros((len(kept["verts"]), len(paths)))
        whole[:, [columns[number] for number in held]] = kept[key][:, held]
        rows.append(whole)
    return Shared(kept["verts"], *rows)


class Again(NamedTuple):
    """The weights with the share of the rig's own helpers, then with that of ours too, and the
    names of both."""

    plain: np.ndarray
    weights: np.ndarray
    theirs: list[str]
    ours: list[str]


def shared_again(
    rig: _bend.Rig,
    body: Body,
    free: list[str],
    later: Collection[str],
    points: np.ndarray,
    weights: np.ndarray,
    most: int,
) -> Again:
    """New weights of a bind with the share of the helpers that stand in the skeleton already,
    but for the kinds that get theirs `later`. `weights` has a column for each joint of the rig,
    the skin may use `free`."""
    joints = rig.paths
    own = [index for index, path in enumerate(joints) if _helperrig.read(path)]
    brought = _helperrig.brought_along(rig, body)
    theirs, ours = [], []
    for helper in helperjoints.plan(body, (*KINDS, PALM), own, brought).helpers:
        there = stands_at(helper, joints)
        if there not in free or helperjoints.asked_for(helper.place, later):
            continue
        column = joints.index(there)
        if weights[:, column].any():
            continue  # it holds the flesh of a joint that the skin leaves out
        pairs = theirs if helper.stands >= 0 else ours
        pairs.append((helper, column))

    count = len(joints)
    steps = [weights]
    for pairs in (theirs, ours):
        helpers = [helper for helper, _ in pairs]
        out = (
            helperjoints.shared_out(body, points, steps[-1], helpers, most) if pairs else steps[-1]
        )
        out[:, [column for _, column in pairs]] = out[:, count:]
        steps.append(out[:, :count])
    names = [[display_name(joints[column]) for _, column in pairs] for pairs in (theirs, ours)]
    return Again(steps[1], steps[2], *names)


def remember_bind(
    cluster: str, shape: str, joints: list[str], plain: np.ndarray, shared: np.ndarray
) -> None:
    """`plain` are the weights of the bind before the helpers took their share, `shared` those
    after. The skin that hand work changed has neither, and is not remembered."""
    paths, after = read_weights(cluster, shape)
    known = [column for column, path in enumerate(paths) if path in joints]
    from_bind = [joints.index(paths[column]) for column in known]
    before, given = np.zeros_like(after), np.zeros_like(after)
    before[:, known] = plain[:, from_bind]
    given[:, known] = shared[:, from_bind]
    remember(cluster, paths, np.where(differ(given, after)[:, None], after, before), after)
