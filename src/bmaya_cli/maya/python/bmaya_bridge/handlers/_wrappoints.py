"""The point pairs of `bmaya wrap`, kept in the scene on the meshes themselves.

The base keeps its points as spots on its own faces (vertex ids and weights), so they
survive moving, skinning and saving the base. The target keeps where each point lands, in
its own object space, with whether a person or agent set it or a wrap proposed it. Both are
JSON in a string attribute.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
from maya import cmds

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._wrapscene import from_world, to_world
from bmaya_bridge.handlers.mesh import transform_of

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.mesh import Mesh, Points
    from bmaya_bridge.wrapping.points import Spot
    from bmaya_bridge.wrapping.solver import Marks

# The first name of this data: scenes that already hold points must still read.
ATTR = "mwrapPoints"
VERSION = 1


@dataclass
class Landing:
    """Where a point lands on the target, in the target's object space."""

    at: list[float]
    set: bool
    confidence: float = 1.0


@dataclass
class Pairs:
    base: dict[str, Spot] = field(default_factory=dict)
    target: dict[str, Landing] = field(default_factory=dict)

    def confirmed(self) -> list[str]:
        return [name for name in self.base if name in self.target and self.target[name].set]


class Frames:
    """Moves points between the target's object space and the base's object space."""

    def __init__(self, base_shape: str, target_shape: str) -> None:
        self.base_shape = base_shape
        self.target_shape = target_shape

    def target_to_base(self, points: Points) -> Points:
        flat = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        return from_world(to_world(flat, self.target_shape), self.base_shape)

    def base_to_target(self, points: Points) -> Points:
        flat = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        return from_world(to_world(flat, self.base_shape), self.target_shape)


def solver_marks(pairs: Pairs, frames: Frames, mesh: Mesh) -> Marks | None:
    """The set pairs as the solver takes them: corner vertex ids, weights and goals."""
    from bmaya_bridge.wrapping.solver import Marks

    names = pairs.confirmed()
    if not names:
        return None
    corners = np.array([pairs.base[n].triangle for n in names])
    weights = np.array([pairs.base[n].weights for n in names])
    targets = frames.target_to_base(np.array([pairs.target[n].at for n in names]))
    return Marks(mesh.triangles[corners], weights, targets)


def _load(node: str, restart: str) -> dict[str, Any]:
    if not cmds.attributeQuery(ATTR, node=node, exists=True):
        return {}
    text = str(cmds.getAttr(f"{node}.{ATTR}") or "")
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _unreadable(f"{node}.{ATTR} is not valid JSON ({exc}).", node, restart) from exc
    points = data.get("points", {}) if isinstance(data, dict) else {}
    return points if isinstance(points, dict) else {}


def _unreadable(problem: str, node: str, pair: str) -> BridgeError:
    return BridgeError(
        f'{problem} To start over, delete the attribute: cmds.deleteAttr("{node}.{ATTR}")',
        hint="Run the cmds.deleteAttr(...) above through `bmaya exec`, then put the points "
        f"again: `bmaya wrap {pair} --points --show overview -o o.png`.",
    )


def read(base_shape: str, base_mesh: Mesh, target_shape: str, pair: str) -> Pairs:
    """`pair` is BASE and TARGET as the caller named them, for the hints."""
    from bmaya_bridge.wrapping.points import Spot

    pairs = Pairs()
    by_corners = {tuple(row): index for index, row in enumerate(base_mesh.triangles.tolist())}
    base_node = transform_of(base_shape)
    for name, entry in _load(base_node, pair).items():
        try:
            vertices = tuple(int(v) for v in entry["vertices"])
            weights = np.asarray(entry["weights"], dtype=np.float64)
            if weights.shape != (len(vertices),):
                raise ValueError("one weight per vertex")
        except (KeyError, TypeError, ValueError) as exc:
            damaged = f"Point '{name}' in {base_node}.{ATTR} is damaged."
            raise _unreadable(damaged, base_node, pair) from exc
        triangle = by_corners.get(vertices)
        if triangle is None:
            moved = (
                f"Base point '{name}' sits on vertices the base no longer has together; "
                "its topology changed, so the stored points no longer fit it."
            )
            raise _unreadable(moved, base_node, pair)
        pairs.base[name] = Spot(triangle, weights)
    target_node = transform_of(target_shape)
    for name, entry in _load(target_node, pair).items():
        try:
            at = [float(v) for v in entry["at"]]
            if len(at) != 3:
                raise ValueError("a point has three coordinates")
            landing = Landing(at, bool(entry.get("set")), float(entry.get("confidence", 1)))
        except (KeyError, TypeError, ValueError) as exc:
            damaged = f"Point '{name}' in {target_node}.{ATTR} is damaged."
            raise _unreadable(damaged, target_node, pair) from exc
        pairs.target[name] = landing
    return pairs


def dump(base_mesh: Mesh, pairs: Pairs) -> tuple[dict[str, Any], dict[str, Any]]:
    """What `write` stores on the base and on the target, as plain data."""
    base = {
        name: {
            "vertices": spot.vertices(base_mesh).tolist(),
            "weights": [round(float(w), 6) for w in spot.weights],
        }
        for name, spot in pairs.base.items()
    }
    target = {
        name: {
            "at": [round(v, 6) for v in landing.at],
            "set": landing.set,
            "confidence": round(landing.confidence, 3),
        }
        for name, landing in pairs.target.items()
        if name in pairs.base
    }
    return base, target


def write(base_shape: str, base_mesh: Mesh, target_shape: str, pairs: Pairs) -> None:
    base, target = dump(base_mesh, pairs)
    for shape, points in ((base_shape, base), (target_shape, target)):
        node = transform_of(shape)
        if not cmds.attributeQuery(ATTR, node=node, exists=True):
            cmds.addAttr(node, longName=ATTR, dataType="string")
        text = json.dumps({"version": VERSION, "points": points})
        cmds.setAttr(f"{node}.{ATTR}", text, type="string")
