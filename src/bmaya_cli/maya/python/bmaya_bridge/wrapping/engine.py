"""Place a target, wrap a base onto it and measure the result, without Maya.

Meshes come in as arrays in one frame, the base's object space; the result is
new positions for the base vertices in that frame.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from bmaya_bridge.wrapping.align import Fit, Similarity, fit
from bmaya_bridge.wrapping.even import GROWTH, lay_changed
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.parts import ChartError
from bmaya_bridge.wrapping.quality import Quality, measure
from bmaya_bridge.wrapping.solver import PRESETS, Marks, Masks, Progress, Report, held, wrap
from bmaya_bridge.wrapping.surface import Surface, prepare_target

__all__ = [
    "LAYOUTS",
    "PRESETS",
    "ChartError",
    "Marks",
    "Masks",
    "Mesh",
    "Placement",
    "Result",
    "place",
    "run",
]

LAYOUTS = ("auto", "even", "nearest")


@dataclass(frozen=True)
class Placement:
    """The target, cleaned and moved into the base's frame, with how it got there."""

    target: Mesh
    fit: Fit

    def summary(self) -> dict[str, Any]:
        t = self.fit.transform
        return {
            "scale": round(t.scale, 6),
            "rotation": np.round(t.rotation, 6).tolist(),
            "offset": np.round(t.offset, 6).tolist(),
            "score": round(self.fit.score, 6),
            "ambiguous_facing": self.fit.ambiguous_facing,
        }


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
        return {
            "seconds": round(self.seconds, 2),
            "fit": self.placement.summary(),
            "quality": self.quality.metrics,
            "ok": self.quality.ok,
            "problems": self.quality.problems,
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
) -> Placement:
    """Clean the target and bring it into the base's frame.

    By default the target is turned upright, sized to `scale` times the base
    height and stood on the base's floor. `flip` takes the other facing when
    the report says front and back fit alike. `transform` skips the search
    and uses the given placement as is.
    """
    ready = prepare_target(target)
    if transform is not None:
        chosen = Fit(transform, 0.0, False, transform)
    else:
        base_marks = marks.on(base.points) if marks is not None else None
        chosen = fit(
            base, ready, up=up, scale=scale, base_marks=base_marks, target_marks=target_marks
        )
        if flip:
            chosen = Fit(chosen.flipped, chosen.score, chosen.ambiguous_facing, chosen.transform)
    return Placement(ready.moved(chosen.transform.apply(ready.points)), chosen)


def run(
    base: Mesh,
    target: Mesh,
    marks: Marks | None = None,
    masks: Masks | None = None,
    preset: str = "normal",
    up: int = 1,
    scale: float = 1.0,
    flip: bool = False,
    transform: Similarity | None = None,
    progress: Progress | None = None,
    morph: bool = False,
    layout: str = "auto",
) -> Result:
    """Place the target, wrap the base onto it and measure the result.

    `marks` hold base spots and, in `marks.targets`, where they land in the
    target's own frame; they are moved along with the target. `morph`: the
    target is the base with some parts changed; what already matches stays.

    `layout`: "nearest" follows closest points, "even" spreads the parts that changed over
    the target through a flat map and raises ChartError when they do not suit. "auto" takes
    "even" for a morph or a base with kept vertices where a part grows a lot.
    """
    assert layout in LAYOUTS, layout
    if preset not in PRESETS:
        raise ValueError(f"unknown preset {preset!r}; choose one of {', '.join(PRESETS)}")
    started = time.perf_counter()
    target_marks = marks.targets if marks is not None else None
    placement = place(base, target, up, scale, flip, marks, target_marks, transform)
    placed_marks = None
    if marks is not None:
        moved = placement.fit.transform.apply(marks.targets)
        placed_marks = Marks(marks.corners, marks.weights, moved)
    surface = Surface(placement.target)
    report = Report()
    kept = masks is not None and masks.keep is not None and bool(masks.keep.any())
    evened = refusal = None
    if layout == "even" or (layout == "auto" and (morph or kept)):
        least_growth = None if layout == "even" else GROWTH
        try:
            evened = lay_changed(base, surface, placed_marks, masks, least_growth)
        except ChartError as exc:
            if layout == "even":
                raise
            refusal = exc

    if evened is not None:
        points = evened.points
        pulled = evened.moved | evened.left
        if evened.left.any():
            near = wrap(base, surface, None, masks, preset, progress, report, morph=True)
            points[evened.left] = near[evened.left]
        refusal = evened.refusal
        how = {
            "method": "even",
            "parts": evened.parts,
            "vertices": int(evened.moved.sum()),
            "growth": round(evened.growth, 2),
        }
    else:
        points = wrap(base, surface, placed_marks, masks, preset, progress, report, morph)
        pulled = np.ones(len(base.points), dtype=bool)
        how = {"method": "nearest"}
    if refusal is not None:
        how.update(not_even=str(refusal), advice=refusal.advice)
    free = np.zeros(len(base.points), dtype=bool)
    if report.pockets is not None:
        free |= report.pockets
    if masks is not None and masks.free is not None:
        free |= masks.free
    pulled &= ~free
    if not kept:
        hold = np.zeros(len(base.points))
    elif evened is not None:
        hold = masks.keep.astype(float)
    else:
        hold = held(base, masks)
    quality = measure(base, points, surface, placed_marks, pulled & (hold == 0))
    extra: dict[str, Any] = {"layout": how, "free_vertices": int(free.sum())}
    if hold.any():
        extra["held_vertices"] = int((hold == 1).sum())
        extra["blended_vertices"] = int(((hold > 0) & (hold < 1)).sum())
    return Result(points, placement, quality, time.perf_counter() - started, extra, hold)
