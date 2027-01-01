"""Place a target, wrap a base onto it and measure the result, without Maya.

Meshes come in as arrays in one frame, the base's object space; the result is
new positions for the base vertices in that frame.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.align import AsideTarget, Fit, Similarity, aside, fit
from bmaya_bridge.wrapping.asked import Marks, Masks, Progress
from bmaya_bridge.wrapping.cutends import Differ, differ, only_aside
from bmaya_bridge.wrapping.folded import Evened
from bmaya_bridge.wrapping.landmarks import Hints, feature_of, hints, shows
from bmaya_bridge.wrapping.lay import Laid, lay
from bmaya_bridge.wrapping.layers import set_behind
from bmaya_bridge.wrapping.lines import Line
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.partplace import placed
from bmaya_bridge.wrapping.pleats import PER_FOLD, pleats_at
from bmaya_bridge.wrapping.pulls import REACH_BACK, REACH_FIRST
from bmaya_bridge.wrapping.quality import Quality, measure
from bmaya_bridge.wrapping.surface import Surface, prepare_target, without_specks
from bmaya_bridge.wrapping.tied import Tied, tied
from bmaya_bridge.wrapping.turnups import outer

SHOWN = 8
"""How many of the parts that ride along the reply names."""
TORN = ("coarse", "flipped", "skewed", "uneven")
"""What folds the solver cannot lay the base into look like."""
SPOILED = 0.5
"""And the vertices whose polygons are so far spoiled are in them."""
MISSED = 0.01
"""A feature this far from its place on the target, in diagonals of the base, is off it."""
FOLDED = 1.3
"""A target with so many times the surface that runs through its middle has folds."""


@dataclass(frozen=True)
class Placement:
    """The target, cleaned and moved into the base's frame, with how it got there."""

    target: Mesh
    """What the skin of the base is laid onto: without floating specks."""
    whole: Mesh
    """The same with them. An eyeball is no bigger than a speck: it says where the eye is, and
    the eyeball of the base goes onto it."""
    fit: Fit
    ends: Differ | None = None
    """How the end the target was cut off at came to lie to the base's."""

    def summary(self) -> dict[str, Any]:
        fit, t = self.fit, self.fit.transform
        out: dict[str, Any] = {
            "scale": round(t.scale, 6),
            "rotation": np.round(t.rotation, 6).tolist(),
            "offset": np.round(t.offset, 6).tolist(),
            "score": round(fit.score, 6),
            "ambiguous_facing": fit.ambiguous_facing,
            "how": fit.how,
        }
        if fit.misfit is not None:
            out["misfit"] = round(fit.misfit, 3)
        if fit.clear is not None:
            out["clear"] = round(fit.clear, 2)
        if self.ends is not None:
            out["cut_end"] = {
                "size": round(self.ends.size, 3),
                "degrees": round(self.ends.turn, 1),
            }
        if fit.others:
            out["candidates"] = [
                {
                    "centre": np.round(other.centre, 4).tolist(),
                    "scale": round(1.0 / other.scale, 6),
                    "misfit": round(other.misfit, 3),
                }
                for other in fit.others
            ]
        return out


@dataclass
class Result:
    points: Points
    placement: Placement
    quality: Quality
    seconds: float
    extra: dict[str, Any] = field(default_factory=dict)
    held: NDArray[np.float64] = field(default_factory=lambda: np.zeros(0))
    """Per base vertex, how much it stayed at the base under a keep mask (1 fully)."""

    def summary(self) -> dict[str, Any]:
        pleats = self.quality.pleats
        folds = {} if pleats is None else {"folds": pleats.summary()}
        return {
            "seconds": round(self.seconds, 2),
            "fit": self.placement.summary(),
            "quality": self.quality.metrics,
            "ok": self.quality.ok,
            "problems": self.quality.problems,
            **folds,
            **self.extra,
        }


def place(
    base: Mesh,
    target: Mesh,
    up: int = 1,
    scale: float = 1.0,
    flip: bool = False,
    marks: Marks | None = None,
    target_marks: Points | None = None,
    transform: Similarity | None = None,
    onto: NDArray[np.bool_] | None = None,
    same_size: bool = False,
) -> Placement:
    """Clean the target and bring it into the base's frame.

    A whole figure is turned upright, sized to `scale` times the base height and stood on the
    base's floor. A part of a model (a head, a hand) finds its own place on the target instead,
    the size free, and `scale` then makes the target bigger about the middle of the base. `flip`
    takes the other facing when the report says front and back fit alike. `transform` skips the
    search and uses the given placement as is. `onto` names the vertices of the target that take
    part; the rest is left out for good. `same_size` only moves the target: a figure that crouches
    is lower than the base and would be sized up. A target cut off at the same end as the base, in
    the same size and turn, tells by itself that it only stands elsewhere.
    """
    if onto is not None:
        named = onto[target.triangles].all(axis=1)
        if not named.any():
            raise ValueError("--onto names no whole face of the target")
        target = Mesh(target.points, target.triangles[named])
    whole = prepare_target(target)
    ready = without_specks(whole)
    if transform is not None:
        check_near(base, ready.moved(transform.apply(ready.points)))
        chosen = Fit(transform, 0.0, False, transform, "given")
    elif same_size:
        move = only_aside(base, ready) or aside(base, ready, up)
        chosen = Fit(move, 0.0, False, move, "aside")
    elif scale == 1.0 and not flip and (move := only_aside(base, ready)):
        chosen = Fit(move, 0.0, False, move, "aside")
    else:
        base_marks = marks.on(base.points) if marks is not None else None
        chosen = fit(
            base, ready, up=up, scale=scale, base_marks=base_marks, target_marks=target_marks
        )
        chosen = placed(base, ready, chosen, up, scale, flip, base_marks, target_marks)
        if flip:
            chosen = replace(chosen, transform=chosen.flipped, flipped=chosen.transform)
    whole = whole.moved(chosen.transform.apply(whole.points))
    placed_target = without_specks(whole)
    ends = differ(base, placed_target) if chosen.how == "standing" else None
    return Placement(placed_target, whole, chosen, ends)


def check_near(base: Mesh, target: Mesh) -> None:
    """Refuses a target that nobody will move and that no part of the base can reach."""
    reach = REACH_BACK * REACH_FIRST * base.diagonal
    gap = np.maximum(
        target.points.min(axis=0) - base.points.max(axis=0),
        base.points.min(axis=0) - target.points.max(axis=0),
    )
    if gap.max() > reach:
        raise AsideTarget(
            f"the target stands {gap.max():.4g} away from the base, too far for the base to reach"
        )


def run(
    base: Net,
    target: Mesh,
    marks: Marks | None = None,
    lines: list[Line] | None = None,
    masks: Masks | None = None,
    up: int = 1,
    scale: float = 1.0,
    flip: bool = False,
    transform: Similarity | None = None,
    progress: Progress | None = None,
    morph: bool = False,
    onto: NDArray[np.bool_] | None = None,
    same_size: bool = False,
) -> Result:
    """Place the target, lay the base onto it and measure the result.

    `marks` hold base spots and, in `marks.targets`, where they land in the
    target's own frame; they are moved along with the target. `lines` go
    through some of these marks and do not help to place the target: the many
    vertices of a lip would outweigh the rest. `morph`: the target is the base
    with some parts changed; what already matches stays. Without marks and
    without `morph` a base that is a hand alone is led by the fingertips found
    on both meshes; the sides of fingers that the target has grown together
    are left free. A base with a face is led by the places both faces show,
    its lids and lips onto the rims of the target's.
    """
    started = time.perf_counter()
    target_marks = marks.targets if marks is not None else None
    placement = place(
        base.mesh, target, up, scale, flip, marks, target_marks, transform, onto, same_size
    )
    if marks is not None:
        moved = placement.fit.transform.apply(marks.targets)
        marks = Marks(marks.corners, marks.weights, moved)
    seams = tied(base, placement.target, marks)
    if seams is not None:
        base, marks = seams.net, seams.marks(marks)
        lines, masks = seams.lines(lines), seams.masks(masks)

    def shown(mesh: Mesh) -> Surface:
        return Surface(mesh) if morph else outer(Surface(mesh))

    surface = shown(placement.target)
    whole = surface if placement.whole is placement.target else shown(placement.whole)
    for line in lines or []:
        assert marks is not None, "a line goes through marks"
        marks = marks.joined(*line.between(base, marks.targets, surface))
    found = hints(base.mesh, placement.whole) if marks is None and not morph else None
    if found is not None and len(found.between):
        masks = grown_together(masks or Masks(), found.between, found.lumped, len(base.points))
    by_shape: dict[str, Any] = {}
    if found is not None:
        by_shape = {"hints": found.marks, "rims": found.rims}
        by_shape |= {"unseen": found.unseen, "pocket": found.pocket}
    laid = lay(base, whole, marks, masks, morph, progress, **by_shape)

    free, quality = _measured(base, laid, surface, marks, masks)
    folds = None
    if not morph and (masks is None or (masks.keep is None and masks.mirror is None)):
        folds = _through_folds(base, laid, quality, surface, marks, masks, progress)
    if folds is not None:
        laid, free, quality = folds.laid, folds.free, folds.quality
    extra: dict[str, Any] = {"free_vertices": int(free.sum())}
    if found is not None and found.names:
        extra["found"] = found.names
    if found is not None and found.fused:
        extra["fused"] = found.fused
    if folds is not None:
        extra["folds"] = folds.summary
    if quality.inner.any():
        extra["inner_side"] = int(quality.inner.sum())
    if laid.riding:
        extra["riding"] = _named(laid.riding, laid.points)
    if laid.held.any():
        extra["held_vertices"] = int((laid.held == 1).sum())
        extra["blended_vertices"] = int(((laid.held > 0) & (laid.held < 1)).sum())
    if laid.passage is not None:
        extra["passage"] = laid.passage.summary(base.mesh.diagonal)
        beside = _off_their_place(base.mesh, placement.whole, laid, found)
        if beside:
            extra["passage"]["features"] = beside
    seconds = time.perf_counter() - started
    result = Result(laid.points, placement, quality, seconds, extra, laid.held)
    return result if seams is None else _opened(result, seams)


def _measured(
    base: Net,
    laid: Laid,
    surface: Surface,
    marks: Marks | None,
    masks: Masks | None,
    evened: tuple[Points, Surface] | None = None,
) -> tuple[NDArray[np.bool_], Quality]:
    """The vertices that were not asked to lie on the target, and the numbers of the others.
    `evened` is the net and the target without the folds the net was led through."""
    free = laid.pockets.copy()
    for part in laid.riding:
        free[part] = True
    if masks is not None and masks.free is not None:
        free |= masks.free
    pulled = ~free & (laid.held == 0)
    more = {"held": laid.held, "passage": laid.passage, "evened": evened}
    return free, measure(base, laid.points, surface, marks, pulled, **more)


@dataclass(frozen=True)
class _Folds:
    laid: Laid
    free: NDArray[np.bool_]
    quality: Quality
    summary: dict[str, Any]


def _through_folds(
    base: Net,
    laid: Laid,
    quality: Quality,
    surface: Surface,
    marks: Marks | None,
    masks: Masks | None,
    progress: Progress | None,
) -> _Folds | None:
    """The wrap by way of the evened target (`folded.py`), when the one that was `laid` tore in
    the folds of the target, the base is fine enough for them and it comes out better."""
    kinds = {problem["kind"] for problem in quality.problems}
    if kinds.isdisjoint(TORN) or shows(base.mesh):
        return None
    torn = quality.spoiled > SPOILED
    for problem in quality.problems:
        if problem["kind"] in TORN:
            torn[problem["sample"]] = True
    folds = pleats_at(base, laid.points, surface.mesh, torn)
    if folds is None or folds.surface < FOLDED or PER_FOLD * folds.polygon > 1.5 * folds.width:
        return None
    evened = Evened(surface.mesh, folds.width * folds.surface)
    led = evened.marks(base, marks)
    over = lay(base, evened.surface, led, masks, progress=progress)
    points = evened.folded(base, over.points)
    flat = (over.points, evened.surface)
    found = replace(over, points=points)
    free, better = _measured(base, found, surface, marks, masks, flat)
    if better.inner.any():
        found = replace(found, points=set_behind(base, points, better.inner))
        free, better = _measured(base, found, surface, marks, masks, flat)
    if _wrong(better) > _wrong(quality) / 2:
        return None
    if any(better.metrics[name] > quality.metrics[name] for name in ("flipped", "uncovered")):
        return None
    told = folds.summary()
    if folds.lie_down():
        del told["times"]
    told |= {"followed": True, "stretched": better.stretched}
    return _Folds(found, free, better, told)


def _wrong(quality: Quality) -> int:
    """How many vertices the problems name together, a spot with two faults twice. The skewed ones
    are left out: flat cloth stretches across folds even when it lies in them as it should."""
    return sum(p.get("vertices", 1) for p in quality.problems if p["kind"] != "skewed")


def _off_their_place(base: Mesh, target: Mesh, laid: Laid, found: Hints | None) -> dict[str, float]:
    """The features of a face or a hand in the passage, each with how far it came out from where
    the target has it. What lies as near as the wrap asks for is left out."""
    seen = hints(base, target) if found is None else found
    if seen.marks is None:
        return {}
    places = seen.marks.corners[:, 0]
    off = np.linalg.norm(laid.points[places] - seen.marks.targets, axis=1)
    inside = (laid.held[places] > 0) & (laid.held[places] < 1) & (off > MISSED * base.diagonal)
    out: dict[str, float] = {}
    for k in np.flatnonzero(inside):
        name = feature_of(seen.names[k])
        out[name] = max(out.get(name, 0.0), float(f"{off[k]:.3g}"))
    return dict(sorted(out.items(), key=lambda item: -item[1]))


def _opened(result: Result, seams: Tied) -> Result:
    """`result` for the base as it was given, its seams two borders again at one place."""
    quality = result.quality
    whole = replace(
        quality,
        problems=seams.named(quality.problems),
        distances=quality.distances[seams.into],
        spoiled=quality.spoiled[seams.into],
        inner=quality.inner[seams.into],
    )
    extra = dict(result.extra)
    extra["tied_vertices"] = len(seams.into) - len(seams.first)
    if "riding" in extra:
        rows = [
            {**row, "vertex": int(seams.first[row["vertex"]])} for row in extra["riding"]["parts"]
        ]
        extra["riding"] = {**extra["riding"], "parts": rows}
    points, held = result.points[seams.into], result.held[seams.into]
    return replace(result, points=points, quality=whole, extra=extra, held=held)


def grown_together(masks: Masks, between: Index, fingers: Index, count: int) -> Masks:
    """`masks` for fingers that are one lump on the target: the skin `between` them is free as
    well. Their twins are too when the wrap is mirrored."""
    free = np.zeros(count, dtype=bool) if masks.free is None else masks.free.copy()
    lumped = np.zeros(count, dtype=bool)
    free[between] = True
    lumped[fingers] = True
    if masks.mirror is not None:
        free |= free[masks.mirror]
        lumped |= lumped[masks.mirror]
    return replace(masks, free=free, lumped=lumped)


def _named(parts: list[Index], points: Points) -> dict[str, Any]:
    """The biggest parts, each by its size, middle and a vertex to select it by."""
    biggest = sorted(parts, key=len, reverse=True)[:SHOWN]
    rows = [
        {
            "vertices": len(part),
            "centre": np.round(points[part].mean(axis=0), 4).tolist(),
            "vertex": int(part[0]),
        }
        for part in biggest
    ]
    return {"parts": rows, "shown": len(rows), "total": len(parts)}
