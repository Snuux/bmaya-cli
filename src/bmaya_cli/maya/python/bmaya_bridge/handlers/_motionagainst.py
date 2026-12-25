"""What `bmaya motion --against` names: clips of the scene and files `--save` wrote."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import NamedTuple

from maya import cmds

from bmaya_bridge import framespec, motionreport
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import cm_per_unit
from bmaya_bridge.handlers._sampling import deadline_after
from bmaya_bridge.handlers._timeline import find_clip, span
from bmaya_bridge.motioncompare import Sample
from bmaya_bridge.motionreport import Report
from bmaya_bridge.skeleton import CM_PER_UNIT

SAVE = "`bmaya motion ... --save before.json`"

Measure = Callable[[str, list[float], float], Report]


class Named(NamedTuple):
    """A sample before it is measured: a report read from a file, else a clip and its frames."""

    name: str
    report: Report | None
    frames: list[float]


def named(names: list[str], clip: str, step: float, most: int) -> list[Named]:
    """The samples behind the names, clips of `most` frames at most. Bad ones are told before
    anything is sampled."""
    found = []
    for name in dict.fromkeys(names):
        if name.lower().endswith(".json"):
            found.append(Named(os.path.basename(name), read_file(name), []))
            continue
        if name == clip:
            raise BridgeError(
                f"'{name}' is the clip itself, so there is nothing to compare.",
                hint=f"To see what a change does, run {SAVE} before it and pass "
                "--against before.json after it.",
            )
        found.append(Named(name, None, clip_frames(name, step, most)))
    return found


def read_file(path: str) -> Report:
    try:
        with open(path, encoding="utf-8") as handle:
            report = motionreport.from_dict(json.load(handle))
    except FileNotFoundError as exc:
        raise BridgeError(f"There is no file {path}.", hint=f"{SAVE} writes one.") from exc
    except (OSError, ValueError) as exc:
        raise BridgeError(
            f"{path} cannot be compared: {exc}.",
            hint=f"Name a file of {SAVE}, or save that clip again.",
        ) from exc

    unit = cmds.currentUnit(query=True, linear=True)
    if report.unit == unit:
        return report
    factor = CM_PER_UNIT.get(report.unit, 1.0) / cm_per_unit()
    return motionreport.in_unit(report, unit, factor)


def clip_frames(name: str, step: float, most: int) -> list[float]:
    """The frames of a clip, at the step of the compared one when that ends on its last frame."""
    whole = span(find_clip(name))
    frames = framespec.parse(whole)
    if step > 1.0 and (frames[-1] - frames[0]) % step == 0:
        frames = framespec.parse(f"{whole}:{framespec.label(step)}")
    if not 2 <= len(frames) <= most:
        raise BridgeError(
            f"Clip '{name}' has {len(frames)} frames; a sample needs 2 to {most}.",
            hint="Name a clip as long as one motion; `bmaya clip` lists them.",
        )
    return frames


def reports(samples: list[Named], measure: Measure) -> list[Sample]:
    deadline = deadline_after()
    return [
        Sample(name, report or measure(name, frames, deadline)) for name, report, frames in samples
    ]
