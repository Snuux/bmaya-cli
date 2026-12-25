"""Small separate parts: an eyeball rides with the skin or goes onto the eyeball of the target."""

from __future__ import annotations

import numpy as np
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.mesh import Mesh, Points, edges
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.riding import carry, riders
from bmaya_bridge.wrapping.surface import Surface

from wrapping.bulge import ball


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
