"""Close pictures of the results `stand.py --points FOLDER` saved, one row per mesh.

    uv run --with matplotlib python tests/wrapping/stand_sheet.py NAME FOLDER [FOLDER...] --out PNG
        [--views front:1 front:2.5:0.5:0.7 ...] [--rows target answer] [--up z]

A view is LOOK:ZOOM[:X:Y]: how many times closer than the whole job, and where in the picture of
the whole job the middle of the tile lies (0-1 from the left and from the bottom). Only the edges
of the polygons are drawn. White is a polygon that kept its shape, orange one stretched 1.5 times
more one way than the other, red one twice or more; blue faces look away from the camera.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / "src" / "bmaya_cli" / "maya" / "python")]

import matplotlib  # noqa: E402
import numpy as np  # noqa: E402
from bmaya_bridge.wrapping.mesh import Index, Points  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from bmaya_bridge.wrapping.evenness import Values, polygons, shear, stretch  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402

LOOKS = {
    "front": (0.0, 0.0, -1.0),
    "three": (-0.7, -0.15, -0.7),
    "side": (-1.0, 0.0, 0.0),
    "back": (0.0, 0.0, 1.0),
    "top": (0.0, -1.0, -0.02),
    "below": (0.0, 0.75, -0.66),
}
CALM, HOT = 1.15, 2.0
"""The shear where the color starts and where it is full."""
DENSE = 60000
"""With more polygons than this the edges would hide the shape, so they are left out."""
TILE_IN = 4.2
DPI = 75


@dataclass(frozen=True)
class Row:
    name: str
    points: Points
    counts: Index
    indices: Index
    shear: Values | None = None


@dataclass(frozen=True)
class View:
    """Where the camera looks: the axes of the picture and the square of it that is shown."""

    look: Points
    right: Points
    high: Points
    middle: Points
    half: float

    @classmethod
    def of(cls, spec: str, box: Points, up: int) -> View:
        name, *numbers = spec.split(":")
        zoom, x, y = [*map(float, numbers), *(1.0, 0.5, 0.5)[len(numbers) :]]
        look = np.array(LOOKS[name])
        if up == 2:
            look = look[[0, 2, 1]] * [1, -1, 1]
        look /= np.linalg.norm(look)
        right = np.cross(look, np.eye(3)[up])
        right /= np.linalg.norm(right)
        high = np.cross(right, look)
        flat = box @ np.stack([right, high], axis=1)
        low, top = flat.min(axis=0), flat.max(axis=0)
        half = 0.52 * float((top - low).max()) / zoom
        return cls(look, right, high, low + (top - low) * [x, y], half)


def draw(ax: Axes, row: Row, view: View) -> None:
    corners, colors, depths = [], [], []
    for which, faces in polygons(row.counts, row.indices):
        c = row.points[faces]
        flat = np.stack([c @ view.right, c @ view.high], axis=-1)
        near = (flat.max(axis=1) > view.middle - view.half) & (
            flat.min(axis=1) < view.middle + view.half
        )
        shown = near.all(axis=1)
        c, flat, which = c[shown], flat[shown], which[shown]
        normal = np.cross(c - c.mean(axis=1, keepdims=True), np.roll(c, -1, axis=1) - c).sum(axis=1)
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
        facing = -(normal @ view.look)
        light = np.clip(0.6 * facing + 0.4, 0.2, 1.0)[:, None]
        color = np.repeat(light, 3, axis=1)
        if row.shear is not None:
            hot = np.clip((row.shear[which] - CALM) / (HOT - CALM), 0, 1)[:, None]
            tint = np.where(hot < 0.4, [1.0, 0.75, 0.3], [1.0, 0.25, 0.2])
            color = color * (1 - hot) + light * hot * tint
        color[facing < 0] = [0.45, 0.55, 0.9]
        corners += list(flat)
        colors.append(color)
        depths.append(c.mean(axis=1) @ view.look)
    order = np.argsort(-np.concatenate(depths))
    edge = "none" if len(row.counts) > DENSE else (0, 0.05, 0.25, 0.9)
    painted = [corners[k] for k in order]
    faces_drawn = PolyCollection(
        painted, facecolors=np.concatenate(colors)[order], edgecolors=edge, linewidths=0.25
    )
    ax.add_collection(faces_drawn)
    ax.set_xlim(view.middle[0] - view.half, view.middle[0] + view.half)
    ax.set_ylim(view.middle[1] - view.half, view.middle[1] + view.half)
    ax.set_aspect("equal")
    ax.axis("off")


def rows_of(name: str, folders: list[Path], wanted: list[str]) -> tuple[list[Row], Points]:
    """The rows of the sheet, and the points of the job that every tile is framed by."""
    held = np.load(folders[0] / f"{name}.npz")
    rest, counts, indices = held["points"], held["counts"], held["indices"]

    def result(label: str, points: Points) -> Row:
        most, least, _ = stretch(rest, points, counts, indices)
        return Row(label, points, counts, indices, shear(most, least))

    rows = []
    if "base" in wanted:
        rows.append(Row("base", rest, counts, indices))
    if "target" in wanted:
        triangles = held["target_triangles"]
        threes = np.full(len(triangles), 3)
        rows.append(Row("target", held["target_points"], threes, triangles.ravel()))
    if "answer" in wanted and "answer" in held.files:
        rows.append(result("answer", held["answer"]))
    results = [result(folder.name, np.load(folder / f"{name}.npz")["result"]) for folder in folders]
    box = np.concatenate([row.points[held["changing"]] for row in results])
    return rows + results, box


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("name")
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--views", nargs="+", default=["front:1", "three:1", "side:1"])
    parser.add_argument("--rows", nargs="*", default=["target", "answer"])
    parser.add_argument("--up", choices=("y", "z"), default="y")
    args = parser.parse_args()

    rows, box = rows_of(args.name, args.folders, args.rows)
    size = (TILE_IN * len(args.views), TILE_IN * len(rows))
    figure, tiles = plt.subplots(len(rows), len(args.views), figsize=size, squeeze=False)
    for line, row in zip(tiles, rows, strict=True):
        for tile, spec in zip(line, args.views, strict=True):
            draw(tile, row, View.of(spec, box, "xyz".index(args.up)))
            tile.set_title(f"{args.name}: {row.name}, {spec}", fontsize=9)
    figure.tight_layout()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.out, dpi=DPI)
    print(args.out)


if __name__ == "__main__":
    main()
