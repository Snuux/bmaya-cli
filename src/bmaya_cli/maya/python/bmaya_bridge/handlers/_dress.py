"""`bmaya skin SHIRT --copy-from BODY`: the weights of clothes, or of a remeshed copy, from the
skin under them. The math is in `bmaya_bridge.skinning.worn`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np

from bmaya_bridge import skinweights, zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _scipy
from bmaya_bridge.handlers._common import cm_per_unit, dag_path, listing, rnd
from bmaya_bridge.handlers._skin import BUDGET, clusters_of, read_skin, skin_fn
from bmaya_bridge.skinweights import Row

if TYPE_CHECKING:
    from bmaya_bridge.skinning.worn import Dressed
    from bmaya_bridge.wrapping.mesh import Mesh

AUTO = "auto"
NO_HARD = "none"
ALL_HARD = "all"
HARD_USE = (
    "--hard none lets every piece bend, --hard all moves each piece of the mesh as one, "
    "--hard vtx:12,300 the pieces these vertices are in and no others."
)
HARD_SHOWN = 8
JOINTS_SHOWN = 3


class Copied(NamedTuple):
    rows: list[Row]
    dressed: Dressed


def copied_weights(
    shape: str,
    points: np.ndarray,
    mirrored: bool,
    source: tuple[str, str],
    body_points: np.ndarray,
    hard: str,
    most: int | None,
) -> Copied:
    """`points` are those of the mesh, in the world or mirrored in it, where the skin of the
    `source` (shape, cluster) stands at its bind pose with `body_points`."""
    _scipy.load(("skinning.worn",), "bmaya skin --copy-from")
    from bmaya_bridge.skinning import worn

    source_shape, cluster = source
    skin = read_skin(cluster, source_shape)
    column = {name: index for index, name in enumerate(skin.names)}
    weights = np.zeros((len(skin.rows), len(column)))
    for vertex, row in enumerate(skin.rows):
        for name, weight in row.items():
            weights[vertex, column[name]] = weight
    most = most or max([BUDGET, *map(len, skin.rows)])

    body = mesh_of(source_shape, body_points, False)
    cloth = mesh_of(shape, points, mirrored)
    dressed = worn.dress(body, weights, cloth, most, hard_pieces(hard, cloth))
    rows: list[Row] = [{} for _ in points]
    kept = dressed.weights > skinweights.NO_WEIGHT
    for vertex, joint in zip(*np.nonzero(kept), strict=True):
        rows[vertex][skin.names[joint]] = float(dressed.weights[vertex, joint])
    return Copied(rows, dressed)


def mesh_of(shape: str, points: np.ndarray, mirrored: bool) -> Mesh:
    from bmaya_bridge.wrapping.mesh import Mesh, triangulate_polygons

    node = dag_path(shape).node()
    clusters = clusters_of(shape)
    if clusters:
        fn = skin_fn(clusters[0])
        node = fn.inputShapeAtIndex(fn.indexForOutputShape(node))
    counts, corners = om.MFnMesh(node).getVertices()
    triangles = triangulate_polygons(list(counts), list(corners))
    return Mesh.of(points, triangles[:, ::-1] if mirrored else triangles)


def hard_pieces(text: str, cloth: Mesh) -> list[np.ndarray] | None:
    """The vertices of every piece named; None leaves it to the size of the pieces."""
    from bmaya_bridge.skinning.worn import shells_of

    if text in ("", AUTO):
        return None
    if text == NO_HARD:
        return []
    shells = shells_of(cloth)
    if text == ALL_HARD:
        return shells
    if not text.startswith(zonespec.IDS):
        raise BridgeError(f"Bad --hard '{text}'.", hint=HARD_USE)
    try:
        asked = zonespec.parse_ids(text[len(zonespec.IDS) :])
    except ValueError as exc:
        raise BridgeError(f"Bad --hard '{text}': {exc}.", hint=HARD_USE) from None
    count = len(cloth.points)
    if asked[-1] >= count:
        raise BridgeError(
            f"--hard names vertex {asked[-1]}, and the mesh has {count}, numbered from 0.",
            hint=HARD_USE,
        )
    return [verts for verts in shells if np.isin(asked, verts).any()]


def told(dressed: Dressed, points: np.ndarray, rows: list[Row]) -> dict[str, Any]:
    """What the reply says; `rows` are the weights as the mesh gets them."""
    stiff = sum(map(len, dressed.hard))
    lining = int(dressed.lining.sum())
    skin = int(dressed.taken.sum())
    counts = {
        "from_skin": skin,
        "along_cloth": len(points) - skin - lining - stiff,
        "lining": lining,
        "hard": stiff,
    }
    out: dict[str, Any] = {"verts": {key: count for key, count in counts.items() if count}}
    if dressed.hard:
        pieces = sorted(dressed.hard, key=lambda verts: -len(verts))
        found = [hard_row(verts, points, rows[verts[0]]) for verts in pieces]
        out["hard"] = listing(found, HARD_SHOWN)
        out["note"] = f"`hard` pieces move as one, each on one set of weights. {HARD_USE}"
    return out


def hard_row(verts: np.ndarray, points: np.ndarray, row: Row) -> dict[str, Any]:
    per_unit = cm_per_unit()
    first = sorted(row.items(), key=lambda item: -item[1])[:JOINTS_SHOWN]
    return {
        "vertex": int(verts[0]),
        "verts": len(verts),
        "at": [rnd(value / per_unit) for value in points[verts].mean(axis=0).tolist()],
        "size": rnd(float(np.ptp(points[verts], axis=0).max()) / per_unit),
        "joints": {name: rnd(weight, 2) for name, weight in first},
    }


def not_over(name: str, mirrored: bool) -> BridgeError:
    return BridgeError(
        f"'{name}'{' mirrored' if mirrored else ''} does not overlap the source mesh, so no "
        "vertex has weights to take.",
        hint="The weights come from the skin under the mesh in world space: put the meshes on "
        "top of each other first. With --mirror check the axis and the plane.",
    )


def overlaps(points: np.ndarray, body: np.ndarray, reach: float) -> bool:
    """Whether the boxes round the two meshes meet, the second one grown by a share."""
    room = reach * float(np.ptp(body, axis=0).max())
    low, high = body.min(axis=0) - room, body.max(axis=0) + room
    return bool((points.max(axis=0) >= low).all() and (points.min(axis=0) <= high).all())
