"""Colors for the parts of a `views` sheet: skin weights, influences and materials."""

from __future__ import annotations

from typing import Any

import maya.api.OpenMaya as om
from maya import cmds

from bmaya_bridge import skinweights, softrender
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _sampling, _skin
from bmaya_bridge.handlers._common import hex_color

LEGEND_LIMIT = 12
NO_MATERIAL = "no material"


def skin_rows(shape: str) -> list[skinweights.Row] | None:
    clusters = _skin.clusters_of(shape)
    if not clusters:
        return None
    return _skin.read_skin(clusters[0], shape).rows


def joint_named(joint: str, counts: dict[str, int]) -> str:
    if joint in counts:
        return joint
    matches = [name for name in counts if name.rsplit("|", 1)[-1].rsplit(":", 1)[-1] == joint]
    if len(matches) == 1:
        return matches[0]
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    raise BridgeError(
        f"'{joint}' is not an influence of these meshes." if joint else "Which joint?",
        hint="--style weights shows one joint's weights: --joint "
        + (ranked[0] if ranked else "NAME")
        + ". The influences, most vertices first: "
        + ", ".join(ranked[:LEGEND_LIMIT])
        + (f" and {len(ranked) - LEGEND_LIMIT} more" if len(ranked) > LEGEND_LIMIT else "")
        + ".",
    )


def colored_parts(
    meshes: list[str], parts: list[softrender.Part], style: str, joint: str
) -> tuple[list[softrender.Part], list[dict[str, Any]], dict[str, Any]]:
    """Parts painted with skin weights, the legend for them and what the result reports."""
    rows_by_mesh = [skin_rows(shape) for shape in meshes]
    if all(rows is None for rows in rows_by_mesh):
        raise BridgeError(
            "None of these meshes is skinned.",
            hint="`bmaya skin` lists the skinned meshes; --style parts draws any mesh.",
        )
    counts: dict[str, int] = {}
    for rows in rows_by_mesh:
        for row in rows or []:
            for name in row:
                counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    unskinned = any(rows is None for rows in rows_by_mesh)
    painted = []
    report: dict[str, Any] = {}
    if style == "weights":
        joint = joint_named(joint, counts)
        for index, rows in enumerate(rows_by_mesh):
            if rows is None:
                colors = [skinweights.NO_SKIN] * len(parts[index].points)
            else:
                colors = [skinweights.heat(row.get(joint, 0.0)) for row in rows]
            painted.append(parts[index]._replace(colors=colors))
        legend = [
            {"name": f"{joint} {share:g}", "color": hex_color(skinweights.heat(share))}
            for share in (1.0, 0.75, 0.5, 0.25, 0.0)
        ]
        report["joint"] = joint
    else:
        palette = {name: softrender.part_color(index) for index, name in enumerate(ranked)}
        for index, rows in enumerate(rows_by_mesh):
            if rows is None:
                colors = [skinweights.NO_SKIN] * len(parts[index].points)
            else:
                colors = [skinweights.mixed_color(row, palette) for row in rows]
            painted.append(parts[index]._replace(colors=colors))
        legend = [
            {"name": name, "color": hex_color(palette[name])} for name in ranked[:LEGEND_LIMIT]
        ]
        report["influences"] = {
            "items": legend,
            "shown": len(legend),
            "total": len(ranked),
        }
        if len(ranked) > len(softrender.PALETTE):
            report["note"] = (
                f"{len(ranked)} influences share {len(softrender.PALETTE)} colors; "
                "name fewer meshes or use --style weights --joint J for one joint"
            )
    if unskinned:
        legend = legend + [{"name": "no skin", "color": hex_color(skinweights.NO_SKIN)}]
    return painted, legend, report


def material_triangles(shape: str) -> dict[str, list[int]]:
    """Each material of a mesh with the point indices of the triangles that wear it."""
    mesh = om.MFnMesh(_sampling.dag_path(shape))
    engines, polygon_engine = mesh.getConnectedShaders(0)
    names = []
    for engine in engines:
        shaders = cmds.listConnections(
            om.MFnDependencyNode(engine).name() + ".surfaceShader", source=True, destination=False
        )
        names.append(shaders[0] if shaders else NO_MATERIAL)
    counts, points = mesh.getTriangles()
    split: dict[str, list[int]] = {}
    start = 0
    for polygon, count in enumerate(counts):
        index = polygon_engine[polygon]
        name = names[index] if index >= 0 else NO_MATERIAL
        split.setdefault(name, []).extend(points[start * 3 : (start + count) * 3])
        start += count
    return split


def paint_materials(
    shapes: list[str], row_parts: list[list[softrender.Part]]
) -> tuple[list[list[softrender.Part]], list[dict[str, Any]], int]:
    """Each mesh cut into one part per material, colored by material, and the legend for them."""
    splits = [material_triangles(shape) for shape in shapes]
    counts: dict[str, int] = {}
    for split in splits:
        for name in split:
            counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    colors = {name: softrender.part_color(index) for index, name in enumerate(ranked)}
    painted = [
        [
            row[index]._replace(triangles=triangles, color=colors[name])
            for index, split in enumerate(splits)
            for name, triangles in split.items()
        ]
        for row in row_parts
    ]
    legend = [
        {"name": name, "color": hex_color(colors[name]), "meshes": counts[name]}
        for name in ranked[:LEGEND_LIMIT]
    ]
    return painted, legend, len(ranked)
