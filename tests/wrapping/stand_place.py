"""A part finds its place: targets moved, turned and sized by a known amount are brought back.

    uv run python tests/wrapping/stand_place.py [NAMES...] [--moves N] [--wrap]

A case is a base and a target that already lies on it. The target is sent away by `MOVES` and
placed by `engine.place`, as the command does it. Where it comes back to is compared with where
it lay, after the same small steps that end the search (`Finder.seat_from`): a target bent or
grown against the base has its best place a little off the one it was given in. `--wrap` also
wraps the base onto the target as placed for the first move, where the case has a right answer,
and names the limits of `stand_score` the result breaks beside those a wrap from the given place
breaks: it is said, not judged, the cases of a part break some from either place. Private cases
come from the folder of `stand.py`.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / "src" / "bmaya_cli" / "maya" / "python")]

import numpy as np  # noqa: E402
from bmaya_bridge.wrapping import engine  # noqa: E402
from bmaya_bridge.wrapping.align import Similarity  # noqa: E402
from bmaya_bridge.wrapping.mesh import Mesh  # noqa: E402
from bmaya_bridge.wrapping.partplace import Finder  # noqa: E402
from bmaya_bridge.wrapping.surface import prepare_target, without_specks  # noqa: E402
from scipy.spatial.transform import Rotation  # noqa: E402

from wrapping.body import ROUGH, make_case, surface_nets  # noqa: E402
from wrapping.figure import HAND_AT, HEAD_AT, HIGH, LOW, figure_sdf, palmed_hand_sdf  # noqa: E402
from wrapping.heads_and_hands import curl, hand_sdf, head_sdf  # noqa: E402
from wrapping.stand import load, private_cases, private_folder, solve  # noqa: E402
from wrapping.stand_score import Case, failures, limits_of, score  # noqa: E402
from wrapping.stand_shapes import CASES, HAND, HEAD, _bent, split  # noqa: E402

TURN = 5.0
"""Degrees the base may be turned off its place."""
SIZE = 0.05
"""Share its size may be off."""
PLACE = 0.03
"""How far its middle may be off, in its diagonals."""
MOVES: list[tuple[tuple[float, float, float], float, tuple[float, float, float]]] = [
    ((0.1, -0.12, 0.08), 0.3, (2.0, 0.5, -1.0)),
    ((1.5708, 0.0, 0.0), 1.7, (-40.0, 3.0, 9.0)),
    ((2.1, -1.3, 0.7), 3.0, (0.3, -0.2, 6.0)),
    ((-0.9, 2.4, 1.9), 0.8, (0.0, 0.0, 0.0)),
]
"""How a target is sent away: a turn as a rotation vector, a size and a step in base diagonals."""


@dataclass(frozen=True)
class Job:
    """A base, a target that lies on it, and how the two have to be placed."""

    base: Mesh
    target: Mesh
    how: str = "part"
    up: int = 1
    case: Case | None = None
    """The case of `stand.py` this is, to wrap it."""


def _meshed(case: Case) -> Job:
    return Job(case.base, case.target, case=case)


def _cut(name: str, sdf: Callable, box: tuple, low: float, bend: Callable) -> Job:
    """A part and the same part finer, bent a little and cut at another height."""
    target_box = ((box[0][0], low, box[0][2]), box[1])
    case = _bent(name, "piece", sdf, box, (0.0045, 0.003), bend, target_box)
    return Job(case.base, case.target)


def _mild(p: np.ndarray) -> np.ndarray:
    return curl(p, (12.0, 9.0, 6.0, 9.0, 6.0))


def _on_figure(sdf: Callable, box: tuple, at: Similarity) -> Job:
    low, high = np.asarray(box)
    points, quads = surface_nets(sdf, 0.0045, low, high)
    whole, whole_quads = surface_nets(figure_sdf, 0.004, LOW, HIGH)
    return Job(split(points, quads, 1), split(at.inverse().apply(whole), whole_quads))


def _figures() -> Job:
    """Two whole figures: placed by height and floor, as they always were."""
    case = make_case(**ROUGH)
    return Job(case.base, case.target, how="standing")


BUILT: dict[str, Callable[[], Job]] = {
    "hand_of_body": lambda: _meshed(CASES["hand_of_body"]()),
    "head_of_body": lambda: _meshed(CASES["head_of_body"]()),
    "hand_cut_longer": lambda: _cut("hand_cut_longer", hand_sdf, HAND, -0.24, _mild),
    "hand_cut_shorter": lambda: _cut("hand_cut_shorter", hand_sdf, HAND, -0.115, _mild),
    "head_cut_longer": lambda: _cut("head_cut_longer", head_sdf, HEAD, -0.26, lambda p: p),
    "hand_on_figure": lambda: _on_figure(palmed_hand_sdf, HAND, HAND_AT),
    "head_on_figure": lambda: _on_figure(head_sdf, HEAD, HEAD_AT),
    "figures": _figures,
}
PRIVATE = {"pair_hand": 2, "pair_head": 2}
"""Private cases of a part and the axis that is up in them."""


def job(name: str) -> Job:
    if name in BUILT:
        return BUILT[name]()
    folder = private_folder()
    case = load(folder, private_cases(folder)[name])
    return Job(case.base, case.target, up=PRIVATE[name], case=case)


def sent(move: tuple, diagonal: float) -> Similarity:
    turn, size, step = move
    return Similarity(size, Rotation.from_rotvec(turn).as_matrix(), diagonal * np.asarray(step))


def off(found: Similarity, right: Similarity, base: Mesh) -> tuple[float, float, float]:
    """How far one placing of a target is from another: degrees, share of size, diagonals."""
    error = found.after(right.inverse())
    middle = base.points.mean(axis=0)
    turn = float(np.degrees(Rotation.from_matrix(error.rotation).magnitude()))
    place = float(np.linalg.norm(error.apply(middle[None])[0] - middle) / base.diagonal)
    return turn, abs(error.scale - 1.0), place


def wrapped(job: Job, lying: Similarity) -> list[str]:
    """What a wrap onto the target as placed breaks of the limits of its case. The wrap is taken
    back to where the case has its target, so its numbers are shares of the same moves: a place
    that takes the difference in size away would leave nearly nothing to divide by."""
    case = job.case
    assert case is not None and case.answer is not None
    marks = case.marks
    if marks is not None:
        marks = replace(marks, targets=lying.apply(marks.targets))
    target = case.target.moved(lying.apply(case.target.points))
    result = lying.inverse().apply(solve(replace(case, target=target, marks=marks)))
    return failures(score(case, result), limits_of(case, score(case, case.answer)))


def run(name: str, moves: int, wrap: bool) -> bool:
    started = time.perf_counter()
    work = job(name)
    base = work.base
    ready = without_specks(prepare_target(work.target))
    right = Similarity.identity()
    if work.how == "part":
        right = Finder(base, ready).seat_from(right).onto.inverse()
    given = off(right, Similarity.identity(), base)
    print(
        f"{name}: {len(base.points)} on {len(work.target.points)} vertices, built in "
        f"{time.perf_counter() - started:.0f} s; its best place is {given[0]:.1f} deg, "
        f"{100 * given[1]:.1f} % and {100 * given[2]:.1f} % off the given one",
        flush=True,
    )

    good = True
    for number, move in enumerate(MOVES[:moves]):
        away = sent(move, base.diagonal)
        started = time.perf_counter()
        fit = engine.place(base, work.target.moved(away.apply(work.target.points)), work.up).fit
        seconds = time.perf_counter() - started
        lying = fit.transform.after(away)
        turn, size, place = off(lying, right, base)
        wrong = [] if fit.how == work.how else [f"placed as {fit.how}"]
        if work.how == "part":
            wrong += ["turn"] if turn > TURN else []
            wrong += ["size"] if size > SIZE else []
            wrong += ["place"] if place > PLACE else []
            wrong += [f"{len(fit.others)} alike"] if fit.others else []
        clear = "" if fit.clear is None else f"{fit.clear:5.2f}"
        print(
            f"  size {move[1]:3.1f}: {fit.how:8} turn {turn:6.2f} deg  size {100 * size:5.2f} %  "
            f"place {100 * place:5.2f} %  misfit {fit.misfit:.3f}  next {clear:5}  "
            f"{seconds:5.1f} s  {'FAIL ' + ', '.join(wrong) if wrong else 'ok'}",
            flush=True,
        )
        good &= not wrong
        if wrap and number == 0 and work.case is not None and work.case.answer is not None:
            here = ", ".join(wrapped(work, lying)) or "nothing"
            there = ", ".join(wrapped(work, Similarity.identity())) or "nothing"
            print(f"  a wrap from there breaks {here}; from the given place {there}", flush=True)
    return good


def main() -> int:
    names = [*BUILT, *PRIVATE]
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("names", nargs="*", help=f"cases; without any, all: {', '.join(names)}")
    parser.add_argument("--moves", type=int, default=len(MOVES), help="how many moves of each")
    parser.add_argument("--wrap", action="store_true", help="say what a wrap from there breaks")
    args = parser.parse_args()
    unknown = [name for name in args.names if name not in names]
    if unknown:
        parser.error(f"no such case: {', '.join(unknown)}; there are {', '.join(names)}")
    if not private_cases(private_folder()):
        print("no private cases: only the built ones run")
        names = list(BUILT)

    results = [run(name, args.moves, args.wrap) for name in args.names or names]
    print(f"{sum(results)} of {len(results)} cases came back to their place")
    return int(not all(results))


if __name__ == "__main__":
    sys.exit(main())
