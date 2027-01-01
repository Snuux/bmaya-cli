"""Which parts of a mesh are inside each other, and which only touch."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.insidecheck import Surfaces
from bmaya_bridge.insiderows import Entry, entries, news

GRID = 6


def box(low: tuple[float, ...], high: tuple[float, ...], cuts: int = GRID) -> tuple:
    """A closed box whose sides are grids, facing out."""
    spots, triangles = [], []
    for axis in range(3):
        for end in (0, 1):
            start = len(spots) * (cuts + 1) ** 2
            u, v = np.meshgrid(*[np.linspace(0, 1, cuts + 1)] * 2, indexing="ij")
            side = np.empty((u.size, 3))
            side[:, axis] = end
            side[:, (axis + 1) % 3], side[:, (axis + 2) % 3] = u.ravel(), v.ravel()
            spots.append(side)
            for i in range(cuts):
                for j in range(cuts):
                    a = start + i * (cuts + 1) + j
                    quad = [a, a + cuts + 1, a + cuts + 2, a + 1]
                    quad = quad if end else quad[::-1]
                    triangles += [[quad[0], quad[1], quad[2]], [quad[0], quad[2], quad[3]]]
    points, which = np.unique(np.concatenate(spots).round(9), axis=0, return_inverse=True)
    low, high = np.array(low, float), np.array(high, float)
    return low + points * (high - low), which.ravel()[np.array(triangles)]


def together(*parts: tuple) -> tuple[np.ndarray, np.ndarray]:
    points = np.concatenate([part[0] for part in parts])
    starts = np.cumsum([0] + [len(part[0]) for part in parts])
    return points, np.concatenate([part[1] + at for part, at in zip(parts, starts, strict=False)])


def told(points: np.ndarray, triangles: np.ndarray) -> list[Entry]:
    mesh = Surfaces(points, triangles)
    return entries(mesh, mesh.look(points), points)


def hand() -> tuple[np.ndarray, np.ndarray]:
    """One closed skin 20 long, 2 thick and 2 wide: a palm up to x = 10, then a finger."""
    points, triangles = box((0, 0, 0), (1, 1, 1), 20)
    return points * (20, 2, 2), triangles


def curled(points: np.ndarray, deep: float) -> np.ndarray:
    """The finger turned right back over the palm, 1 above it, its tip bent down to the palm and
    `deep` into it."""
    gap = 1.0
    along = points[:, 0] - 10
    turn = np.clip(along, 0, 4) / 4 * np.pi
    rest = np.maximum(along - 4, 0)
    lift = points[:, 1] - 2 - gap / 2
    out = points.copy()
    bent = along > 0
    out[:, 0] = np.where(bent, 10 + np.sin(turn) * -lift + np.cos(turn) * rest, points[:, 0])
    out[:, 1] = np.where(bent, 2 + gap / 2 + np.cos(turn) * lift, points[:, 1])
    tip = np.maximum(points[:, 0] - 17, 0) / 3
    out[:, 1] -= (gap + deep) * tip
    return out


def test_a_fingertip_in_the_palm_is_found_with_its_depth() -> None:
    points, triangles = hand()
    names = ["palm" if x <= 10 else "finger" for x in points[:, 0]]
    mesh = Surfaces(points, triangles)
    posed = curled(points, 0.8)

    found = entries(mesh, news(mesh, mesh.look(points), mesh.look(posed)), posed, names)
    assert set(found[0].parts) == {"finger", "palm"}
    assert found[0].depth == pytest.approx(0.8, abs=0.1)
    gap = np.linalg.norm(found[0].at - found[0].out)
    assert gap == pytest.approx(found[0].depth)


def test_a_finger_that_only_lies_on_the_palm_is_not_named() -> None:
    points, triangles = hand()
    mesh = Surfaces(points, triangles)
    for deep in (-0.3, 0.0, 0.005):
        posed = curled(points, deep)
        assert entries(mesh, mesh.look(posed), posed) == [], deep


def test_boxes_side_by_side_only_touch() -> None:
    assert told(*together(box((0, 0, 0), (1, 1, 1)), box((1, 0, 0), (2, 1, 1)))) == []
    assert told(*together(box((0, 0, 0), (1, 1, 1)), box((1, 0.3, 0.2), (2, 1.3, 1.2)))) == []


@pytest.mark.parametrize("scale", [0.01, 1.0, 100.0])
def test_the_unit_does_not_change_the_verdict(scale: float) -> None:
    points, triangles = together(box((0, 0, 0), (1, 1, 1)), box((0.9, 0.2, 0.2), (2, 0.7, 0.7)))
    found = told(points * scale, triangles)
    assert len(found) == 1
    assert found[0].depth == pytest.approx(0.1 * scale, rel=0.05)
    assert found[0].shells[0] != found[0].shells[1]


def test_bars_that_cross_without_a_vertex_inside_are_found() -> None:
    found = told(*together(box((0, 0, 0), (9, 1, 1), 1), box((4, -4, 0.2), (4.5, 5, 0.7), 1)))
    assert len(found) == 1
    assert 0.1 < found[0].depth <= 0.6


def test_a_piece_inside_all_over_is_whole() -> None:
    found = told(*together(box((0, 0, 0), (4, 4, 4)), box((1, 1, 1), (2, 2, 2))))
    assert [entry.whole for entry in found] == [True]
    assert found[0].depth == pytest.approx(2.0, abs=0.1)


def test_an_eye_that_turns_in_its_head_is_no_news() -> None:
    head, eye = box((0, 0, 0), (4, 4, 4)), box((3, 1, 1), (4.4, 2.4, 2.4))
    points, triangles = together(head, eye)
    mesh = Surfaces(points, triangles)
    rest = mesh.look(points)
    assert len(entries(mesh, rest, points)) == 1

    own = np.arange(len(points)) >= len(head[0])
    middle = points[own].mean(axis=0)
    turn = np.array([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    posed = points.copy()
    posed[own] = (points[own] - middle) @ turn + middle
    assert entries(mesh, news(mesh, rest, mesh.look(posed)), posed) == []

    posed[own] = points[own] - (1.6, 0, 0)
    assert len(entries(mesh, news(mesh, rest, mesh.look(posed)), posed)) == 1


def sheet(size: float, height: float, cuts: int = 8) -> tuple[np.ndarray, np.ndarray]:
    points, triangles = box((0, 0, 0), (size, size, 1), cuts)
    top = (points[triangles][:, :, 2] == 1).all(axis=1)
    used, which = np.unique(triangles[top], return_inverse=True)
    flat = points[used]
    flat[:, 2] = height
    return flat, which.reshape(-1, 3)


def test_open_sheets_give_no_false_alarm() -> None:
    assert told(*sheet(4, 0)) == []
    assert told(*together(sheet(4, 0), sheet(4, 0.5))) == []
    # The sheet covers the box like a shirt: the box is not inside it.
    assert told(*together(box((1, 1, -3), (3, 3, -0.2)), sheet(4, 0))) == []


def test_a_sheet_that_a_body_goes_through_is_told() -> None:
    points, triangles = together(box((1, 1, -3), (3, 3, 0.2)), sheet(4, 0))
    found = told(points, triangles)
    assert len(found) == 1
    assert found[0].depth > 0.1


def tube(radius: float, low: float, high: float) -> tuple[np.ndarray, np.ndarray]:
    around, rings = 24, 12
    turns = 2 * np.pi * np.arange(around) / around
    ring = np.stack([radius * np.cos(turns), np.zeros(around), radius * np.sin(turns)], axis=1)
    points = np.concatenate([ring + (0, y, 0) for y in np.linspace(low, high, rings)])
    triangles = []
    for i in range(rings - 1):
        for j in range(around):
            a, b = i * around + j, i * around + (j + 1) % around
            triangles += [[a, a + around, b], [b, a + around, b + around]]
    return points, np.array(triangles)


def test_a_limb_cut_off_still_has_an_inside() -> None:
    limb = tube(1.0, 0, 10)
    found = told(*together(limb, box((0.5, 4, -0.3), (2, 5, 0.3))))
    assert len(found) == 1
    assert found[0].depth == pytest.approx(0.5, abs=0.15)


def test_a_sleeve_round_an_arm_is_cloth() -> None:
    arm, sleeve = tube(1.0, 0, 10), tube(1.2, 2, 8)
    assert told(*together(arm, sleeve)) == []
    points, triangles = together(arm, sleeve)
    dent = (np.arange(len(points)) >= len(arm[0])) & (points[:, 0] > 1.1)
    dent &= np.abs(points[:, 1] - 5) < 1
    points[dent] -= (0.5, 0, 0)
    found = told(points, triangles)
    assert len(found) == 1
    assert found[0].depth == pytest.approx(0.3, abs=0.1)


def test_a_box_inside_out_is_read_as_a_box() -> None:
    first, second = box((0, 0, 0), (1, 1, 1)), box((0.9, 0.2, 0.2), (2, 0.7, 0.7))
    found = told(*together((first[0], first[1][:, ::-1]), second))
    assert [entry.depth for entry in found] == [pytest.approx(0.1, rel=0.05)]


def test_two_sleeves_through_each_other_are_one_place() -> None:
    one, two = tube(1.0, 0, 6), tube(1.0, 0, 6)
    found = told(*together(one, (two[0] + (1.7, 0.1, 0.05), two[1])))
    assert len(found) == 1
    assert found[0].at_least
    assert 0.02 < found[0].depth < 0.35
