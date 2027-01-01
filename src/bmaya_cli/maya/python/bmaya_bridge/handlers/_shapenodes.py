"""The nodes of a corrective shape: a blend shape target in front of the skin, and what drives
its weight by the way a bone points. All of them are plain Maya nodes, so the scene needs no
bmaya and no plug-in, and an exporter bakes the weight like any other curve.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import skinweights
from bmaya_bridge.handlers._common import few, fps, rnd
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.transfer import next_target, read_deltas, targets_of, write_deltas
from bmaya_bridge.shapepose import MIDDLE, MIDDLE_SLOPE

ATTR = "bmayaShape"
VECTOR_TIMES_MATRIX = 3
MOVED = 1e-6
OTHER_WEIGHTS = 0.02
"""A joint holds the skin under a shape otherwise than before when this share of it changed."""
JOINTS_SHOWN = 3


class Made(NamedTuple):
    """A target that bmaya drives. `record` is what it was made for and on."""

    node: str
    index: int
    geometry: int
    name: str
    curve: str
    record: dict[str, Any]

    @property
    def weight(self) -> str:
        return f"{self.node}.weight[{self.index}]"


class Driver(NamedTuple):
    """`along` points down the bone in the space of `joint`, `goal` is where that has to point
    in the space over `top`. `opening` is the angle at which nothing of the shape is left."""

    joint: str
    top: str
    along: np.ndarray
    goal: np.ndarray
    opening: float


def blend_shapes(node: str, shape: str) -> list[tuple[str, int]]:
    """Those in the history of `node` that move this mesh, the last to act first, each with the
    number it knows the mesh by."""
    found = []
    for blend in cmds.ls(cmds.listHistory(node, pruneDagObjects=True) or [], type="blendShape"):
        meshes = cmds.ls(cmds.blendShape(blend, query=True, geometry=True) or [], long=True)
        if shape in meshes:
            numbers = cmds.blendShape(blend, query=True, geometryIndices=True)
            found.append((blend, numbers[meshes.index(shape)]))
    return found


def made_shapes(shape: str) -> list[Made]:
    found = []
    for node, geometry in blend_shapes(shape, shape):
        for index, name in targets_of(node):
            curves = cmds.listConnections(
                f"{node}.weight[{index}]", source=True, destination=False, type="animCurve"
            )
            if curves and cmds.attributeQuery(ATTR, node=curves[0], exists=True):
                record = json.loads(cmds.getAttr(f"{curves[0]}.{ATTR}"))
                found.append(Made(node, index, geometry, name, curves[0], record))
    return found


def shapes_to_carry(body: str, clothes: str) -> bool:
    """Whether a pose shape pushes the skin of `body` out and the clothes over it lack it."""
    worn = {name for node, _ in blend_shapes(clothes, clothes) for _, name in targets_of(node)}
    return any(made.name not in worn for made in made_shapes(body))


def offsets_of(made: Made, count: int) -> np.ndarray:
    return np.array(read_deltas(made.node, made.index, count, made.geometry))


def mute(made: Made) -> None:
    cmds.disconnectAttr(f"{made.curve}.output", made.weight)
    cmds.setAttr(made.weight, 0.0)


def unmute(made: Made) -> None:
    cmds.connectAttr(f"{made.curve}.output", made.weight)


def receiver(shape: str, cluster: str) -> tuple[str, int]:
    """The blend shape that gets the target: the one in front of the skin, else a new one. A
    glTF holds only one of a mesh, so the shapes of a face and these go together."""
    found = blend_shapes(cluster, shape)
    if found:
        return found[0]
    transform = transform_of(shape)
    name = transform.rsplit("|", 1)[-1].rsplit(":", 1)[-1] + "_blendShape"
    return cmds.blendShape(transform, frontOfChain=True, name=name)[0], 0


def add_target(node: str, geometry: int, name: str, offsets: np.ndarray) -> Made:
    index = next_target(node)
    write_deltas(node, index, [om.MVector(row) for row in offsets.tolist()], geometry)
    weight = f"{node}.weight[{index}]"
    cmds.setAttr(weight, 0.0)
    cmds.aliasAttr(name, weight)
    return Made(node, index, geometry, name, "", {})


def replace_target(made: Made, offsets: np.ndarray) -> Made:
    """New offsets for a target; what drove it is gone."""
    upstream = cmds.listHistory(made.curve) or []
    kinds = ("animCurve", "unitConversion", "angleBetween", "vectorProduct")
    cmds.delete(cmds.ls(upstream, type=kinds))
    cmds.setAttr(made.weight, 0.0)
    write_deltas(
        made.node, made.index, [om.MVector(row) for row in offsets.tolist()], made.geometry
    )
    return made._replace(curve="")


def drive(made: Made, driver: Driver, record: dict[str, Any]) -> None:
    bone, seen = (
        cmds.createNode("vectorProduct", name=f"{made.name}_{part}", skipSelect=True)
        for part in ("bone", "way")
    )
    for node in (bone, seen):
        cmds.setAttr(node + ".operation", VECTOR_TIMES_MATRIX)
        cmds.setAttr(node + ".normalizeOutput", True)
    cmds.setAttr(bone + ".input1", *driver.along.tolist(), type="double3")
    cmds.connectAttr(driver.joint + ".worldMatrix[0]", bone + ".matrix")
    cmds.connectAttr(bone + ".output", seen + ".input1")
    cmds.connectAttr(driver.top + ".parentInverseMatrix[0]", seen + ".matrix")

    away = cmds.createNode("angleBetween", name=f"{made.name}_away", skipSelect=True)
    cmds.connectAttr(seen + ".output", away + ".vector1")
    cmds.setAttr(away + ".vector2", *driver.goal.tolist(), type="double3")

    curve = cmds.createNode("animCurveUU", name=f"{made.name}_share", skipSelect=True)
    cmds.connectAttr(away + ".angle", curve + ".input")
    # Maya puts a unit conversion between them, whose factor depends on the unit of angles.
    links = cmds.listConnections(curve + ".input", source=True, destination=False)
    turn = cmds.getAttr(links[0] + ".conversionFactor") if links[0] != away else 1.0
    middle, height = MIDDLE
    opening = driver.opening * turn
    for place, value, slope in (
        (0.0, 1.0, 0.0),
        ((1.0 - middle) * opening, height, -MIDDLE_SLOPE / opening),
        (opening, 0.0, 0.0),
    ):
        cmds.setKeyframe(curve, float=place, value=value)
        # An angle counts its slope per frame-second even on a curve that knows no time.
        angle = math.degrees(math.atan(slope / fps()))
        span = {"float": (place, place)}
        cmds.keyTangent(curve, edit=True, inTangentType="fixed", outTangentType="fixed", **span)
        cmds.keyTangent(curve, edit=True, inAngle=angle, outAngle=angle, **span)
    cmds.addAttr(curve, longName=ATTR, dataType="string", hidden=True)
    cmds.setAttr(f"{curve}.{ATTR}", json.dumps(record, separators=(",", ":")), type="string")
    cmds.connectAttr(curve + ".output", made.weight)


def mark_of(offsets: np.ndarray) -> str:
    """Tells offsets that were sculpted since from those that were given."""
    return hashlib.sha1(np.round(offsets, 4).astype(np.float32).tobytes()).hexdigest()[:12]


def sculpted(made: Made, count: int) -> bool:
    """Whether someone changed the target after bmaya made it."""
    return made.record["offsets"] != mark_of(offsets_of(made, count))


def holds_of(joints: list[str], weights: np.ndarray, offsets: np.ndarray) -> dict[str, list[float]]:
    """How the joints hold the skin that the shape moves: the sum of their weights and of the
    squares, as shares of its vertices."""
    rows = weights[np.abs(offsets).max(axis=1) > MOVED]
    if not len(rows):
        return {}
    return {
        joint: [rnd(rows[:, column].mean(), 3), rnd((rows[:, column] ** 2).mean(), 3)]
        for column, joint in enumerate(joints)
        if rows[:, column].max() > skinweights.NO_WEIGHT
    }


def report(shape: str, joints: list[str], weights: np.ndarray) -> list[dict[str, Any]]:
    """The corrective shapes of a skin, for `bmaya skin MESH`."""
    told = []
    for made in made_shapes(shape):
        offsets = offsets_of(made, len(weights))
        spec = made.record["shape"]
        entry = {
            "shape": made.name,
            "node": made.node,
            "made_for": spec,
            "at": rnd(cmds.getAttr(made.weight), 2),
        }
        if sculpted(made, len(weights)):
            entry["by_hand"] = True
        changed = holds_changed(made.record["holds"], holds_of(joints, weights, offsets))
        if changed:
            entry["stale"] = (
                f"the weights under it changed since ({few(changed, JOINTS_SHOWN)}): make it "
                f"anew with --shape {spec}"
            )
        told.append(entry)
    return told


def holds_changed(was: dict[str, list[float]], now: dict[str, list[float]]) -> list[str]:
    nothing = [0.0, 0.0]
    gaps = {
        joint: max(
            abs(a - b)
            for a, b in zip(was.get(joint, nothing), now.get(joint, nothing), strict=True)
        )
        for joint in {**was, **now}
    }
    return sorted((j for j, gap in gaps.items() if gap > OTHER_WEIGHTS), key=lambda j: -gaps[j])
