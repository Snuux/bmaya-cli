"""`bmaya skin MESH --shape PLACE`: a corrective shape, a blend shape target that comes in as a
joint bends and gives the skin there back what the bend took from it.

The form it goes to is that of elastic flesh round the joint. The math is in
`bmaya_bridge.skinning`, which needs scipy; nothing here imports it before `_scipy.load`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import bendcheck, bendreport, bodyposes, shapepose
from bmaya_bridge.bodyposes import Pose
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _keep, _scipy, _shapenodes
from bmaya_bridge.handlers._common import (
    cm_per_unit,
    display_name,
    few,
    int_param,
    rnd,
    select_only,
    text_param,
    undo_off,
    unit_per_cm,
)
from bmaya_bridge.handlers._fixzone import Subject, measured, read_subject
from bmaya_bridge.handlers._shapenodes import Driver, Made
from bmaya_bridge.handlers._skin import AXES, METHODS, parse_mirror
from bmaya_bridge.handlers.bones import world_matrix
from bmaya_bridge.handlers.fix import POSES_SHOWN, told_poses
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.skin import skinned_mesh
from bmaya_bridge.shapepose import Cone
from bmaya_bridge.skinmemory import Step

if TYPE_CHECKING:
    from bmaya_bridge.skinning.bones import Skeleton
    from bmaya_bridge.skinning.choosing import Chooser, Shape, Spoiled, State
    from bmaya_bridge.wrapping.mesh import Points

REACH = 4.0
"""Radii of the limb round the joint whose flesh is let go."""
LEAST_SHARE = 1e-3
TEARS = ("bulge", "stretch")
TORN = 2.0
LEAST_KNOWN = 0.5
FAR_TWIN = 0.02
HALF_TURN = 180.0
MIRROR_USE = (
    "Pass the axis the body is symmetric across: --mirror x makes the same shape across the "
    "plane x = 0, --mirror x=12.5 across x = 12.5."
)
SPEC_USE = (
    "--shape knee_l takes the pose that is worst there, --shape hip_l=squat a pose of --bend, "
    "--shape elbow_l=110 the joint at that angle: for elbows and knees degrees from a straight "
    "limb, for wrists and ankles from the bind pose. A joint may stand for its place."
)


class Wanted(NamedTuple):
    """`how` is what the caller names the pose by, a name or degrees."""

    place: str
    how: str
    pose: Pose

    @property
    def spec(self) -> str:
        return f"{self.place}={self.how}"


def shape_skin(params: dict[str, Any]) -> dict[str, Any]:
    name, role = text_param(params, "name"), text_param(params, "role")
    limit = int_param(params, "limit", POSES_SHOWN, 1, 1000)
    mirror = parse_mirror(text_param(params, "mirror"), MIRROR_USE)
    shape, cluster = skinned_mesh(name)
    refuse_method(name, cluster)
    _scipy.load(("skinning.flesh", "skinning.choosing"), "bmaya skin --shape")
    from bmaya_bridge.skinning.choosing import Shape, Side, carried

    subject = read_subject(shape, cluster)
    body = _bend.find_body(subject.rig, role)
    poses = bodyposes.poses_of(body)
    place, _, how = (part.strip() for part in text_param(params, "shape").partition("="))
    place = place_of(name, place, subject, body, poses)
    before = None
    if not how:
        with undo_off():
            before = _bend.measure(cluster, shape, role)
        how = worst_pose(name, before, place, poses)
    asked = Wanted(place, how, pose_of(place, how, poses))
    side = place[-1]
    pose = shapepose.of_side(body, asked.pose, side)
    called = f"{pose.name}_{side}".replace("-", "m").replace(".", "p")
    places = [place]
    if mirror:
        places.append(bendreport.twin_of(place))
    names = [f"{called[:-1]}{one[-1]}" for one in places]
    old = {made.name: made for made in _shapenodes.made_shapes(shape) if made.name in names}
    refuse_taken(shape, cluster, names, old, len(subject.weights))

    with undo_off():
        for made in old.values():
            _shapenodes.mute(made)
        try:
            if before is None or old:
                before = _bend.measure(cluster, shape, role)
            state = state_in(subject, before, pose)
        finally:
            for made in old.values():
                _shapenodes.unmute(made)
    skin = before.skin
    if place not in skin.places:
        raise no_place(name, place, list(skin.places))
    cones = [cone_in(skin, one, asked.pose) for one in places]
    if cones[0].opening < shapepose.LEAST_TURN:
        raise BridgeError(
            f"{pose.name} turns the bone at {place} by {math.degrees(cones[0].opening):.0f} "
            "degrees only, so there is nothing to tell the shape when to come in.",
            hint=SPEC_USE,
        )

    weights = _bend.dense_weights(cluster, shape, subject.rig, len(subject.weights))
    states = [
        state_of(one, before.posed[one.name], before.moves[one.name], weights)
        for one in poses
        if any(cone.share(before.moves[one.name], 1.0) > LEAST_SHARE for cone in cones)
    ]
    chooser = chooser_of(name, subject, before, place, state)
    sides = [Side(cones[0], lambda offsets: offsets)]
    if mirror:
        sides.append(Side(cones[1], image_of(subject, mirror.axis, mirror.at * cm_per_unit())))
    found = chooser.choose(states, sides)
    if not isinstance(found, Shape):
        others = [one for one in shapepose.own_poses(poses, place) if one != how]
        raise no_better(name, place, pose.name, others, found)
    if mirror and not (np.abs(found.offsets[1]) > _shapenodes.MOVED).any():
        raise BridgeError(
            f"Nothing of '{name}' stands across the plane {AXES[mirror.axis]} = "
            f"{rnd(mirror.at)} from {place}.",
            hint=MIRROR_USE,
        )

    selection = cmds.ls(selection=True, long=True) or []
    made = [
        put(subject, cone, offsets, found.reach, old.get(own), own, asked._replace(place=one))
        for cone, offsets, own, one in zip(cones, found.offsets, names, places, strict=True)
    ]
    select_only([node for node in selection if cmds.objExists(node)])
    remember(subject, params, asked)
    with undo_off():
        after = measured(subject, role)
    assert after is not None

    moved = np.logical_or.reduce(
        [np.abs(part).max(axis=1) > _shapenodes.MOVED for part in found.offsets]
    )
    longest = np.linalg.norm(carried(found.offsets[0], state.blend), axis=1).max()
    result: dict[str, Any] = {
        "name": subject.name,
        "skin": cluster,
        "shapes": names,
        "node": made[0].node,
        "place": place,
        "pose": pose.name,
        "changed": int(moved.sum()),
        "max_move": rnd(float(longest) * unit_per_cm()),
        "unit": cmds.currentUnit(query=True, linear=True),
        "in_pose": told_pose(chooser, found),
        "comes_in": told_driver(subject, before, cones[0], found),
        "poses": told_poses(before.report, after.report, dict.fromkeys(places, 0), limit),
    }
    if old:
        result["replaced"] = sorted(old)
    result["issues"] = torn_places(subject.name, chooser)
    result["next"] = (
        f"look at it: bmaya views {subject.name} --style clay in this pose; Maya's own tools "
        f"sculpt {names[0]} further (Shape Editor, Edit, with the joint bent); `bmaya undo` "
        "takes it back"
    )
    worn = followers(subject, cones[0].joint)
    if worn:
        result["next"] += (
            f". {few(worn, POSES_SHOWN)} follows the same joint: `bmaya transfer {subject.name} "
            f"{worn[0]} --targets {','.join(names)} --follow` gives it the shape"
        )
    return result


def followers(subject: Subject, joint: int) -> list[str]:
    """Other meshes that this joint skins, like clothes."""
    path = subject.rig.paths[joint]
    clusters = cmds.listConnections(path + ".worldMatrix", type="skinCluster") or []
    meshes = {
        mesh
        for cluster in clusters
        for mesh in cmds.ls(cmds.skinCluster(cluster, query=True, geometry=True) or [], long=True)
    }
    return sorted(display_name(transform_of(mesh)) for mesh in meshes - {subject.shape})


def refuse_method(name: str, cluster: str) -> None:
    method = METHODS.get(cmds.getAttr(cluster + ".skinningMethod"), "other")
    if method != METHODS[0]:
        raise BridgeError(
            f"'{name}' is skinned with {method}: a corrective shape is made for linear skinning, "
            "which is what game engines do.",
            hint=f"Set it and look at the bends first: cmds.setAttr('{cluster}.skinningMethod', "
            "0) in `bmaya exec`.",
        )


def pose_of(place: str, how: str, poses: list[Pose]) -> Pose:
    own = shapepose.own_poses(poses, place)
    named = next((pose for pose in poses if pose.name == how), None)
    if named and how in own:
        return named
    use = f"Its poses: {', '.join(own)}. {SPEC_USE}"
    if named:
        rolled = how in bodyposes.ROLLS
        why = "a roll, which takes a twist joint, not a shape" if rolled else "no pose of it"
        raise BridgeError(f"--shape {place}: '{how}' is {why}.", hint=use)
    try:
        degrees = float(how)
    except ValueError:
        degrees = math.nan
    pose = shapepose.bent_by(poses, place, degrees) if abs(degrees) < HALF_TURN else None
    if pose is None:
        raise BridgeError(f"--shape {place}: no pose or angle '{how}' there.", hint=use)
    return pose


def place_of(
    name: str, text: str, subject: Subject, body: bodyposes.Body, poses: list[Pose]
) -> str:
    """A place by its own name or by that of the joint that bends there."""
    there = list(
        dict.fromkeys(
            place
            for pose in poses
            for place in pose.places
            if place.partition("_")[0] in shapepose.SHAPED
        )
    )
    if text in there:
        return text
    paths = cmds.ls(text, long=True) if re.fullmatch(r"[\w:|]+", text) else []
    columns = [subject.rig.paths.index(path) for path in paths or [] if path in subject.rig.paths]
    for place in there:
        part, _, side = place.partition("_")
        role = f"{bendcheck.JOINT_OF[part]}_{side}"
        if columns == [body.roles.get(role)]:
            return place
    raise no_place(name, text, there)


def no_place(name: str, text: str, there: list[str]) -> BridgeError:
    shaped = [place for place in there if place.partition("_")[0] in shapepose.SHAPED]
    if not shaped:
        return BridgeError(
            f"No limb of '{name}' was recognised, so nothing tells how its joints bend.",
            hint="Name the joints: --role arm_l=JOINT,forearm_l=JOINT,hand_l=JOINT.",
        )
    return BridgeError(
        f"--shape: '{text}' is no place that can have a shape.",
        hint=f"Places: {', '.join(shaped)}. For fingers set the width of the bend instead: "
        f"bmaya skin {name} --fold JOINT",
    )


def worst_pose(name: str, before: _bend.Measured, place: str, poses: list[Pose]) -> str:
    own = shapepose.own_poses(poses, place)
    scores = dict.fromkeys(own, -1.0)
    for (where, _, pose), (_, at) in bendreport.scores(before.report.cells).items():
        if where == place and pose in scores:
            scores[pose] = max(scores[pose], at)
    worst = max(own, key=lambda pose: scores[pose])
    if scores[worst] < 0.0:
        raise no_place(name, place, list(before.skin.places))
    return worst


def refuse_taken(
    shape: str, cluster: str, names: list[str], old: dict[str, Made], count: int
) -> None:
    edited = [name for name, made in old.items() if _shapenodes.sculpted(made, count)]
    if edited:
        raise BridgeError(
            f"{few(edited, len(names))} was sculpted by hand since bmaya made it.",
            hint="Rename the target in the Shape Editor to keep it, or delete it, then run this "
            "again.",
        )
    for node, _ in _shapenodes.blend_shapes(cluster, shape):
        taken = {alias for _, alias in _shapenodes.targets_of(node)} - old.keys()
        both = [name for name in names if name in taken]
        if both:
            raise BridgeError(
                f"{node} has a target {both[0]} that bmaya did not make.",
                hint="Rename it in the Shape Editor, then run this again.",
            )


def state_in(subject: Subject, before: _bend.Measured, pose: Pose) -> State:
    rig, body = subject.rig, before.body
    with _bend.staged(rig, body, [pose], subject.cluster, subject.shape) as stage:
        stage.take(pose)
        points, moves = stage.points(), stage.moves()
    weights = _bend.dense_weights(subject.cluster, subject.shape, rig, len(points))
    return state_of(pose, points, moves, weights)


def state_of(pose: Pose, points: np.ndarray, moves: np.ndarray, weights: np.ndarray) -> State:
    from bmaya_bridge.skinning.choosing import State
    from bmaya_bridge.skinning.shaping import blended

    return State(pose, points, moves, blended(weights, moves))


def cone_in(skin: bendcheck.Skin, place: str, pose: Pose) -> Cone:
    return shapepose.cone_of(skin, place, shapepose.of_side(skin.body, pose, place[-1]))


def chooser_of(
    name: str, subject: Subject, before: _bend.Measured, place: str, state: State
) -> Chooser:
    """Lets the flesh round the joint go where the pose takes it."""
    from bmaya_bridge.skinning.binding import NoBones
    from bmaya_bridge.skinning.choosing import Chooser
    from bmaya_bridge.skinning.flesh import Flesh
    from bmaya_bridge.skinning.shaping import Patch

    skin = before.skin
    # What other blend shapes make of the mesh is part of the body that bends.
    mesh = subject.mesh.moved(skin.points)
    at, radius = skin.centre(place), skin.radius[place]
    try:
        goal = (
            Flesh(mesh, skeleton_of(subject, before)).near(at, REACH * radius).settle(state.moves)
        )
    except NoBones:
        goal = np.full_like(mesh.points, np.nan)
    patch = Patch(mesh, skin.places[place], at, radius)
    known = np.isfinite(goal).all(axis=1)[patch.fade > 0.0]
    if known.mean() < LEAST_KNOWN:
        raise BridgeError(
            f"The bones have no body round them at {place} of '{name}', so nothing tells what "
            "form it should keep.",
            hint="A shape needs a mesh with an inside. Clothes take the shapes of the body under "
            f"them: bmaya transfer BODY {name} --follow",
        )
    return Chooser(skin, mesh, patch, place, state, goal)


def skeleton_of(subject: Subject, before: _bend.Measured) -> Skeleton:
    """The joints that carry flesh: not helpers that follow others, nor what the skin lacks."""
    from bmaya_bridge.skinning.bones import Skeleton

    rig, body = subject.rig, before.body
    acting = {*body.roles.values(), *body.spine, *body.neck}
    idle = [
        index
        for index, path in enumerate(rig.paths)
        if index not in acting and (path in rig.riders or not rig.skins[index])
    ]
    at = np.array([joint.at for joint in body.joints])
    names = [joint.name for joint in body.joints]
    return Skeleton(names, np.array(rig.parents), at, frozenset(idle))


def image_of(subject: Subject, axis: int, at: float) -> Callable[[Points], Points]:
    """Makes the offsets of the other side: each vertex takes those of the skin at its mirror
    image."""
    from bmaya_bridge.nearest import Surface

    mesh = subject.mesh
    spots = mesh.points.copy()
    spots[:, axis] = 2.0 * at - spots[:, axis]
    hits = Surface(mesh.points, mesh.triangles).closest(spots)
    corners = mesh.triangles[hits.triangles]
    shares = np.where(hits.distances < FAR_TWIN * mesh.diagonal, 1.0, 0.0)[:, None] * hits.shares

    def image(offsets: Points) -> Points:
        out = np.einsum("nc,nck->nk", shares, offsets[corners])
        out[:, axis] *= -1.0
        return out

    return image


def no_better(
    name: str, place: str, pose: str, others: list[str], found: Spoiled | None
) -> BridgeError:
    another = f"name another pose: {', '.join(f'--shape {place}={one}' for one in others)}"
    if found is None:
        return BridgeError(
            f"{place} in {pose} is as near to the elastic form as a shape gets it without folding "
            "it sharper.",
            hint=f"`bmaya skin {name} --bend` lists the places that bend worst; or {another}",
        )
    from bmaya_bridge.skinning.choosing import THROUGH

    if found.measure == THROUGH:
        return BridgeError(
            f"No shape makes {place} in {pose} better without harm: the best one puts "
            f"{found.now:.0f} vertices into other skin, {found.was:.0f} are there now. Nothing "
            "was changed.",
            hint=another[0].upper() + another[1:],
        )
    was, now = (bendreport.shown(found.measure, value) for value in (found.was, found.now))
    usual = bendreport.usual(found.measure, found.place, found.pose)
    more = (
        "More edge loops across the bend let the skin turn in smaller steps: "
        f"`bmaya skin {name} --check` tells where to cut"
        if found.measure == "crease"
        else f"`bmaya skin {name} --fold` sets how wide the bend is"
    )
    return BridgeError(
        f"No shape makes {place} in {pose} better without harm: the best one takes the "
        f"{found.measure} of {found.place} in {found.pose} from {was} to {now} "
        f"(usual {bendreport.shown(found.measure, usual)}). Nothing was changed.",
        hint=f"{more}; or {another}",
    )


def put(
    subject: Subject,
    cone: Cone,
    offsets: np.ndarray,
    reach: float,
    old: Made | None,
    name: str,
    asked: Wanted,
) -> Made:
    """The target with its driver. The skin moves offsets of the world it was bound in."""
    bound = np.array(cmds.getAttr(subject.cluster + ".geomMatrix")).reshape(4, 4)[:3, :3]
    own = offsets @ np.linalg.inv(bound)
    if old:
        made = _shapenodes.replace_target(old, own)
    else:
        node, geometry = _shapenodes.receiver(subject.shape, subject.cluster)
        made = _shapenodes.add_target(node, geometry, name, own)
    record = {
        "shape": asked.spec,
        "offsets": _shapenodes.mark_of(_shapenodes.offsets_of(made, len(offsets))),
        "holds": _shapenodes.holds_of(subject.joints, subject.weights, own),
    }
    _shapenodes.drive(made, driver_of(subject, cone, reach), record)
    return made


def driver_of(subject: Subject, cone: Cone, reach: float) -> Driver:
    rig = subject.rig
    # A group may stand between the topmost joint and the joint above it.
    over = np.array(cmds.getAttr(rig.paths[cone.top] + ".parentMatrix[0]")).reshape(4, 4)
    if cone.parent >= 0:
        above = _bend.as_array(world_matrix(rig.paths[cone.parent]))
        over = over @ np.linalg.inv(above) @ _bend.as_array(rig.rest[cone.parent])
    goal = cone.goal @ np.linalg.inv(over[:3, :3])
    along = cone.along @ np.linalg.inv(_bend.as_array(rig.rest[cone.joint])[:3, :3])
    return Driver(
        rig.paths[cone.joint],
        rig.paths[cone.top],
        along / np.linalg.norm(along),
        goal / np.linalg.norm(goal),
        cone.opening * reach,
    )


def remember(subject: Subject, params: dict[str, Any], asked: Wanted) -> None:
    """The step, for --replay. A skin that bmaya knows nothing of has no steps to go after."""
    kept = _keep.read(subject.cluster, subject.shape)
    if kept.memory is None:
        return
    step = Step.of("shape_skin", {**params, "shape": asked.spec})
    steps = [one for one in kept.steps if one != step]
    _keep.remember(
        subject.cluster,
        subject.shape,
        kept.remembered,
        kept.held,
        [*steps, step],
        kept.memory.whole,
    )


def torn_places(name: str, chooser: Chooser) -> list[str]:
    """A shape closes a tear for one angle only."""
    pose = chooser.state.pose.name
    torn = [
        (at, place)
        for (place, measure, _), (_, at) in chooser.was.items()
        if measure in TEARS and at > TORN
    ]
    if not torn:
        return []
    places = list(dict.fromkeys(place for _, place in sorted(torn, reverse=True)))
    return [
        f"the skin at {few(places, len(places))} is torn in {pose}, and a shape covers that at "
        f"this angle only: mend the weights first, `bmaya skin {name} --bend` says how"
    ]


def told_pose(chooser: Chooser, found: Shape) -> dict[str, Any]:
    """The place in the pose itself, with this side of the body in it alone."""
    from bmaya_bridge.skinning.choosing import carried

    state = chooser.state
    now = chooser.scores(state, state.points + carried(found.offsets[0], state.blend))
    radius = chooser.patch.radius * unit_per_cm()
    was_gap, now_gap = (rnd(gap * radius) for gap in found.gap)
    told: dict[str, Any] = {"from_elastic": {"was": was_gap, "now": now_gap}}
    if any(found.overlap):
        told["verts_inside"] = dict(zip(("was", "now"), found.overlap, strict=True))
    for measure in bendreport.MEASURES:
        key = (chooser.place, measure, state.pose.name)
        if key in now:
            told[measure] = {
                "was": bendreport.shown(measure, chooser.was[key][0]),
                "now": bendreport.shown(measure, now[key][0]),
                "usual": bendreport.shown(measure, bendreport.usual(measure, key[0], key[2])),
            }
    return told


def told_driver(
    subject: Subject, before: _bend.Measured, cone: Cone, found: Shape
) -> dict[str, Any]:
    names = [joint.name for joint in before.body.joints]
    whole = math.degrees(cone.opening)
    told: dict[str, Any] = {
        "joint": names[cone.joint],
        "degrees": [rnd(whole * (1.0 - found.reach), 0), rnd(whole, 0)],
    }
    if cone.parent >= 0:
        told["against"] = names[cone.parent]
    if found.strength < 1.0:
        told["strength"] = found.strength
    return told
