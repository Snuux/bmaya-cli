"""The rows of a `views` sheet: the state each one holds, and what is read of the meshes in it."""

from __future__ import annotations

from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import framespec, statespec, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _sampling, _state, _timeline, _zone, framing
from bmaya_bridge.handlers._common import scaled
from bmaya_bridge.projection import Vec

MAX_ROWS = 8
ROW_LABEL = 48

Box = tuple[Vec, Vec]


class Row(NamedTuple):
    label: str
    sets: list[tuple[str, object]]
    frame: float | None


def row_label(text: str) -> str:
    if len(text) <= ROW_LABEL:
        return text
    return text[: ROW_LABEL - 3] + "..."


def plan_rows(params: dict[str, Any]) -> list[Row]:
    """A row of tiles per `--row` state or per frame; one unnamed row without either."""
    texts = [str(text) for text in params.get("rows") or []]
    chosen = _timeline.resolve_frames(params)
    if texts and chosen:
        raise BridgeError(
            "--row and --frames (or --clip) both pick the rows.",
            hint="Use one of them; --with holds values on every row.",
        )
    if chosen:
        frames = framespec.thin(chosen.values, MAX_ROWS)
        return [Row(f"frame {framespec.label(at)}", [], at) for at in frames]
    if len(texts) > MAX_ROWS:
        raise BridgeError(
            f"{len(texts)} rows are more than the {MAX_ROWS} a sheet holds.",
            hint="Split them over two `bmaya views` calls.",
        )
    rows = [
        Row(row_label(text.strip() or "as is"), statespec.parse_row(text), None) for text in texts
    ]
    return rows or [Row("", [], None)]


def read_points(shape: str) -> list[Vec]:
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    return [(point.x, point.y, point.z) for point in mesh.getPoints(om.MSpace.kWorld)]


def read_corner_normals(shape: str) -> np.ndarray:
    """The world normal of every face corner: several per vertex at hard edges."""
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    normals = np.array([(each.x, each.y, each.z) for each in mesh.getNormals(om.MSpace.kWorld)])
    return normals[np.array(mesh.getNormalIds()[1], dtype=np.int64)]


def in_unit(box: Box, scale: float) -> Box:
    return (scaled(box[0], scale), scaled(box[1], scale))


def grown(box: Box | None, other: Box | None) -> Box | None:
    if box is None or other is None:
        return box or other
    return (
        (min(box[0][0], other[0][0]), min(box[0][1], other[0][1]), min(box[0][2], other[0][2])),
        (max(box[1][0], other[1][0]), max(box[1][1], other[1][1]), max(box[1][2], other[1][2])),
    )


def fit_targets(text: str, meshes: list[str]) -> tuple[list[list[int]], framing.FitTarget]:
    """Per mesh, the vertices a zone holds, and what is framed by its own box or place. A zone
    (`vtx:ids`, `near:node:r`, `joint=share`, `a+b`) frames its vertices; among plain names a joint
    frames the vertices it and the joints below it move by half or more, and a joint that moves
    none, like any other node, its box and everything under it. A set gives its members."""
    if not text:
        return [], framing.FitTarget([], [])
    if zonespec.is_zone(text):
        zones = zonespec.parse(text)
        picked = [_zone.vertices(shape, zones) for shape in meshes]
        if not any(picked):
            raise BridgeError(
                f"The zone '{text}' holds no vertex of these meshes.", hint=zonespec.ZONE_HINT
            )
        return picked, framing.FitTarget([], [])
    paths, components = framing.fit_names(text)
    joints = [each for each in paths if cmds.nodeType(each) == "joint"]
    zones = [zonespec.Zone("joint", node=each) for each in joints]
    picked = [_zone.vertices(shape, zones) for shape in meshes] if zones else []
    moving = joints if any(picked) else []
    return picked, framing.FitTarget([each for each in paths if each not in moving], components)


class Read(NamedTuple):
    """What the rows hold: per row the points of every mesh, the corner normals of every mesh, and
    the held values; `fit` is the box of what `--fit` names, in every row."""

    points: list[list[list[Vec]]]
    normals: list[list[np.ndarray]]
    states: list[dict[str, Any]]
    fit: Box | None


def read_rows(
    rows: list[Row], meshes: list[str], fit_text: str, per_unit: float, with_normals: bool
) -> Read:
    row_points: list[list[list[Vec]]] = []
    row_normals: list[list[np.ndarray]] = []
    row_states: list[dict[str, Any]] = []
    fit_box: Box | None = None
    picked, plain = fit_targets(fit_text, meshes)
    for row in rows:
        with _state.holding(row.sets, row.frame) as report:
            points = [read_points(shape) for shape in meshes]
            if with_normals:
                row_normals.append([read_corner_normals(shape) for shape in meshes])
            if plain.nodes or plain.components:
                now = [cmds.currentTime(query=True)]
                found = framing.bounds(plain.nodes, now, plain.components)
                found_box = (
                    (found[0][0], found[0][1], found[0][2]),
                    (found[1][0], found[1][1], found[1][2]),
                )
                fit_box = grown(fit_box, in_unit(found_box, 1.0 / per_unit))
        for index, vertices in enumerate(picked):
            for vertex in vertices:
                spot = points[index][vertex]
                fit_box = grown(fit_box, (spot, spot))
        row_points.append(points)
        row_states.append(report)
    return Read(row_points, row_normals, row_states, fit_box)
