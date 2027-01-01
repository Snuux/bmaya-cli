"""The ways to bind a skin on real jobs: what passes, what fails, what got worse since the saved
numbers, and where `bmaya skin --bind` loses to the others.

    uv run python tests/skinning/stand.py [NAMES...] [--jobs N] [--save-baseline]

Built cases come from `stand_shapes.py`, private ones from `cases.json` in the folder that
BMAYA_SKIN_STAND names. The limits are in `stand_score.py`. What Maya gives a built case is made
once, by `stand_maya.py`, and kept in `cache` in that folder until the case gets another shape.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [
    str(HERE.parent),
    str(ROOT / "src"),
    str(ROOT / "src" / "bmaya_cli" / "maya" / "python"),
]

import numpy as np  # noqa: E402
from bmaya_bridge import power  # noqa: E402
from bmaya_bridge.facejoints import last_of_face  # noqa: E402
from bmaya_bridge.skinning import binding, clothed, volume, worn  # noqa: E402
from bmaya_bridge.skinning.bones import Skeleton  # noqa: E402
from bmaya_bridge.wrapping.mesh import Mesh, triangulate_polygons  # noqa: E402

from bmaya_cli.launch import find_maya  # noqa: E402
from skinning.stand_look import spoiled  # noqa: E402
from skinning.stand_score import (  # noqa: E402
    LOST,
    PARTS,
    Case,
    Goal,
    Score,
    Weights,
    failures,
    helped,
    score,
)
from skinning.stand_shapes import CASES  # noqa: E402

MOST_JOBS = 4
THREADS = "4"
MAYA_CAP_S = 300.0
BUDGET = 4
"""Influences per vertex, what `--bind` gives by itself."""

OURS = "bind"
HELPED = "helpers"
"""Ours with the joints that `--helpers` adds without a word."""
FROM_MAYA = ("closest", "voxel")
FINISHED = "finished"
METHODS = (*FROM_MAYA, FINISHED, OURS)

BEHIND = 0.2
"""Scores this close are the same to the eye."""
WORSE_SHARE = 0.15
"""How much of the saved number a new one may go over it before it counts as worse."""
WORSE_FLOOR = {
    **dict.fromkeys((*PARTS, LOST), 0.15),
    "loss": 1.0,
    "thin": 1.0,
    "away": 2.0,
    "away_max": 5.0,
    "mixed": 3.0,
    "far": 1.0,
    "side": 0.5,
    "torn": 0.3,
    "poke": 3.5,
}
"""And at least by this much, so a change nobody can see is not reported."""
COLUMNS = (*WORSE_FLOOR, "seconds")


@dataclass
class Outcome:
    name: str
    verts: int = 0
    scores: dict[str, Score] = field(default_factory=dict)
    trouble: str = ""
    """Why there is no skin of ours."""
    worse: list[str] = field(default_factory=list)
    spoiled: list[str] = field(default_factory=list)
    """Where helper joints make ours look worse."""

    @property
    def failed(self) -> list[str]:
        return failures(self.scores[OURS]) if OURS in self.scores else []


def private_folder() -> Path:
    """The private cases live beside the main checkout, also when a worktree runs the stand."""
    if named := os.environ.get("BMAYA_SKIN_STAND"):
        return Path(named)
    shared = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(shared.stdout.strip()).parent / "notes" / "skin-stand"


@dataclass(frozen=True)
class Private:
    path: Path
    good: bool
    """Its finished skin is one of those the limits come from."""


def private_cases(folder: Path) -> dict[str, Private]:
    listing = folder / "cases.json"
    if not listing.exists():
        return {}
    entries = json.loads(listing.read_text(encoding="utf8"))
    return {e["name"]: Private(folder / e["file"], e.get("good", False)) for e in entries}


def digest_of(case: Case) -> str:
    """Names the mesh and its joints: weights made for another shape of the case are not used."""
    whole = hashlib.sha256()
    for values in (case.points, case.at):
        whole.update(np.round(values, 4).tobytes())
    for values in (case.counts, case.corners, case.parents):
        whole.update(np.asarray(values, np.int64).tobytes())
    return whole.hexdigest()


def save(case: Case, path: Path) -> None:
    arrays = {
        "points": case.points,
        "counts": case.counts,
        "corners": case.corners,
        "names": np.array(case.names),
        "parents": case.parents,
        "at": case.at,
    }
    if case.cloth is not None:
        arrays |= {"cloth": case.cloth, "apart": np.array(case.apart)}
    np.savez_compressed(path, digest=np.array(digest_of(case)), **arrays)


def load(name: str, path: Path) -> Case:
    with np.load(path) as held:
        arrays = {key: held[key] for key in held.files}
    ready = {key[2:]: arrays[key].astype(float) for key in arrays if key.startswith("w_")}
    for method in FROM_MAYA:
        beside = path.with_suffix(f".{method}.npz")
        if beside.exists():
            with np.load(beside) as made:
                if made["digest"] == arrays["digest"]:
                    ready[method] = made["weights"].astype(float)

    poses = [key.partition("_")[2] for key in arrays if key.startswith("moves_")]
    goals = [
        Goal(
            pose,
            arrays[f"moves_{pose}"],
            arrays[f"shape_{pose}"],
            arrays[f"verts_{pose}"],
            float(arrays[f"size_{pose}"]),
        )
        for pose in poses
    ]
    return Case(
        name,
        arrays["names"].tolist(),
        arrays["parents"],
        arrays["at"],
        arrays["points"],
        arrays["counts"],
        arrays["corners"],
        {int(rider): (int(leader), share) for rider, leader, share in arrays.get("riders", ())},
        arrays.get("cloth"),
        bool(arrays.get("apart", False)),
        ready,
        tuple(goals),
    )


def built(name: str, path: Path) -> set[str]:
    """Builds a case into its file; the ways Maya still has to bind it."""
    save(CASES[name](), path)
    return set(FROM_MAYA) - set(load(name, path).ready)


def bind_in_maya(paths: list[Path]) -> str:
    """The closest bones of the built cases; what went wrong, if anything."""
    install = find_maya()
    if install is None:
        return "no Maya here, so the built cases have no closest bones"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        own = dict.fromkeys(("TEMP", "TMP", "TMPDIR", "BMAYA_HOME"), scratch)
        # without its crash window, which would come up on the desktop
        own["MAYA_DISABLE_CER"] = "1"
        done = subprocess.run(
            [str(install.mayapy), str(HERE / "stand_maya.py"), "closest", *map(str, paths)],
            cwd=scratch,
            env=os.environ | own,
            capture_output=True,
            text=True,
            timeout=MAYA_CAP_S,
        )
    missing = [path.stem for path in paths if "closest" not in load(path.stem, path).ready]
    if missing:
        return f"mayapy gave nothing for {', '.join(missing)}: {done.stderr.strip()[-2000:]}"
    return ""


def bound(case: Case) -> Weights:
    """What the math of `bmaya skin --bind` gives, and that of `--copy-from` for clothes in a mesh
    of their own. Joints that only follow others stay out, as they did for Maya's own ways."""
    real = [joint for joint in range(len(case.names)) if joint not in case.riders]
    parents = []
    for joint in real:
        up = int(case.parents[joint])
        while up in case.riders:
            up = int(case.parents[up])
        parents.append(real.index(up) if up >= 0 else -1)

    face = frozenset(real.index(joint) for joint in last_of_face(case.body) if joint in real)
    names = [case.names[joint] for joint in real]
    skeleton = Skeleton(names, np.array(parents), case.at[real], face)
    mesh = Mesh.of(case.points, triangulate_polygons(case.counts, case.corners))
    out = np.zeros((len(case.points), len(case.names)))
    if not case.apart:
        out[:, real] = clothed.bind(mesh, skeleton, BUDGET).bound.weights
        return out
    body, skin = clothed.part(mesh, ~case.cloth)
    clothes, cloth = clothed.part(mesh, case.cloth)
    out[np.ix_(skin, real)] = binding.bind(body, skeleton, BUDGET).weights
    out[cloth] = worn.dress(body, out[skin], clothes, BUDGET).weights
    return out


def work(name: str, path: Path, out: Path | None) -> Outcome:
    power.full_speed()
    case = load(name, path)
    outcome = Outcome(name, len(case.points))
    weights = dict(case.ready)
    started = time.perf_counter()
    try:
        weights[OURS] = bound(case)
    except (volume.NoInside, binding.NoBones) as refused:
        outcome.trouble = f"REFUSED {type(refused).__name__}"
    seconds = time.perf_counter() - started

    for method in METHODS:
        if method in weights:
            outcome.scores[method] = score(case, weights[method])
    if OURS in weights:
        outcome.scores[OURS].numbers["seconds"] = seconds
        if more := helped(case, weights[OURS], BUDGET):
            outcome.scores[HELPED] = score(*more)
            outcome.spoiled = spoiled(case, weights[OURS], *more)
    if out is not None:
        np.savez_compressed(out / f"{name}.npz", **weights)
    return outcome


def worsened(numbers: dict[str, float], before: dict[str, float]) -> list[str]:
    """What went over the saved numbers; time is left out, it depends on the machine."""
    out = []
    for name, floor in WORSE_FLOOR.items():
        if name in numbers and name in before:
            allowed = before[name] + max(floor, WORSE_SHARE * before[name])
            if numbers[name] > allowed:
                out.append(f"{name} {before[name]:.3g} -> {numbers[name]:.3g}")
    return out


def head() -> str:
    return f"{'case':14}{'method':9}{''.join(f'{name:>9}' for name in COLUMNS)}"


def lines(outcome: Outcome) -> list[str]:
    """A row per method; a verdict for ours, and what the others would fail."""
    out = []
    for method, found in outcome.scores.items():
        cells = [
            f"{found.numbers[name]:9.1f}" if name in found.numbers else f"{'':>9}"
            for name in COLUMNS
        ]
        over = ", ".join(text.split()[0] for text in failures(found))
        verdict = f"over: {over}" if over else ""
        if method == OURS:
            parts = [f"FAIL {over}"] if over else []
            parts += [f"WORSE {', '.join(outcome.worse)}"] if outcome.worse else []
            verdict = "; ".join(parts) or "ok"
        out.append(f"{outcome.name:14}{method:9}{''.join(cells)}  {verdict}")
    if outcome.trouble:
        out.append(f"{outcome.name:14}{OURS:9}  {outcome.trouble}")
    return out


def losses(outcome: Outcome) -> list[str]:
    """The parts of the body where ours is worse than another way, the worst first."""
    ours = outcome.scores.get(OURS)
    if ours is None:
        return []
    rows = []
    for part, worst in ours.worst.items():
        better = {
            method: found.worst[part].score
            for method, found in outcome.scores.items()
            if method not in (OURS, HELPED) and worst.score - found.worst[part].score > BEHIND
        }
        if better:
            others = ", ".join(f"{method} {value:.1f}" for method, value in better.items())
            rows.append(
                (worst.score, f"{outcome.name:14}{worst.text}: {worst.score:.1f}, {others}")
            )
    return [text for _, text in sorted(rows, reverse=True)]


def main() -> int:
    parser = argparse.ArgumentParser(description=" ".join((__doc__ or "").split("\n\n")[0].split()))
    parser.add_argument("names", nargs="*", help="cases; without any, all of them")
    parser.add_argument("--jobs", type=int, default=MOST_JOBS, help="cases at once")
    parser.add_argument(
        "--save-baseline", action="store_true", help="these are the numbers to keep"
    )
    parser.add_argument("--weights", type=Path, metavar="FOLDER", help="save the weights as npz")
    args = parser.parse_args()
    os.environ.setdefault("OPENBLAS_NUM_THREADS", THREADS)

    folder = private_folder()
    private = private_cases(folder)
    if not private:
        print(f"no private cases: {folder / 'cases.json'} is missing, only the built ones run")
    cache = folder / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    files = {name: cache / f"{name}.npz" for name in CASES}
    files |= {name: case.path for name, case in private.items()}
    wanted = args.names or list(files)
    unknown = [name for name in wanted if name not in files]
    if unknown:
        parser.error(f"no such case: {', '.join(unknown)}; there are {', '.join(files)}")
    if args.weights:
        args.weights.mkdir(parents=True, exist_ok=True)

    baselines = {
        name: (folder if name in private else HERE) / "stand_baseline.json" for name in files
    }
    saved: dict[Path, dict[str, dict[str, dict[str, float]]]] = {}
    for path in set(baselines.values()):
        saved[path] = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}

    started = time.perf_counter()
    outcomes = []
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max(1, args.jobs), mp_context=context) as pool:
        fresh = {name: pool.submit(built, name, files[name]) for name in wanted if name in CASES}
        unbound = [files[name] for name, need in fresh.items() if "closest" in need.result()]
        if unbound and (trouble := bind_in_maya(unbound)):
            print(trouble)
        if unseen := [name for name, need in fresh.items() if "voxel" in need.result()]:
            print(f"no voxel weights for {', '.join(unseen)}: stand_maya.py tells how to get them")

        print(head(), flush=True)
        task = partial(work, out=args.weights)
        for done in as_completed([pool.submit(task, name, files[name]) for name in wanted]):
            outcome = done.result()
            before = saved[baselines[outcome.name]].get(outcome.name, {})
            for method in (OURS, HELPED):
                if method in outcome.scores and method in before:
                    found = worsened(outcome.scores[method].numbers, before[method])
                    outcome.worse += [f"{method} {text}" for text in found]
            outcomes.append(outcome)
            print("\n".join(lines(outcome)), flush=True)

    outcomes.sort(key=lambda outcome: wanted.index(outcome.name))
    for name, case in private.items():
        for outcome in outcomes:
            if case.good and outcome.name == name and (over := failures(outcome.scores[FINISHED])):
                print(f"BAD LIMIT: the good finished skin of {name} fails {', '.join(over)}")

    broken = [f"{outcome.name:14}{text}" for outcome in outcomes for text in outcome.failed]
    if broken:
        print("\nwhat fails:", *broken, sep="\n  ")
    spoils = [f"{outcome.name:14}{text}" for outcome in outcomes for text in outcome.spoiled]
    if spoils:
        print("\nwhat helper joints make worse to look at:", *spoils, sep="\n  ")
    behind = [text for outcome in outcomes for text in losses(outcome)]
    if behind:
        print(f"\nwhere {OURS} is worse than another way, by score:", *behind, sep="\n  ")
    if args.save_baseline:
        keep(outcomes, baselines, saved)

    failed = [o for o in outcomes if o.failed or o.trouble]
    worse = [o for o in outcomes if o.worse]
    counts = f"{len(outcomes) - len(failed)} passed, {len(failed)} failed, {len(worse)} got worse"
    print(f"\n{counts}; {time.perf_counter() - started:.0f} s in all")
    return int(bool(failed or worse))


def keep(
    outcomes: list[Outcome],
    baselines: dict[str, Path],
    saved: dict[Path, dict[str, dict[str, dict[str, float]]]],
) -> None:
    """The numbers of every method. A way that has no weights now keeps what it had."""
    for outcome in outcomes:
        methods = saved[baselines[outcome.name]].setdefault(outcome.name, {})
        for method, found in outcome.scores.items():
            methods[method] = {name: float(f"{value:.4g}") for name, value in found.numbers.items()}
    for path in {baselines[outcome.name] for outcome in outcomes}:
        ordered = dict(sorted(saved[path].items()))
        path.write_text(json.dumps(ordered, indent=1) + "\n", encoding="utf8", newline="\n")


if __name__ == "__main__":
    sys.exit(main())
