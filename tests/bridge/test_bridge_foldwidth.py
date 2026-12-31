"""The passage of skin from one bone of a limb to the next, on a straight tube and on a body."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge import foldwidth
from bmaya_bridge.foldwidth import Field, Limb, Side

RINGS = 41
ROUND = 12
RADIUS = 2.0


def tube(size: float = 1.0) -> tuple[Limb, np.ndarray, np.ndarray]:
    """Two bones along x that meet at 0; the limb folds toward z. Rings half a unit apart."""
    turns = 2.0 * np.pi * np.arange(ROUND) / ROUND
    along = np.linspace(-10.0, 10.0, RINGS)
    points = np.array(
        [(x, RADIUS * np.cos(turn), RADIUS * np.sin(turn)) for x in along for turn in turns]
    )
    triangles = []
    for ring in range(RINGS - 1):
        for side in range(ROUND):
            one, other = ring * ROUND + side, ring * ROUND + (side + 1) % ROUND
            triangles += [(one, other, one + ROUND), (other, other + ROUND, one + ROUND)]
    start, at, end = (np.array([x, 0.0, 0.0]) * size for x in (-10.0, 0.0, 10.0))
    limb = Limb(start, at, end, np.array([0, 0, 1.0]), [(start, at)], [(at, end)], [])
    return limb, points * size, np.array(triangles)


def field_of(size: float = 1.0) -> Field:
    limb, points, triangles = tube(size)
    return foldwidth.field(limb, points, triangles, foldwidth.outward(points, triangles))


@pytest.mark.parametrize(("up", "down"), [(1.0, 1.0), (0.3, 2.0), (2.5, 0.4), (0.05, 0.05)])
def test_the_curve_is_smooth(up: float, down: float) -> None:
    """From 0 to 1 over the two widths, a half at the middle, level at the ends, no corner."""
    along = np.linspace(-up - 0.5, down + 0.5, 20001)
    share = foldwidth.passage(along, np.float64(up), np.float64(down))
    assert share[along <= -up].max() == 0.0 and share[along >= down].min() == 1.0
    assert abs(np.interp(0.0, along, share) - 0.5) < 1e-6
    slope = np.gradient(share, along)
    assert slope.min() > -1e-9, "the share goes back"
    middle = np.interp(0.0, along, slope)
    assert middle > 0.5 * (up + down) ** -1, "the share stands still in the middle"
    widest = np.abs(np.diff(slope)).max()
    assert widest < 0.02 * slope.max(), f"a corner of {widest}"


def test_a_ring_gets_one_weight_and_the_sides_pass_evenly() -> None:
    found = field_of()
    assert found.radius == pytest.approx(RADIUS, rel=0.03)
    alike = foldwidth.shares(found, Side(1.0, 1.0), Side(1.0, 1.0)).reshape(RINGS, ROUND)
    assert np.ptp(alike, axis=1).max() < 1e-9

    share = foldwidth.shares(found, Side(2.0, 2.0), Side(0.5, 0.5)).reshape(RINGS, ROUND)
    inside, outside = ROUND // 4, 3 * ROUND // 4
    counts = [
        int(((share[:, side] > 0) & (share[:, side] < 1)).sum()) for side in (inside, outside)
    ]
    assert counts[0] * 3 < counts[1], counts
    ring = share[RINGS // 2 - 3]
    round_it = np.concatenate([ring[outside:], ring[: inside + 1]])
    assert (np.diff(round_it) <= 1e-12).all(), "the weight goes up and down round the limb"


def test_the_same_numbers_on_another_size() -> None:
    sides = Side(1.2, 0.7, 0.2), Side(0.6, 0.5, -0.1)
    small, large = (foldwidth.shares(field_of(size), *sides) for size in (1.0, 40.0))
    assert np.abs(small - large).max() < 1e-9
    assert field_of(40.0).radius == pytest.approx(40.0 * field_of().radius)


@pytest.mark.parametrize(
    ("outer", "inner"),
    [
        (Side(1.0, 1.0), Side(1.0, 1.0)),
        (Side(2.0, 1.0, 0.3), Side(0.7, 0.6, -0.2)),
        (Side(0.6, 0.9, -0.4), Side(1.8, 1.5, 0.0)),
    ],
)
def test_the_passage_is_read_back(outer: Side, inner: Side) -> None:
    found = field_of()
    share = foldwidth.shares(found, outer, inner)
    read = foldwidth.read(found, 1.0 - share, share, tube()[0], sided=True)
    assert read is not None and read.off < 0.005
    assert np.abs(foldwidth.shares(found, read.outer, read.inner) - share).max() < 0.02
    assert read.outer.shift == pytest.approx(outer.shift, abs=0.05)
    assert foldwidth.read(found, 0.0 * share, 0.0 * share, tube()[0], sided=True) is None


def test_skin_of_another_limb_is_left_alone() -> None:
    limb, points, triangles = tube()
    beside = (np.array([-10.0, 5.0, 0.0]), np.array([10.0, 5.0, 0.0]))
    both = np.concatenate([points, points + [0.0, 5.0, 0.0]])
    faces = np.concatenate([triangles, triangles + len(points)])
    found = foldwidth.field(
        limb._replace(others=[beside]), both, faces, foldwidth.outward(both, faces)
    )
    assert found.own[: len(points)].min() > 0.2 and found.own[len(points) :].max() == 0.0


def rows(*lines: list[float]) -> np.ndarray:
    return np.array(lines, float)


def test_only_the_two_bones_change() -> None:
    """Columns: a stranger, the upper bone, its twist joint, the lower bone."""
    before = rows([0.4, 0.2, 0.1, 0.3], [1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0])
    share, own = np.array([0.5, 0.5, 0.25]), np.ones(3)
    after = foldwidth.laid(before, [2, 1], [3], share, own, 4).weights
    assert (after[:, 0] == before[:, 0]).all() and (after[1] == before[1]).all()
    assert after.sum(axis=1) == pytest.approx(1.0)
    assert after[0, 3] == pytest.approx(0.3) and after[0, 1:3] == pytest.approx([0.2, 0.1])
    # Nothing says how the upper bone divides a vertex it did not hold: the nearest joint has it.
    assert after[2] == pytest.approx([0.0, 0.0, 0.75, 0.25])

    half = foldwidth.laid(before, [2, 1], [3], share, np.full(3, 0.5), 4).weights
    assert half[2, 3] == pytest.approx(0.625)


def test_no_vertex_gets_more_influences_than_it_may_have() -> None:
    """Columns: three strangers, the upper bone, its twist joint, the lower bone."""
    before = rows([0.2, 0.2, 0.2, 0.0, 0.0, 0.4], [0.2, 0.2, 0.0, 0.2, 0.1, 0.3])
    laid = foldwidth.laid(before, [4, 3], [5], np.array([0.3, 0.6]), np.ones(2), 4)
    assert (laid.weights > 0.0).sum(axis=1).tolist() == [4, 5], "the second had five already"
    assert laid.full.tolist() == [True, False] and laid.weights[0, 4] == pytest.approx(0.4)
    more = foldwidth.laid(before, [4, 3], [5], np.array([0.3, 0.6]), np.ones(2), 5)
    assert (more.weights[0] > 0.0).sum() == 5 and not more.full.any()
    assert laid.weights.sum(axis=1) == pytest.approx(1.0)
