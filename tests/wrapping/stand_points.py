"""How well the wrap finds the named places of a body and a hand by itself, on the stand's cases.

    uv run python tests/wrapping/stand_points.py [NAMES...] [--draw FOLDER]

A pair is right when its place on the target is where the answer puts the base's place. A place on
the base is right when it is the anatomical one: known for the built shapes, and for a private case
from `landmarks.json` beside it ({case: {name: base vertex}}, picked by hand). The worst outcome is
a pair that is wrong and sure; the last line counts those.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src" / "bmaya_cli" / "maya" / "python")]

import numpy as np  # noqa: E402
from bmaya_bridge.wrapping.landmarks import KINDS, Matched, Reading, match  # noqa: E402
from bmaya_bridge.wrapping.mesh import Points  # noqa: E402
from bmaya_bridge.wrapping.points import CHECK_BELOW  # noqa: E402

from wrapping import body, heads_and_hands  # noqa: E402
from wrapping.stand import load, private_cases, private_folder  # noqa: E402
from wrapping.stand_score import Case  # noqa: E402
from wrapping.stand_shapes import CASES  # noqa: E402

LIMITS = {
    "body": {
        # shares of the body's height; in centimeters on a body of 170 cm
        "crown": 0.018,  # 3 cm: the top of a skull is flat, a mark slides 20 degrees round it
        "hand": 0.006,  # 1 cm: the width of a fingertip, the hand is still led to the hand
        "wrist": 0.008,  # 1.4 cm: a quarter of the wrist's width, a visible twist of the forearm
        "elbow": 0.012,  # 2 cm: a quarter of the elbow's width
        "shoulder": 0.018,  # 3 cm: the deltoid is a 10 cm dome without a sharp place
        "hip": 0.018,  # 3 cm: the same for the outside of a thigh
        "knee": 0.016,  # 2.8 cm: a quarter of the knee's width, half a kneecap
        "ankle": 0.010,  # 1.8 cm: a quarter of the ankle's width
        "heel": 0.009,  # 1.5 cm: half the radius of the heel's ball
        "toe": 0.006,  # 1 cm: half a big toe's width
    },
    "hands": {
        # shares of the hand's length from the wrist to the longest fingertip, 19 cm
        "tip": 0.022,  # 0.4 cm: half a finger's radius, past it the tip sits on the side
        "web": 0.035,  # 0.65 cm: the skin between two fingers is a saddle about 1.3 cm wide
        "wrist": 0.08,  # 1.5 cm: a quarter of the wrist's width
    },
}


@dataclass(frozen=True)
class Row:
    case: str
    kind: str
    name: str
    sure: float
    limit: float
    off: float | None
    """How far the pair is from the answer, in units of the body's height or the hand's length."""
    base_off: float | None
    """How far the base's place is from the anatomical one, the same units."""

    @property
    def wrong(self) -> bool:
        return max(self.off or 0.0, self.base_off or 0.0) > self.limit


def limit_of(kind: str, name: str) -> float:
    words = name.split("_")
    return next(LIMITS[kind][word] for word in words if word in LIMITS[kind])


def unit_of(kind: str, case: Case, found: Matched) -> float:
    """The body's height, or the hand's length, on the base."""
    points = case.points
    if kind == "body":
        feet = 0.5 * (points[found.pairs["toe_l"].base] + points[found.pairs["toe_r"].base])
        return float(np.linalg.norm(points[found.pairs["crown"].base] - feet))
    tips = [pair.base for name, pair in found.pairs.items() if "_tip" in name]
    wrists = [pair.base for name, pair in found.pairs.items() if name.startswith("wrist")]
    ways = np.linalg.norm(points[tips][:, None] - points[wrists][None], axis=2)
    return float(ways.max())


def grown(case: Case) -> float:
    """How many times bigger the answer is than the base."""
    assert case.answer is not None
    first, second = case.sides.T
    rest = np.linalg.norm(case.points[first] - case.points[second], axis=1)
    now = np.linalg.norm(case.answer[first] - case.answer[second], axis=1)
    return float(np.median(now / np.maximum(rest, 1e-30)))


def built_truth(name: str, kind: str) -> dict[str, Points]:
    """Where the named places of a built base really are."""
    if kind == "hands" and name.startswith("hand"):
        out = {}
        for finger, (knuckle, tip, radius) in zip(  # noqa: B905
            ("little", "ring", "middle", "index", "thumb"), heads_and_hands.FINGERS
        ):
            axis = np.asarray(tip) - np.asarray(knuckle)
            out[f"{finger}_tip"] = np.asarray(tip) + radius * axis / np.linalg.norm(axis)
        return out
    if kind == "body" and name.startswith("body"):
        out = {"crown": np.array([0.0, 1.82, 0.0])}
        for side, sign in (("l", 1.0), ("r", -1.0)):
            flip = np.array([sign, 1.0, 1.0])
            out[f"toe_{side}"] = flip * [0.1, 0.04, 0.172]
            out[f"heel_{side}"] = flip * [0.1, 0.05, -0.062]
            knuckle, tip = (np.asarray(end) for end in body.FINGERS[1])
            axis = (tip - knuckle) / np.linalg.norm(tip - knuckle)
            out[f"hand_{side}"] = flip * (tip + body.FINGER_RADIUS * axis)
        return out
    return {}


def measure(name: str, case: Case, truth: dict[str, int]) -> tuple[list[Row], dict[str, Matched]]:
    rows, found = [], {}
    base, target = Reading(case.base), Reading(case.target)
    for kind in KINDS:
        try:
            matched = match(base, target, kind)
        except ValueError:
            continue
        if not matched.pairs:
            continue
        found[kind] = matched
        unit = unit_of(kind, case, matched)
        known = built_truth(name, kind)
        scale = grown(case) if case.answer is not None else 1.0
        for point, pair in matched.pairs.items():
            off = base_off = None
            if case.answer is not None and not (case.loose is not None and case.loose[pair.base]):
                off = float(np.linalg.norm(pair.target - case.answer[pair.base])) / (unit * scale)
            at = case.points[pair.base]
            if point in known:
                base_off = float(np.linalg.norm(at - known[point])) / unit
            elif point in truth:
                base_off = float(np.linalg.norm(at - case.points[truth[point]])) / unit
            rows.append(Row(name, kind, point, pair.sure, limit_of(kind, point), off, base_off))
    return rows, found


def text(row: Row) -> str:
    def share(value: float | None) -> str:
        return f"{'':>9}" if value is None else f"{value / row.limit:9.2f}"

    flags = []
    if row.wrong:
        flags.append("WRONG AND SURE" if row.sure >= CHECK_BELOW else "wrong, to check")
    elif row.sure < CHECK_BELOW:
        flags.append("to check")
    measured = f"{share(row.off)}{share(row.base_off)}"
    return f"{row.case:18}{row.kind:7}{row.name:18}{row.sure:6.2f}{measured}  {' '.join(flags)}"


def draw(name: str, case: Case, found: dict[str, Matched], folder: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    up = int(np.argmax(np.ptp(case.points, axis=0)))
    across = [axis for axis in range(3) if axis != up]
    for kind, matched in found.items():
        at = np.array([case.points[pair.base] for pair in matched.pairs.values()])
        to = np.array([pair.target for pair in matched.pairs.values()])
        figure, axes = plt.subplots(2, 2, figsize=(22, 22))
        for row, (cloud, spots) in enumerate(((case.points, at), (case.target.points, to))):
            if kind == "hands":
                near = np.linalg.norm(cloud[:, None] - spots[None], axis=2).min(axis=1)
                cloud = cloud[near < 0.6 * np.ptp(spots, axis=0).max()]
            thin = cloud[:: max(1, len(cloud) // 60000)]
            for column, side in enumerate(across):
                axis = axes[row][column]
                axis.scatter(thin[:, side], thin[:, up], s=0.4, c="#999999")
                for (point, pair), spot in zip(matched.pairs.items(), spots):  # noqa: B905
                    color = "green" if pair.sure >= CHECK_BELOW else "red"
                    axis.scatter([spot[side]], [spot[up]], s=25, c=color)
                    axis.annotate(f"{point} {pair.sure:.2f}", (spot[side], spot[up]), fontsize=7)
                axis.set_aspect("equal")
                axis.set_title(f"{name} {kind}: {'base' if row == 0 else 'target'}")
        figure.savefig(folder / f"{name}-{kind}.png", dpi=60, bbox_inches="tight")
        plt.close(figure)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("names", nargs="*", help="cases; without any, all of them")
    parser.add_argument("--draw", type=Path, metavar="FOLDER", help="a picture of every case")
    args = parser.parse_args()
    folder = private_folder()
    private = private_cases(folder)
    checked_file = folder / "landmarks.json"
    checked = json.loads(checked_file.read_text(encoding="utf8")) if checked_file.exists() else {}
    jobs = {name: None for name in CASES} | private
    if args.draw:
        args.draw.mkdir(parents=True, exist_ok=True)

    print(f"{'case':18}{'kind':7}{'place':18}{'sure':>6}{'pair':>9}{'base':>9}  (1 is the limit)")
    rows: list[Row] = []
    for name in args.names or list(jobs):
        entry = jobs[name]
        case = CASES[name]() if entry is None else load(folder, entry)
        found_rows, found = measure(name, case, checked.get(name, {}))
        if not found_rows:
            print(f"{name:18}neither a body nor a hand found on both")
            continue
        for kind, matched in found.items():
            if matched.fused:
                print(f"{name:18}{kind:7}fused on the target: {', '.join(matched.fused)}")
        for row in found_rows:
            print(text(row), flush=True)
        if args.draw:
            draw(name, case, found, args.draw)
        rows += found_rows

    known = [row for row in rows if row.off is not None or row.base_off is not None]
    sure = [row for row in known if row.sure >= CHECK_BELOW]
    wrong = [row for row in sure if row.wrong]
    missed = [row for row in known if row.sure < CHECK_BELOW and not row.wrong]
    print(
        f"{len(rows)} pairs, {len(known)} with a known answer: {len(sure)} sure, "
        f"{len(wrong)} of them wrong ({100 * len(wrong) / max(len(sure), 1):.1f} %); "
        f"{len(missed)} right but left to check"
    )
    return int(bool(wrong))


if __name__ == "__main__":
    sys.exit(main())
