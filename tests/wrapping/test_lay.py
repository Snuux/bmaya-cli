"""The parts of the solver, each on the smallest mesh that shows its rule."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pytest
from bmaya_bridge.wrapping.asked import Marks, Masks
from bmaya_bridge.wrapping.borders import Borders, hems, rims
from bmaya_bridge.wrapping.cells import Cells
from bmaya_bridge.wrapping.corners import corners
from bmaya_bridge.wrapping.evenness import spread_of
from bmaya_bridge.wrapping.facing import Facing
from bmaya_bridge.wrapping.lay import lay
from bmaya_bridge.wrapping.layers import through
from bmaya_bridge.wrapping.levels import fields
from bmaya_bridge.wrapping.lids import Row, Rows
from bmaya_bridge.wrapping.mesh import Mesh, Points, mirror_twins, vertex_normals
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.pulls import REACH_FIRST, Pulls, barycentric
from bmaya_bridge.wrapping.still import settled
from bmaya_bridge.wrapping.surface import Surface
from scipy.spatial import cKDTree

from wrapping.stand_score import Case
from wrapping.stand_shapes import lining_alone, lining_strip, split, tube


def sheet(count: int = 12) -> Net:
    """A flat unit square of quads in the plane z = 0, facing +z, around the origin."""
    line = np.linspace(-0.5, 0.5, count + 1)
    x, y = np.meshgrid(line, line, indexing="ij")
    points = np.stack([x.ravel(), y.ravel(), np.zeros(x.size)], axis=1)
    corner = (np.arange(count)[:, None] * (count + 1) + np.arange(count)).ravel()
    quads = np.stack([corner, corner + count + 1, corner + count + 2, corner + 1], axis=1)
    return Net.of(points, np.full(len(quads), 4), quads.ravel())


def ball(rings: int = 16) -> Net:
    grid, quads = tube(2 * rings, rings)
    high = np.pi * (0.06 + 0.88 * grid[:, 1])
    points = np.stack([np.sin(high) * grid[:, 0], -np.cos(high), np.sin(high) * grid[:, 2]], axis=1)
    return Net.of(points, np.full(len(quads), 4), np.asarray(quads).ravel())


def test_a_target_without_changes_gives_the_base_back() -> None:
    net = ball(8)
    assert np.array_equal(lay(net, Surface(net.mesh), morph=True).points, net.points)


def test_an_open_eye_shuts_onto_the_shut_eye_of_a_morph() -> None:
    """The skin nearest to an open upper lid is the lid above it: left to that the eye stays open,
    and the rest of its rim lies on the target already."""

    def eye(count: int) -> Net:
        net = sheet(count)
        middles = net.points[net.indices.reshape(-1, 4)].mean(axis=1)
        hole = (np.abs(middles[:, 0]) < 0.25) & (np.abs(middles[:, 1]) < 0.125)
        quads = net.indices.reshape(-1, 4)[~hole]
        used, corners = np.unique(quads, return_inverse=True)
        return Net.of(net.points[used], np.full(len(quads), 4), corners.ravel())

    def shut(p: Points) -> Points:
        down = 0.24 * np.clip((0.5 - p[:, 1]) / 0.375, 0, 1) * (p[:, 1] > 0.12)
        down *= np.clip((0.25 - np.abs(p[:, 0])) / 0.0625, 0, 1)
        return p + down[:, None] * [0, -1, 0.4]

    net, fine = eye(16), eye(48)
    target = Surface(Mesh(shut(fine.points), fine.mesh.triangles))
    lid = np.isclose(net.points[:, 1], 0.125) & (np.abs(net.points[:, 0]) < 0.1)
    laid = lay(net, target, morph=True).points
    assert np.abs(laid - shut(net.points))[lid, 1:].max() < 0.02


def turned(points: Points, degrees: float) -> Points:
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    return points @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def spread(net: Net, result: Points) -> dict[str, float]:
    whole = np.ones(len(net.points), dtype=bool)
    return spread_of(net.points, result, net.counts, net.indices).numbers(whole)


def everyone(net: Net) -> np.ndarray:
    return np.ones(len(net.points), dtype=bool)


def pulls(net: Net, target: Mesh) -> Pulls:
    return Pulls(net, Surface(target), everyone(net), everyone(net))


def test_a_turned_and_grown_shape_is_at_rest() -> None:
    net = ball()
    cells = Cells(net)
    x = 1.7 * turned(net.points, 80) + [3, 1, 2]
    left = cells.matrix @ x - cells.pull(cells.maps(x))
    assert np.abs(left).max() < 1e-12


def test_a_stretched_shape_is_not_at_rest() -> None:
    net = ball()
    cells = Cells(net)
    x = net.points * [2, 1, 1]
    left = cells.matrix @ x - cells.pull(cells.maps(x))
    assert np.abs(left).max() > 1e-6


def test_the_first_corner_of_a_quad_does_not_matter() -> None:
    net = ball()
    other = Net(net.points, net.counts, np.roll(net.indices.reshape(-1, 4), 1, axis=1).ravel())
    apart = Cells(net).matrix - Cells(other).matrix
    assert abs(apart).max() < 1e-15


def test_fields_move_everything_together_and_nothing_kept() -> None:
    net = sheet()
    movable = net.points[:, 0] > -0.2
    whole = fields(net, everyone(net), 24, 1.0)
    assert np.asarray(whole.sum(axis=1)).ravel() == pytest.approx(1)
    part = np.asarray(fields(net, movable, 24, 0.7).sum(axis=1)).ravel()
    assert part[~movable] == pytest.approx(0)
    assert part[net.points[:, 0] > 0.45] == pytest.approx(1)


def test_barycentric_weights_give_the_point_back() -> None:
    rng = np.random.default_rng(0)
    corners = rng.normal(size=(50, 3, 3))
    weights = rng.dirichlet([1, 1, 1], 50)
    points = np.einsum("nk,nkj->nj", weights, corners)
    assert barycentric(points, corners) == pytest.approx(weights)


def test_the_other_side_of_a_thin_part_does_not_pull() -> None:
    """Under a sheet lies the back of a plate, nearer than its front."""
    net = sheet()
    front, back = net.points - [0, 0, 0.05], net.points - [0, 0, 0.02]
    quads = net.indices.reshape(-1, 4)
    n = len(net.points)
    plate = split(np.concatenate([front, back]), np.concatenate([quads, quads[:, ::-1] + n]))
    sure, planes, _ = pulls(net, plate).find(net.points, REACH_FIRST)
    assert sure[len(sure) // 2] == 1
    assert planes.to[sure > 0.5, 2] == pytest.approx(-0.05)
    only_back = split(back, quads[:, ::-1])
    sure, _, _ = pulls(net, only_back).find(net.points, REACH_FIRST)
    assert sure.max() == 0


def test_a_limit_of_distance_leaves_out_only_what_is_farther() -> None:
    fine, coarse = ball(24).mesh, sheet(2).mesh
    parts = Mesh(
        np.concatenate([fine.points, 4.0 * coarse.points + [0.0, 0.0, 1.5]]),
        np.concatenate([fine.triangles, coarse.triangles + len(fine.points)]),
    )
    facing = Facing(Surface(parts), REACH_FIRST)
    points = np.random.default_rng(0).uniform(-2.0, 2.5, (4000, 3))
    looks = np.tile([0.0, 0.0, 1.0], (len(points), 1))
    every, near = facing.closest(points, looks), facing.closest(points, looks, 0.3)
    close = every.distances <= 0.3
    assert 100 < close.sum() < 3000
    assert np.array_equal(near.triangles[close], every.triangles[close])
    assert np.array_equal(near.distances[close], every.distances[close])
    assert np.isinf(near.distances).sum() > 1000


def test_past_the_rim_the_target_lets_go() -> None:
    """The target ends in the middle of the sheet: what hangs over is not dragged back to it."""
    net = sheet(24)
    half = Mesh.of(net.points - [0, 0, 0.01], net.mesh.triangles)
    inside = (half.points[half.triangles][:, :, 0] <= 1e-9).all(axis=1)
    sure, planes, _ = pulls(net, Mesh(half.points, half.triangles[inside])).find(net.points, 0.15)
    over = net.points[:, 0] > 1e-6
    assert sure[~over].min() > 0.99
    assert sure[net.points[:, 0] > 0.1].max() < 0.2
    assert (planes.across[over & (sure > 0)] == 0).all()


def test_a_cut_part_does_not_grow_over_the_rest_of_the_target() -> None:
    """A hand laid on a whole body: the target goes on past the cut, the hand does not."""
    net, fine = sheet(), sheet(60)
    larger = split(fine.points * 3 + [0, 0, 0.05], fine.indices.reshape(-1, 4))
    result = lay(net, Surface(larger)).points
    assert np.abs(result - net.points - [0, 0, 0.05]).max() < 0.01


@pytest.mark.parametrize("wide, high", [(1.2, 1.4), (0.8, 0.9)])
def test_a_border_lands_on_the_border_of_the_target(wide: float, high: float) -> None:
    """A hem longer than the base's, and a neck cut shorter than it."""
    net, fine = sheet(), sheet(40)
    other = split(fine.points * [wide, high, 1] + [0, 0, 0.05], fine.indices.reshape(-1, 4))
    result = lay(net, Surface(other)).points
    x, y = np.abs(net.points[:, :2].T)
    assert np.abs(result[x == 0.5, 0]) == pytest.approx(0.5 * wide, abs=0.02)
    assert np.abs(result[y == 0.5, 1]) == pytest.approx(0.5 * high, abs=0.02)
    assert spread(net, result)["jump95"] < 1.1


def test_a_border_is_sure_of_its_place_however_far_the_target_ends() -> None:
    net, fine = sheet(), sheet(40)
    shorter = Surface(fine.mesh.moved(fine.points * 0.7))
    borders = Borders(rims(Surface(net.mesh)), shorter)
    borders.pair(net.points)
    whole = everyone(net)
    found = Pulls(net, shorter, whole, whole, borders=borders).find(net.points, REACH_FIRST)
    sure, front, _ = found
    out = np.abs(net.points[:, :2]).max(axis=1)
    assert (sure[out == 0.5] == 1).all()
    # the base ends on that border too, so the rows inside it do not hang past it either
    assert (sure[out > 0.36] == 1).all() and (front.across[out > 0.36] == 1).all()


def test_a_border_does_not_follow_a_chance_hole() -> None:
    net, fine = sheet(), sheet(60)
    corners = fine.indices.reshape(-1, 4)
    middles = 3 * fine.points[corners].mean(axis=1)
    hole = (np.abs(middles[:, 0] - 1.0) < 0.4) & (np.abs(middles[:, 1]) < 0.5)
    holed = split(fine.points * 3 + [0, 0, 0.05], corners[~hole])
    result = lay(net, Surface(holed)).points
    inside = net.points[:, 0] < 0.4
    assert np.abs(result - net.points - [0, 0, 0.05])[inside].max() < 0.01


def test_the_corners_of_a_cloth_land_on_the_corners_of_the_other() -> None:
    base, finer = sheet(), sheet(40)
    skewed = finer.points.copy()
    skewed[:, 0] += 0.12 * skewed[:, 1] * (1.0 + skewed[:, 0])
    ends = np.array([[x, y] for x in (0, 12) for y in (0, 12)]) @ [13, 1]
    their_ends = np.array([[x, y] for x in (0, 40) for y in (0, 40)]) @ [41, 1]

    laid = lay(base, Surface(finer.mesh.moved(skewed))).points

    assert np.allclose(laid[ends], skewed[their_ends], atol=0.002)


def test_a_round_rim_of_eight_edges_has_no_corners() -> None:
    turn = 2 * np.pi * np.arange(8) / 8
    rim = np.stack([np.cos(turn), np.sin(turn), 0.0 * turn], axis=1)
    ends = np.stack([np.arange(8), np.roll(np.arange(8), -1)], axis=1)

    assert len(corners(ends, rim).vertices) == 0
    assert corners(ends, rim * [2.5, 1.0, 1.0]).vertices.tolist() == [0, 4]


def helmet(neck: float) -> Net:
    """A dome on a flat ring, and a round neck of this length down from the hole in the ring."""
    grid, quads = tube(32, 14)
    row = np.round(14 * grid[:, 1]).astype(int)
    outline = [[0.4, -neck], [0.4, -neck / 2], [0.4, 0.0], [0.6, 0.0], [0.8, 0.0], [1.0, 0.0]]
    outline += [[np.cos(turn), np.sin(turn)] for turn in np.linspace(0.0, 1.45, 10)[1:]]
    out, high = np.array(outline)[row].T
    return Net.of(
        np.stack([out * grid[:, 0], high, out * grid[:, 2]], axis=1),
        [4] * len(quads),
        np.ravel(quads),
    )


def test_a_neck_stays_a_neck_on_a_head_cut_high_on_it() -> None:
    base = helmet(0.3)

    laid = lay(base, Surface(helmet(0.1).mesh)).points

    rows, rest_rows = (at[:96].reshape(3, 32, 3) for at in (laid, base.points))
    long, rest_long = (np.linalg.norm(np.diff(at, axis=0), axis=2) for at in (rows, rest_rows))
    assert (long > 0.8 * rest_long).all()


def test_a_plain_border_does_not_follow_a_rolled_one() -> None:
    """Two sleeves; the end of the target's goes back down inside it, its other end is plain."""
    grid, quads = tube(16, 20)
    plain = Net.of(grid * [0.3, 1, 0.3], np.full(len(quads), 4), np.asarray(quads).ravel())
    high = 1.15 * grid[:, 1]
    inside = high > 1
    wide = np.where(inside, 0.28, 0.3)
    points = np.stack([wide * grid[:, 0], np.where(inside, 2 - high, high), wide * grid[:, 2]], 1)
    borders = Borders(rims(Surface(plain.mesh)), Surface(split(points, quads)))
    borders.pair(plain.points)
    led = borders.find(plain.points).vertices
    assert len(led) == 16
    assert (plain.points[led, 1] == 0).all()


def test_a_covered_sample_does_not_pull_and_a_far_one_does() -> None:
    net = sheet()
    edge = net.shortest[0]
    near = pulls(net, net.mesh.moved(net.points + [0, 0, 0.4 * edge]))
    _, _, planes = near.find(net.points, REACH_FIRST)
    assert abs(planes.rows).sum() == 0
    far = pulls(net, net.mesh.moved(net.points + [0, 0, 1.2 * edge]))
    _, _, planes = far.find(net.points, REACH_FIRST)
    assert np.asarray(planes.rows.sum(axis=1)).ravel() == pytest.approx(1)


def test_a_sample_of_the_part_that_stays_pulls_nothing() -> None:
    net = sheet()
    target = net.mesh.moved(net.points + [0, 0, 0.1])
    still = Surface(net.mesh.moved(net.points + [0, 0, 0.12]))
    everything = everyone(net)
    _, _, planes = Pulls(net, Surface(target), everything, everything, still).find(net.points, 0.15)
    assert planes.rows.shape[0] == 0


def test_the_net_does_not_grow_into_what_is_left_free() -> None:
    """The back of a finger, its side bent down and left free: the lump goes on past the side."""
    net = sheet()
    side = net.points[:, 0] > 0.26
    bent = net.points.copy()
    bent[side] = np.stack([0.25 + 0 * bent[side, 0], bent[side, 1], 0.25 - bent[side, 0]], axis=1)
    finger = Net.of(bent, net.counts, net.indices)
    lump = Surface(sheet(24).mesh.moved(2.0 * sheet(24).points))

    def pulled_aside(free: np.ndarray | None) -> bool:
        whole = Pulls(finger, lump, ~side, everyone(finger), free=free)
        _, _, wishes = whole.find(finger.points, REACH_FIRST)
        return bool(np.isin(wishes.rows.nonzero()[1], np.flatnonzero(bent[:, 0] > 0.24)).any())

    assert pulled_aside(None)
    assert not pulled_aside(side)


def test_a_finger_grown_into_a_lump_stays_straight() -> None:
    """In rows so fine that the skin of the lump beside it finds places past the side left free."""

    def finger(across: int, up: int, wider: float) -> Net:
        grid, quads = tube(across, up)
        points = grid * [0.08, 1.0, 0.08]
        points[points[:, 0] > 0, 0] += wider
        return Net.of(points, np.full(len(quads), 4), np.asarray(quads).ravel())

    net, lump = finger(32, 40, 0.0), Surface(finger(80, 60, 0.15).mesh)
    free = net.points[:, 0] > 0.04

    def aside(lumped: np.ndarray | None) -> float:
        laid = lay(net, lump, masks=Masks(free=free, lumped=lumped)).points
        return float(np.abs(laid[:, 0] - net.points[:, 0]).max())

    assert aside(None) > 0.005
    assert aside(everyone(net)) < 0.002


def layers(*heights: float) -> Mesh:
    """Fine sheets over the unit square at these heights, all facing +z."""
    fine = sheet(30)
    points = np.concatenate([fine.points + [0, 0, high] for high in heights])
    step = len(fine.points) * np.arange(len(heights))[:, None, None]
    return Mesh.of(points, (fine.mesh.triangles + step).reshape(-1, 3))


@pytest.mark.parametrize("heights", [(0.05, -0.1), (0.1, -0.05), (0.02, -0.03)])
def test_between_two_layers_the_whole_sheet_takes_the_nearer(heights: tuple[float, float]) -> None:
    net = sheet()
    result = lay(net, Surface(layers(*heights))).points
    nearer = min(heights, key=abs)
    assert result[:, 2] == pytest.approx(nearer, abs=1e-6)


def test_a_sample_of_a_layer_behind_the_chosen_one_does_not_pull() -> None:
    net = sheet()
    both = pulls(net, layers(0.0, -0.15))
    _, _, planes = both.find(net.points, REACH_FIRST)
    assert abs(planes.rows).sum() == 0
    grown = pulls(net, layers(0.15))
    _, _, planes = grown.find(net.points, REACH_FIRST)
    assert np.asarray(planes.rows.sum(axis=1)).ravel() == pytest.approx(1)


def test_a_turned_and_grown_target_is_met_without_shear() -> None:
    base = ball()
    fine = ball(40)
    target = split(1.4 * turned(fine.points, 25), fine.indices.reshape(-1, 4))
    got = spread(base, lay(base, Surface(target)).points)
    assert got["shear99"] < 1.05
    assert got["jump95"] < 1.02


def test_a_held_neck_runs_into_a_thicker_one_without_a_ledge() -> None:
    def neck(across: int, up: int, wide: float) -> Net:
        grid, quads = tube(across, up)
        points = grid * [wide, 2.0, wide]
        return Net.of(points, np.full(len(quads), 4), np.asarray(quads).ravel())

    net = neck(32, 32, 0.3)
    keep = net.points[:, 1] < 1.0
    edge = np.median(net.shortest)

    def rows(step: float) -> np.ndarray:
        """How far each row above the held ones stands off the base, in edges."""
        target = Surface(neck(64, 60, 0.3 + step * edge).mesh)
        laid = lay(net, target, masks=Masks(keep=keep, feather=0.15)).points
        out = np.linalg.norm(laid[~keep][:, [0, 2]], axis=1).reshape(-1, 32).mean(axis=1)
        return (out - 0.3) / edge

    small, big = rows(0.9), rows(2.0)
    assert small[0] < 0.8
    assert small[5:].min() > 0.89, "the passage is as wide as asked, five rows, and no wider"
    assert np.diff(big, prepend=0.0).max() < 0.7


def test_kept_vertices_do_not_move_and_marks_are_met() -> None:
    base = ball()
    fine = ball(40)
    target = Surface(split(1.2 * fine.points, fine.indices.reshape(-1, 4)))
    keep = base.points[:, 1] < -0.5
    result = lay(base, target, masks=Masks(keep=keep)).points
    assert np.array_equal(result[keep], base.points[keep])
    assert np.linalg.norm(result[base.points[:, 1] > 0.8], axis=1) == pytest.approx(1.2, abs=0.01)

    vertex = int(base.points[:, 2].argmax())
    place = 1.2 * turned(base.points[vertex][None], 20)
    result = lay(base, target, Marks.at_vertices([vertex], place)).points
    assert np.linalg.norm(result[vertex] - place) < 0.03


def curled(points: Points, degrees: float) -> Points:
    """A tube along y in 0..1 bent toward +z, its foot in place."""
    turn = np.radians(degrees) * points[:, 1]
    radius = 1 / np.radians(degrees)
    high = (radius - points[:, 2]) * np.sin(turn)
    return np.stack([points[:, 0], high, radius - (radius - points[:, 2]) * np.cos(turn)], axis=1)


def test_a_hint_leads_a_finger_round_and_then_lets_go() -> None:
    (coarse, quads), (dense, fine) = tube(12, 24), tube(24, 72)
    thin = np.array([0.08, 1.0, 0.08])
    finger = Net.of(coarse * thin, np.full(len(quads), 4), np.ravel(quads))
    target = Surface(split(curled(dense * thin, 200), fine))
    answer = curled(finger.points, 200)
    tip = np.flatnonzero(finger.points[:, 1] == 1)

    def led(off: float) -> Points:
        hints = Marks.at_vertices(tip, answer[tip] + [off, 0, 0])
        return lay(finger, target, hints=hints).points

    alone, exact = lay(finger, target).points, led(0.0)
    assert np.linalg.norm(alone - answer, axis=1).mean() > 0.2
    assert np.linalg.norm(exact - answer, axis=1).mean() < 0.05
    assert led(0.02) == pytest.approx(exact, abs=0.005)


def test_a_row_is_led_across_its_rim_and_its_ends_to_the_corners() -> None:
    rim = np.array([[0.0, 1.0, 0.0], [1.0, 1.0, 0.0], [2.0, 1.0, 0.0]])
    x = np.array(
        [[-0.5, 0.0, 0.0], [0.7, 0.5, 0.3], [2.4, 0.2, 0.0], [1.6, 0.0, 0.0], [9.0, 9.0, 9.0]]
    )

    wishes = Rows([Row(np.array([0, 1, 2, 3]), rim)]).wishes(x)
    goal = wishes.goal(x)

    assert goal[[0, 3]] == pytest.approx(rim[[0, 2]])
    assert goal[1] == pytest.approx([0.7, 1.0, 0.0])
    assert goal[2] == pytest.approx(x[2])


def test_a_row_led_onto_a_rim_takes_the_net_around_it_along() -> None:
    net, target = sheet(12), Surface(split(sheet(36).points, sheet(36).indices.reshape(-1, 4)))
    row = np.flatnonzero((np.abs(net.points[:, 1]) < 1e-9) & (np.abs(net.points[:, 0]) < 0.3))
    rim = net.points[row] + [0.0, 0.05, 0.0]

    led = lay(net, target, rims=Rows([Row(row, rim)])).points

    assert led[row, 1] == pytest.approx(0.05, abs=0.003)
    assert lay(net, target).points[row, 1] == pytest.approx(0.0, abs=0.003)
    beside = np.flatnonzero((net.points[:, 1] > 0.05) & (net.points[:, 1] < 0.1))
    assert (led[beside, 1] > net.points[beside, 1] + 0.01).all()


def test_a_lock_over_the_target_does_not_pull_the_net_off() -> None:
    """A lock of hair lies an edge above a forehead: the net stays on the skin and stays even."""
    net, fine = sheet(20), sheet(50)
    skin = fine.indices.reshape(-1, 4)
    middles = fine.points[skin].mean(axis=1)
    lock = skin[(np.abs(middles[:, 0]) < 0.04) & (np.abs(middles[:, 1]) < 0.25)]
    points = np.concatenate([fine.points, fine.points + [0, 0, 0.05]])
    target = split(points, np.concatenate([skin, lock + len(fine.points)]))
    result = lay(net, Surface(target)).points
    assert np.abs(result[:, 2]).max() < 1e-6
    assert spread(net, result)["shear99"] < 1.1


def across(result: Points) -> float:
    """The farthest a vertex is from the mirror image of the result."""
    return float(cKDTree(result).query(result * [-1, 1, 1])[0].max())


def test_a_symmetric_job_comes_out_symmetric() -> None:
    base, fine = ball(), ball(40)
    target = Surface(split(fine.points * [1.3, 1.1, 1.0], fine.indices.reshape(-1, 4)))
    assert across(lay(base, target).points) < 1e-9


@pytest.mark.parametrize("morph", [False, True])
def test_marks_alike_on_both_sides_keep_the_symmetry(morph: bool) -> None:
    base = ball()
    target = Surface(split(base.points, base.indices.reshape(-1, 4)))
    left = int(np.argmin(np.linalg.norm(base.points - [0.6, 0.2, 0.77], axis=1)))
    right = int(np.argmin(np.linalg.norm(base.points - base.points[left] * [-1, 1, 1], axis=1)))
    there = turned(base.points[[left]], 12)
    both = Marks.at_vertices([left, right], np.concatenate([there, there * [-1, 1, 1]]))
    assert across(lay(base, target, both, morph=morph).points) < 1e-9

    masks = Masks(mirror=mirror_twins(base.mesh)[0])
    assert across(lay(base, target, Marks.at_vertices([left], there), masks, morph).points) < 1e-9
    assert across(lay(base, target, Marks.at_vertices([left], there), morph=morph).points) > 0.02


def test_a_crooked_tooth_does_not_switch_the_symmetry_off() -> None:
    base, fine = ball(), ball(40)
    target = Surface(split(fine.points * [1.3, 1.1, 1.0], fine.indices.reshape(-1, 4)))
    n = len(base.points)
    tooth = np.array([[0.1, 0, 0], [0.2, 0, 0], [0.2, 0.1, 0]])
    crooked = Net(
        np.concatenate([base.points, tooth]),
        np.append(base.counts, 3),
        np.append(base.indices, [n, n + 1, n + 2]),
    )
    result = lay(crooked, target).points
    assert across(result[:n]) < 1e-9
    assert (result[n:, 0] > 1.1 * tooth[:, 0]).all()


def test_a_vertex_at_a_sharp_rim_lies_on_its_own_surface() -> None:
    turn = np.radians(60.0 * np.arange(6))
    ring = np.stack([np.cos(turn), np.sin(turn), np.zeros(6)], axis=1)
    ring[5] = 0.05 * ring[5] - [0.0, 0.0, 0.2]
    after = np.arange(6)
    fan = np.stack([np.zeros(6, dtype=np.int64), 1 + after, 1 + (after + 1) % 6], axis=1)
    rim = Mesh.of(np.concatenate([np.zeros((1, 3)), ring]), fan)
    assert settled(rim, Surface(rim)).all()


def test_the_two_sides_of_thin_cloth_are_tied_and_those_of_a_ball_are_not() -> None:
    case = lining_alone()
    cloth = Net.of(case.points, case.counts, case.indices)
    ties = through(cloth)
    inner = case.loose
    assert len(ties) > 0.8 * inner.sum()
    assert (inner[ties].sum(axis=1) == 1).all()
    assert len(through(ball())) == 0


def test_a_hem_is_the_fold_between_the_two_sides() -> None:
    case = lining_alone()
    (hem,) = hems(Surface(case.base))
    assert len(hem) == 48
    assert case.points[hem[:, :2], 1] == pytest.approx(case.points[:, 1].min())
    assert hems(Surface(ball().mesh)) == []


def test_a_hem_is_the_outer_edge_of_the_strip_extrude_leaves() -> None:
    """Without it the hem of such cloth had nothing to go to and hung a finger past TARGET's."""
    case = lining_strip()
    (hem,) = hems(Surface(case.base))
    outer = ~case.loose
    assert len(hem) == 44 and outer[hem].all()
    assert case.points[hem[:, :2], 1] == pytest.approx(case.points[outer, 1].min())

    box = [[x, y, z] for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)]
    faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    assert hems(Surface(Net.of(box, [4] * 6, np.ravel(faces)).mesh)) == []


@pytest.mark.parametrize("build", [lining_alone, lining_strip])
def test_a_side_the_target_does_not_have_keeps_the_cloth_as_thick(
    build: Callable[[], Case],
) -> None:
    case = build()
    cloth = Net.of(case.points, case.counts, case.indices)
    result = lay(cloth, Surface(case.target)).points
    inner = case.loose
    outer = case.base.triangles[~inner[case.base.triangles].any(axis=1)]

    def thick(points: Points) -> Points:
        return Surface(Mesh.of(points, outer)).closest(points[inner]).distances

    apart = thick(case.points) > 1e-6
    change = thick(result)[apart] / thick(case.points)[apart]
    assert change.min() > 0.85
    assert change.max() < 1.15
    normals = vertex_normals(cloth.mesh.moved(result))
    pairs = through(cloth)
    assert (np.einsum("ij,ij->i", normals[pairs[:, 0]], normals[pairs[:, 1]]) < 0).all()
