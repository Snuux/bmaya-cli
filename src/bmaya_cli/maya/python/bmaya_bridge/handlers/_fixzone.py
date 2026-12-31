"""What `bmaya skin MESH --fix` is asked to do: the skin, the zone and the joints that may pull
it. Everything stands in the world the mesh was bound in, in centimeters.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bendcheck, bodyposes, skinweights
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _zone
from bmaya_bridge.handlers._common import (
    cm_per_unit,
    dag_path,
    display_name,
    rnd,
    split_names,
)
from bmaya_bridge.handlers._skin import AXES, influence_names, parse_mirror, skin_fn
from bmaya_bridge.handlers.mesh import transform_of

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.mesh import Mesh

SELECTION = "selection"
BONES_SHOWN = 12
LEAST_TOLD = 0.01
HOLDS = 0.1
MIRROR_USE = (
    "Pass the axis the body is symmetric across: --mirror x repeats the fix across the plane "
    "x = 0, --mirror x=12.5 across x = 12.5."
)


class Subject(NamedTuple):
    """The skin before the edit. `columns` are the joints of the skin among those of the rig,
    `weights` has a column per joint of the skin, `a` and `b` are the ends of the edges."""

    name: str
    shape: str
    cluster: str
    rig: _bend.Rig
    joints: list[str]
    columns: list[int]
    mesh: Mesh
    weights: np.ndarray
    a: np.ndarray
    b: np.ndarray

    def twin(self, bone: int) -> int | None:
        """The joint of the skin on the other side of the body, if this one has any."""
        other = skinweights.other_side(self.joints[bone])
        if other == self.joints[bone] or other not in self.joints:
            return None
        return self.joints.index(other)

    def gaps(self, verts: np.ndarray, bones: list[int]) -> np.ndarray:
        """How far each of these vertices is from each of these bones."""
        from bmaya_bridge.skinning.zone import bone_gaps

        at = np.array([[rest.getElement(3, axis) for axis in range(3)] for rest in self.rig.rest])
        columns = [self.columns[bone] for bone in bones]
        return bone_gaps(self.mesh.points[verts], at, self.rig.parents, columns)


class Asked(NamedTuple):
    """`zone` are the vertices that get new weights, `pinned` those of it that keep theirs,
    `bones` are columns of the weights, `across` is the other side of the body, which the zone
    did not widen into."""

    zone: np.ndarray
    pinned: np.ndarray
    bones: list[int]
    across: np.ndarray


def read_subject(shape: str, cluster: str) -> Subject:
    from bmaya_bridge.wrapping.mesh import Mesh, edges, triangulate_polygons

    fn = skin_fn(cluster)
    source = om.MFnMesh(fn.inputShapeAtIndex(fn.indexForOutputShape(dag_path(shape).node())))
    bound = np.array(cmds.getAttr(cluster + ".geomMatrix")).reshape(4, 4)
    points = (np.array(source.getPoints()) @ bound)[:, :3]
    counts, corners = source.getVertices()
    mesh = Mesh.of(points, triangulate_polygons(np.array(counts), np.array(corners)))
    a, b = edges(mesh).T

    rig = _bend.read_rig(cluster)
    columns = [rig.paths.index(joint.fullPathName()) for joint in fn.influenceObjects()]
    flat, width = fn.getWeights(dag_path(shape), component_of(range(len(points))))
    return Subject(
        display_name(transform_of(shape)),
        shape,
        cluster,
        rig,
        influence_names(cluster),
        columns,
        mesh,
        np.array(flat).reshape(-1, width),
        a,
        b,
    )


def measured(subject: Subject, role: str) -> _bend.Measured | None:
    """How the skin bends now, or None when the skeleton is not that of a body."""
    if not bodyposes.poses_of(_bend.find_body(subject.rig, role)):
        return None
    return _bend.measure(subject.cluster, subject.shape, role)


def component_of(verts: Iterable[int]) -> om.MObject:
    component = om.MFnSingleIndexedComponent()
    picked = component.create(om.MFn.kMeshVertComponent)
    component.addElements(om.MIntArray([int(vertex) for vertex in verts]))
    return picked


def selected_verts(shape: str) -> list[int]:
    """The selected vertices of this mesh, with those of its selected edges and faces."""
    picked = cmds.ls(selection=True, long=True) or []
    parts = [item for item in picked if any(kind in item for kind in (".vtx[", ".e[", ".f["))]
    if not parts:
        return []
    found = []
    as_verts = cmds.polyListComponentConversion(parts, toVertex=True) or []
    for item in cmds.ls(as_verts, flatten=True, long=True) or []:
        node, _, index = item.partition(".vtx[")
        if node in (shape, transform_of(shape)):
            found.append(int(index.rstrip("]")))
    return found


class Asking:
    """Reads the zone, the pins, the joints and the mirror of one call."""

    def __init__(
        self, subject: Subject, before: _bend.Measured | None, selected: list[int]
    ) -> None:
        self.subject = subject
        self.before = before
        self.selected = selected

    def read(self, zone: str, grow: float, pin: str, bones: str) -> Asked:
        from bmaya_bridge.skinning import zone as zones

        whole = self.verts_of(zone)
        across = self.across(zone)
        if grow:
            whole |= zones.grown(self.subject.mesh, whole, grow) & ~across
        pins = self.verts_of(pin) if pin else np.zeros(len(whole), bool)
        if not (whole & ~pins).any():
            raise BridgeError(
                "Every vertex of the zone is pinned.",
                hint="Pin fewer, or widen the zone: --grow 6.",
            )
        allowed = self.bones_of(bones, whole, bool(across.any()))
        return Asked(whole & ~pins, whole & pins, allowed, across)

    def verts_of(self, spec: str) -> np.ndarray:
        zone = np.zeros(len(self.subject.weights), bool)
        for part in filter(None, (piece.strip() for piece in spec.split("+"))):
            place, _, side = part.partition(":")
            if part == SELECTION:
                zone[self.picked()] = True
            elif place in bendcheck.PLACES:
                zone[self.place_verts(place, side)] = True
            else:
                zone[_zone.required(self.subject.shape, part)] = True
        if not zone.any():
            self.refuse_empty_sides(spec)
            raise BridgeError(
                "No zone to fix.",
                hint="Name a place that `bmaya skin MESH --bend` lists (shoulder_l, or "
                "shoulder_l:under for the armpit), vtx:0:20,45, near:JOINT:RADIUS or selection.",
            )
        return zone

    def refuse_empty_sides(self, spec: str) -> None:
        """Tells where a place has vertices when the side that was named has none."""
        for part in (piece.strip() for piece in spec.split("+")):
            place, _, side = part.partition(":")
            if side and place in bendcheck.PLACES:
                raise BridgeError(
                    f"No vertex of '{self.subject.name}' lies on the side '{side}' of '{place}'.",
                    hint=f"{self.sides_with_verts(place)} Or take the place whole: {place}.",
                )

    def sides_with_verts(self, place: str) -> str:
        assert self.before is not None
        skin = self.before.skin
        counts = {side: len(bendcheck.verts_at(skin, place, side)) for side in ways(skin, place)}
        filled = [f"{place}:{side} ({count})" for side, count in counts.items() if count]
        return f"Sides with vertices: {', '.join(filled)}."

    def picked(self) -> list[int]:
        if not self.selected:
            raise BridgeError(
                f"No vertices, edges or faces of '{self.subject.name}' are selected.",
                hint="Select them, or name the zone: --fix shoulder_l:under, --fix vtx:0:20,45.",
            )
        return self.selected

    def place_verts(self, place: str, side: str) -> np.ndarray:
        name = self.subject.name
        there = list(self.before.skin.places) if self.before else []
        if self.before is None or place not in there:
            raise BridgeError(
                f"'{name}' has no place '{place}'. Places: {', '.join(there) or 'none'}.",
                hint=f"`bmaya skin {name} --bend` tells which joints were not recognised; "
                "vtx:0:20,45 and near:JOINT:RADIUS need no place.",
            )
        if not side:
            return self.before.skin.places[place]
        sides = ways(self.before.skin, place)
        if side not in sides:
            whole = f"It has no sides, take it whole: --fix {place}."
            raise BridgeError(
                f"'{place}' has no side '{side}'.",
                hint=self.sides_with_verts(place) if sides else whole,
            )
        return bendcheck.verts_at(self.before.skin, place, side)

    def across(self, spec: str) -> np.ndarray:
        """The arm and the leg on the other side of the body from the place that is named: a zone
        inside one thigh does not widen over the crotch into the other."""
        found = np.zeros(len(self.subject.weights), bool)
        places = self.before.skin.places if self.before else {}
        twins = {place: skinweights.other_side(place) for place in places}
        named = {part.partition(":")[0].strip() for part in spec.split("+")}
        sides = {place[-1] for place in named & places.keys() if twins[place] != place}
        if len(sides) == 1:
            for place, twin in twins.items():
                if twin != place and twin[-1] in sides:
                    found[places[place]] = True
        return found

    def both_sides(self, spec: str) -> str:
        parts = [part.strip() for part in spec.split("+")]
        twins = [
            skinweights.other_side(place) + colon + side
            for place, colon, side in (part.partition(":") for part in parts)
            if place in bendcheck.PLACES
        ]
        return "+".join(dict.fromkeys([*parts, *twins]))

    def bones_of(self, text: str, zone: np.ndarray, sided: bool) -> list[int]:
        subject = self.subject
        names = split_names(text)
        if not names:
            raise BridgeError(
                "Say which joints may pull the zone.",
                hint="--bones JOINT,JOINT. The skin round it is held by "
                f"{self.round(zone, sided)}.",
            )
        index_of = {cmds.ls(joint, long=True)[0]: i for i, joint in enumerate(subject.joints)}
        found = []
        for name in names:
            own = [index_of[path] for path in cmds.ls(name, long=True) or [] if path in index_of]
            if len(own) != 1:
                many = f"names {len(own)} joints" if own else "is not a joint"
                raise BridgeError(
                    f"'{name}' {many} of the skin '{subject.cluster}'.",
                    hint=f"The skin round the zone is held by {self.round(zone, sided)}; "
                    f"`bmaya skin {subject.name}` lists all of its joints.",
                )
            found.append(own[0])
        return list(dict.fromkeys(found))

    def round(self, zone: np.ndarray, sided: bool) -> str:
        """Who holds the skin next to the zone, for the caller to pick from. In a zone that is
        `sided` the joints of the other arm or leg are told apart."""
        beside = ring(self.subject, zone)
        if not beside.any():
            return "nobody: the zone is a whole piece of the mesh"
        rows = self.subject.weights[beside]
        holds = rows.max(axis=0) >= HOLDS
        order = [i for i in np.argsort(-rows.mean(axis=0)).tolist() if holds[i]]
        strangers = self.nearer_twins(order, zone) if sided else []
        own = [i for i in order if i not in strangers]
        told = f"{self.names(own[:BONES_SHOWN])}, the one that holds most first"
        if strangers:
            told += f" (and by {self.names(strangers)} of the other side: leave them out)"
        return told

    def names(self, bones: list[int]) -> str:
        return ", ".join(self.subject.joints[bone] for bone in bones)

    def nearer_twins(self, bones: list[int], zone: np.ndarray) -> list[int]:
        """Those whose twin on the other side is nearer to the zone than they are."""
        subject = self.subject
        paired = [(bone, twin) for bone in bones if (twin := subject.twin(bone)) is not None]
        if not paired:
            return []
        own, twins = (list(side) for side in zip(*paired, strict=True))
        here, there = (subject.gaps(zone, side).mean(axis=0) for side in (own, twins))
        return np.array(own)[there < here].tolist()

    def with_twin(self, asked: Asked, mirror_text: str) -> list[Asked]:
        """The fix, and with --mirror its image on the other side. Two that meet in the middle
        are solved as one, so that neither side comes first."""
        from bmaya_bridge.skinning import zone as zones

        mirror = parse_mirror(mirror_text, MIRROR_USE)
        if mirror is None:
            return [asked]
        subject = self.subject
        at = mirror.at * cm_per_unit()
        zone, pinned = (
            zones.across(subject.mesh, part, mirror.axis, at) for part in (asked.zone, asked.pinned)
        )
        zone &= ~(pinned | asked.pinned)
        if not zone.any():
            raise BridgeError(
                f"Nothing of '{subject.name}' stands across the plane "
                f"{AXES[mirror.axis]} = {rnd(mirror.at)} from the zone.",
                hint=MIRROR_USE,
            )
        nowhere = np.zeros(len(zone), bool)
        twin = Asked(zone, pinned, [self.twin_of(bone) for bone in asked.bones], nowhere)
        if not zones.touching(asked.zone, zone, subject.a, subject.b):
            return [asked, twin]
        pins = asked.pinned | pinned
        bones = list(dict.fromkeys([*asked.bones, *twin.bones]))
        return [Asked((asked.zone | zone) & ~pins, pins, bones, nowhere)]

    def twin_of(self, bone: int) -> int:
        joints = self.subject.joints
        other = skinweights.other_side(joints[bone])
        if other not in joints:
            raise BridgeError(
                f"'{joints[bone]}' has no twin '{other}' in the skin '{self.subject.cluster}'.",
                hint="Fix the other side in a call of its own, with its own --bones.",
            )
        return joints.index(other)


def ways(skin: bendcheck.Skin, place: str) -> list[str]:
    return list(bendcheck.ways_from(skin, place))


def ring(subject: Subject, zone: np.ndarray) -> np.ndarray:
    """The vertices next to the zone."""
    a, b = subject.a, subject.b
    beside = np.zeros(len(zone), bool)
    beside[a[zone[b]]] = True
    beside[b[zone[a]]] = True
    return beside & ~zone
