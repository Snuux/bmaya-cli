"""Small separate parts: an eyeball rides with the skin or goes onto the eyeball of the target."""

from __future__ import annotations

import numpy as np
import pytest
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Mesh, Points, edges
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.quality import measure
from bmaya_bridge.wrapping.riding import carry, riders, twins
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball
from wrapping.stand_shapes import tube


def together(*parts: tuple[Net, Points]) -> Net:
    """One net of separate parts, each at its own points."""
    starts = np.cumsum([0, *(len(points) for _, points in parts[:-1])])
    return Net.of(
        np.concatenate([points for _, points in parts]),
        np.concatenate([net.counts for net, _ in parts]),
        np.concatenate([net.indices + start for (net, _), start in zip(parts, starts)]),  # noqa: B905
    )


def with_eye() -> tuple[Net, np.ndarray]:
    skin, eye = ball(8), ball(3)
    base = together((skin, skin.points), (eye, 0.15 * eye.points + [0.0, 0.0, 0.95]))
    return base, np.arange(len(skin.points), len(base.points))


def test_an_eye_rides_with_the_skin_and_keeps_its_shape() -> None:
    base, eye = with_eye()
    target = ball(20).mesh
    target = target.moved(target.points * [1.3, 1.1, 1.0] + [0.0, 0.0, 0.1])

    laid = lay(base, Surface(target))

    ends = edges(ball(3).mesh)
    grown = lengths(laid.points[eye], ends) / lengths(base.points[eye], ends)
    assert np.isclose(grown.max(), grown.min())
    assert np.allclose(laid.points[eye].mean(axis=0), [0.0, 0.0, 1.05], atol=0.03)
    assert [len(part) for part in laid.riding] == [len(eye)]


def test_an_eye_goes_onto_the_eye_of_the_target_and_the_skin_does_not() -> None:
    base, eye = with_eye()
    skin, own = ball(20), ball(12)
    there = [0.05, 0.0, 1.0]
    target = together((skin, skin.points), (own, 0.16 * own.points + there))

    laid = lay(base, Surface(target.mesh))

    assert np.allclose(np.linalg.norm(laid.points[eye] - there, axis=1), 0.16, atol=0.004)
    assert np.allclose(np.linalg.norm(laid.points[: eye[0]], axis=1), 1.0, atol=0.004)
    assert laid.riding == []


def test_an_eye_that_a_morph_leaves_in_place_does_not_follow_the_skin() -> None:
    base, eye = with_eye()
    grown = base.points.copy()
    grown[: eye[0]] *= [1.0, 1.0, 1.15]

    laid = lay(base, Surface(base.mesh.moved(grown)), morph=True)

    assert np.allclose(laid.points[eye], base.points[eye], atol=1e-9)
    assert not np.allclose(laid.points[: eye[0]], base.points[: eye[0]], atol=0.05)


def test_only_a_part_beside_the_skin_rides() -> None:
    skin, part = ball(8), ball(3)
    size = 0.15 * part.points
    beside = together((skin, skin.points), (part, size + [0.0, 0.0, 0.95]))
    hand = together((skin, skin.points), (part, size * [1, 1, 3] + [0.0, 0.0, 1.45]))
    assert [len(own) for own in riders(beside.mesh)] == [len(part.points)]
    assert riders(hand.mesh) == []


def test_many_locks_are_the_model_itself() -> None:
    skin, lock = ball(8), ball(3)
    places = skin.points[:: len(skin.points) // 24]
    locks = [(lock, 0.15 * lock.points + place) for place in places]
    assert riders(together((skin, skin.points), *locks).mesh) == []


def lock(turn: float, long: float, rows: int) -> tuple[Net, Points]:
    """A flat tube that hangs from the rim of the unit ball, `long` from top to bottom."""
    grid, quads = tube(8, rows)
    out = 1.0 + 0.02 * grid[:, 2]
    across = 0.08 * grid[:, 0]
    s, c = np.sin(turn), np.cos(turn)
    points = [out * s + across * c, -long * (1.0 - grid[:, 1]), out * c - across * s]
    return Net.of(grid, np.full(len(quads), 4), np.ravel(quads)), np.stack(points, axis=1)


def with_locks(
    long: float, rows: int, lean: float = 0.0, turns: tuple[float, ...] = (0.0, 0.25, 0.5, 2.0)
) -> Net:
    skin = ball(8)
    locks = [lock(turn, long, rows) for turn in turns]
    leant = [(net, points + np.outer(lean * points[:, 1] ** 2, [1, 0, 0])) for net, points in locks]
    return together((skin, skin.points), *leant)


def test_a_lock_is_paired_with_the_lock_that_starts_where_it_does() -> None:
    base, target = with_locks(0.8, 6), with_locks(1.6, 20, lean=0.3)
    skin = len(ball(8).points)
    parts = [skin + 56 * k + np.arange(56) for k in range(4)]

    found = twins(base.mesh, parts, target.mesh)

    there = [np.unique(target.mesh.triangles[own]) for own in found]
    assert [(own.min() - skin) // 168 for own in there] == [0, 1, 2, 3]
    assert [len(own) for own in there] == [168] * 4


def test_a_lock_grows_evenly_along_its_own_lock_and_stays_at_the_cap() -> None:
    base, target = with_locks(0.8, 6), with_locks(1.6, 20, lean=0.3)
    skin = len(ball(8).points)

    laid = lay(base, Surface(target.mesh))

    assert laid.riding == []
    for k in range(4):
        rows = laid.points[skin + 56 * k + np.arange(56)].reshape(7, 8, 3)
        middle = rows.mean(axis=1)
        steps = np.linalg.norm(np.diff(middle, axis=0), axis=1)
        assert middle[-1, 1] == pytest.approx(0.0, abs=0.02)
        assert middle[0, 1] == pytest.approx(-1.6, abs=0.04)
        assert steps.max() < 1.3 * steps.min()


def test_a_lock_without_a_twin_keeps_its_shape_and_stays_at_the_cap() -> None:
    around = tuple(np.linspace(0.0, 2 * np.pi, 16, endpoint=False))
    base = with_locks(0.8, 6, turns=around)
    paired = with_locks(1.6, 20, lean=0.3, turns=around[:-1])
    strand, hanging = lock(around[-1], 1.6, 20)
    off = hanging + 0.25 * np.array([np.sin(around[-1]), 0.0, np.cos(around[-1])])
    target = together((paired, paired.points), (strand, off))
    skin = len(ball(8).points)
    alone = skin + 56 * 15 + np.arange(56)

    laid = lay(base, Surface(target.mesh)).points

    ends = base.sides[np.isin(base.sides, alone).all(axis=1)]
    assert np.allclose(lengths(laid, ends), lengths(base.points, ends), rtol=0.05)
    top = alone[base.points[alone, 1] > -0.01]
    assert np.linalg.norm(laid[top] - base.points[top], axis=1).max() < 0.05
    assert laid[skin + np.arange(56), 1].min() < -1.4


def test_locks_on_a_target_without_locks_are_reported() -> None:
    around = tuple(np.linspace(0.0, 2 * np.pi, 16, endpoint=False))
    base = with_locks(1.6, 6, turns=around)
    lump = Surface(ball(20).mesh.moved(1.1 * ball(20).points))
    same = Surface(with_locks(1.6, 20, turns=around).mesh)

    found = measure(base, base.points, lump).problems
    assert {"kind": "parts", "parts": 16, "matched": 0} in found
    assert "parts" not in {problem["kind"] for problem in measure(base, base.points, same).problems}


def test_a_cap_ends_where_the_other_ends_under_the_locks_around_its_rim() -> None:
    around = tuple(np.linspace(0.0, 2 * np.pi, 16, endpoint=False))

    def cap(grown: float, hem: float) -> Net:
        grid, quads = tube(32, 12)
        high = hem + (1.45 - hem) * grid[:, 1]
        out = np.cos(high)
        points = grown * np.stack([out * grid[:, 0], np.sin(high), out * grid[:, 2]], axis=1)
        locks = [lock(turn, 0.8, 6) for turn in around]
        shift = np.array([0.0, 0.1, 0.0])
        skin = Net.of(points, np.full(len(quads), 4), np.ravel(quads))
        return together((skin, points), *((net, there + shift) for net, there in locks))

    base = cap(0.98, 0.05)

    laid = lay(base, Surface(cap(1.0, -0.05).mesh)).points

    assert np.allclose(laid[:32, 1], np.sin(-0.05), atol=0.005)


def test_a_brow_follows_the_bend_of_the_skin() -> None:
    """One turn for the whole part would lift its ends off a skin that bends."""
    along = np.linspace(-1.0, 1.0, 41)
    grid = np.array([[x, 0.0, z] for x in along for z in along[::4]])
    corners = np.arange(len(grid)).reshape(len(along), -1)
    near, far = corners[:-1, :-1].ravel(), corners[1:, 1:].ravel()
    halves = [[near, corners[:-1, 1:].ravel(), far], [near, far, corners[1:, :-1].ravel()]]
    bent = grid + np.outer(0.4 * grid[:, 0] ** 2, [0.0, 1.0, 0.0])
    brow = np.array([[x, 0.02, 0.0] for x in np.linspace(-0.5, 0.5, 11)])
    skin = np.arange(len(grid))
    part = np.arange(len(grid), len(grid) + len(brow))
    rest = Mesh(np.concatenate([grid, brow]), np.concatenate([np.stack(h, axis=1) for h in halves]))

    moved = carry(rest, np.concatenate([bent, brow]), part, skin)[:, :2]

    assert np.allclose(moved[:, 1] - 0.4 * moved[:, 0] ** 2, 0.02, atol=0.006)


def lengths(points: Points, ends: np.ndarray) -> np.ndarray:
    return np.asarray(np.linalg.norm(points[ends[:, 0]] - points[ends[:, 1]], axis=1))
