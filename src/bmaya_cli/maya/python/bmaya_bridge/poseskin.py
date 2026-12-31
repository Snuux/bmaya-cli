"""The skin of a scene over frames and poses as data: the file `diff --save` writes, how its frames
and meshes pair with those of another scene. No maya import."""

from __future__ import annotations

import json
import os
from typing import Any, NamedTuple

import numpy as np

from bmaya_bridge import framespec

VERSION = 1
MOST_STATES = 400
MOST_BYTES = 100_000_000
NOISE = 5e-5
"""Two scenes that hold the same pose differ by less than this share of the size of the figure."""
FLOAT_NOISE = 2.0**-20


class State(NamedTuple):
    """One pose: a frame, with the values held on it. `start` is where the clip begins."""

    label: str
    frame: float
    clip: str = ""
    start: float = 0.0
    sets: tuple[str, ...] = ()


class SavedMesh(NamedTuple):
    """`points` go by state, in centimeters; `counts` and `corners` are the faces."""

    name: str
    counts: np.ndarray
    corners: np.ndarray
    triangles: np.ndarray
    points: np.ndarray


class Saved(NamedTuple):
    scene: str
    unit: str
    up: str
    fps: float
    states: list[State]
    clips: dict[str, tuple[float, float]]
    parents: dict[str, str]
    meshes: list[SavedMesh]


class Paired(NamedTuple):
    """The states to look at here with the number of each in the file, and those with no pair."""

    states: list[tuple[int, State]]
    missing: list[dict[str, Any]]
    clips: dict[str, Any]


def clip_states(name: str, frames: list[float]) -> list[State]:
    return [
        State(f"{name} {framespec.label(at)}" if name else f"frame {framespec.label(at)}", at, name)
        for at in frames
    ]


def thinned(states: list[State], count: int) -> list[State]:
    """At most about `count` states: fewer frames, evenly in every clip, and every held pose."""
    poses = [state for state in states if state.sets]
    groups: dict[str, list[State]] = {}
    for state in states:
        if not state.sets:
            groups.setdefault(state.clip, []).append(state)
    total = sum(len(group) for group in groups.values())
    room = max(count - len(poses), len(groups))
    kept = []
    for group in groups.values():
        share = max(1, min(len(group), int(room * len(group) / total)))
        numbers = framespec.thin([float(index) for index in range(len(group))], share)
        kept += [group[int(index)] for index in numbers]
    return kept + poses


def room_for(verts: int) -> int:
    return max(1, min(MOST_STATES, MOST_BYTES // max(1, verts * 12)))


def write(path: str, saved: Saved) -> None:
    """Writes the file whole or not at all."""
    about = {
        "bmaya": "diff --save",
        "version": VERSION,
        "scene": saved.scene,
        "unit": saved.unit,
        "up": saved.up,
        "fps": saved.fps,
        "states": [state._asdict() for state in saved.states],
        "clips": saved.clips,
        "parents": saved.parents,
        "meshes": [mesh.name for mesh in saved.meshes],
    }
    arrays = {"about": np.frombuffer(json.dumps(about).encode("utf-8"), dtype=np.uint8)}
    for index, mesh in enumerate(saved.meshes):
        arrays[f"counts{index}"] = mesh.counts.astype(np.int32)
        arrays[f"corners{index}"] = mesh.corners.astype(np.int32)
        arrays[f"triangles{index}"] = mesh.triangles.astype(np.int32)
        arrays[f"points{index}"] = mesh.points.astype(np.float32)
    partial = path + ".partial"
    try:
        with open(partial, "wb") as handle:
            np.savez(handle, **arrays)
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.remove(partial)


def read(path: str) -> Saved:
    """Raises ValueError when the file is not one of `diff --save`."""
    try:
        with np.load(path, allow_pickle=False) as arrays:
            about = json.loads(arrays["about"].tobytes().decode("utf-8"))
            if about.get("version") != VERSION:
                raise ValueError("another version of bmaya wrote it")
            meshes = [
                SavedMesh(
                    name,
                    *(arrays[f"{part}{index}"] for part in ("counts", "corners", "triangles")),
                    arrays[f"points{index}"],
                )
                for index, name in enumerate(about["meshes"])
            ]
    except (KeyError, AttributeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("it is not a file `bmaya diff --save` wrote") from exc
    states = [State(**{**each, "sets": tuple(each["sets"])}) for each in about["states"]]
    clips = {name: (start, end) for name, (start, end) in about["clips"].items()}
    return Saved(
        about["scene"],
        about["unit"],
        about["up"],
        about["fps"],
        states,
        clips,
        about["parents"],
        meshes,
    )


def pair_states(saved: Saved, here: dict[str, list[tuple[float, float]]]) -> Paired:
    """Frames of a clip go by their place in it, so a clip may stand elsewhere on the time line. A
    clip this scene does not have is looked at on the frames it had."""
    starts: dict[str, tuple[float, float] | None] = {}
    clips: dict[str, Any] = {}
    for name, (start, end) in saved.clips.items():
        ranges = here.get(name, [])
        same = [each for each in ranges if abs((each[1] - each[0]) - (end - start)) < 1e-3]
        chosen = (same or ranges or [None])[0]
        starts[name] = chosen
        if chosen is None:
            clips[name] = {"file": [start, end], "here": None}
        elif chosen != (start, end):
            clips[name] = {"file": [start, end], "here": list(chosen)}

    states = []
    missing = []
    for index, state in enumerate(saved.states):
        chosen = starts.get(state.clip)
        if chosen is None:
            states.append((index, state))
            continue
        at = chosen[0] + state.frame - state.start
        if at > chosen[1] + 1e-3:
            missing.append({"state": state.label, "why": "past the end of the clip here"})
            continue
        states.append((index, state._replace(frame=at)))
    return Paired(states, missing, clips)


def pair_names(before: list[str], now: list[str]) -> tuple[list[tuple[int, int]], list[str]]:
    """Which mesh of the file is which here, by name without namespaces and groups, and the names
    that stand for several. The names are paths from the top, like `hero|body`."""
    pairs = []
    several = []
    taken: set[int] = set()
    for one, name in enumerate(before):
        leaf = name.rsplit("|", 1)[-1]
        close = [
            (shared_tail(name, other), two)
            for two, other in enumerate(now)
            if two not in taken and other.rsplit("|", 1)[-1] == leaf
        ]
        if not close:
            continue
        most = max(close)[0]
        best = [two for tail, two in close if tail == most]
        if len(best) > 1:
            several.append(name)
            continue
        taken.add(best[0])
        pairs.append((one, best[0]))
    return pairs, several


def shared_tail(name: str, other: str) -> int:
    count = 0
    for one, two in zip(name.split("|")[::-1], other.split("|")[::-1], strict=False):
        if one != two:
            break
        count += 1
    return count


def tolerance(meshes: list[SavedMesh]) -> float:
    """The largest difference that is only noise: of deformers that count one pose twice, and of
    the shorter numbers in the file."""
    first = np.concatenate([mesh.points[0] for mesh in meshes])
    size = float(np.linalg.norm(np.ptp(first, axis=0)))
    farthest = max(float(np.abs(mesh.points).max()) for mesh in meshes)
    return max(NOISE * size, FLOAT_NOISE * farthest, 1e-6)


def moved_whole(before: np.ndarray, now: np.ndarray) -> bool:
    """True when every point moved alike."""
    shift = now - before
    mean = shift.mean(axis=0)
    length = float(np.linalg.norm(mean))
    return float(np.linalg.norm(shift - mean, axis=1).max()) < 0.05 * length
