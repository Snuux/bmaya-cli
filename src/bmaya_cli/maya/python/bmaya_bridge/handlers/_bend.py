"""A skinned body put into the extreme poses in the scene itself, measured, and put back.

The scene is posed rather than a copy of the weights, so helper joints that follow the
skeleton, dual quaternions and shapes a pose switches on are all measured as they are.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterator
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bendadvice, bendcheck, bendreport, bodyposes, bodyroles, helperjoints
from bmaya_bridge.bendreport import Report
from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import (
    cm_per_unit,
    dag_path,
    display_name,
    listing,
    plug_of,
    scene_kept,
    split_names,
)
from bmaya_bridge.handlers._motionreport import groups_of
from bmaya_bridge.handlers._sampling import up_index
from bmaya_bridge.handlers._skin import all_verts, skin_fn
from bmaya_bridge.handlers.bones import KEPT_ATTRS, bind_pre_matrices, plugs_of
from bmaya_bridge.handlers.mesh import transform_of

TIME_CURVES = ("animCurveTL", "animCurveTA", "animCurveTU", "animCurveTT")
INVERSES = ("worldInverseMatrix", "parentInverseMatrix")
LIMITS = tuple(
    f"{end}{kind}{axis}LimitEnable"
    for end in ("min", "max")
    for kind in ("Rot", "Trans")
    for axis in "XYZ"
)
UPSTREAM_LIMIT = 300
NAMES_SHOWN = 10
BONES_SHOWN = 4
VERTS_SHOWN = 5
SHARE_SHOWN = 0.05
SLIGHT = 0.5
STUCK_CM = 0.05
STILL_CM = 1e-3


class Rig(NamedTuple):
    """The joints behind a skin, parents first, with their world matrices when it was bound.
    `riders` are the joints the scene ties to other joints of the skeleton."""

    paths: list[str]
    parents: list[int]
    rest: list[om.MMatrix]
    skins: list[bool]
    riders: set[str]


def attr_of(plug: str) -> str:
    return plug.partition(".")[2]


def moving_inputs(node: str) -> list[tuple[str, str]]:
    """(source, plug) of everything that sets where the node is."""
    pairs = (
        cmds.listConnections(node, source=True, destination=False, plugs=True, connections=True)
        or []
    )
    wanted = {
        plug for attr in (*KEPT_ATTRS, "jointOrient", "rotateAxis") for plug in plugs_of(attr)
    }
    wanted.add("offsetParentMatrix")
    return [
        (pairs[index + 1], pairs[index])
        for index in range(0, len(pairs), 2)
        if attr_of(pairs[index]) in wanted
    ]


def rides(joint: str, skeleton: set[str]) -> bool:
    """True when another joint of the skeleton drives this one, through any network. What a
    joint only divides out, its parent's inverse matrix, does not drive it."""
    sources = [source for source, _ in moving_inputs(joint)]
    seen = {joint}
    while sources and len(seen) < UPSTREAM_LIMIT:
        plug = sources.pop()
        if attr_of(plug).partition("[")[0] in INVERSES:
            continue
        node = (cmds.ls(plug.partition(".")[0], long=True) or [""])[0]
        if node in seen or not node:
            continue
        seen.add(node)
        if node in skeleton:
            return True
        if cmds.objectType(node, isAType="dagNode") and not cmds.objectType(
            node, isAType="constraint"
        ):
            continue
        sources += cmds.listConnections(node, source=True, destination=False, plugs=True) or []
    return False


def riders_among(joints: list[str]) -> set[str]:
    skeleton = set(joints)
    return {joint for joint in joints if rides(joint, skeleton)}


def read_rig(cluster: str) -> Rig:
    bound = {path: pre.inverse() for path, _, pre in bind_pre_matrices(cluster)}
    parents: dict[str, str] = {}
    rest: dict[str, om.MMatrix] = {}
    for group in groups_of(list(bound), [], []):
        parents.update(group.parents)
        rest.update(group.rest)
    rest.update(bound)

    paths = sorted(parents, key=lambda path: (path.count("|"), path))
    index_of = {path: index for index, path in enumerate(paths)}
    return Rig(
        paths,
        [index_of.get(parents[path], -1) for path in paths],
        [rest[path] for path in paths],
        [path in bound for path in paths],
        riders_among(paths),
    )


def find_body(rig: Rig, given: str) -> bodyroles.Body:
    joints = [
        bodyroles.Joint(
            path,
            display_name(path),
            rig.parents[index],
            tuple(rig.rest[index].getElement(3, axis) for axis in range(3)),
            rig.skins[index],
            path in rig.riders,
        )
        for index, path in enumerate(rig.paths)
    ]
    return bodyroles.find_body(joints, up_index(), given_roles(given, rig))


def given_roles(text: str, rig: Rig) -> dict[str, int]:
    found = {}
    for item in split_names(text):
        role, _, name = item.partition("=")
        if role not in bodyroles.ROLES or not name:
            raise BridgeError(
                f"Bad role '{item}'.",
                hint="Write ROLE=JOINT, like --role arm_l=joint12,hand_l=joint15. Roles: "
                + ", ".join(bodyroles.ROLES)
                + ".",
            )
        paths = [path for path in cmds.ls(name, long=True) or [] if path in rig.paths]
        if len(paths) != 1:
            raise BridgeError(
                f"'{name}' names {len(paths)} joints of this mesh's skeleton, not one.",
                hint="`bmaya bones MESH` lists its joints; a full path tells two alike apart.",
            )
        found[role] = rig.paths.index(paths[0])
    return found


@contextlib.contextmanager
def loose(joints: list[str]) -> Iterator[None]:
    """Takes keys, controls, IK, locks and limits off the joints, then puts all of it back with
    the values they had."""
    undo: list[Any] = []
    solving = cmds.ikSystem(query=True, solve=True)
    keying = cmds.autoKeyframe(query=True, state=True)
    try:
        cmds.ikSystem(edit=True, solve=False)
        cmds.autoKeyframe(state=False)
        for joint in joints:
            free(joint, undo)
        yield
    finally:
        for restore, args, kwargs in reversed(undo):
            restore(*args, **kwargs)
        cmds.autoKeyframe(state=keying)
        cmds.ikSystem(edit=True, solve=solving)


def free(joint: str, undo: list[Any]) -> None:
    """Puts on `undo` how to take each step back, before the step is made."""
    for attr in KEPT_ATTRS:
        for plug in plugs_of(attr):
            if cmds.getAttr(f"{joint}.{plug}", lock=True):
                undo.append((cmds.setAttr, (f"{joint}.{plug}",), {"lock": True}))
                cmds.setAttr(f"{joint}.{plug}", lock=False)
    for attr in LIMITS:
        if cmds.getAttr(f"{joint}.{attr}"):
            undo.append((cmds.setAttr, (f"{joint}.{attr}", True), {}))
            cmds.setAttr(f"{joint}.{attr}", False)

    inputs = moving_inputs(joint)
    # connectAttr would put a unit conversion where the scene had a plain connection.
    links = om.MDGModifier()
    for source, plug in inputs:
        links.disconnect(plug_of(source), plug_of(plug))
    undo.append((links.undoIt, (), {}))
    for attr in KEPT_ATTRS:
        undo.append((cmds.setAttr, (f"{joint}.{attr}", *cmds.getAttr(f"{joint}.{attr}")[0]), {}))
    links.doIt()


def place(joint: str, matrix: om.MMatrix) -> None:
    cmds.xform(joint, worldSpace=True, matrix=list(matrix))


def as_array(matrix: om.MMatrix) -> np.ndarray:
    return np.array(list(matrix)).reshape(4, 4)


class Posed:
    """A skinned mesh as the scene holds it now, in the world it was bound in."""

    def __init__(self, cluster: str, shape: str) -> None:
        self.path = dag_path(shape)
        # The skin takes the mesh to the world it was bound in with this, wherever it is now.
        self.geometry = np.array(cmds.getAttr(cluster + ".geomMatrix")).reshape(4, 4)

    def points(self) -> np.ndarray:
        points = np.array(om.MFnMesh(self.path).getPoints())
        return (points @ self.geometry)[:, :3]


class Stage:
    """The scene held in the bind pose, ready to take any pose of the body."""

    def __init__(self, rig: Rig, body: bodyroles.Body) -> None:
        self.rig = rig
        self.body = body
        self.dags = [dag_path(path) for path in rig.paths]
        self.backs = [as_array(matrix.inverse()) for matrix in rig.rest]
        self.turned: list[int] = []
        self.stuck: set[int] = set()

    def moves(self) -> np.ndarray:
        """What the scene did to the space round every joint since the bind pose."""
        now = [as_array(dag.inclusiveMatrix()) for dag in self.dags]
        return np.array([back @ matrix for back, matrix in zip(self.backs, now, strict=True)])

    def take(self, pose: Pose | None) -> None:
        """Turns the joints of a pose; those of the pose before go back first."""
        turns = pose.turns if pose else {}
        moves = bodyposes.carried(self.body, turns)
        changed = sorted({*self.turned, *turns})
        for index in changed:
            goal = om.MMatrix((as_array(self.rig.rest[index]) @ moves[index]).ravel().tolist())
            place(self.rig.paths[index], goal)
            gap = self.dags[index].inclusiveMatrix() - goal
            if max(abs(gap.getElement(3, axis)) for axis in range(3)) > STUCK_CM:
                self.stuck.add(index)
        self.turned = list(turns)


@contextlib.contextmanager
def staged(rig: Rig, body: bodyroles.Body, poses: list[Pose]) -> Iterator[Stage]:
    """The body in its bind pose with every joint free, but for those that ride on others."""
    acting = {*body.roles.values(), *body.spine, *body.neck}
    acting.update(index for pose in poses for index in pose.turns)
    held = [
        index for index, path in enumerate(rig.paths) if path not in rig.riders or index in acting
    ]
    with scene_kept(), loose([rig.paths[index] for index in held]):
        for index in held:
            place(rig.paths[index], rig.rest[index])
        yield Stage(rig, body)


def dense_weights(cluster: str, shape: str, rig: Rig, count: int) -> np.ndarray:
    """A row per vertex, a column per joint of the rig."""
    fn = skin_fn(cluster)
    columns = [rig.paths.index(path.fullPathName()) for path in fn.influenceObjects()]
    flat, width = fn.getWeights(dag_path(shape), all_verts(count))
    out = np.zeros((count, len(rig.paths)))
    out[:, columns] = np.array(flat).reshape(count, width)
    return out


class Measured(NamedTuple):
    """`posed` has the vertices in every pose and `moves` what it did to the space round each
    joint, in cm of the world the skin was bound in. `weights` has a row per vertex and a column
    per joint; `advice` is by place and issue."""

    report: Report
    body: bodyroles.Body
    skin: bendcheck.Skin
    cells: list[bendcheck.Cell]
    posed: dict[str, np.ndarray]
    moves: dict[str, np.ndarray]
    weights: np.ndarray
    riding: list[str]
    stuck: list[str]
    advice: dict[tuple[str, str], bendadvice.Advice]


def no_limbs() -> BridgeError:
    return BridgeError(
        "No limb, neck or spine was recognised in this skeleton, so there is nothing to bend.",
        hint="Name the joints: --role arm_l=JOINT,forearm_l=JOINT,hand_l=JOINT. Roles: "
        + ", ".join(bodyroles.ROLES)
        + ".",
    )


def measure(cluster: str, shape: str, given: str) -> Measured:
    rig = read_rig(cluster)
    body = find_body(rig, given)
    poses = bodyposes.poses_of(body)
    if not poses:
        raise no_limbs()
    counts, corners = om.MFnMesh(dag_path(shape)).getVertices()

    cells = []
    posed_in = {}
    moves_in = {}
    skinned = Posed(cluster, shape)
    with staged(rig, body, poses) as stage:
        rest = skinned.points()
        skin = bendcheck.Skin(body, rest, np.array(counts), np.array(corners))
        for pose in poses:
            stage.take(pose)
            posed_in[pose.name] = skinned.points()
            moves_in[pose.name] = stage.moves()
            cells += skin.measure(pose, posed_in[pose.name], moves_in[pose.name])
    if max(float(np.abs(posed - rest).max()) for posed in posed_in.values()) < STILL_CM:
        raise BridgeError(
            f"'{display_name(transform_of(shape))}' does not follow its skeleton.",
            hint=f"Look at the skin '{cluster}': its envelope may be 0, or its state may be "
            f"HasNoEffect. `bmaya object {cluster}` shows both.",
        )

    weights = dense_weights(cluster, shape, rig, len(rest))
    problems, advice = problems_of(skin, cells, weights, moves_in)
    names = [joint.name for joint in body.joints]
    riding = sorted(names[rig.paths.index(path)] for path in rig.riders)
    stuck = sorted(names[index] for index in stage.stuck)
    report = report_of(cluster, shape, body, skin, poses, cells, problems)
    return Measured(report, body, skin, cells, posed_in, moves_in, weights, riding, stuck, advice)


def problems_of(
    skin: bendcheck.Skin,
    cells: list[bendcheck.Cell],
    weights: np.ndarray,
    moves_in: dict[str, np.ndarray],
) -> tuple[list[bendreport.Problem], dict[tuple[str, str], bendadvice.Advice]]:
    """The worst pose for each kind of trouble at each place, and what to do about it."""
    worst: dict[tuple[str, str], tuple[float, str, bendcheck.Cell]] = {}
    for cell in cells:
        for measure in bendreport.MEASURES:
            value = getattr(cell, measure)
            if value is None:
                continue
            at = bendreport.score(measure, value, cell.place, cell.pose)
            kind = bendreport.issue_of(measure, cell.place, cell.pose in bodyposes.ROLLS)
            key = (cell.place, kind)
            if at >= SLIGHT and (key not in worst or at > worst[key][0]):
                worst[key] = (at, measure, cell)

    missing = no_helper_at(skin)
    problems = []
    advice = {}
    for key, (_, measure, cell) in worst.items():
        problem, advice[key] = problem_at(
            skin, cell, measure, weights, moves_in[cell.pose], missing
        )
        problems.append(problem)
    return sorted(problems, key=lambda problem: (-problem.score, problem.place)), advice


def no_helper_at(skin: bendcheck.Skin) -> set[str]:
    """The places where `--helpers` could still put a joint."""
    return {helper.place for helper in helperjoints.plan(skin.body, helperjoints.KINDS).helpers}


def problem_at(
    skin: bendcheck.Skin,
    cell: bendcheck.Cell,
    measure: str,
    weights: np.ndarray,
    moves: np.ndarray,
    missing: set[str],
) -> tuple[bendreport.Problem, bendadvice.Advice]:
    """`missing` are the places `no_helper_at` gives."""
    names = [joint.name for joint in skin.body.joints]
    verts = cell.worst[measure]
    found = bendcheck.pulls(skin, verts, weights, moves)
    bones = {
        names[index]: round(share, 2)
        for index, share in found[:BONES_SHOWN]
        if share >= SHARE_SHOWN
    }
    side = bendcheck.spot(skin, cell.place, verts)
    value = float(getattr(cell, measure))
    rolled = cell.pose in bodyposes.ROLLS
    at = bendreport.score(measure, value, cell.place, cell.pose)
    advice = bendadvice.advise(
        skin, weights, cell.place, side, measure, at, cell.pose, verts, found, missing
    )
    problem = bendreport.Problem(
        cell.place,
        side,
        bendreport.issue_of(measure, cell.place, rolled),
        measure,
        cell.pose,
        round(value, 3),
        round(at, 3),
        verts[:VERTS_SHOWN],
        bones,
    )
    return problem, advice


def with_degrees(row: dict[str, Any]) -> dict[str, Any]:
    """A row that names a pose, with the angle of the turn where the name does not tell it."""
    pose = row["pose"]
    if pose not in bodyposes.TURNS:
        return row
    told: dict[str, Any] = {}
    for key, value in row.items():
        told[key] = value
        if key == "pose":
            told["degrees"] = round(abs(bodyposes.TURNS[pose]))
    return told


def in_pose(measured: Measured, pose: str) -> list[tuple[bendreport.Problem, bendadvice.Advice]]:
    """How each place bears one pose, by its worst measure there, the worst place first. The other
    side goes with its twin when it is about as bad."""
    worst = []
    for cell in measured.cells:
        if cell.pose != pose:
            continue
        scores = {
            measure: bendreport.score(measure, value, cell.place, pose)
            for measure in bendreport.MEASURES
            if (value := getattr(cell, measure)) is not None and len(cell.worst[measure])
        }
        if scores:
            measure = max(scores, key=lambda name: scores[name])
            worst.append((scores[measure], measure, cell))
    worst.sort(key=lambda each: (-each[0], each[2].place))

    missing = no_helper_at(measured.skin)
    kept: dict[str, float] = {}
    found = []
    for score, measure, cell in worst:
        if score >= bendreport.ALIKE * kept.get(bendreport.twin_of(cell.place), float("inf")):
            continue
        kept[cell.place] = score
        found.append(
            problem_at(
                measured.skin, cell, measure, measured.weights, measured.moves[pose], missing
            )
        )
    return found


def report_of(
    cluster: str,
    shape: str,
    body: bodyroles.Body,
    skin: bendcheck.Skin,
    poses: list[Pose],
    cells: list[bendcheck.Cell],
    problems: list[bendreport.Problem],
) -> Report:
    per_unit = cm_per_unit()
    names = [joint.name for joint in body.joints]
    joints = [
        bendreport.Joint(
            joint.name,
            names[joint.parent] if joint.parent >= 0 else "",
            tuple(round(value / per_unit, 4) for value in joint.at),
        )
        for joint in body.joints
    ]
    places = []
    for name, verts in skin.places.items():
        joint = skin.joint(name)
        places.append(
            bendreport.Place(name, names[joint] if joint is not None else "", verts.tolist())
        )
    told = [
        bendreport.Pose(
            pose.name,
            list(pose.places),
            pose.name in bodyposes.ROLLS,
            {
                names[index]: tuple(round(part, 6) for part in bodyposes.quaternion(turn))
                for index, turn in pose.turns.items()
            },
        )
        for pose in poses
    ]
    plain = [
        bendreport.Cell(
            cell.place,
            cell.pose,
            None if cell.volume is None else round(cell.volume, 2),
            round(cell.bulge, 2),
            round(cell.crease, 2),
            round(cell.stretch, 3),
        )
        for cell in cells
    ]
    return Report(
        cmds.file(query=True, sceneName=True, shortName=True),
        display_name(transform_of(shape)),
        cluster,
        cmds.currentUnit(query=True, linear=True),
        cmds.upAxis(query=True, axis=True),
        tuple(round(float(value), 4) for value in body.front),
        len(skin.points),
        joints,
        {role: names[index] for role, index in body.roles.items()},
        places,
        told,
        plain,
        problems,
    )


def joints_told(measured: Measured) -> dict[str, Any]:
    """What was made of the skeleton, and which joints the caller may have to name."""
    body = measured.body
    names = [joint.name for joint in body.joints]
    out: dict[str, Any] = {"roles": len(body.roles)}
    if body.by_shape:
        out["by_shape"] = {role: names[body.roles[role]] for role in body.by_shape}
    if body.missing:
        out["missing"] = body.missing
    if body.unknown:
        out["no_role"] = listing([names[index] for index in body.unknown], NAMES_SHOWN)
    if measured.riding:
        out["follow_others"] = listing(measured.riding, NAMES_SHOWN)
    if measured.stuck:
        out["stuck"] = listing(measured.stuck, NAMES_SHOWN)
    return out


def changes_told(changes: dict[str, Any], limit: int) -> dict[str, Any]:
    """What `bendreport.compare` gives, its lists cut to `limit`."""
    within = changes["within_usual"]
    told = {
        way: {**listing(changes[way], limit), "within_usual": within[way]}
        for way in ("worse", "better")
    }
    rest = {key: value for key, value in changes.items() if key not in (*told, "within_usual")}
    return {**told, **rest}


def save(report: Report, path: str) -> dict[str, Any]:
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    partial = path + ".partial"
    with open(partial, "w", encoding="utf-8") as handle:
        json.dump(bendreport.to_dict(report), handle, separators=(",", ":"))
    os.replace(partial, path)
    return {"path": path, "size": os.path.getsize(path)}


def read(path: str) -> Report:
    hint = "`bmaya skin MESH --bend --save FILE` writes one."
    if not os.path.isfile(path):
        raise BridgeError(f"No measurements at {path}.", hint=hint)
    try:
        with open(path, encoding="utf-8") as handle:
            return bendreport.from_dict(json.load(handle))
    except ValueError as exc:
        raise BridgeError(f"Cannot compare with {path}: {exc}.", hint=hint) from None
