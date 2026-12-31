"""What `bindcheck` finds, asked of a mesh and a skeleton in the scene and put into words: for
`bmaya skin MESH --check`, and for the bind, which prints the worst of it by itself."""

from __future__ import annotations

import os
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
from bmaya_bridge.handlers._images import compose_sheet, load_opaque, new_image_path
from bmaya_bridge.handlers._sampling import up_index
from bmaya_bridge.handlers.mesh import read_faces, transform_of
from bmaya_bridge.handlers.views import Label, get_model_views

NAMES_SHOWN = 5
EDGES_SHOWN = 12
SAID = {
    "outside": "outside the body",
    "wrong finger": "inside the finger next to their own",
    "aside": "too far from the middle of the limb",
    "loops": f"fewer than {LOOPS_NEEDED} edge loops across the bend",
    "one place": "in the place of another joint, so the two share its flesh",
    "sides": "not like the other side of the body",
}
CLOSE_UP = 0.12
"""A close-up shows what lies this near the worst place, as a share of the body."""
PLACES_SHOWN = 3
MARGIN = 0.04
LABEL_GAP = 0.03
"""Joints closer than this to a named one get no name: the words would cover each other."""
BONE: softrender.Color = (70, 70, 70)
WRONG: softrender.Color = (205, 35, 35)
RIGHT: softrender.Color = (20, 130, 60)

Spot = tuple[float, float, float]


class Wrong(NamedTuple):
    """A trouble at a joint: where that stands and, when it has to move, where it goes."""

    found: Finding
    here: np.ndarray
    goal: np.ndarray | None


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
    rest: dict[str, om.MMatrix],
    idle: set[str],
    points: np.ndarray,
    given: str = "",
) -> Look:
    """`joints` come parents first, `rest` holds their world matrices from when the skin was
    made, `idle` those that hold no flesh; `points` are in centimeters."""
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
    """The worst places seen through the skin, a line of views for each: the bones, a red dot where
    a joint stands and a green one where it has to go. `pictured` names the joints."""
    at = seen.bench.at
    marks = [
        softrender.Mark([spot(at[joint.parent]), spot(at[index])], BONE)
        for index, joint in enumerate(seen.body.joints)
        if joint.parent >= 0
    ]
    placed = [Wrong(one, *ends) for one in seen.found if (ends := ends_of(seen, one)) is not None]
    if not placed:
        marks.append(softrender.Mark([spot(one) for one in at], BONE, dots=True))
        return views_of(seen, marks, [], None, "", max_size)

    size = seen.bench.size
    near = near_places(placed, CLOSE_UP * size)[:PLACES_SHOWN]
    for one in placed:
        if one.goal is not None:
            marks.append(softrender.Mark([spot(one.here), spot(one.goal)], RIGHT))
            marks.append(softrender.Mark([spot(one.goal)], RIGHT, dots=True))
        marks.append(softrender.Mark([spot(one.here)], WRONG, dots=True))
    drawn = []
    for group in near:
        ends = [end for one in group for end in (one.here, one.goal) if end is not None]
        low = np.min(ends, axis=0) - MARGIN * size
        high = np.max(ends, axis=0) + MARGIN * size
        views = "" if len(near) == 1 else ",".join(telling_views(group))
        labels = named(seen, group, LABEL_GAP * size)
        drawn.append(views_of(seen, marks, labels, (list(low), list(high)), views, max_size))
    pictured = [seen.bench.name(one.found.joint) for group in near for one in group]
    return {**(stacked(drawn) if len(drawn) > 1 else drawn[0]), "pictured": pictured}


def near_places(placed: list[Wrong], reach: float) -> list[list[Wrong]]:
    """What fits one close-up goes together, round the worst that is in none yet."""
    groups: list[list[Wrong]] = []
    for one in placed:
        own = [group for group in groups if np.linalg.norm(one.here - group[0].here) < reach]
        if own:
            own[0].append(one)
        else:
            groups.append([one])
    return groups


def telling_views(group: list[Wrong]) -> list[str]:
    """Two sides that show how far the worst joint of a place is off, and the one at a slant."""
    one = group[0]
    step = np.abs(one.goal - one.here) if one.goal is not None else np.zeros(3)
    up = up_index()
    # Each of these looks along one axis of the world and does not see a step along it.
    along = {"front": 2 if up == 1 else 1, "right": 0, "top": up}
    sides = sorted(along, key=lambda view: float(step[along[view]]))[:2]
    return [*(view for view in along if view in sides), "persp"]


def named(seen: Look, group: list[Wrong], apart: float) -> list[Label]:
    labels: list[Label] = []
    for one in group:
        if all(np.linalg.norm(one.here - np.array(place)) > apart for place, *_ in labels):
            name = seen.bench.name(one.found.joint)
            labels.append((spot(one.here), name.rpartition("|")[2], WRONG))
    return labels


def stacked(drawn: list[dict[str, Any]]) -> dict[str, Any]:
    """The sheets of several places under each other, the legend once."""
    images = [load_opaque(sheet["path"]) for sheet in drawn]
    width = images[0].width()
    high = width // len(drawn[0]["views"])
    images = [*(image.copy(0, 0, width, high) for image in images[:-1]), images[-1]]
    path = new_image_path("joints")
    heights = [image.height() for image in images]
    size = compose_sheet([("", one) for one in images], 1, (width, high), path, heights=heights)
    for sheet in drawn:
        os.remove(sheet["path"])
    views = [sheet["views"] for sheet in drawn]
    return {"path": path, "width": size[0], "height": size[1], "views": views}


def ends_of(seen: Look, one: Finding) -> tuple[np.ndarray, np.ndarray | None] | None:
    """Where the trouble is and where the joint should go."""
    if one.joint < 0:
        return None
    return seen.bench.at[one.joint], one.data.get("to")


def spot(place: np.ndarray) -> Spot:
    return (float(place[0]), float(place[1]), float(place[2]))


def views_of(
    seen: Look,
    marks: list[softrender.Mark],
    labels: list[Label],
    box: tuple[list[float], list[float]] | None,
    views: str,
    max_size: int,
) -> dict[str, Any]:
    mesh = cmds.ls(seen.shape, long=True)[0]
    params = {"names": mesh, "style": "xray", "views": views, "max_size": max_size}
    drawn = get_model_views(params, marks, labels, box)
    return {key: drawn[key] for key in ("path", "width", "height", "views")}


def in_units(place: np.ndarray) -> Spot:
    return scaled(spot(place), unit_per_cm())
