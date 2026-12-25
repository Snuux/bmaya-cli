"""The wrap on real jobs: what passes, what fails, what got worse since the saved numbers.

    uv run python tests/wrapping/stand.py [NAMES...] [--jobs N] [--save-baseline]

Built cases come from `stand_shapes.py`, private ones from `cases.json` in the folder that
BMAYA_WRAP_STAND names. The limits are in `stand_score.py`.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / "src" / "bmaya_cli" / "maya" / "python")]

import numpy as np  # noqa: E402
from bmaya_bridge import power  # noqa: E402
from bmaya_bridge.wrapping.asked import Marks, Masks  # noqa: E402
from bmaya_bridge.wrapping.engine import left_free  # noqa: E402
from bmaya_bridge.wrapping.landmarks import hints  # noqa: E402
from bmaya_bridge.wrapping.lay import lay  # noqa: E402
from bmaya_bridge.wrapping.mesh import Mesh, Points, mirror_twins  # noqa: E402
from bmaya_bridge.wrapping.net import Net  # noqa: E402
from bmaya_bridge.wrapping.surface import Surface  # noqa: E402
from bmaya_bridge.wrapping.turnups import outer  # noqa: E402

from wrapping.stand_score import (  # noqa: E402
    Case,
    answer_failures,
    failures,
    limits_of,
    score,
)
from wrapping.stand_shapes import CASES  # noqa: E402

CAP_S = 120.0
"""How long one wrap may take before it counts as no answer."""
BUILD_CAP_S = 300.0
MOST_JOBS = 3
"""The solver uses every core by itself; more cases at once only slow each other down."""

WORSE_SHARE = 0.15
"""How much of the saved number a new one may go over it before it counts as worse."""
WORSE_FLOOR = {
    "dist95": 0.05,
    "dist_max": 0.3,
    "bare": 0.5,
    "turned": 0.3,
    "folds": 0.2,
    "grow99": 0.2,
    "grow_max": 1.0,
    "uneven": 0.3,
    "shear95": 0.1,
    "shear99": 0.3,
    "jump95": 0.05,
    "bend95": 3.0,
    "err": 2.0,
    "err95": 5.0,
    "rest": 0.05,
    "spot": 0.2,
    "held": 0.0,
    "asym": 2.0,
}
"""And at least by this much, so a change nobody can see is not reported."""


@dataclass
class Outcome:
    name: str
    job: str = ""
    numbers: dict[str, float] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)
    worse: list[str] = field(default_factory=list)
    trouble: str = ""

    @property
    def verdict(self) -> str:
        if self.trouble:
            return self.trouble
        parts = [f"FAIL {', '.join(self.failed)}"] if self.failed else []
        parts += [f"WORSE {', '.join(self.worse)}"] if self.worse else []
        return "; ".join(parts) or "ok"


def private_folder() -> Path:
    """The private cases live beside the main checkout, also when a worktree runs the stand."""
    if named := os.environ.get("BMAYA_WRAP_STAND"):
        return Path(named)
    shared = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(shared.stdout.strip()).parent / "notes" / "checks" / "wrap-stand"


def private_cases(folder: Path) -> dict[str, dict[str, Any]]:
    listing = folder / "cases.json"
    if not listing.exists():
        return {}
    return {entry["name"]: entry for entry in json.loads(listing.read_text(encoding="utf8"))}


def load(folder: Path, entry: dict[str, Any]) -> Case:
    """A private case: arrays from its npz file, the options from its line in cases.json."""
    options = {key: value for key, value in entry.items() if key != "file"}
    with np.load(folder / entry["file"]) as held:
        arrays = {key: held[key] for key in held.files}
    target = Mesh.of(arrays.pop("target_points"), arrays.pop("target_triangles"))
    if "marks_vertices" in arrays:
        spots = arrays.pop("marks_vertices")
        options["marks"] = Marks.at_vertices(spots, arrays.pop("marks_targets"))
    return Case(target=target, **arrays, **options)


def solve(case: Case, find: bool = True) -> Points:
    """The wrap as `engine.run` does it for a target that is already placed; `find` lets it look
    for the ends of bodies and hands by itself."""
    twins = mirror_twins(case.base)[0] if case.mirror else None
    masks = Masks(keep=case.keep, mirror=twins)
    net = Net.of(case.points, case.counts, case.indices)
    led, rims = None, None
    if find and case.marks is None and not case.morph:
        found = hints(case.base, case.target)
        led, rims = found.marks, found.rims
        if len(found.between):
            masks = left_free(masks, found.between, len(case.points))
    surface = Surface(case.target) if case.morph else outer(Surface(case.target))
    return lay(net, surface, case.marks, masks, case.morph, hints=led, rims=rims).points


def work(
    name: str,
    entry: dict[str, Any] | None,
    folder: Path,
    out: Path | None,
    find: bool,
    pipe: Connection,
) -> None:
    """Runs in a process of its own: says when the case is ready, then sends its numbers."""
    power.full_speed()
    case = CASES[name]() if entry is None else load(folder, entry)
    own = None if case.answer is None else score(case, case.answer)
    limits = limits_of(case, own)
    if own is not None and (wrong := answer_failures(case, own)):
        pipe.send(f"BAD LIMIT: the right answer fails {', '.join(wrong)}")
        return
    pipe.send("ready")

    started = time.perf_counter()
    result = solve(case, find)
    seconds = time.perf_counter() - started
    pipe.send("wrapped")

    numbers = {"seconds": seconds, **score(case, result)}
    if out is not None:
        save(case, result, out / f"{name}.npz")
    pipe.send((case.job, numbers, failures(numbers, limits)))


def save(case: Case, result: Points, path: Path) -> None:
    arrays = {
        "points": case.points,
        "counts": case.counts,
        "indices": case.indices,
        "triangles": case.base.triangles,
        "target_points": case.target.points,
        "target_triangles": case.target.triangles,
        "changing": case.changing,
        "result": result,
    }
    if case.answer is not None:
        arrays["answer"] = case.answer
    np.savez(path, **arrays)


def run(
    name: str, entry: dict[str, Any] | None, folder: Path, out: Path | None, find: bool
) -> Outcome:
    context = multiprocessing.get_context("spawn")
    ours, theirs = context.Pipe(duplex=False)
    process = context.Process(
        target=work, args=(name, entry, folder, out, find, theirs), daemon=True
    )
    process.start()
    theirs.close()
    outcome = Outcome(name)
    try:
        for step, cap in (("build", BUILD_CAP_S), ("wrap", CAP_S), ("score", BUILD_CAP_S)):
            if not ours.poll(cap):
                outcome.trouble = f"NO ANSWER in {cap:.0f} s ({step})"
                return outcome
            message = ours.recv()
            if isinstance(message, str) and message.startswith("BAD LIMIT"):
                outcome.trouble = message
                return outcome
        outcome.job, outcome.numbers, outcome.failed = message
    except EOFError:
        outcome.trouble = "CRASHED, its traceback is above"
    finally:
        process.terminate()
        process.join()
    return outcome


def worsened(numbers: dict[str, float], before: dict[str, float]) -> list[str]:
    """What went over the saved numbers; time is left to its limit, it depends on the machine."""
    out = []
    for name, floor in WORSE_FLOOR.items():
        if name in numbers and name in before:
            allowed = before[name] + max(floor, WORSE_SHARE * before[name])
            if numbers[name] > allowed:
                out.append(f"{name} {before[name]:.3g} -> {numbers[name]:.3g}")
    return out


COLUMNS = ("seconds", *WORSE_FLOOR)


def line(outcome: Outcome) -> str:
    cells = [
        f"{outcome.numbers[name]:9.3g}" if name in outcome.numbers else f"{'':>9}"
        for name in COLUMNS
    ]
    return f"{outcome.name:22}{outcome.job:8}{''.join(cells)}  {outcome.verdict}"


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("names", nargs="*", help="cases; without any, all of them")
    parser.add_argument("--jobs", type=int, default=MOST_JOBS, help="cases at once, 3 at most")
    parser.add_argument(
        "--save-baseline", action="store_true", help="these are the numbers to keep"
    )
    parser.add_argument("--points", type=Path, metavar="FOLDER", help="save every result as npz")
    parser.add_argument(
        "--no-hints", action="store_true", help="do not look for the ends of bodies and hands"
    )
    args = parser.parse_args()
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")

    folder = private_folder()
    private = private_cases(folder)
    if not private:
        print(f"no private cases: {folder / 'cases.json'} is missing, only the built ones run")
    jobs = {name: None for name in CASES} | private
    wanted = args.names or list(jobs)
    unknown = [name for name in wanted if name not in jobs]
    if unknown:
        parser.error(f"no such case: {', '.join(unknown)}; there are {', '.join(jobs)}")
    if args.points:
        args.points.mkdir(parents=True, exist_ok=True)

    files = {name: (folder if name in private else HERE) / "stand_baseline.json" for name in jobs}
    saved: dict[Path, dict[str, dict[str, float]]] = {}
    for path in set(files.values()):
        saved[path] = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}

    started = time.perf_counter()
    print(f"{'case':22}{'job':8}{''.join(f'{name:>9}' for name in COLUMNS)}", flush=True)
    outcomes = []
    with ThreadPoolExecutor(max(1, min(args.jobs, MOST_JOBS))) as pool:
        runs = [
            pool.submit(run, name, jobs[name], folder, args.points, not args.no_hints)
            for name in wanted
        ]
        for outcome in (done.result() for done in as_completed(runs)):
            before = saved[files[outcome.name]].get(outcome.name, {})
            outcome.worse = worsened(outcome.numbers, before)
            outcomes.append(outcome)
            print(line(outcome), flush=True)

    if args.save_baseline:
        for outcome in outcomes:
            rounded = {name: float(f"{value:.4g}") for name, value in outcome.numbers.items()}
            saved[files[outcome.name]][outcome.name] = rounded
        for path in {files[name] for name in wanted}:
            ordered = dict(sorted(saved[path].items()))
            path.write_text(json.dumps(ordered, indent=1) + "\n", encoding="utf8", newline="\n")

    failed = [o for o in outcomes if o.failed or o.trouble]
    worse = [o for o in outcomes if o.worse]
    counts = f"{len(outcomes) - len(failed)} passed, {len(failed)} failed, {len(worse)} got worse"
    print(f"{counts}; {time.perf_counter() - started:.0f} s in all")
    return int(bool(failed or worse))


if __name__ == "__main__":
    sys.exit(main())
