"""Numbers that say whether a wrap can be trusted and where to look if not.

Distances are in percent of the base's bounding-box diagonal, so the same
thresholds hold at any scene scale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components

from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, adjacency, face_normals, sample_surface
from bmaya_bridge.wrapping.solver import Marks
from bmaya_bridge.wrapping.surface import Surface

LIMITS = {
    "distance_p95": 1.0,
    "distance_max": 3.0,
    "stretch_max": 5.0,
    "mark_max": 0.5,
    "uncovered": 2.0,
}
"""A metric above its limit is reported as a problem; so is any flipped face."""

GAP = 1.0
"""A spot of the target farther than this from the wrapped base is uncovered (percent)."""

COVER_SAMPLES = 20000

ON_TARGET = 0.3
"""A face lies on the target when its middle is this close, as a share of its own edges."""
FACING_CANDIDATES = 64


@dataclass
class Quality:
    metrics: dict[str, float]
    problems: list[dict[str, Any]] = field(default_factory=list)
    distances: NDArray[np.float64] = field(default_factory=lambda: np.zeros(0))
    """Per base vertex, distance to the target in percent of the base diagonal."""

    @property
    def ok(self) -> bool:
        return not self.problems


def measure(
    base: Mesh,
    result: Points,
    surface: Surface,
    marks: Marks | None = None,
    pulled: NDArray[np.bool_] | None = None,
    spots: int = 5,
) -> Quality:
    """Measure a wrap and list the spots that break a limit, biggest first."""
    unit = base.diagonal / 100.0
    wrapped = base.moved(result)
    checked = np.ones(len(result), dtype=bool) if pulled is None else pulled

    distance = surface.closest(result).distances / unit
    far = checked & (distance > LIMITS["distance_max"])

    flipped = _flipped(base, wrapped, surface, checked)
    flipped_vertices = np.zeros(len(result), dtype=bool)
    flipped_vertices[base.triangles[flipped].ravel()] = True

    stretch = _edge_stretch(base, result)
    typical = float(np.median(stretch.ratio))
    stretched_edges = stretch.ratio > LIMITS["stretch_max"] * typical
    stretched = np.zeros(len(result), dtype=bool)
    stretched[stretch.pairs[stretched_edges].ravel()] = True

    metrics: dict[str, float] = {
        "distance_mean": round(float(distance[checked].mean()), 4),
        "distance_p95": round(float(np.quantile(distance[checked], 0.95)), 4),
        "distance_max": round(float(distance[checked].max()), 4),
        "flipped": int(flipped.sum()),
        "stretch_max": round(float(stretch.ratio.max() / typical), 3),
        "stretch_p99": round(float(np.quantile(stretch.ratio, 0.99) / typical), 3),
    }
    problems: list[dict[str, Any]] = []
    if marks is not None and len(marks):
        residual = np.linalg.norm(marks.on(result) - marks.targets, axis=1) / unit
        metrics["mark_max"] = round(float(residual.max()), 4)
        for i in np.flatnonzero(residual > LIMITS["mark_max"]):
            problems.append({"kind": "mark", "mark": int(i), "off": round(float(residual[i]), 3)})

    # Every base vertex can lie on the target while the base slides around a bulge and leaves
    # it bare, so also measure from the target to the base.
    samples, _, _ = sample_surface(surface.mesh, COVER_SAMPLES)
    back = Surface(wrapped)
    reached = back.closest(samples)
    counted = checked[base.triangles[reached.triangles]].all(axis=1) & ~back.on_open_border(reached)
    bare = counted & (reached.distances / unit > GAP)
    metrics["uncovered"] = round(100.0 * float(bare.sum()) / max(int(counted.sum()), 1), 2)
    uncovered = np.zeros(len(result), dtype=bool)
    uncovered[base.triangles[reached.triangles[bare]].ravel()] = True
    if metrics["uncovered"] <= LIMITS["uncovered"]:
        uncovered[:] = False

    if metrics["distance_p95"] > LIMITS["distance_p95"]:
        problems.append({"kind": "loose", "distance_p95": metrics["distance_p95"]})
    for kind, mask in (
        ("far", far),
        ("uncovered", uncovered),
        ("flipped", flipped_vertices),
        ("stretched", stretched),
    ):
        problems.extend(_spots(kind, mask, wrapped, distance, spots))
    return Quality(metrics, problems, distance)


def _flipped(
    base: Mesh, wrapped: Mesh, surface: Surface, pulled: NDArray[np.bool_]
) -> NDArray[np.bool_]:
    """The faces that are inside out.

    A face lying on the target faces the way the target does there: the side of a big bulge
    rightly looks elsewhere than the flat skin it grew from. Every other face is compared with
    its own direction on the base.
    """
    after = face_normals(wrapped)
    out = np.asarray(np.einsum("ij,ij->i", face_normals(base), after) < 0)

    corners = wrapped.points[wrapped.triangles]
    middles = corners.mean(axis=1)
    size = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2).mean(axis=1)
    near = ON_TARGET * size
    ask = np.flatnonzero(pulled[base.triangles].any(axis=1) & (size > 0))
    away = surface.closest(middles[ask]).distances
    ask, away = ask[away <= near[ask]], away[away <= near[ask]]
    same = surface.closest(middles[ask], FACING_CANDIDATES, facing=after[ask]).distances
    out[ask] = same > np.maximum(2 * away, near[ask])
    return out


@dataclass(frozen=True)
class _Stretch:
    pairs: Index
    ratio: NDArray[np.float64]


def _edge_stretch(base: Mesh, result: Points) -> _Stretch:
    graph = adjacency(base)
    upper = graph.tocoo()
    keep = upper.row < upper.col
    pairs = np.stack([upper.row[keep], upper.col[keep]], axis=1).astype(np.int64)
    before = np.linalg.norm(base.points[pairs[:, 0]] - base.points[pairs[:, 1]], axis=1)
    after = np.linalg.norm(result[pairs[:, 0]] - result[pairs[:, 1]], axis=1)
    real = before > 1e-6 * base.diagonal
    ratio = after[real] / before[real]
    return _Stretch(pairs[real], np.maximum(ratio, 1.0 / np.maximum(ratio, 1e-12)))


def _spots(
    kind: str, mask: NDArray[np.bool_], mesh: Mesh, distance: NDArray[np.float64], limit: int
) -> list[dict[str, Any]]:
    """Group flagged vertices into connected patches; report the biggest with a center and ids."""
    if not mask.any():
        return []
    ids = np.flatnonzero(mask)
    sub = adjacency(mesh)[ids][:, ids]
    count, label = connected_components(sub, directed=False)
    sizes = np.bincount(label, minlength=count)
    out = []
    for patch in np.argsort(-sizes)[:limit]:
        members = ids[label == patch]
        out.append(
            {
                "kind": kind,
                "vertices": len(members),
                "centre": [round(float(v), 4) for v in mesh.points[members].mean(axis=0)],
                "worst": int(members[np.argmax(distance[members])]),
                "sample": [int(v) for v in members[:8]],
            }
        )
    return out
