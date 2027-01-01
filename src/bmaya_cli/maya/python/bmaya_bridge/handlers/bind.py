"""`bmaya skin MESH --bind`: weights for a mesh on a ready skeleton, without a window.

The math is in `bmaya_bridge.skinning`, which needs scipy; nothing here imports it before
`_scipy.load`, so the bridge starts and works in a Maya without scipy.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import facejoints, skinweights
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bindcheck, _helperrig, _keep, _scipy, helpers
from bmaya_bridge.handlers._bend import riders_among
from bmaya_bridge.handlers._common import (
    dag_path,
    display_name,
    few,
    int_param,
    listing,
    resolve,
    rnd,
    select_only,
    split_names,
    text_param,
)
from bmaya_bridge.handlers._sampling import up_index
from bmaya_bridge.handlers._skin import (
    BUDGET,
    bind_pose,
    clusters_of,
    influence_names,
    load_undoable,
    new_cluster,
    read_skin,
    skin_issues,
)
from bmaya_bridge.handlers._standins import closest_follower, rest_matrices
from bmaya_bridge.handlers.bones import (
    bind_pre_matrices,
    held_by,
    joints_below,
    world_matrix,
)
from bmaya_bridge.handlers.mesh import single_mesh, transform_of
from bmaya_bridge.handlers.rig import ik_chains
from bmaya_bridge.handlers.skin import MOST_BUDGET, NAMES_SHOWN, bind_points, skinned_mesh
from bmaya_bridge.skinmemory import AUTO, Step

if TYPE_CHECKING:
    from bmaya_bridge.skinning.binding import Bound
    from bmaya_bridge.skinning.bones import Skeleton
    from bmaya_bridge.skinning.clothed import Clothed

VERTS_NAMED = 10
DRIVEN_NAMED = 3
BEND = 90


def bind_skin(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    most = int_param(params, "max", BUDGET, 1, MOST_BUDGET)
    shape = single_mesh(name)
    cluster = skinned_mesh(name)[1] if clusters_of(shape) else ""
    root, like = text_param(params, "root"), text_param(params, "like")
    joints, spare = joints_to_bind(name, root, skinned_mesh(like)[1] if like else cluster)
    if not (cluster or like) and root in ("", AUTO):
        root = display_name(joints[0])
    step = Step.of("bind_skin", {**params, "root": root or AUTO})
    skipped = spare | to_skip(joints, spare, split_names(text_param(params, "skip")))
    # Those of --helpers get their share of the finished weights, by the same rule as there.
    skipped |= {joint for joint in joints if _helperrig.read(joint)}
    _scipy.load(("skinning.clothed",), "bmaya skin --bind")

    began = time.perf_counter()
    kept = _keep.before_bind(name, cluster, shape, text_param(params, "free"))
    later = set(split_names(text_param(params, "later")))
    if kept and later:
        kept = helpers.without(kept, helpers.of_kinds(kept.joints, later))
    points, own = at_bind(name, shape, cluster, joints, skipped)
    skeleton, doubles, rest = skeleton_of(joints, own, skipped, points)
    seen = _bindcheck.look(shape, joints, rest, skipped, points)
    face = [joint for joint in facejoints.last_of_face(seen.body) if joints[joint] not in skipped]
    skeleton = replace(skeleton, skipped=skeleton.skipped.union(face))
    solved = solve(name, shape, points, skeleton, most)
    bound = solved.bound
    edges = np.stack(_keep.edges_of(shape), axis=1)
    for joint, verts in facejoints.pieces(seen.body, face, points, edges).items():
        bound.weights[verts] = np.eye(len(joints))[joint]
    seconds = time.perf_counter() - began

    free = [joint for joint in joints if joint not in spare]
    shared = helpers.shared_again(seen.rig, seen.body, free, later, points, bound.weights, most)
    weights = shared.weights

    count = len(points)
    before = read_skin(cluster, shape).rows if cluster else [{} for _ in range(count)]
    working = [joint for joint, used in zip(joints, weights.any(0), strict=True) if used]
    result: dict[str, Any] = {"name": display_name(transform_of(shape))}
    selection = cmds.ls(selection=True, long=True) or []
    load_undoable()  # refused later, it would leave a skin with Maya's own weights
    if cluster:
        have = set(cmds.ls(influence_names(cluster), long=True))
        added = [joint for joint in working if joint not in have]
        if added:
            cmds.skinCluster(cluster, edit=True, addInfluence=added, weight=0.0, lockWeights=False)
    else:
        cluster = new_cluster(working, transform_of(shape), most)
        result["bound"] = cluster
    select_only([node for node in selection if cmds.objExists(node)])

    rows, by_hand = _keep.bind_rows(
        kept, cluster, shape, before, rows_of(weights, joints), most, step
    )
    if shared.ours:
        helpers.remember_bind(cluster, shape, joints, shared.plain, weights)
    helping = [*shared.ours, *shared.theirs]
    if helping:
        result["helper_joints"] = listing(helping, NAMES_SHOWN)
    found = skinweights.survey(rows, influence_names(cluster), most)
    result.update(
        {
            "skin": cluster,
            "changed": sum(map(skinweights.differs, before, rows)),
            "after": {"influences": len(working), "most_per_vertex": found.most},
            **clothes_told(solved),
            **left_out(bound, skeleton, doubles, weights, face),
            **({"by_hand": by_hand} if by_hand else {}),
            "seconds": rnd(seconds, 1),
            "issues": [
                *missing_joints(name, joints, spare, own, bound),
                *skin_issues(cluster, shape, found, most),
                *spoiled(name, root, seen),
            ],
            "next": next_step(name, joints, skeleton, bound, doubles),
        }
    )
    return result


def spoiled(name: str, root: str, seen: _bindcheck.Look) -> list[str]:
    """The worst thing about the body itself that new weights do not mend."""
    said = _bindcheck.sentences(seen)
    if not said:
        return []
    more = f", and {len(said) - 1} more kinds of trouble" if len(said) > 1 else ""
    under = f" {root}" if root and root != AUTO else ""
    return [
        f"{said[0]}{more}. Weights do not mend that: `bmaya skin {name} --check{under}` says "
        "what to change before you bind again"
    ]


def joints_to_bind(
    name: str, root: str, cluster: str, flag: str = "--bind"
) -> tuple[list[str], set[str]]:
    """Full paths, parents first: the joints under ROOT, or the skin's own, or the only
    skeleton of the scene. Then those above and below the skin's own that it does not use:
    they hold nothing again, but the bones run through them as they did when it was made."""
    if root and root != AUTO:
        found = {joint for item in split_names(root) for joint in joints_below(resolve(item))}
        if not found:
            raise BridgeError(
                f"No joints under {root}.",
                hint="ROOT is the top joint of the skeleton or a group that holds it. "
                "`bmaya bones` lists the joints.",
            )
        return sorted(found), set()
    if cluster:
        own = set(cmds.ls(influence_names(cluster), long=True, type="joint"))
        if own:
            whole = {joint for top in own for joint in joints_below(top)}
            above = {path for joint in own for path in paths_above(joint)}
            whole |= above.intersection(cmds.ls(type="joint", long=True))
            return sorted(whole), whole - own
    joints = cmds.ls(type="joint", long=True) or []
    known = set(joints)
    roots = [joint for joint in joints if not any(up in known for up in paths_above(joint))]
    if not roots:
        raise BridgeError(
            "No joints in the scene.",
            hint="Build a skeleton with cmds.joint, or import one with `bmaya file import`.",
        )
    if len(roots) > 1:
        raise BridgeError(
            f"The scene has {len(roots)} skeletons.",
            hint=f"Name one: bmaya skin {name} {flag} {display_name(roots[0])}. "
            f"Their roots: {few([display_name(joint) for joint in roots], NAMES_SHOWN)}.",
        )
    return sorted(joints), set()


def paths_above(path: str) -> list[str]:
    """The nodes over a full path, nearest first."""
    parts = path.split("|")
    return ["|".join(parts[:end]) for end in range(len(parts) - 1, 1, -1)]


def to_skip(joints: list[str], spare: set[str], names: list[str]) -> set[str]:
    strangers = [name for name in names if resolve(name) not in joints]
    if strangers:
        raise BridgeError(
            f"--skip: {few(strangers, NAMES_SHOWN)} is not a joint of this skeleton.",
            hint="--skip takes joints that must hold no flesh, like weapon_r,eye_l.",
        )
    skipped = {resolve(name) for name in names}
    if skipped | spare == set(joints):
        raise BridgeError("--skip leaves no joints.", hint="Skip fewer of them.")
    return skipped


def at_bind(
    name: str, shape: str, cluster: str, joints: list[str], skipped: set[str]
) -> tuple[np.ndarray, dict[str, om.MMatrix]]:
    """World points of the mesh as it is bound, or stands now, and the world matrices of the
    skin's own joints when it was made."""
    own: dict[str, om.MMatrix] = {}
    if cluster:
        own = {full: pre.inverse() for full, _, pre in bind_pre_matrices(cluster)}
        new = [joint for joint in joints if joint not in own and joint not in skipped]
        moved = bind_pose(cluster)
        if new and moved:
            raise BridgeError(
                f"The skeleton of '{name}' is not at its bind pose, so the "
                f"{len(new)} joints new to the skin have no place in it.",
                hint=to_bind_pose(name, moved),
            )
        spots = bind_points(cluster, shape)
    else:
        spots = om.MFnMesh(dag_path(shape)).getPoints(om.MSpace.kWorld)
    points = np.array([[spot.x, spot.y, spot.z] for spot in spots])
    return points, own


def to_bind_pose(name: str, moved: list[str]) -> str:
    chains = ik_chains()
    driven = [joint for joint in moved if held_by(joint, chains)]
    if not driven:
        return f"Put it back first: bmaya bones {name} --bind"
    return (
        f"`bmaya skin {name} --bind` without ROOT needs no bind pose: it takes the joints the "
        "skin has. For the new ones first put the rig into its bind pose with its own controls, "
        f"which drive {few(driven, DRIVEN_NAMED)}."
    )


def skeleton_of(
    joints: list[str], own: dict[str, om.MMatrix], skipped: set[str], points: np.ndarray
) -> tuple[Skeleton, dict[int, int], dict[str, om.MMatrix]]:
    """The skeleton as it was bound, or stands now, which joints of the skin took the places of
    joints that must hold nothing, and the world matrices of all of them then."""
    from bmaya_bridge.skinning import bones

    index = {joint: number for number, joint in enumerate(joints)}
    parents = [next((index[up] for up in paths_above(j) if up in index), -1) for j in joints]
    now = bones.Skeleton(
        [display_name(joint) for joint in joints],
        np.array(parents),
        places_of([world_matrix(joint) for joint in joints]),
        frozenset(index[joint] for joint in skipped),
        frozenset(index[joint] for joint in riders_among(joints)),
        up_index(),
    )
    size = float(np.ptp(points, axis=0).max())
    doubles = {
        joints[joint]: closest_follower(joints[joint], [joints[other] for other in others])
        for joint, others in bones.vacancies(now, size).items()
    }
    rest = rest_matrices(joints, own, doubles)
    bound = replace(now, at=places_of([rest[joint] for joint in joints]))
    by_number = {index[joint]: index[double] for joint, double in doubles.items()}
    return bones.stood_in(bound, by_number), by_number, rest


def places_of(matrices: list[om.MMatrix]) -> np.ndarray:
    return np.array([[matrix.getElement(3, axis) for axis in range(3)] for matrix in matrices])


def solve(name: str, shape: str, points: np.ndarray, skeleton: Skeleton, most: int) -> Clothed:
    from bmaya_bridge.skinning import binding, clothed, volume
    from bmaya_bridge.wrapping.mesh import Mesh, triangulate_polygons

    counts, corners = om.MFnMesh(dag_path(shape)).getVertices()
    mesh = Mesh.of(points, triangulate_polygons(list(counts), list(corners)))
    clothes = f"For clothes over a skinned body: bmaya skin {name} --copy-from BODY."
    try:
        return clothed.bind(mesh, skeleton, most)
    except volume.NoInside:
        raise BridgeError(
            f"'{name}' has no inside: it is a flat sheet or has very thin walls.", hint=clothes
        ) from None
    except binding.NoBones:
        raise BridgeError(
            f"No bone of the skeleton runs inside '{name}'.",
            hint=f"Look at both with `bmaya bones` and `bmaya object {name}`: they may stand "
            f"apart or differ in size. {clothes}",
        ) from None


def rows_of(weights: np.ndarray, joints: list[str]) -> list[skinweights.Row]:
    names = [dag_path(joint).partialPathName() for joint in joints]
    rows: list[skinweights.Row] = [{} for _ in weights]
    for vertex, joint in zip(*np.nonzero(weights > skinweights.NO_WEIGHT), strict=True):
        rows[vertex][names[joint]] = float(weights[vertex, joint])
    return rows


def clothes_told(solved: Clothed) -> dict[str, Any]:
    """Clothes joined with the body in one mesh; they took their weights from its skin."""
    if not len(solved.cloth):
        return {}
    out: dict[str, Any] = {"verts": len(solved.cloth), "first": int(solved.cloth[0])}
    if solved.hard:
        out["hard_pieces"] = solved.hard
    return {"clothes": out}


def left_out(
    bound: Bound,
    skeleton: Skeleton,
    doubles: dict[int, int],
    weights: np.ndarray,
    face: list[int],
) -> dict[str, Any]:
    """The joints that hold nothing, by reason, and the vertices the volume did not reach."""
    out: dict[str, Any] = {}
    holding = bound.holding
    used = {name for name, held in zip(skeleton.names, weights.any(0), strict=True) if held}
    helpers_left = [name for name in holding.helpers if name not in used]
    told = {*holding.outside, *holding.helpers, *holding.ends}
    idle = [
        skeleton.names[joint]
        for joint in np.flatnonzero(~bound.weights.any(0))
        if joint not in skeleton.skipped and skeleton.names[joint] not in told
    ]
    stand_ins = [
        f"{skeleton.names[double]} for {skeleton.names[joint]}" for joint, double in doubles.items()
    ]
    for key, names in (
        ("stand_ins", stand_ins),
        ("outside", holding.outside),
        ("helpers", helpers_left),
        ("ends", holding.ends),
        ("face", [skeleton.names[joint] for joint in face if skeleton.names[joint] not in used]),
        ("idle", idle),
    ):
        if names:
            out[key] = listing(names, NAMES_SHOWN)
    if len(bound.unreached):
        out["unreached"] = listing([int(vertex) for vertex in bound.unreached], VERTS_NAMED)
    return out


def missing_joints(
    name: str,
    joints: list[str],
    spare: set[str],
    own: dict[str, om.MMatrix],
    bound: Bound,
) -> list[str]:
    """A chain of the skin that runs through a joint the skin does not have."""
    lost: dict[int, list[str]] = {}
    for joint, keeper in bound.holding.passed_on.items():
        path = joints[joint]
        if path in spare and any(other.startswith(path + "|") for other in own):
            lost.setdefault(keeper, []).append(display_name(path))
    return [
        f"{few(names, NAMES_SHOWN)}: the skeleton runs through but the skin does not have it, so "
        + (f"{display_name(joints[keeper])} holds" if keeper >= 0 else "the joints next to it hold")
        + f" its flesh. `bmaya skin {name} --bind ROOT` adds the joints under ROOT"
        for keeper, names in lost.items()
    ]


def next_step(
    name: str, joints: list[str], skeleton: Skeleton, bound: Bound, doubles: dict[int, int]
) -> str:
    joint = bend_to_look_at(skeleton, bound)
    leader = next((lead for lead, double in doubles.items() if double == joint), joint)
    look = f"`bmaya views {name} --style weights --joint {quoted(display_name(joints[joint]))}"
    axis = bend_axis(joints[leader], skeleton, joint)
    turn = quoted(f"{display_name(joints[leader])}.r{axis}={BEND}")
    return (
        f"`bmaya skin {name} --bend -o bends.png` bends it into the extreme poses, measures and "
        "draws the worst; an elbow or a knee that gets thin takes --helpers, then --shape, for "
        f"weights alone do not keep its volume. For one bend by itself {look} --with {turn} "
        "-o bent.png`; "
        "`bmaya undo` takes the bind back"
    )


def quoted(text: str) -> str:
    return f'"{text}"' if "|" in text else text  # a shell reads a bare | as a pipe


def bend_to_look_at(skeleton: Skeleton, bound: Bound) -> int:
    """The joint between the two longest bones, a knee or an elbow."""
    at, parents = skeleton.at, skeleton.parents
    used = bound.weights.any(0)
    length = np.array(
        [np.linalg.norm(at[j] - at[up]) if up >= 0 else 0.0 for j, up in enumerate(parents)]
    )
    below = np.zeros(len(at))
    for joint, up in enumerate(parents):
        if up >= 0:
            below[up] = max(below[up], length[joint])
    return int(np.argmax(np.where(used, np.minimum(length, below), -1.0)))


def bend_axis(path: str, skeleton: Skeleton, joint: int) -> str:
    """The joint's own axis that lies most across its bone and points most to a side."""
    at = skeleton.at
    kids = [k for k, up in enumerate(skeleton.parents) if up == joint]
    if not kids:
        return "z"
    bone = max((at[kid] - at[joint] for kid in kids), key=np.linalg.norm)
    matrix = np.array(cmds.getAttr(path + ".worldMatrix[0]")).reshape(4, 4)[:3, :3]
    across = np.linalg.norm(np.cross(matrix, bone), axis=1) / np.linalg.norm(matrix, axis=1)
    return "xyz"[int(np.argmax(across * (1 + 0.2 * abs(matrix[:, 0]))))]
