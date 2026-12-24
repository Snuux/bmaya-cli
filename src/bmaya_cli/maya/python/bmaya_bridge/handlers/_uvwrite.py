"""UV layouts written into meshes under their deformers, as one step `bmaya undo` takes back."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import seams, undoable
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import dag_path, display_name, source_of, split_by
from bmaya_bridge.handlers._skin import run_undoable
from bmaya_bridge.handlers.mesh import corner_uvs, transform_of
from bmaya_bridge.uvcheck import UV

INPUTS = ("inputPolymesh", "inputGeometry", "inMesh")
SAME = 1e-5


class Base(NamedTuple):
    """Where the mesh is still undeformed. `shape` is the mesh there when it has no history
    and can be written directly, else empty: then nodes go in front of the plug `entry`.
    `spent` are outputs of nodes on the way that only edit the UV set about to be replaced."""

    shape: str
    entry: str
    spent: list[str]


def plug_of(name: str) -> om.MPlug:
    return om.MSelectionList().add(name).getPlug(0)


def node_of(plug: str) -> str:
    return plug.split(".", 1)[0]


def faces_of(mesh: om.MFnMesh) -> list[list[int]]:
    return split_by(*mesh.getVertices())


def mesh_at(plug: str) -> om.MFnMesh:
    """The mesh that comes in at `plug`; the shape's own when nothing does."""
    source = source_of(plug)
    if source:
        return om.MFnMesh(plug_of(source).asMObject())
    return om.MFnMesh(dag_path(node_of(plug)))


def way_in(output: str) -> str:
    """The plug a mesh enters a node through to leave it at `output`; empty for a node that
    makes the mesh."""
    node = node_of(output)
    if cmds.objectType(node, isAType="geometryFilter"):
        index = output.rsplit("[", 1)[1].rstrip("]")
        return f"{node}.input[{index}].inputGeometry"
    for attr in INPUTS:
        if cmds.attributeQuery(attr, node=node, exists=True):
            return f"{node}.{attr}"
    return ""


def only_edits(node: str, uv_set: str) -> bool:
    if not cmds.attributeQuery("uvSetName", node=node, exists=True):
        return False
    return cmds.getAttr(node + ".uvSetName") == uv_set and cmds.nodeType(node) != "deleteUVSet"


def base_of(shape: str, uv_set: str) -> Base:
    """Follows the mesh up from `shape` while its faces stay the same."""
    faces = faces_of(om.MFnMesh(dag_path(shape)))
    entry = plug = shape + ".inMesh"
    spent = []
    while True:
        source = source_of(plug)
        if not source:
            break
        node = node_of(source)
        above = way_in(source)
        is_mesh = cmds.nodeType(node) == "mesh"
        if not above or (is_mesh and not cmds.getAttr(node + ".intermediateObject")):
            break
        if faces_of(mesh_at(above)) != faces:
            break
        if is_mesh or cmds.objectType(node, isAType="geometryFilter"):
            entry = above
        elif only_edits(node, uv_set) and source_of(above):
            spent.append(source)
        plug = above

    if not source and cmds.nodeType(node_of(plug)) == "mesh":
        return Base(node_of(plug), entry, spent)
    deformers = cmds.ls(cmds.listHistory(source_of(entry)) or [], type="geometryFilter")
    if deformers:
        name = display_name(transform_of(shape))
        raise BridgeError(
            f"The faces of '{name}' changed after {deformers[0]} deformed it, so there is no "
            "rest shape to work from.",
            hint="Move those edits under the deformers first: bmaya exec "
            f"\"cmds.bakePartialHistory('{name}', prePostDeformers=True)\".",
        )
    return Base("", entry, spent)


def refuse_unfit(shape: str, name: str) -> None:
    if cmds.referenceQuery(shape, isNodeReferenced=True):
        raise BridgeError(
            f"'{name}' is from a referenced file, and a new layout would be lost on save.",
            hint="Make it in the mesh's own file; the reference brings the layout in.",
        )
    mesh = om.MFnMesh(dag_path(shape))
    if not mesh.numPolygons:
        raise BridgeError(
            f"'{name}' has no faces to lay out.",
            hint="`bmaya scene --type mesh` lists the meshes.",
        )
    if mesh.getHoles():
        raise BridgeError(
            f"'{name}' has faces with holes in them, which cannot be laid out.",
            hint=f"Triangulate it first: bmaya exec \"cmds.polyTriangulate('{name}')\".",
        )


def component_list(kind: int, ids: list[int] | None, count: int) -> om.MObject:
    """Faces or edges as a value of `inputComponents`; all `count` of them without `ids`."""
    component = om.MFnSingleIndexedComponent()
    part = component.create(kind)
    if ids is None:
        component.setCompleteData(count)
    else:
        component.addElements(ids)
    data = om.MFnComponentListData()
    value = data.create()
    data.add(part)
    return value


class Rewrite:
    """The new layout of one UV set, and the way back to the old one. A face without UVs has
    no corners and stays without."""

    def __init__(
        self, shape: str, base: Base, uv_set: str, uvs: list[UV], corners: list[list[int]]
    ) -> None:
        self.shape = shape
        self.base = base
        self.uv_set = uv_set
        self.uvs = uvs
        self.corners = corners
        self.modifier = om.MDGModifier()
        self.listed: om.MPlug | None = None
        self.old: tuple[Any, Any] | None = None
        if base.shape:
            mesh = om.MFnMesh(dag_path(base.shape))
            if uv_set in mesh.getUVSetNames():
                self.old = (mesh.getUVs(uv_set), mesh.getAssignedUVs(uv_set))

    def write(self) -> None:
        self.modifier = om.MDGModifier()
        for output in self.base.spent:
            self.bypass(output)
        if self.base.shape:
            counts = [len(ids) for ids in self.corners]
            ids = [uv for ids in self.corners for uv in ids]
            self.fill(([uv[0] for uv in self.uvs], [uv[1] for uv in self.uvs]), (counts, ids))
        else:
            self.insert()
        self.list_set()

    def take_back(self) -> None:
        if self.old is not None:
            self.fill(*self.old)
        elif self.base.shape:
            mesh = om.MFnMesh(dag_path(self.base.shape))
            mesh.deleteUVSet(self.uv_set)
            self.refresh(mesh)
        self.modifier.undoIt()
        if self.listed is not None:
            # Undoing the name leaves the element there, and the set with it.
            removal = om.MDGModifier()
            removal.removeMultiInstance(self.listed, True)
            removal.doIt()
            self.listed = None

    def fill(self, uvs: tuple[Any, Any], assigned: tuple[Any, Any]) -> None:
        mesh = om.MFnMesh(dag_path(self.base.shape))
        if self.uv_set not in mesh.getUVSetNames():
            mesh.createUVSet(self.uv_set)
        if mesh.numUVs(self.uv_set):
            mesh.clearUVs(self.uv_set)
        if len(uvs[0]):
            mesh.setUVs(uvs[0], uvs[1], self.uv_set)
            mesh.assignUVs(assigned[0], assigned[1], self.uv_set)
        self.refresh(mesh)

    def refresh(self, mesh: om.MFnMesh) -> None:
        mesh.updateSurface()
        # updateSurface alone leaves the deformers above with the old UVs.
        cmds.dgdirty(self.base.shape)

    def bypass(self, output: str) -> None:
        source = plug_of(source_of(way_in(output)))
        spent = plug_of(output)
        for target in spent.destinations():
            self.modifier.disconnect(spent, target)
            self.modifier.connect(source, target)
        self.modifier.doIt()

    def insert(self) -> None:
        """A mesh with history takes its UVs from nodes: every face in one island, the cuts,
        then the place of each UV."""
        entry = plug_of(self.base.entry)
        mesh = mesh_at(self.base.entry)
        faces = faces_of(mesh)
        mapped = [face for face, ids in enumerate(self.corners) if ids]
        bare = [face for face, ids in enumerate(self.corners) if not ids]
        kinds = ["polyPlanarProj", "polyMapCut", "polyTweakUV"]
        if bare:
            kinds.insert(0, "polyMapDel")
        if self.uv_set not in mesh.getUVSetNames():
            kinds.insert(0, "createUVSet")
        nodes = {kind: om.MFnDependencyNode(self.modifier.createNode(kind)) for kind in kinds}

        source = entry.source()
        self.modifier.disconnect(source, entry)
        for kind, node in nodes.items():
            made = kind == "createUVSet"
            self.modifier.newPlugValueString(node.findPlug("uvSetName", False), self.uv_set)
            into = node.findPlug("inputGeometry" if made else "inputPolymesh", False)
            self.modifier.connect(source, into)
            source = node.findPlug("outputGeometry" if made else "output", False)
        self.modifier.connect(source, entry)

        if bare:
            self.set_faces(nodes["polyMapDel"], bare, len(faces))
        project = nodes["polyPlanarProj"]
        self.set_faces(project, mapped if bare else None, len(faces))
        for axis in "UV":
            # At no size every UV lands on one spot, so the tweaks below do not depend on the
            # points: a later change of the history keeps the layout.
            self.modifier.newPlugValueDouble(project.findPlug("imageScale" + axis, False), 0.0)
        joined = [ids if self.corners[face] else [] for face, ids in enumerate(faces)]
        opened = seams.cut_edges(joined, seams.edge_sides(joined), self.corners)
        cut_ids = [
            edge
            for edge in range(mesh.numEdges)
            if seams.edge_key(*mesh.getEdgeVertices(edge)) in opened
        ]
        if cut_ids:
            cut = component_list(om.MFn.kMeshEdgeComponent, cut_ids, 0)
            self.modifier.newPlugValue(nodes["polyMapCut"].findPlug("inputComponents", False), cut)
        self.modifier.doIt()
        self.place(nodes["polyTweakUV"])

    def set_faces(self, node: om.MFnDependencyNode, faces: list[int] | None, count: int) -> None:
        value = component_list(om.MFn.kMeshPolygonComponent, faces, count)
        self.modifier.newPlugValue(node.findPlug("inputComponents", False), value)

    def place(self, tweak: om.MFnDependencyNode) -> None:
        mesh = mesh_at(tweak.absoluteName().lstrip(":") + ".inputPolymesh")
        us, vs = mesh.getUVs(self.uv_set)
        moves = tweak.findPlug("uvTweak", False)
        for face, ids in enumerate(split_by(*mesh.getAssignedUVs(self.uv_set))):
            for corner, uv in enumerate(ids):
                to = self.uvs[self.corners[face][corner]]
                move = moves.elementByLogicalIndex(uv)
                move.child(0).setFloat(to[0] - us[uv])
                move.child(1).setFloat(to[1] - vs[uv])

    def list_set(self) -> None:
        """A deformed shape keeps its own list of UV sets, the one Maya's commands read."""
        if self.uv_set in (cmds.polyUVSet(self.shape, query=True, allUVSets=True) or []):
            return
        sets = plug_of(self.shape + ".uvSet")
        index = max(sets.getExistingArrayAttributeIndices(), default=-1) + 1
        self.listed = sets.elementByLogicalIndex(index)
        self.modifier.newPlugValueString(self.listed.child(0), self.uv_set)
        self.modifier.doIt()

    def shows(self) -> bool:
        """Whether the shown mesh has the new layout; nodes above can still change it."""
        mesh = om.MFnMesh(dag_path(self.shape))
        found = corner_uvs(mesh, self.uv_set)
        wanted: list[UV | None] = []
        for face, ids in enumerate(self.corners):
            wanted += [self.uvs[uv] for uv in ids] or [None] * mesh.polygonVertexCount(face)
        return len(found) == len(wanted) and all(
            uv == to or (uv and to and math.dist(uv, to) < SAME)
            for uv, to in zip(found, wanted, strict=True)
        )


def write_layouts(rewrites: list[Rewrite]) -> None:
    """All of them, or none and an error; one step in Maya's undo queue."""

    def take_back() -> None:
        for rewrite in reversed(written):
            rewrite.take_back()
        written.clear()

    def write() -> None:
        try:
            for rewrite in rewrites:
                written.append(rewrite)
                rewrite.write()
        except Exception:
            take_back()
            raise

    written: list[Rewrite] = []
    clean = not cmds.file(query=True, modified=True)
    write()
    lost = [rewrite.shape for rewrite in rewrites if not rewrite.shows()]
    take_back()
    if lost:
        if clean:
            cmds.file(modified=False)
        name = display_name(transform_of(lost[0]))
        raise BridgeError(
            f"The construction history of '{name}' changes its UVs after the place they are "
            "written to, so no layout was changed.",
            hint="Bake the history first: bmaya exec "
            f"\"cmds.bakePartialHistory('{name}', prePostDeformers=True)\".",
        )
    run_undoable(undoable.Step(do=write, undo=take_back))
    spent = {node_of(output) for rewrite in rewrites for output in rewrite.base.spent}
    if spent:
        cmds.delete(sorted(spent))
