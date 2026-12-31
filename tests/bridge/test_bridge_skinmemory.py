from __future__ import annotations

import numpy as np
from bmaya_bridge import skincarry, skinmemory
from bmaya_bridge.skinmemory import Memory, Step
from bmaya_bridge.surfacegap import Mesh


def sheet(size: int, step: float = 1.0, height: float = 0.0, down: bool = False) -> Mesh:
    """A flat square of `size` by `size` vertices that looks up, or down."""
    spots = [(x * step, y * step, height) for y in range(size) for x in range(size)]
    triangles = []
    for y in range(size - 1):
        for x in range(size - 1):
            a = y * size + x
            triangles += [(a, a + 1, a + size + 1), (a, a + size + 1, a + size)]
    corners = np.array(triangles)
    return Mesh(np.array(spots, float), corners[:, ::-1] if down else corners)


def ends(mesh: Mesh) -> tuple[np.ndarray, np.ndarray]:
    pairs = np.concatenate([mesh.triangles[:, [i, (i + 1) % 3]] for i in range(3)])
    return tuple(np.unique(np.sort(pairs, axis=1), axis=0).T)


def memory(count: int = 500, joints: int = 7) -> Memory:
    rng = np.random.default_rng(3)
    rows = rng.random((count, joints)) * (rng.random((count, joints)) > 0.5)
    rows[:, 0] += 0.01
    rows /= rows.sum(axis=1, keepdims=True)
    hand = rng.random(count) > 0.9
    steps = [Step("bind_skin", {"root": "hips"}), Step("fix_skin", {"zone": "knee_l"})]
    names = [(index * 2, f"joint{index}") for index in range(joints)]
    return Memory(names, rows, hand, rng.random((count, 3)) * 180.0 - 20.0, steps, True)


def test_what_is_packed_comes_back() -> None:
    kept = memory()
    text = skinmemory.packed(kept)
    back = skinmemory.unpacked(text)
    assert back is not None
    assert back.joints == kept.joints and back.steps == kept.steps and back.whole
    assert np.abs(back.rows - kept.rows).max() <= 0.5 / skinmemory.UNITS + 1e-6
    assert (back.hand == kept.hand).all()
    assert np.abs(back.points - kept.points).max() < 0.002
    assert not skinmemory.changed_by_hand(back.rows, kept.rows).any()


def test_a_broken_or_newer_record_is_no_record() -> None:
    text = skinmemory.packed(memory(5))
    assert skinmemory.unpacked("") is None
    assert skinmemory.unpacked("{}") is None
    assert skinmemory.unpacked(text[: len(text) // 2]) is None
    assert skinmemory.unpacked(text.replace('"version":1', '"version":2')) is None
    assert skinmemory.unpacked(text.replace('"weights":"', '"weights":"A')) is None


def test_no_hand_and_one_vertex_are_packed_too() -> None:
    kept = memory(1)._replace(hand=np.zeros(1, bool))
    back = skinmemory.unpacked(skinmemory.packed(kept))
    assert back is not None and not back.hand.any() and len(back.points) == 1


def test_steps_read_as_command_lines() -> None:
    params = {"name": "body", "root": "auto", "skip": "", "max": 4, "free": "all"}
    assert Step.of("bind_skin", params).line() == "--bind --max 4"
    fix = Step.of("fix_skin", {"zone": "knee_l+vtx:1:4", "bones": "thigh_l,shin_l"})
    assert fix.line() == '--fix "knee_l+vtx:1:4" --bones thigh_l,shin_l'
    fold = Step.of("fold_skin", {"joint": "knee_l", "width": "1,1", "shift": "-0.1,0.3"})
    assert fold.line() == "--fold knee_l --width 1,1 --shift=-0.1,0.3"
    shape = Step.of("shape_skin", {"shape": "hip_l=squat", "mirror": "x", "limit": 3})
    assert shape.line() == "--shape hip_l=squat --mirror x"
    assert Step.of("edit_skin", {"normalize": True}).line() == "--normalize"


def test_vertices_are_found_again_by_place() -> None:
    old = np.random.default_rng(1).random((400, 3)) * 100.0
    old[7] = old[3]
    order = np.random.default_rng(2).permutation(400)[:300]
    order = np.sort(order)
    new = np.concatenate([old[order], np.random.default_rng(4).random((50, 3)) * 100.0])
    found = skinmemory.same_vertices(old, new + 0.004)
    same = found[:300] == order
    doubled = np.isin(order, (3, 7))
    assert same[~doubled].all()
    assert (found[300:] == -1).all()
    whole = skinmemory.same_vertices(old, old)
    assert (whole == np.arange(400)).all(), "two vertices at one place changed places"


def test_a_new_vertex_between_held_ones_is_held() -> None:
    a, b = np.array([0, 1, 2, 3, 4, 5]), np.array([1, 2, 3, 4, 5, 6])
    known = np.array([True, False, False, True, False, True, True])
    held = np.array([True, False, False, True, False, False, False])
    found = skinmemory.between(known, held, a, b)
    assert found.tolist() == [True, True, True, True, True, False, False]
    held[3] = False
    held[0] = False
    assert not skinmemory.between(known, held, a, b).any()


def test_patches_come_biggest_first() -> None:
    a, b = np.arange(9), np.arange(1, 10)
    mask = np.array([1, 1, 0, 1, 1, 1, 0, 0, 1, 0], bool)
    found = skinmemory.pieces(mask, a, b)
    assert [patch.tolist() for patch in found] == [[3, 4, 5], [0, 1], [8]]
    assert skinmemory.pieces(np.zeros(10, bool), a, b) == []


def test_hand_work_goes_to_a_finer_mesh_by_place() -> None:
    old = sheet(11)
    new = sheet(41, 0.25)
    held = (np.abs(old.points[:, :2] - 5.0) <= 2.0).all(axis=1)
    given = np.tile([1.0, 0.0], (len(held), 1))
    own = np.where(held[:, None], [0.2, 0.8], given)
    found = skincarry.carried(old, held, own, given, new)
    taken = found.share >= skincarry.MOSTLY
    inside = (np.abs(new.points[:, :2] - 5.0) <= 2.0).all(axis=1)
    far = (np.abs(new.points[:, :2] - 5.0) >= 3.0).any(axis=1)
    assert taken[inside].all() and not found.share[far].any()
    assert np.allclose(found.rows[inside], [0.2, 0.8])
    partly = (found.share > 0.0) & ~taken
    assert partly.any()
    assert np.allclose(given[0] + found.added[partly], found.rows[partly])
    assert not found.missed.any()


def test_hand_work_does_not_jump_to_skin_that_faces_away() -> None:
    """Two fingers side by side: the new vertices of one are nearer to the other."""
    one, other = sheet(9), sheet(9, height=0.3, down=True)
    both = Mesh(
        np.concatenate([one.points, other.points]),
        np.concatenate([one.triangles, other.triangles + len(one.points)]),
    )
    held = np.arange(len(both.points)) < len(one.points)
    rows = np.where(held[:, None], [0.0, 1.0], [1.0, 0.0])
    given = np.tile([1.0, 0.0], (len(held), 1))
    new = both._replace(points=both.points + np.where(held, 0.2, -0.2)[:, None] * [0, 0, 1])
    found = skincarry.carried(both, held, rows, given, new)
    assert (found.share[held] > 0.99).all() and not found.share[~held].any()
    there = skincarry.across(both, held, new)
    assert (there == held).all()


def test_hand_work_with_no_mesh_left_is_missed() -> None:
    old = sheet(11)
    held = old.points[:, 0] >= 8.0
    rows = np.ones((len(held), 1))
    small = sheet(6)
    found = skincarry.carried(old, held, rows, rows, small)
    assert (found.missed == held).all() and not found.share.any()


def test_the_skin_beside_runs_in() -> None:
    mesh = sheet(31)
    a, b = ends(mesh)
    held = (np.abs(mesh.points[:, :2] - 15.0) <= 3.0).all(axis=1)
    given = np.tile([1.0, 0.0], (len(held), 1))
    moved = np.where(held[:, None], [-0.6, 0.6], 0.0)
    after, band = skincarry.eased(given, held, moved, a, b)
    own = np.where(held[:, None], given + moved, after)
    steps = 0.5 * np.abs(own[a] - own[b]).sum(axis=1)
    assert steps.max() < 0.3 and band.any() and not (band & held).any()
    assert np.allclose(after.sum(axis=1), 1.0)
    far = (np.abs(mesh.points[:, :2] - 15.0) > 3.0 + skincarry.RINGS).any(axis=1)
    assert (after[far] == given[far]).all()


def test_the_same_weights_again_leave_a_sharp_edge_sharp() -> None:
    mesh = sheet(11)
    held = mesh.points[:, 0] < 3.0
    given = np.tile([0.5, 0.5], (len(held), 1))
    after, band = skincarry.eased(given, held, np.zeros_like(given), *ends(mesh))
    assert not band.any() and (after == given).all()
