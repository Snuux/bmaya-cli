"""Meshes of `bmaya wrap`: read them, turn mask items into arrays, write the result.

Everything is in the base's object space before its deformers (the Orig shape when the base
is skinned), which is where blend shape targets live.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import TYPE_CHECKING

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds
from numpy.typing import NDArray

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import dag_path, shapes_of, unit_per_cm
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.transfer import (
    ITEM,
    base_path,
    first_blend_shape,
    item_plug,
    ranges,
)

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.align import Similarity
    from bmaya_bridge.wrapping.asked import Masks
    from bmaya_bridge.wrapping.mesh import Mesh, Points
    from bmaya_bridge.wrapping.net import Net

NEUTRAL_HINT = "`bmaya guide wrap` explains the options and the limits."
STILL = 1e-6
"""Offsets shorter than this, in centimetres, are left out of a blend shape target."""


@contextlib.contextmanager
def writing(hint: str) -> Iterator[None]:
    try:
        yield
    except RuntimeError as exc:
        reason = str(exc).strip().rstrip(".")
        raise BridgeError(f"Maya refused the change: {reason}.", hint=hint) from exc


def read_points(path: om.MDagPath, world: bool = False) -> Points:
    space = om.MSpace.kWorld if world else om.MSpace.kObject
    raw = om.MFnMesh(path).getPoints(space)
    return np.array([(p.x, p.y, p.z) for p in raw], dtype=np.float64)


def read_net(path: om.MDagPath, world: bool = False) -> Net:
    from bmaya_bridge.wrapping.net import Net

    counts, indices = om.MFnMesh(path).getVertices()
    return Net.of(read_points(path, world), list(counts), list(indices))


def read_base(shape: str) -> Net:
    """The mesh before its deformers, in object space."""
    return read_net(base_path(shape))


def read_target(shape: str, base_shape: str) -> Mesh:
    """The target as it shows (deformers applied), carried into the base's object space."""
    target = read_net(dag_path(shape), world=True).mesh
    inverse = np.array(dag_path(base_shape).inclusiveMatrixInverse()).reshape(4, 4)
    return target.moved(target.points @ inverse[:3, :3] + inverse[3, :3])


def world_matrix(shape: str) -> NDArray[np.float64]:
    """The shape's world matrix, 4x4, Maya's row-vector order."""
    return np.array(dag_path(shape).inclusiveMatrix()).reshape(4, 4)


def scene_length(shape: str) -> float:
    """How long a length of 1 in the shape's object space is in the scene, in its unit."""
    grown = abs(float(np.linalg.det(world_matrix(shape)[:3, :3]))) ** (1.0 / 3.0)
    return grown * unit_per_cm()


def to_world(points: Points, shape: str) -> Points:
    matrix = world_matrix(shape)
    return np.asarray(points @ matrix[:3, :3] + matrix[3, :3])


def from_world(points: Points, shape: str) -> Points:
    inverse = np.linalg.inv(world_matrix(shape))
    return np.asarray(points @ inverse[:3, :3] + inverse[3, :3])


def vertex_mask(items: list[str], shape: str, base_name: str) -> NDArray[np.bool_]:
    """Vertices of `shape` named by components (vertices, edges, faces), object sets of
    them, or the mesh itself."""
    name_parts = (
        f'Name parts of {base_name}: "{base_name}.f[1:5],{base_name}.f[8]", or a set of them.'
    )
    mask = np.zeros(int(cmds.polyEvaluate(shape, vertex=True)), dtype=bool)
    for item in items:
        if not cmds.ls(item):
            raise BridgeError(f"There is no node or component named '{item}'.", hint=NEUTRAL_HINT)
        is_set = bool(cmds.ls(item, type="objectSet"))
        members = cmds.sets(item, query=True) if is_set else [item]
        vertices = cmds.polyListComponentConversion(members or [], toVertex=True) or []
        named = 0
        for found in cmds.ls(vertices, flatten=True, long=True):
            node, _, index = found.partition(".vtx[")
            on_shape = bool(index) and visible_mesh(node) == shape
            # a copy of a mesh joins its sets, so a set may also name other meshes
            if not on_shape and is_set:
                continue
            if not on_shape:
                raise BridgeError(f"'{item}' is not on {transform_of(shape)}.", hint=name_parts)
            mask[int(index[:-1])] = True
            named += 1
        if is_set and not named:
            raise BridgeError(
                f"The set '{item}' names nothing on {transform_of(shape)}.", hint=name_parts
            )
    return mask


def visible_mesh(node: str) -> str:
    """The mesh a component's node stands for: the node, or its shown mesh shape."""
    if cmds.nodeType(node) == "mesh":
        return node
    found = shapes_of(node, "mesh")
    return found[0] if found else ""


def build_masks(
    base_shape: str,
    base_mesh: Mesh,
    set_names: list[str],
    hold: list[str],
    region: list[str],
    free: list[str],
    feather: float | None,
    symmetry: bool,
    base_name: str,
    pair: str,
) -> Masks | None:
    from bmaya_bridge.wrapping.asked import Masks
    from bmaya_bridge.wrapping.points import mirrored_name
    from bmaya_bridge.wrapping.riding import mirrored

    if not (hold or region or free or symmetry):
        return None
    if feather is not None and feather < 0:
        raise BridgeError("feather must be 0 or more (percent of the base diagonal).", NEUTRAL_HINT)
    fitted = (
        f"Leave a part of {base_name} to be fitted: name less in --hold and --free, "
        "or more in --region."
    )
    keep = None
    if hold or region:
        keep = vertex_mask(hold, base_shape, base_name)
        if region:
            keep |= ~vertex_mask(region, base_shape, base_name)
        if keep.all():
            raise BridgeError(
                "The masks hold every vertex of the base; nothing would change.", hint=fitted
            )
    loose = vertex_mask(free, base_shape, base_name) if free else None
    twins = None
    if symmetry:
        twins, found = mirrored(base_mesh)
        if not found.all():
            lonely_ids = np.flatnonzero(~found)
            shown = ", ".join(str(i) for i in lonely_ids[:10])
            more = " ..." if len(lonely_ids) > 10 else ""
            raise BridgeError(
                f"The base is not symmetric about its own X axis: {len(lonely_ids)} of "
                f"{len(found)} vertices have no twin (vtx {shown}{more}). Symmetry needs a "
                "base modeled symmetric about X=0 in its own space; a difference below a "
                "quarter of an edge is fine.",
                hint="Leave --symmetry out, or move the vertices named above so that each has "
                "its twin.",
            )
        for option, mask in (("hold/region", keep), ("free", loose)):
            lonely_side = 0 if mask is None else int((mask & ~mask[twins]).sum())
            if lonely_side:
                raise BridgeError(
                    f"The {option} part is not symmetric: {lonely_side} vertices are named "
                    "on one side only.",
                    hint="Name the same components on both sides in --hold, --region and "
                    "--free, or leave --symmetry out.",
                )
        lonely = [
            f"{name} (needs {other})"
            for name in sorted(set_names)
            if (other := mirrored_name(name)) is not None and other not in set_names
        ]
        if lonely:
            raise BridgeError(
                "Symmetry needs both sides of every set point; no twin is set for "
                f"{', '.join(lonely)}. --points --mirror proposes the twins; "
                "keep them with --accept or place them with --set.",
                hint=f"`bmaya wrap {pair} --points --mirror -o pairs.png` proposes the twins; "
                "or leave --symmetry out.",
            )
    if loose is not None:
        if keep is not None:
            loose &= ~keep  # held wins where both name a vertex
        if (loose if keep is None else keep | loose).all():
            parts = "free parts" if keep is None else "held and free parts"
            raise BridgeError(
                f"The {parts} cover every vertex of the base; nothing would be fitted.",
                hint=fitted,
            )
    wide = None if feather is None else feather / 100
    return Masks(free=loose, keep=keep, feather=wide, mirror=twins)


def write_mesh(base_shape: str, points: Points, name: str) -> str:
    """A new mesh with the base's topology and UVs at `points`; returns its transform.

    The copy takes the points through a blend shape that is then baked: writing `.pnts`
    directly does not move vertices in a Maya without a window.
    """
    copy = cmds.duplicate(transform_of(base_shape), name=name, returnRootsOnly=True)[0]
    try:
        copy = cmds.ls(copy, long=True)[0]
        for child in cmds.listRelatives(copy, children=True, fullPath=True) or []:
            if cmds.nodeType(child) != "mesh" or cmds.getAttr(child + ".intermediateObject"):
                cmds.delete(child)
        for attr in "trs":
            for axis in "xyz":
                cmds.setAttr(f"{copy}.{attr}{axis}", lock=False)
        shape = shapes_of(copy, "mesh")[0]
        if om.MFnMesh(dag_path(shape)).numVertices != len(points):
            raise BridgeError(
                f"'{copy}' has a different vertex count than the result.", hint=NEUTRAL_HINT
            )
        made = add_target(shape, points, "wrap_result")
        cmds.setAttr(f"{made['node']}.wrap_result", 1.0)
        cmds.delete(copy, constructionHistory=True)
    except Exception:
        if cmds.objExists(copy):
            cmds.delete(copy)
        raise
    return str(copy)


def stand_on_target(mesh: str, base_shape: str, moved_by: Similarity) -> None:
    """Moves the result to where the target stands in the scene. Its points stay as they are, in
    the base's frame, so it still fits BASE as a blend shape; the transform carries the move."""
    back = moved_by.inverse()
    turn = np.eye(4)
    turn[:3, :3] = back.scale * back.rotation.T
    turn[3, :3] = back.offset
    cmds.xform(mesh, pivots=(0, 0, 0))
    cmds.xform(mesh, matrix=(turn @ world_matrix(base_shape)).ravel().tolist(), worldSpace=True)


def add_target(base_shape: str, points: Points, name: str) -> dict[str, object]:
    """Store `points` as a blend shape target of the base, in front of any skin.

    `name` must be free on the blend shape and fit an attribute name.
    """
    rest = read_points(base_path(base_shape))
    if rest.shape != points.shape:
        raise BridgeError(
            f"The base has {len(rest)} vertices, the result has {len(points)}.", hint=NEUTRAL_HINT
        )
    node = first_blend_shape(base_shape)
    made = ""
    if not node:
        short = transform_of(base_shape).split("|")[-1]
        node = cmds.blendShape(
            transform_of(base_shape), frontOfChain=True, name=f"{short}_blendShape"
        )[0]
        made = node

    used = cmds.getAttr(node + ".weight", multiIndices=True) or []
    index = max(used) + 1 if used else 0

    offsets = points - rest
    moved = np.flatnonzero(np.linalg.norm(offsets, axis=1) > STILL)
    plug = item_plug(node, index)
    values = [(*offsets[v], 1.0) for v in moved]
    cmds.setAttr(plug + ".inputPointsTarget", len(values), *values, type="pointArray")
    spans = ranges(moved.tolist())
    cmds.setAttr(plug + ".inputComponentsTarget", len(spans), *spans, type="componentList")
    cmds.setAttr(f"{node}.weight[{index}]", 0.0)
    cmds.aliasAttr(name, f"{node}.weight[{index}]")
    return {
        "node": node,
        "made": made,
        "target": name,
        "index": int(index),
        "item": ITEM,
        "moved": len(moved),
    }
