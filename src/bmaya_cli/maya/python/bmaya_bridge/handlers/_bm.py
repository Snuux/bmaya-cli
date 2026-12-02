"""Helpers for `bmaya exec` code, preloaded there as `bm`.

Positions are in the scene unit and come as numpy arrays, one row per vertex, world space.

    bm.points(mesh)               (N, 3) vertices as shown, deformers applied
    bm.points(mesh, bind=True)    (N, 3) vertices before any deformer (the Orig mesh)
    bm.set_points(mesh, xyz)      writes vertices, one undo step; bind=True writes the Orig
    bm.matrix(node)               (4, 4) world matrix, rows are x, y, z axes and position
    bm.turn(node, axis, degrees)  turns a node or joint around a world axis through its pivot
    bm.aim(joint, direction, degrees=None)  swings a bone toward a world direction
    bm.twist(joint, degrees)      turns a joint around its own bone
    bm.bone(joint)                unit world direction from the joint to its first child
    bm.edges(mesh)                (E, 2) vertex pairs
    bm.neighbors(mesh)            per vertex, the vertices sharing an edge with it
    bm.triangles(mesh)            (T, 3) vertex triples
    bm.mirror(mesh, axis="x", at=0.0)  per vertex, its twin across the plane, and how far off
    bm.closest(mesh, xyz)         nearest points on the surface and their face ids
    bm.zone(mesh, "thigh_l")      vertex ids of a zone: joint=0.2, vtx:0:20, near:node:5, a+b
    bm.skin(mesh)                 weights and linear skinning: .names, .weights, .bind,
                                  .pose(bind_xyz) and .unpose(shown_xyz)
    bm.material(name, "#c82828")  a lambert and nameSG from a colour as it looks on screen;
                                  texture="C:/t/a.png" instead of a colour; the same name
                                  and look again returns it, a different look raises
"""

from __future__ import annotations

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import numpy as np
from maya import cmds
from numpy.typing import ArrayLike

from bmaya_bridge import undoable
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _material, _skin, _zone
from bmaya_bridge.handlers._common import dag_path, unit_per_cm

AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def path(node: str) -> om.MDagPath:
    try:
        return dag_path(node)
    except RuntimeError:
        raise BridgeError(
            f"No node named '{node}'.", hint="`bmaya scene -q NAME` finds it."
        ) from None


def mesh_path(mesh: str) -> om.MDagPath:
    found = path(mesh)
    if found.apiType() == om.MFn.kTransform:
        found.extendToShape()
    if not found.hasFn(om.MFn.kMesh):
        raise BridgeError(f"'{mesh}' is not a mesh.", hint="`bmaya scene --type mesh` lists them.")
    return found


def orig_path(mesh: str) -> om.MDagPath | None:
    shown = mesh_path(mesh).fullPathName()
    found = cmds.deformableShape(shown, originalGeometry=True) or [""]
    node = found[0].split(".")[0]
    return path(node) if node else None


def as_array(points: om.MPointArray) -> np.ndarray:
    return np.array([(point.x, point.y, point.z) for point in points]) * unit_per_cm()


def to_points(xyz: ArrayLike, count: int) -> om.MPointArray:
    values = np.asarray(xyz, dtype=float) / unit_per_cm()
    if values.shape != (count, 3):
        raise BridgeError(
            f"Expected {count} rows of x, y, z, got the shape {values.shape}.",
            hint="Pass one row per vertex, as bm.points gives.",
        )
    return om.MPointArray([om.MPoint(*row) for row in values.tolist()])


def points(mesh: str, bind: bool = False) -> np.ndarray:
    target = mesh_path(mesh)
    if bind:
        target = orig_path(mesh) or target
        inclusive = mesh_path(mesh).inclusiveMatrix()
        local = om.MFnMesh(target).getPoints(om.MSpace.kObject)
        return as_array(om.MPointArray([point * inclusive for point in local]))
    return as_array(om.MFnMesh(target).getPoints(om.MSpace.kWorld))


def set_points(mesh: str, xyz: ArrayLike, bind: bool = False) -> None:
    shown = mesh_path(mesh)
    orig = orig_path(mesh)
    if orig is not None and not bind:
        raise BridgeError(
            f"'{mesh}' is deformed, so the shown points cannot be written.",
            hint="Write the mesh before its deformers with bind=True, or write a duplicate.",
        )
    target = orig if bind and orig is not None else shown
    fn = om.MFnMesh(target)
    inverse = shown.inclusiveMatrixInverse()
    after = om.MPointArray([point * inverse for point in to_points(xyz, fn.numVertices)])
    before = fn.getPoints(om.MSpace.kObject)
    name = target.fullPathName()

    def write(values: om.MPointArray) -> None:
        om.MFnMesh(path(name)).setPoints(values, om.MSpace.kObject)

    _skin.run_undoable(undoable.Step(do=lambda: write(after), undo=lambda: write(before)))


def matrix(node: str) -> np.ndarray:
    found = np.array(list(path(node).inclusiveMatrix())).reshape(4, 4)
    found[3, :3] *= unit_per_cm()
    return found


def set_matrix(node: str, value: np.ndarray) -> None:
    raw = np.array(value, dtype=float)
    raw[3, :3] /= unit_per_cm()
    cmds.xform(path(node).fullPathName(), worldSpace=True, matrix=raw.ravel().tolist())


def rotation(axis: str | ArrayLike, degrees: float) -> np.ndarray:
    turn = np.eye(4)
    vector = np.array(AXES.get(axis, axis) if isinstance(axis, str) else axis, dtype=float)
    vector = vector / np.linalg.norm(vector)
    quaternion = om.MQuaternion(np.radians(degrees), om.MVector(*vector))
    turn[:3, :3] = np.array(list(quaternion.asMatrix())).reshape(4, 4)[:3, :3]
    return turn


def turn(node: str, axis: str | ArrayLike, degrees: float) -> None:
    """Turns around a world axis ("x", "y", "z" or a vector) through the node's pivot."""
    world = matrix(node)
    pivot = np.array(
        cmds.xform(path(node).fullPathName(), query=True, worldSpace=True, rotatePivot=True)
    )
    shifted = world.copy()
    shifted[3, :3] -= pivot
    shifted = shifted @ rotation(axis, degrees)
    shifted[3, :3] += pivot
    set_matrix(node, shifted)


def bone(joint: str) -> np.ndarray:
    children = cmds.listRelatives(
        path(joint).fullPathName(), children=True, type="joint", fullPath=True
    )
    if not children:
        raise BridgeError(
            f"'{joint}' has no child joint, so it has no bone.", hint="Name its parent."
        )
    start = matrix(joint)[3, :3]
    direction = matrix(children[0])[3, :3] - start
    return direction / np.linalg.norm(direction)


def aim(joint: str, direction: str | ArrayLike, degrees: float | None = None) -> float:
    """Swings the bone toward a world direction, all the way or by `degrees`; returns the angle
    it turned."""
    target = np.array(
        AXES.get(direction, direction) if isinstance(direction, str) else direction, dtype=float
    )
    target = target / np.linalg.norm(target)
    now = bone(joint)
    axis = np.cross(now, target)
    if np.linalg.norm(axis) < 1e-9:
        return 0.0
    full = float(np.degrees(np.arccos(np.clip(now @ target, -1.0, 1.0))))
    angle = full if degrees is None else degrees
    turn(joint, axis, angle)
    return angle


def twist(joint: str, degrees: float) -> None:
    turn(joint, bone(joint), degrees)


def edges(mesh: str) -> np.ndarray:
    fn = om.MFnMesh(mesh_path(mesh))
    return np.array([fn.getEdgeVertices(edge) for edge in range(fn.numEdges)], dtype=int).reshape(
        -1, 2
    )


def neighbors(mesh: str) -> list[np.ndarray]:
    pairs = edges(mesh)
    count = om.MFnMesh(mesh_path(mesh)).numVertices
    found: list[list[int]] = [[] for _ in range(count)]
    for first, second in pairs.tolist():
        found[first].append(second)
        found[second].append(first)
    return [np.array(each, dtype=int) for each in found]


def triangles(mesh: str) -> np.ndarray:
    _, flat = om.MFnMesh(mesh_path(mesh)).getTriangles()
    return np.array(list(flat), dtype=int).reshape(-1, 3)


def mirror(mesh: str, axis: str = "x", at: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Per vertex, the index of the vertex nearest its mirror image across the world plane
    `axis` = `at`, and that distance."""
    shown = points(mesh)
    flipped = shown.copy()
    index = "xyz".index(axis)
    flipped[:, index] = 2.0 * at - flipped[:, index]
    twins = np.empty(len(shown), dtype=int)
    gaps = np.empty(len(shown))
    for vertex, spot in enumerate(flipped):
        distances = np.linalg.norm(shown - spot, axis=1)
        twins[vertex] = int(np.argmin(distances))
        gaps[vertex] = distances[twins[vertex]]
    return twins, gaps


def closest(mesh: str, xyz: ArrayLike) -> tuple[np.ndarray, np.ndarray]:
    target = mesh_path(mesh)
    intersector = om.MMeshIntersector()
    intersector.create(target.node(), target.inclusiveMatrix())
    values = np.asarray(xyz, dtype=float).reshape(-1, 3) / unit_per_cm()
    found = []
    faces = []
    for row in values.tolist():
        hit = intersector.getClosestPoint(om.MPoint(*row))
        spot = om.MPoint(hit.point) * target.inclusiveMatrix()
        found.append((spot.x, spot.y, spot.z))
        faces.append(hit.face)
    return np.array(found) * unit_per_cm(), np.array(faces, dtype=int)


class Skin:
    """A mesh's skin cluster: `names`, `weights` (N, J), `bind` (N, 3) points before the skin,
    and linear skinning with the joints as they stand now. `bind` is the Orig mesh: blend
    shape offsets in front of the skin are not in it."""

    def __init__(self, mesh: str) -> None:
        clusters = _skin.clusters_of(mesh_path(mesh).fullPathName())
        if not clusters:
            raise BridgeError(f"'{mesh}' has no skin.", hint="`bmaya skin` lists skinned meshes.")
        self.cluster = clusters[0]
        self.mesh = mesh
        fn = oma.MFnSkinCluster(om.MSelectionList().add(self.cluster).getDependNode(0))
        influences = fn.influenceObjects()
        self.names = [each.partialPathName() for each in influences]
        self.indices = [fn.indexForInfluenceObject(each) for each in influences]
        flat, count = fn.getWeights(mesh_path(mesh), om.MObject())
        self.weights = np.array(list(flat)).reshape(-1, count)
        self.method = cmds.getAttr(self.cluster + ".skinningMethod")
        self.bind = points(mesh, bind=True)

    def joint_matrices(self) -> np.ndarray:
        """Per influence, bind space to where the joint takes it now (centimetres)."""
        found = []
        for position, name in enumerate(self.names):
            index = self.indices[position]
            pre = np.array(cmds.getAttr(f"{self.cluster}.bindPreMatrix[{index}]")).reshape(4, 4)
            now = np.array(cmds.getAttr(name + ".worldMatrix[0]")).reshape(4, 4)
            found.append(pre @ now)
        return np.array(found)

    def vertex_matrices(self) -> np.ndarray:
        if self.method != 0:
            raise BridgeError(
                f"{self.cluster} uses dual quaternion or blended skinning; bm.skin does linear.",
                hint="Read the shown points with bm.points instead.",
            )
        return np.einsum("vj,jab->vab", self.weights, self.joint_matrices())

    def pose(self, bind_xyz: ArrayLike) -> np.ndarray:
        """Where the skin puts these bind points with the joints as they stand."""
        cm = np.asarray(bind_xyz, dtype=float) / unit_per_cm()
        rows = np.c_[cm, np.ones(len(cm))]
        return np.einsum("va,vab->vb", rows, self.vertex_matrices())[:, :3] * unit_per_cm()

    def unpose(self, shown_xyz: ArrayLike) -> np.ndarray:
        """The bind points the skin would carry onto these shown points: what an edit made in
        the pose becomes before the skin."""
        cm = np.asarray(shown_xyz, dtype=float) / unit_per_cm()
        rows = np.c_[cm, np.ones(len(cm))]
        inverse = np.linalg.inv(self.vertex_matrices())
        return np.einsum("va,vab->vb", rows, inverse)[:, :3] * unit_per_cm()


def zone(mesh: str, spec: str) -> np.ndarray:
    """The vertex ids a zone holds, the same zones `views --fit` and `diff --zone` take."""
    return np.array(_zone.required(mesh_path(mesh).fullPathName(), spec), dtype=int)


def skin(mesh: str) -> Skin:
    return Skin(mesh)


def material(name: str, color: str | ArrayLike | None = None, texture: str = "") -> str:
    """A lambert and its shading group `name`SG from a colour as it looks on screen, stored in
    the scene's rendering space; the same name and look again returns the existing one."""
    return _material.make(name, color, texture)
