"""Numbers that say whether a wrap can be trusted and where to look if not.

Distances are in percent of the base's bounding-box diagonal, so the same
thresholds hold at any scene scale. A net can lie on the target and still be crumpled, so its
polygons are compared with their rest shape too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.belongs import own_part
from bmaya_bridge.wrapping.borders import Borders, rims
from bmaya_bridge.wrapping.evenness import spread_of
from bmaya_bridge.wrapping.inside import inside_out
from bmaya_bridge.wrapping.layers import lone_side, spoiled_side, through
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    adjacency,
    face_areas,
    sample_surface,
)
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.partplace import cut_ends
from bmaya_bridge.wrapping.passage import Passage, kinks
from bmaya_bridge.wrapping.pleats import Pleats, pleats_at
from bmaya_bridge.wrapping.riding import EXTRAS, loose, twins
from bmaya_bridge.wrapping.surface import Surface

LIMITS = {
    "distance_p95": 1.0,
    "distance_max": 3.0,
    "shear_p99": 3.0,
    "jump_p95": 1.3,
    "mark_max": 0.5,
    "uncovered": 2.0,
}
"""A metric above its limit is reported as a problem; so is any flipped face. What the base does
not reach is `uncovered`, or `coarse` when nearly everywhere its vertices lie on the target and
only the polygons between them do not: relief finer than the net, which no point can mend. `parts`
says the base is made of separate parts and the target has no part for most of them. One polygon
in a hundred may be a strip three times as long as wide, in an armpit or behind an ear; neighbors
that differ in size by more than a third read as patches."""

CALM = 1.2
SKEWED = 3.0
UNEVEN = 2.0
"""A polygon starts to look wrong when it is `CALM` times longer one way than the other, or bigger
than a neighbor, and is plainly spoiled at the other two."""

GAP = 1.0
"""A spot of the target farther than this from the wrapped base is uncovered (percent)."""

ON_IT = 0.5
"""A vertex lies on the target when it is nearer than this share of `GAP`."""
MISSED = 0.2
"""With more than this of the bare spots left out by the vertices too, a part was missed: a mouth
that did not open has 0.26, a hair cap on a scan of fine locks 0.11."""
MANY_PARTS = 3
"""So many separate parts beside the biggest, making up more of the mesh than `riding.EXTRAS`, are
the model itself: without a part of the target for each of most of them the target does not fit."""

COVER_SAMPLES = 20000
OWN = 0.15
"""What a part of a model has to cover lies within this share of its diagonal of it, wrapped: the
strip `belongs` keeps past a cut end is 0.1."""


@dataclass
class Quality:
    metrics: dict[str, float]
    problems: list[dict[str, Any]] = field(default_factory=list)
    distances: NDArray[np.float64] = field(default_factory=lambda: np.zeros(0))
    """Per base vertex, distance to the target in percent of the base diagonal; 0 where the
    vertex was not asked to lie on it."""
    spoiled: NDArray[np.float64] = field(default_factory=lambda: np.zeros(0))
    """Per base vertex, how spoiled the worst polygon around it is, 0 to 1."""

    asked: float = 1.0
    """How many times longer one way than the other half of all faces became: what the target
    asks of every face, not damage."""

    pleats: Pleats | None = None
    """The folds of the target that are finer than the base, where it is `coarse`."""
    inner: NDArray[np.bool_] = field(default_factory=lambda: np.zeros(0, dtype=bool))
    """Per base vertex, whether it is on a side of cloth that the target has nothing for."""
    stretched: int = 0
    """How many vertices have faces that only the folds of the target stretched."""

    @property
    def ok(self) -> bool:
        return not self.problems


def _off_the_edge(wrapped: Surface, target: Surface) -> tuple[NDArray[np.int64], Points]:
    """The vertices of the open borders that have their own border on the target, and how far each
    is from it. A hem that stops short lies on the target all the same."""
    borders = Borders(rims(wrapped), target)
    borders.pair(wrapped.mesh.points)
    return borders.off(wrapped.mesh.points)


def _to_cover(wrapped: Surface, target: Surface) -> Mesh:
    """What of the target the wrapped base has to cover: all of it, but for a part of a model that
    ends in a cut where the target goes on (a hand on a whole figure) only its own part."""
    mesh = wrapped.mesh
    open_borders = rims(wrapped)
    cut = cut_ends(mesh, open_borders)
    borders = Borders([rim for rim, long in zip(open_borders, cut) if long], target)  # noqa: B905
    borders.pair(mesh.points)
    ends = borders.unpaired()
    if not len(ends):
        return target.mesh

    whole = target.mesh
    apart, _ = cKDTree(mesh.points).query(whole.points, distance_upper_bound=OWN * mesh.diagonal)
    near = np.isfinite(apart)[whole.triangles].any(axis=1)
    if not near.any():
        return whole
    beside = Surface(Mesh(whole.points, whole.triangles[near]))
    own = own_part(mesh, ends, beside, OWN * mesh.diagonal)
    return Mesh(whole.points, beside.mesh.triangles[own])


def measure(
    base: Net,
    result: Points,
    surface: Surface,
    marks: Marks | None = None,
    pulled: NDArray[np.bool_] | None = None,
    spots: int = 5,
    held: NDArray[np.float64] | None = None,
    passage: Passage | None = None,
    evened: tuple[Points, Surface] | None = None,
) -> Quality:
    """Measure a wrap and list the spots that break a limit, biggest first. `held` is how much
    every vertex stayed at the base, 1 fully, and `passage` the skin beside that part when the
    target stands off its border: a kink there is then no crease of the target. The inner side of
    cloth that the target has only the outer side of stands behind it, as thick as the cloth is:
    its distance is no fault. `evened` is the result and the target before the folds came back: flat
    cloth has to stretch across folds and its hem to turn in them, so the faces and the open edges
    are judged without."""
    mesh = base.mesh
    unit = mesh.diagonal / 100.0
    wrapped = mesh.moved(result)
    checked = np.ones(len(result), dtype=bool) if pulled is None else pulled

    pairs = through(base)
    inner = lone_side(base, result, surface, pairs)
    lying = checked & ~inner
    distance = surface.closest(result).distances / unit
    far = lying & (distance > LIMITS["distance_max"])

    flipped = inside_out(mesh, wrapped, surface, checked)
    flipped &= ~_inner_side(base, flipped, pairs)
    flipped_vertices = np.zeros(len(result), dtype=bool)
    flipped_vertices[mesh.triangles[flipped].ravel()] = True

    spread = spread_of(base.points, result, base.counts, base.indices)
    metrics: dict[str, float] = {
        "distance_mean": round(float(distance[lying].mean()), 4),
        "distance_p95": round(float(np.quantile(distance[lying], 0.95)), 4),
        "distance_max": round(float(distance[lying].max()), 4),
        "flipped": int(flipped.sum()),
        "growth_p99": round(float(np.quantile(spread.growth, 0.99)), 3),
    }
    judged = spread
    if evened is not None:
        judged = spread_of(base.points, evened[0], base.counts, base.indices)
    even = judged.numbers(checked)
    for name, value in spread.numbers(checked).items():
        metrics[f"{name[:-2]}_p{name[-2:]}"] = round(value, 3)
    problems: list[dict[str, Any]] = []
    if marks is not None and len(marks):
        residual = np.linalg.norm(marks.on(result) - marks.targets, axis=1) / unit
        metrics["mark_max"] = round(float(residual.max()), 4)
        for i in np.flatnonzero(residual > LIMITS["mark_max"]):
            vertex = int(marks.corners[i][marks.weights[i].argmax()])
            off = round(float(residual[i]), 3)
            problems.append({"kind": "mark", "mark": int(i), "vertex": vertex, "off": off})

    # Every base vertex can lie on the target while the base slides around a bulge and leaves
    # it bare, so also measure from the target to the base.
    back = Surface(wrapped)
    samples, _, _ = sample_surface(_to_cover(back, surface), COVER_SAMPLES)
    reached = back.closest(samples)
    short = np.zeros(len(result), dtype=bool)
    edge, from_edge = (
        _off_the_edge(back, surface)
        if evened is None
        else _off_the_edge(Surface(mesh.moved(evened[0])), evened[1])
    )
    short[edge] = lying[edge] & (from_edge / unit > GAP)
    counted = checked[mesh.triangles[reached.triangles]].all(axis=1) & ~back.on_open_border(reached)
    bare = counted & (reached.distances / unit > GAP)
    metrics["uncovered"] = round(100.0 * float(bare.sum()) / max(int(counted.sum()), 1), 2)
    # bare under a polygon whose corners all lie on the target, no deeper than the polygon is
    # wide: relief finer than the net
    corners = mesh.triangles[reached.triangles]
    at = result[corners]
    wide = np.linalg.norm(at - np.roll(at, -1, axis=1), axis=2).mean(axis=1)
    fine = bare & (distance[corners].max(axis=1) < ON_IT * GAP) & (reached.distances < wide)
    left_out = np.zeros(len(result), dtype=bool)
    if metrics["uncovered"] > LIMITS["uncovered"]:
        left_out[corners[bare].ravel()] = True
    missed = (bare & ~fine).sum() > MISSED * bare.sum()

    if metrics["distance_p95"] > LIMITS["distance_p95"]:
        problems.append({"kind": "loose", "distance_p95": metrics["distance_p95"]})
    shear, jump = _worst_around(base, judged.shear), _worst_around(base, judged.jump)
    skewed = checked & (shear > SKEWED) & (even["shear99"] > LIMITS["shear_p99"])
    uneven = checked & (jump > UNEVEN) & (even["jump95"] > LIMITS["jump_p95"])
    stretched = 0
    if evened is not None:
        stretched = int((checked & (_worst_around(base, spread.shear) > SKEWED)).sum())
    for kind, mask, badness in (
        ("coarse", left_out & ~missed, distance),
        ("far", far, distance),
        ("edge", short, distance),
        ("uncovered", left_out & missed, distance),
        ("flipped", flipped_vertices, distance),
        ("lining", spoiled_side(base, result, inner, pairs), distance),
        ("skewed", skewed, shear),
        ("uneven", uneven, jump),
    ):
        problems.extend(_spots(kind, mask, wrapped, badness, spots))
    if held is not None:
        problems += _at_the_border(base, result, held, passage, problems, spots)
    problems.extend(_unmatched_parts(mesh, surface.mesh))
    starts = np.cumsum(base.counts) - base.counts
    asked = float(np.median(spread.shear[np.logical_or.reduceat(checked[base.indices], starts)]))
    shear, jump = (_worst_around(base, values) for values in spread.seen(asked))
    spoiled = np.maximum(
        np.log(shear / CALM) / np.log(SKEWED / CALM), np.log(jump / CALM) / np.log(UNEVEN / CALM)
    )
    too_fine = left_out & ~missed
    pleats = pleats_at(base, result, surface.mesh, too_fine) if too_fine.any() else None
    if pleats is not None and pleats.lie_down():
        pleats = None
    shown = np.where(lying, distance, 0.0)
    spoiled = np.clip(spoiled, 0.0, 1.0)
    return Quality(metrics, problems, shown, spoiled, asked, pleats, inner, stretched)


def _at_the_border(
    base: Net,
    result: Points,
    held: NDArray[np.float64],
    passage: Passage | None,
    problems: list[dict[str, Any]],
    spots: int,
) -> list[dict[str, Any]]:
    """Where the skin between the held part and the target has a kink or a ledge. Flipped faces
    that touch this skin are marked `beside` it: they have the same cause."""
    beside = adjacency(base.mesh) @ (held > 0).astype(np.float64) > 0
    for problem in problems:
        if problem["kind"] == "flipped":
            problem["beside_held"] = bool(beside[problem["sample"]].any())
    if passage is None:
        return []
    bent = kinks(base, held, result) | passage.ledge
    return _spots("passage", bent, base.mesh.moved(result), 1.0 - held, spots)


def _unmatched_parts(mesh: Mesh, target: Mesh) -> list[dict[str, Any]]:
    """A base made of separate parts on a target that is not: locks of hair on a scan where
    they are one lump. Each part could only be laid as a piece of one skin."""
    parts = loose(mesh)
    if len(parts) < MANY_PARTS:
        return []
    apart = np.zeros(len(mesh.points), dtype=bool)
    apart[np.concatenate(parts)] = True
    area = face_areas(mesh)
    if area[apart[mesh.triangles[:, 0]]].sum() < EXTRAS * area.sum():
        return []
    matched = sum(own is not None for own in twins(mesh, parts, target))
    if 2 * matched > len(parts):
        return []
    return [{"kind": "parts", "parts": len(parts), "matched": matched}]


def _worst_around(base: Net, values: NDArray[np.float64]) -> NDArray[np.float64]:
    """Per vertex, the highest value among the polygons around it; 1 where there is none."""
    out = np.ones(len(base.points))
    np.maximum.at(out, base.indices, np.repeat(values, base.counts))
    return out


def _inner_side(base: Net, flipped: NDArray[np.bool_], pairs: Index) -> NDArray[np.bool_]:
    """The flipped faces that are the inner side of thin cloth whose outer side lies right: a
    target that has the outer side only has nothing that looks their way."""
    triangles = base.mesh.triangles
    wrong = np.zeros(len(base.points), dtype=bool)
    wrong[triangles[flipped].ravel()] = True
    inner = np.zeros(len(base.points), dtype=bool)
    first, second = pairs.T
    inner[first[~wrong[second]]] = True
    inner[second[~wrong[first]]] = True
    fold = np.ones(len(base.points), dtype=bool)
    fold[first] = fold[second] = False
    corners = inner[triangles]
    return np.asarray(corners.any(axis=1) & (corners | fold[triangles]).all(axis=1))


def _spots(
    kind: str, mask: NDArray[np.bool_], mesh: Mesh, badness: NDArray[np.float64], limit: int
) -> list[dict[str, Any]]:
    """Group flagged vertices into connected patches; report the biggest with a center and ids.
    The center is a vertex: the mean of a ring around a neck lies inside of it."""
    if not mask.any():
        return []
    ids = np.flatnonzero(mask)
    sub = adjacency(mesh)[ids][:, ids]
    count, label = connected_components(sub, directed=False)
    sizes = np.bincount(label, minlength=count)
    out = []
    for patch in np.argsort(-sizes)[:limit]:
        members = ids[label == patch]
        at = mesh.points[members]
        middle = at[np.argmin(np.linalg.norm(at - at.mean(axis=0), axis=1))]
        out.append(
            {
                "kind": kind,
                "vertices": len(members),
                "centre": [round(float(v), 4) for v in middle],
                "worst": int(members[np.argmax(badness[members])]),
                "sample": [int(v) for v in members[:8]],
            }
        )
    return out
