"""What `bindcheck` finds, asked of a mesh and a skeleton in the scene and put into words: for
`bmaya skin MESH --check`, and for the bind, which prints the worst of it by itself."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bodyroles, softrender
from bmaya_bridge.bindcheck import LOOPS_NEEDED, Bench, Finding
from bmaya_bridge.handlers import _bend
from bmaya_bridge.handlers._common import (
    dag_path,
    display_name,
    few,
    rnd,
    rnd_list,
    scaled,
    unit_per_cm,
)
from bmaya_bridge.handlers._standins import rest_matrices
from bmaya_bridge.handlers.mesh import read_faces, transform_of
from bmaya_bridge.handlers.views import get_model_views

NAMES_SHOWN = 5
EDGES_SHOWN = 12
MISPLACED = ("outside", "wrong finger", "aside")
SAID = {
    "outside": "outside the body",
    "wrong finger": "inside the finger next to their own",
    "aside": "too far from the middle of the limb",
    "loops": f"fewer than {LOOPS_NEEDED} edge loops across the bend",
    "one place": "in the place of another joint, so the two share its flesh",
    "sides": "not like the other side of the body",
}
CLOSE_UP = 0.12
"""The picture shows what lies this near the worst place, as a share of the body."""
MARGIN = 0.04
LABEL_GAP = 0.03
"""Joints closer than this to a named one get no name: the words would cover each other."""
BONE: softrender.Color = (70, 70, 70)
WRONG: softrender.Color = (205, 35, 35)
RIGHT: softrender.Color = (20, 130, 60)

Spot = tuple[float, float, float]


class Look(NamedTuple):
    shape: str
    name: str
    bench: Bench
    found: list[Finding]

    @property
    def body(self) -> bodyroles.Body:
        return self.bench.body


def look(
    shape: str,
    joints: list[str],
    own: dict[str, om.MMatrix],
    idle: set[str],
    points: np.ndarray,
    given: str = "",
) -> Look:
    """`joints` come parents first, `own` holds the world matrices of those the skin knows, from
    when it was made, `idle` those that hold no flesh; `points` are in centimeters."""
    rest = rest_matrices(joints, own, {})
    number = {joint: index for index, joint in enumerate(joints)}
    skeleton = set(joints)
    rig = _bend.Rig(
        joints,
        [number.get(joint.rpartition("|")[0], -1) for joint in joints],
        [rest[joint] for joint in joints],
        [joint not in idle for joint in joints],
        {joint for joint in joints if _bend.rides(joint, skeleton)},
    )
    faces = read_faces(om.MFnMesh(dag_path(shape)))
    bench = Bench(_bend.find_body(rig, given), points, faces)
    return Look(shape, display_name(transform_of(shape)), bench, bench.findings())


def sentences(seen: Look) -> list[str]:
    """One for each kind of trouble, the worst first."""
    kinds: dict[str, list[Finding]] = {}
    for one in seen.found:
        kinds.setdefault(one.issue, []).append(one)
    return [
        normals_said(found[0].data)
        if issue == "normals"
        else f"{few([seen.bench.name(one.joint) for one in found], NAMES_SHOWN)}: {SAID[issue]}"
        for issue, found in kinds.items()
    ]


def normals_said(data: dict[str, Any]) -> str:
    told = []
    if "faces" in data:
        told.append(f"{data['faces']} faces are wound against their neighbours")
    if "shells" in data:
        told.append(f"{data['shells']} closed parts of the mesh have their normals inward")
    return "; ".join(told)


def rows(seen: Look) -> list[dict[str, Any]]:
    edges = edge_numbers(seen.shape, [one.ring for one in seen.found if one.ring is not None])
    return [row(seen, one, edges) for one in seen.found]


def row(seen: Look, one: Finding, edges: dict[tuple[int, int], int]) -> dict[str, Any]:
    out: dict[str, Any] = {"issue": one.issue}
    if one.joint >= 0:
        out["joint"] = seen.bench.name(one.joint)
    for key, value in one.data.items():
        if isinstance(value, np.ndarray):
            out[key] = rnd_list(value * unit_per_cm(), 3)
        elif isinstance(value, float):
            out[key] = rnd(value * unit_per_cm(), 3)
        elif isinstance(value, list):
            out[key] = rnd_list((item * unit_per_cm() for item in value), 3)
        else:
            out[key] = value
    if one.ring is not None:
        cut = sorted({edges[pair] for pair in pairs_of(one.ring) if pair in edges})
        out["edges"] = cut[:EDGES_SHOWN]
        if len(cut) > EDGES_SHOWN:
            out["edges_total"] = len(cut)
    return out


def pairs_of(ring: np.ndarray) -> Iterable[tuple[int, int]]:
    return ((min(one, other), max(one, other)) for one, other in ring.tolist())


def edge_numbers(shape: str, rings: list[np.ndarray]) -> dict[tuple[int, int], int]:
    """The edges of the mesh among these pairs; a pair across a face is none."""
    wanted = {pair for ring in rings for pair in pairs_of(ring)}
    if not wanted:
        return {}
    mesh = om.MFnMesh(dag_path(shape))
    ends = (tuple(sorted(mesh.getEdgeVertices(edge))) for edge in range(mesh.numEdges))
    return {pair: edge for edge, pair in enumerate(ends) if pair in wanted}


def draw(seen: Look, max_size: int) -> dict[str, Any]:
    """The worst place seen through the skin: the bones, a red dot where a joint stands and a
    green one where it has to go."""
    at = seen.bench.at
    marks = [
        softrender.Mark([spot(at[joint.parent]), spot(at[index])], BONE)
        for index, joint in enumerate(seen.body.joints)
        if joint.parent >= 0
    ]
    placed = [(one, *ends) for one in seen.found if (ends := ends_of(seen, one)) is not None]
    if not placed:
        marks.append(softrender.Mark([spot(one) for one in at], BONE, dots=True))
        return sheet(seen, marks, [], None, max_size)

    worst, size = placed[0][1], seen.bench.size
    near = [one for one in placed if np.linalg.norm(one[1] - worst) < CLOSE_UP * size]
    labels = []
    for one, here, there in near:
        name = seen.bench.name(one.joint)
        if there is not None:
            marks.append(softrender.Mark([spot(here), spot(there)], RIGHT))
            marks.append(softrender.Mark([spot(there)], RIGHT, dots=True))
        marks.append(softrender.Mark([spot(here)], WRONG, dots=True))
        if all(np.linalg.norm(here - place) > LABEL_GAP * size for place, *_ in labels):
            labels.append((spot(here), name.rpartition("|")[2], WRONG))
    shown = np.array([place for _, *ends in near for place in ends if place is not None])
    low, high = shown.min(axis=0) - MARGIN * size, shown.max(axis=0) + MARGIN * size
    return sheet(seen, marks, labels, (list(low), list(high)), max_size)


def ends_of(seen: Look, one: Finding) -> tuple[np.ndarray, np.ndarray | None] | None:
    """Where the trouble is and where the joint should go."""
    if one.joint < 0:
        return None
    return seen.bench.at[one.joint], one.data.get("to")


def spot(place: np.ndarray) -> Spot:
    return (float(place[0]), float(place[1]), float(place[2]))


def sheet(
    seen: Look,
    marks: list[softrender.Mark],
    labels: list[tuple[Spot, str, softrender.Color]],
    box: tuple[list[float], list[float]] | None,
    max_size: int,
) -> dict[str, Any]:
    drawn = get_model_views(
        {"names": cmds.ls(seen.shape, long=True)[0], "style": "xray", "max_size": max_size},
        marks,
        labels,
        box,
    )
    return {key: drawn[key] for key in ("path", "width", "height", "views")}


def in_units(place: np.ndarray) -> Spot:
    return scaled(spot(place), unit_per_cm())
