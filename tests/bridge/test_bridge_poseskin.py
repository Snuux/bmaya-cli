from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from bmaya_bridge import poseskin
from bmaya_bridge.poseskin import Saved, SavedMesh, State


def triangle(name: str, points: np.ndarray) -> SavedMesh:
    corners = np.array([0, 1, 2])
    return SavedMesh(name, np.array([3]), corners, corners[None], points.astype(np.float32))


def saved(states: list[State], clips: dict[str, tuple[float, float]]) -> Saved:
    points = np.random.default_rng(1).normal(size=(len(states), 3, 3)) * 100.0
    return Saved(
        "old.ma", "cm", "y", 30.0, states, clips, {"hip": "root"}, [triangle("a|body", points)]
    )


def walk(start: float, end: float) -> list[State]:
    frames = [start + index for index in range(int(end - start) + 1)]
    return [state._replace(start=start) for state in poseskin.clip_states("walk", frames)]


def test_the_file_gives_back_what_was_saved(tmp_path: Path) -> None:
    path = tmp_path / "before.npz"
    pose = State("leg up", 4.0, sets=("leg.ty=40",))
    before = saved([*walk(0, 2), pose], {"walk": (0.0, 2.0)})
    poseskin.write(str(path), before)
    found = poseskin.read(str(path))
    assert found[:7] == before[:7]
    assert found.meshes[0].name == "a|body"
    assert np.array_equal(found.meshes[0].points, before.meshes[0].points)
    assert [each.name for each in tmp_path.iterdir()] == ["before.npz"]


def test_another_file_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "other.npz"
    np.savez(other, x=np.zeros(3))
    text = tmp_path / "text.npz"
    text.write_text("hello")
    for path in (other, text):
        with pytest.raises(ValueError, match="."):
            poseskin.read(str(path))


def test_a_clip_is_paired_by_the_place_in_it() -> None:
    before = saved(walk(10, 14), {"walk": (10.0, 14.0)})
    same = poseskin.pair_states(before, {"walk": [(10.0, 14.0)]})
    assert [state.frame for _, state in same.states] == [10, 11, 12, 13, 14]
    assert same.clips == {}

    moved = poseskin.pair_states(before, {"walk": [(50.0, 90.0), (100.0, 104.0)]})
    assert [state.frame for _, state in moved.states] == [100, 101, 102, 103, 104]
    assert moved.clips == {"walk": {"file": [10.0, 14.0], "here": [100.0, 104.0]}}

    short = poseskin.pair_states(before, {"walk": [(0.0, 2.0)]})
    assert [index for index, _ in short.states] == [0, 1, 2]
    assert [each["state"] for each in short.missing] == ["walk 13", "walk 14"]

    gone = poseskin.pair_states(before, {})
    assert [state.frame for _, state in gone.states] == [10, 11, 12, 13, 14]
    assert gone.clips["walk"]["here"] is None


def test_thinning_keeps_the_ends_of_clips_and_every_pose() -> None:
    poses = [State("up", 0.0, sets=("a.b=1",)), State("down", 0.0, sets=("a.b=2",))]
    kept = poseskin.thinned([*walk(0, 100), *poses], 12)
    frames = [state.frame for state in kept if not state.sets]
    assert kept[-2:] == poses
    assert len(kept) <= 12
    assert (frames[0], frames[-1]) == (0.0, 100.0)


def test_meshes_pair_by_name_and_the_nearest_group() -> None:
    pairs, several = poseskin.pair_names(
        ["hero|body", "hero|boot", "gun"], ["enemy|body", "rig|hero|body", "gun", "new"]
    )
    assert (pairs, several) == ([(0, 1), (2, 2)], [])
    assert poseskin.pair_names(["body"], ["a|body", "b|body"]) == ([], ["body"])


def test_tolerance_follows_the_size_and_the_place() -> None:
    points = np.array([[(0.0, 0, 0), (100, 0, 0), (0, 0, 0)]])
    assert poseskin.tolerance([triangle("a", points)]) == pytest.approx(5e-3)
    assert poseskin.tolerance([triangle("a", points + 1e6)]) == pytest.approx(0.95, abs=0.01)


def test_moved_whole() -> None:
    before = np.random.default_rng(2).normal(size=(50, 3))
    assert poseskin.moved_whole(before, before + (0.0, 3.0, 0.0))
    assert not poseskin.moved_whole(before, before * 1.5)
