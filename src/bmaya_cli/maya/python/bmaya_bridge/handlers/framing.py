from __future__ import annotations

import contextlib
import math
import re
from collections.abc import Iterator, Sequence
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import framespec, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _sampling, _zone
from bmaya_bridge.handlers._common import resolve, split_names

FIT_SAMPLES = 60
FIT_POINTS = 500
MARGIN = 1.1
FIT_CAMERA = "bmaya_fit_cam"
PLACE_CAMERA = "bmaya_place_cam"
FOV = 54.43
NEAR_SHARE = 1e-4
CENTER_STEPS = 12
COMPONENT = re.compile(r"\.(vtx|e|f|map|vtxFace|cv|pt|ep)\[")
FIT_HINT = (
    "--fit takes nodes with a place in the scene, sets of nodes or components, or a zone "
    "(near:NODE:RADIUS). `bmaya scene --query NAME` finds names."
)

Box = tuple[list[float], list[float]]


def fit_nodes(raw: str) -> list[str]:
    return [resolve(name) for name in split_names(raw)]


class FitTarget(NamedTuple):
    """What `--fit` frames: nodes by their box, components by where they are."""

    nodes: list[str]
    components: list[str]


def add_target(item: str, target: FitTarget) -> None:
    if COMPONENT.search(item):
        # Faces and edges become their vertices; a CV or a lattice point stays as it is.
        found = cmds.polyListComponentConversion(item, toVertex=True) or [item]
        target.components.extend(found)
    elif "." in item:
        return
    elif cmds.objectType(item, isAType="objectSet"):
        for member in cmds.sets(item, query=True) or []:
            for path in cmds.ls(member, long=True) or []:
                add_target(path, target)
    elif cmds.ls(item, dag=True):
        target.nodes.append(item)


def fit_names(raw: str) -> FitTarget:
    """The nodes and components of comma-separated names, sets opened."""
    target = FitTarget([], [])
    for name in split_names(raw):
        had = len(target.nodes) + len(target.components)
        add_target(resolve(name), target)
        if len(target.nodes) + len(target.components) == had:
            raise BridgeError(f"'{name}' holds nothing to frame.", hint=FIT_HINT)
    return target


def zone_components(text: str) -> list[str]:
    """The vertices a zone holds on the meshes the scene shows."""
    zones = zonespec.parse(text)
    shapes = cmds.ls(type="mesh", noIntermediate=True, visible=True, long=True) or []
    if any(zone.kind == "ids" for zone in zones) and len(shapes) != 1:
        raise BridgeError(
            f"The zone '{text}' names vertex numbers and the scene shows {len(shapes)} meshes.",
            hint="`bmaya views MESH --fit ZONE` takes it for one mesh, or make a set of the "
            "vertices and pass its name.",
        )
    found: list[str] = []
    for shape in shapes:
        picked = _zone.vertices(shape, zones)
        if picked:
            found.extend(cmds.ls([f"{shape}.vtx[{vertex}]" for vertex in picked]))
    if not found:
        raise BridgeError(
            f"The zone '{text}' holds no vertex of a shown mesh.", hint=zonespec.ZONE_HINT
        )
    return found


def fit_target(raw: str) -> FitTarget:
    if zonespec.is_zone(raw):
        return FitTarget([], zone_components(raw))
    return fit_names(raw)


def fit_frames(tiles: list[float], requested: list[float]) -> list[float]:
    spread = framespec.thin(requested, FIT_SAMPLES) if requested else []
    return sorted(set(tiles) | set(spread))


def points_of(nodes: list[str]) -> list[str]:
    """The joints and the empty nodes: where they stand is all there is of them to see. The pivot
    of a mesh or a group is left out, it often stays at the origin."""
    found = cmds.ls(nodes, dag=True, long=True, type="transform") or []
    points = [
        node
        for node in found
        if cmds.nodeType(node) == "joint" or not cmds.listRelatives(node, children=True)
    ]
    return points[:FIT_POINTS]


def grow(box: Box | None, low: list[float], high: list[float]) -> Box:
    if box is None:
        return list(low), list(high)
    return (
        [min(box[0][axis], low[axis]) for axis in range(3)],
        [max(box[1][axis], high[axis]) for axis in range(3)],
    )


def bounds(nodes: list[str], frames: list[float], components: Sequence[str] = ()) -> Box:
    """World box around the nodes, their geometry, their joints and the components over the
    frames.

    Moves the current time; the caller restores it.
    """
    # A transform's own box takes in the undeformed shape behind a skin, where it was bound.
    shapes = []
    if nodes:
        shapes = cmds.ls(nodes, dag=True, long=True, shapes=True, noIntermediate=True) or []
    points = points_of(nodes) if nodes else []
    box: Box | None = None
    for at in frames:
        cmds.currentTime(at, update=True)
        if shapes:
            found = cmds.exactWorldBoundingBox(shapes)
            if found[3] >= found[0]:
                box = grow(box, found[:3], found[3:])
        for point in points:
            spot = cmds.xform(point, query=True, worldSpace=True, translation=True)
            box = grow(box, spot, spot)
        for component in components:
            flat = cmds.xform(component, query=True, worldSpace=True, translation=True)
            spots = np.reshape(flat, (-1, 3))
            box = grow(box, spots.min(axis=0).tolist(), spots.max(axis=0).tolist())
    if box is None:
        raise BridgeError("There is nothing to frame under the named nodes.", hint=FIT_HINT)
    return box


def lens(camera: str) -> om.MFnCamera:
    path = _sampling.dag_path(camera)
    path.extendToShape()
    return om.MFnCamera(path)


def aim(camera: str, box: Box, shape: tuple[int, int]) -> None:
    low, high = box
    center = [(low[axis] + high[axis]) / 2.0 for axis in range(3)]
    radius = max(0.5 * math.dist(low, high), 1e-3)
    matrix = cmds.xform(camera, query=True, worldSpace=True, matrix=True)
    back = om.MVector(matrix[8], matrix[9], matrix[10]).normal()
    camera_lens = lens(camera)
    camera_shape = camera_lens.fullPathName()
    aspect = shape[0] / float(shape[1])
    left, right, bottom, top = camera_lens.getViewingFrustum(aspect, False, False, True)
    if camera_lens.isOrtho():
        seen = min(right - left, top - bottom) / camera_lens.orthoWidth
        cmds.setAttr(camera_shape + ".orthographicWidth", 2.0 * radius * MARGIN / seen)
        distance = radius * 4.0
    else:
        near = camera_lens.nearClippingPlane
        half = min(right, -left, top, -bottom) / near
        distance = radius * MARGIN / math.sin(math.atan(half))
    position = [center[axis] + back[axis] * distance for axis in range(3)]
    cmds.xform(camera, worldSpace=True, translation=position)
    cmds.setAttr(camera_shape + ".centerOfInterest", distance)
    clip_planes(camera_shape, distance, radius)


def close_in(camera: str, points: np.ndarray, margin: float) -> None:
    """Moves a perspective camera, without turning it, to where the points just fill a square
    picture less the margin."""
    camera_lens = lens(camera)
    left, right, bottom, top = camera_lens.getViewingFrustum(1.0, False, False, True)
    slope = min(right, -left, top, -bottom) / camera_lens.nearClippingPlane / margin
    matrix = cmds.xform(camera, query=True, worldSpace=True, matrix=True)
    turn = np.array(matrix).reshape(4, 4)[:3, :3]
    center = points.mean(axis=0)
    across, up, back = ((points - center) @ turn.T).T

    # How far back the camera has to be to see every point, across the picture and up it.
    needed = [
        ((along + slope * back).max() - (along - slope * back).min()) / (2.0 * slope)
        for along in (across, up)
    ]
    reach = max(float(np.ptp(each)) for each in (across, up, back)) / 2.0
    away = max(*needed, float(back.max()) + max(reach * 0.1, 1e-3))

    # Near points move more in the picture than far ones, so the middle is found by steps.
    depths = away - back
    middles = []
    for along in (across, up):
        middle = float(along.mean())
        for _ in range(CENTER_STEPS):
            seen = (along - middle) / depths
            middle += float(seen.max() + seen.min()) / 2.0 * float(depths.mean())
        middles.append(middle)
    place = center + turn.T @ [*middles, away]
    cmds.xform(camera, worldSpace=True, translation=place.tolist())
    distance = away - float(back.max() + back.min()) / 2.0
    cmds.setAttr(camera_lens.fullPathName() + ".centerOfInterest", distance)
    clip_planes(camera_lens.fullPathName(), distance, max(reach, 1e-3) * math.sqrt(3.0))


def zoom_in(camera: str, points: np.ndarray, margin: float) -> None:
    """Moves a perspective camera sideways to the middle of the points and narrows its lens until
    they fill a square picture less the margin; never brings it nearer or widens the lens."""
    camera_lens = lens(camera)
    left, right, bottom, top = camera_lens.getViewingFrustum(1.0, False, False, True)
    slope = min(right, -left, top, -bottom) / camera_lens.nearClippingPlane
    matrix = np.array(cmds.xform(camera, query=True, worldSpace=True, matrix=True)).reshape(4, 4)
    turn, stand = matrix[:3, :3], matrix[3, :3]
    seen = (points - stand) @ turn.T
    middle = seen.mean(axis=0) * (1.0, 1.0, 0.0)
    cmds.xform(camera, worldSpace=True, translation=(stand + middle @ turn).tolist())
    seen -= middle
    needed = float((np.abs(seen[:, :2]) / -seen[:, 2:3]).max()) * margin
    if needed < slope:
        plug = camera_lens.fullPathName() + ".focalLength"
        cmds.setAttr(plug, cmds.getAttr(plug) * slope / needed)


def clip_planes(camera_shape: str, distance: float, radius: float) -> None:
    """Near and far around a ball `radius` wide whose center is `distance` from the camera."""
    far = cmds.getAttr(camera_shape + ".farClipPlane")
    cmds.setAttr(camera_shape + ".farClipPlane", max(far, (distance + radius) * 2.0))
    cmds.setAttr(
        camera_shape + ".nearClipPlane", max((distance - radius) * 0.5, radius * NEAR_SHARE)
    )


def look_rotation(at: list[float], to: list[float]) -> list[float]:
    """World rotation in degrees of a camera at `at` looking at `to`, upright."""
    back = (om.MVector(at) - om.MVector(to)).normal()
    z_up = cmds.upAxis(query=True, axis=True) == "z"
    up = om.MVector(0, 0, 1) if z_up else om.MVector(0, 1, 0)
    if (up ^ back).length() < 1e-6:
        # Straight down or up: the screen-up Maya's own top camera has.
        up = om.MVector(0, back.z, 0) if z_up else om.MVector(0, 0, -back.y)
    right = (up ^ back).normal()
    up = back ^ right
    rows = [right.x, right.y, right.z, 0, up.x, up.y, up.z, 0, back.x, back.y, back.z, 0]
    turn = om.MTransformationMatrix(om.MMatrix([*rows, 0, 0, 0, 1])).rotation()
    return [math.degrees(angle) for angle in (turn.x, turn.y, turn.z)]


def scene_ball() -> tuple[list[float], float] | None:
    shapes = cmds.ls(type=("mesh", "nurbsSurface"), noIntermediate=True)
    if not shapes:
        return None
    found = cmds.exactWorldBoundingBox(shapes)
    low, high = found[:3], found[3:]
    center = [(low[axis] + high[axis]) / 2.0 for axis in range(3)]
    return center, max(0.5 * math.dist(low, high), 1e-3)


def tidy(values: list[float]) -> list[float]:
    """Rounded, and -0.0 written as 0.0."""
    return [round(value, 4) + 0.0 for value in values]


def camera_info(camera: str, shape: tuple[int, int]) -> dict[str, Any]:
    """Where the camera stands and what it sees, in world space and the scene unit.

    `fov` is the horizontal angle of a picture of this shape; rotation is XYZ.
    """
    camera_lens = lens(camera)
    camera_shape = camera_lens.fullPathName()
    matrix = om.MMatrix(cmds.xform(camera, query=True, worldSpace=True, matrix=True))
    turn = om.MTransformationMatrix(matrix).rotation()
    position = cmds.xform(camera, query=True, worldSpace=True, translation=True)
    back = om.MVector(matrix[8], matrix[9], matrix[10]).normal()
    reach = cmds.getAttr(camera_shape + ".centerOfInterest")
    info: dict[str, Any] = {
        "position": tidy(position),
        "rotation": tidy([math.degrees(angle) for angle in (turn.x, turn.y, turn.z)]),
        "target": tidy([position[axis] - back[axis] * reach for axis in range(3)]),
    }
    if cmds.getAttr(camera_shape + ".orthographic"):
        info["width"] = round(cmds.getAttr(camera_shape + ".orthographicWidth"), 4)
    else:
        left, right, _, _ = camera_lens.getViewingFrustum(shape[0] / shape[1], False, False, True)
        half = (right - left) / 2.0 / camera_lens.nearClippingPlane
        info["fov"] = round(math.degrees(2.0 * math.atan(half)), 4)
    info["near"] = round(cmds.getAttr(camera_shape + ".nearClipPlane"), 6)
    info["far"] = round(cmds.getAttr(camera_shape + ".farClipPlane"), 4)
    return info


@contextlib.contextmanager
def placed_camera(place: dict[str, Any]) -> Iterator[str]:
    """A camera at `place["at"]` looking at `place["to"]`, with `fov` or `width`; deleted after.

    A picture's camera brings its `rotation`, `near` and `far` too, and they are kept.
    """
    width = place.get("width")
    made = cmds.camera(name=PLACE_CAMERA, orthographic=bool(width))[0]
    try:
        camera = cmds.ls(made, long=True)[0]
        camera_shape = cmds.listRelatives(camera, shapes=True, fullPath=True)[0]
        cmds.setAttr(camera_shape + ".filmFit", 1)
        if width:
            cmds.setAttr(camera_shape + ".orthographicWidth", float(width))
        else:
            cmds.camera(camera_shape, edit=True, horizontalFieldOfView=place.get("fov") or FOV)
        at = [float(value) for value in place["at"]]
        to = [float(value) for value in place["to"]]
        rotation = place.get("rotation") or look_rotation(at, to)
        cmds.xform(camera, worldSpace=True, translation=at, rotation=rotation)
        cmds.setAttr(camera_shape + ".centerOfInterest", math.dist(at, to))
        if "near" in place:
            cmds.setAttr(camera_shape + ".farClipPlane", place["far"])
            cmds.setAttr(camera_shape + ".nearClipPlane", place["near"])
        elif ball := scene_ball():
            clip_planes(camera_shape, math.dist(at, ball[0]), ball[1])
        yield camera
    finally:
        if cmds.objExists(made):
            cmds.delete(made)


@contextlib.contextmanager
def fitted_camera(
    camera: str, target: FitTarget, frames: list[float], shape: tuple[int, int]
) -> Iterator[str]:
    """A copy of `camera` that keeps the target in view on every frame; deleted after."""
    box = bounds(target.nodes, frames, target.components)
    copy = cmds.duplicate(camera, name=FIT_CAMERA, returnRootsOnly=True)[0]
    try:
        copy = cmds.ls(copy, long=True)[0]
        children = cmds.listRelatives(copy, children=True, fullPath=True) or []
        extras = [child for child in children if cmds.nodeType(child) != "camera"]
        if extras:
            cmds.delete(extras)
        for attr in ("translate", "rotate", "scale"):
            for axis in "XYZ":
                cmds.setAttr(f"{copy}.{attr}{axis}", lock=False)
        aim(copy, box, shape)
        yield copy
    finally:
        if cmds.objExists(copy):
            cmds.delete(copy)
