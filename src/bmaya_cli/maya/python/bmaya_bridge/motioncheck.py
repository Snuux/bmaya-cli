"""Motion checks on sampled world poses and on keys. Pure Python: no maya import.

Distances come in centimetres and go out in scene units (`unit` is scene units per cm).
Thresholds scale with the size of what is checked, so they hold for a coin and a giant.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from statistics import median
from typing import Any, NamedTuple

from bmaya_bridge.skeleton import length_digits, rounded, sub

Vec = tuple[float, float, float]
Quat = tuple[float, float, float, float]

NEIGHBOURS = 3
POP_RATIO = 4.0
POP_MOVE = 0.03
POP_TURN = 25.0
FLIP_TURN = 90.0
FLIP_RATIO = 3.0
MOVED = 1e-3
TURNED = 0.01
PLANT_HEIGHT = 0.02
PLANT_RISE = 0.005
SLIDE_SPEED = 0.004
SLIDE_STEPS = 2
SLIDE_LEAST = 0.02
SINK = 0.005
LOOP_MOVE = 0.005
LOOP_TURN = 2.0
LOOP_SPEED_RATIO = 2.0
LOOP_SPEED_FLOOR = 0.002
EULER_JUMP = 180.0
SUBFRAME = 1e-3
DEFAULT_SIZE = 100.0


class Track(NamedTuple):
    path: str
    name: str
    positions: list[Vec]
    rotations: list[Quat]


class Curve(NamedTuple):
    node: str
    attr: str
    times: list[float]
    values: list[float]
    angular: bool


class Setup(NamedTuple):
    frames: list[float]
    spans: list[tuple[int, int]]
    size: float
    unit: float
    up: int
    fps: float


def rnd(value: float, digits: int = 2) -> float | int:
    return rounded(value, digits)


def in_scene(length: float, unit: float, more_digits: int = 0) -> float | int:
    """A length in cm as it goes out: in scene units."""
    return rnd(length * unit, length_digits(1.0 / unit) + more_digits)


def label(value: float) -> float | int:
    return rnd(value, 3)


def turn(a: Quat, b: Quat) -> float:
    """Angle in degrees between two orientations."""
    dot = abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3])
    return math.degrees(2.0 * math.acos(min(1.0, dot)))


def conjugate(q: Quat) -> Quat:
    return (-q[0], -q[1], -q[2], q[3])


def multiply(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def reference_size(points: list[Vec]) -> float:
    """The largest extent of the points, in cm; 0 when there is only one point."""
    if len(points) < 2:
        return 0.0
    return max(max(p[axis] for p in points) - min(p[axis] for p in points) for axis in range(3))


def spans(frames: list[float], clip_ranges: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """Index spans of frames to check as one piece each. Together they cover the whole range;
    it is only cut where one clip ends and where the next one begins, and the steps over the
    cuts are never compared.
    """
    merged: list[tuple[int, int]] = []
    for start, end in sorted(clip_ranges):
        within = [i for i, at in enumerate(frames) if start - 1e-6 <= at <= end + 1e-6]
        if not within:
            continue
        if merged and within[0] < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(within[-1], merged[-1][1]))
        else:
            merged.append((within[0], within[-1]))

    pieces = []
    start = 0
    for (_, end), (begin, _) in zip(merged, merged[1:], strict=False):
        pieces += [(start, end), (end + 1, begin - 1)]
        start = begin
    pieces.append((start, len(frames) - 1))
    whole = [(0, len(frames) - 1)] if len(frames) > 1 else []
    return [(first, last) for first, last in pieces if first < last] or whole


def steps_of(setup: Setup) -> list[tuple[int, int]]:
    return [(i, i + 1) for first, last in setup.spans for i in range(first, last)]


def per_frame(setup: Setup, index: int) -> float:
    return setup.frames[index + 1] - setup.frames[index]


def spikes(values: list[float], ratio: float, floor: float) -> list[tuple[int, float, float]]:
    found = []
    for index, value in enumerate(values):
        around = (
            values[max(0, index - NEIGHBOURS) : index] + values[index + 1 : index + 1 + NEIGHBOURS]
        )
        if not around:
            continue
        usual = median(around)
        if value > ratio * usual and value - usual > floor:
            found.append((index, value, usual))
    return found


def runs(hits: list[tuple[int, float, float]]) -> list[list[tuple[int, float, float]]]:
    grouped: list[list[tuple[int, float, float]]] = []
    for hit in hits:
        if grouped and hit[0] == grouped[-1][-1][0] + 1:
            grouped[-1].append(hit)
        else:
            grouped.append([hit])
    return grouped


def track_stats(track: Track, setup: Setup) -> dict[str, Any]:
    path = 0.0
    peak = 0.0
    peak_at = setup.frames[0]
    for index, following in steps_of(setup):
        moved = math.dist(track.positions[index], track.positions[following])
        path += moved
        speed = moved / per_frame(setup, index)
        if speed > peak:
            peak = speed
            peak_at = setup.frames[following]
    heights = [p[setup.up] for p in track.positions]
    return {
        "name": track.name,
        "path": in_scene(path, setup.unit),
        "height": [in_scene(min(heights), setup.unit), in_scene(max(heights), setup.unit)],
        "peak_speed": in_scene(peak * setup.fps, setup.unit),
        "peak_at": label(peak_at),
    }


def span_pops(track: Track, setup: Setup, first: int, last: int) -> list[dict[str, Any]]:
    moves = []
    turns = []
    for index in range(first, last):
        frames = per_frame(setup, index)
        moves.append(math.dist(track.positions[index], track.positions[index + 1]) / frames)
        turns.append(turn(track.rotations[index], track.rotations[index + 1]) / frames)

    issues = []
    flipped = set()
    for index, value, _ in spikes(turns, FLIP_RATIO, 0.0):
        if value >= FLIP_TURN:
            flipped.add(index)
            at = first + index
            issues.append(
                {
                    "type": "flip",
                    "node": track.name,
                    "frames": [label(setup.frames[at]), label(setup.frames[at + 1])],
                    "turn": rnd(value, 1),
                }
            )

    def add_pops(
        hits: list[tuple[int, float, float]], key: str, out: Callable[[float], float | int]
    ) -> None:
        for run in runs([hit for hit in hits if hit[0] not in flipped]):
            at = first + run[0][0]
            end = first + run[-1][0] + 1
            issues.append(
                {
                    "type": "pop",
                    "node": track.name,
                    "frames": [label(setup.frames[at]), label(setup.frames[end])],
                    key: out(max(hit[1] for hit in run)),
                    "usual": out(run[0][2]),
                }
            )

    jumps = spikes(moves, POP_RATIO, POP_MOVE * setup.size)
    add_pops(jumps, "move", lambda value: in_scene(value, setup.unit))
    add_pops(spikes(turns, POP_RATIO, POP_TURN), "turn", lambda value: rnd(value, 1))
    return issues


def pop_issues(tracks: list[Track], setup: Setup) -> list[dict[str, Any]]:
    issues = []
    for track in tracks:
        for first, last in setup.spans:
            issues.extend(span_pops(track, setup, first, last))
    return issues


def moves(track: Track) -> bool:
    return any(
        math.dist(place, track.positions[0]) > MOVED or turn(spin, track.rotations[0]) > TURNED
        for place, spin in zip(track.positions, track.rotations, strict=True)
    )


def horizontal(vector: Vec, up: int) -> Vec:
    flat = list(vector)
    flat[up] = 0.0
    return (flat[0], flat[1], flat[2])


def level_steps(positions: list[Vec], setup: Setup) -> list[int]:
    """The steps a node spends low and level: where a foot may be standing, guessed before its
    sole and the speed of the ground are known. `gait` says when it stands."""
    heights = [place[setup.up] for place in positions]
    near = min(heights) + PLANT_HEIGHT * setup.size
    rise = PLANT_RISE * setup.size
    return [
        index
        for index, following in steps_of(setup)
        if max(heights[index], heights[following]) < near
        and abs(heights[following] - heights[index]) / per_frame(setup, index) < rise
    ]


def index_runs(indices: list[int]) -> list[list[int]]:
    grouped: list[list[int]] = []
    for index in indices:
        if grouped and index == grouped[-1][-1] + 1:
            grouped[-1].append(index)
        else:
            grouped.append([index])
    return grouped


def sunk_issues(contacts: list[Track], setup: Setup, ground: float) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for track in contacts:
        heights = [p[setup.up] for p in track.positions]
        sunk = [i for i, h in enumerate(heights) if h < ground - SINK * setup.size]
        for run in index_runs(sunk):
            issues.append(
                {
                    "type": "below_ground",
                    "node": track.name,
                    "frames": [label(setup.frames[run[0]]), label(setup.frames[run[-1]])],
                    "depth": in_scene(ground - min(heights[i] for i in run), setup.unit),
                }
            )
    return issues


def loop_report(
    tracks: list[Track], root: Track, setup: Setup, contacts: set[str] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compares the first and last frame of a cycle; the last frame repeats the first pose.

    A contact may turn around at the seam, like a ball bouncing, so only its pose counts.
    """
    issues: list[dict[str, Any]] = []
    first = setup.spans[0][0] if setup.spans else 0
    last = setup.spans[-1][1] if setup.spans else len(setup.frames) - 1
    travel = sub(root.positions[last], root.positions[first])

    def relative(track: Track, index: int) -> tuple[Vec, Quat]:
        offset = sub(track.positions[index], root.positions[index])
        spin = multiply(conjugate(root.rotations[index]), track.rotations[index])
        return offset, spin

    def relative_velocity(track: Track, index: int) -> Vec:
        before = relative(track, index)[0]
        after = relative(track, index + 1)[0]
        frames = setup.frames[index + 1] - setup.frames[index]
        return (
            (after[0] - before[0]) / frames,
            (after[1] - before[1]) / frames,
            (after[2] - before[2]) / frames,
        )

    for track in tracks:
        if track.path == root.path or last - first < 2:
            continue
        start_offset, start_spin = relative(track, first)
        end_offset, end_spin = relative(track, last)
        move = math.dist(start_offset, end_offset)
        spun = turn(start_spin, end_spin)
        if move > LOOP_MOVE * setup.size or spun > LOOP_TURN:
            issues.append(
                {
                    "type": "loop_pose",
                    "node": track.name,
                    "frames": [label(setup.frames[first]), label(setup.frames[last])],
                    "move": in_scene(move, setup.unit),
                    "turn": rnd(spun, 1),
                }
            )
            continue
        if contacts and track.path in contacts:
            continue
        speeds = [relative_velocity(track, index) for index in range(first, last)]
        changes = [math.hypot(*sub(speeds[i + 1], speeds[i])) for i in range(len(speeds) - 1)]
        out_speed = speeds[0]
        in_speed = speeds[-1]
        jump = math.hypot(*sub(out_speed, in_speed))
        if jump > max(LOOP_SPEED_RATIO * max(changes), LOOP_SPEED_FLOOR * setup.size):
            issues.append(
                {
                    "type": "loop_speed",
                    "node": track.name,
                    "frames": [label(setup.frames[first]), label(setup.frames[last])],
                    "speed_out": in_scene(math.hypot(*out_speed) * setup.fps, setup.unit),
                    "speed_in": in_scene(math.hypot(*in_speed) * setup.fps, setup.unit),
                }
            )
    return {"root": root.name, "root_travel": [in_scene(v, setup.unit) for v in travel]}, issues


def overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if "frames" not in a or "frames" not in b:
        return True
    return a["frames"][0] <= b["frames"][1] and b["frames"][0] <= a["frames"][1]


def fold_children(issues: list[dict[str, Any]], tracks: list[Track]) -> list[dict[str, Any]]:
    """A descendant that only inherits its ancestor's problem is counted, not listed."""
    paths = {track.name: track.path for track in tracks}
    kept: list[dict[str, Any]] = []
    for issue in sorted(issues, key=lambda item: paths.get(item["node"], "").count("|")):
        path = paths.get(issue["node"], "")
        owner = None
        for known in kept:
            known_path = paths.get(known["node"], "")
            if not known_path or known["type"] != issue["type"] or not overlaps(known, issue):
                continue
            if path.startswith(known_path + "|"):
                owner = known
                break
        if owner is None:
            kept.append(issue)
        else:
            owner["children"] = owner.get("children", 0) + 1
    return kept


def inside(at: float, ranges: list[tuple[float, float]]) -> bool:
    return any(start - SUBFRAME <= at <= end + SUBFRAME for start, end in ranges)


def key_issues(
    curves: list[Curve],
    window: tuple[float, float],
    clip_ranges: list[tuple[float, float]],
    edges: list[tuple[float, float]],
) -> list[dict[str, Any]]:
    """Problems in the keys inside `window`, the frames being checked.

    `clip_ranges` decide which keys are stray: keys outside every one of them. `edges` are
    the clips whose first and last frame should carry a key on every animated channel.
    """
    issues: list[dict[str, Any]] = []
    jumps: dict[str, dict[str, Any]] = {}
    subframes: dict[str, list[float]] = {}
    strays: dict[str, list[float]] = {}
    unkeyed: dict[tuple[str, str, float], int] = {}

    for curve in curves:
        times = curve.times
        if curve.angular:
            for index in range(1, len(times)):
                delta = curve.values[index] - curve.values[index - 1]
                if abs(delta) <= EULER_JUMP:
                    continue
                if not (inside(times[index - 1], [window]) or inside(times[index], [window])):
                    continue
                entry = jumps.setdefault(
                    f"{curve.node}.{curve.attr}",
                    {
                        "type": "euler_jump",
                        "node": curve.node,
                        "attr": curve.attr,
                        "frames": [label(times[index - 1]), label(times[index])],
                        "delta": rnd(delta, 1),
                        "count": 0,
                        "fix": f"cmds.filterCurve(cmds.listConnections('{curve.node}', "
                        "type='animCurveTA'))",
                    },
                )
                entry["count"] += 1
        for at in times:
            if not inside(at, [window]):
                continue
            if abs(at - round(at)) > SUBFRAME:
                subframes.setdefault(curve.node, []).append(at)
            if clip_ranges and not inside(at, clip_ranges):
                strays.setdefault(curve.node, []).append(at)
        for start, end in edges:
            for edge, name in ((start, "start"), (end, "end")):
                before = any(at < edge - SUBFRAME for at in times)
                after = any(at > edge + SUBFRAME for at in times)
                on = any(abs(at - edge) <= SUBFRAME for at in times)
                if before and after and not on:
                    key = (curve.node, name, edge)
                    unkeyed[key] = unkeyed.get(key, 0) + 1

    for entry in jumps.values():
        if entry["count"] == 1:
            del entry["count"]
        issues.append(entry)
    for node, times in subframes.items():
        issues.append(
            {
                "type": "subframe_keys",
                "node": node,
                "count": len(times),
                "first": label(min(times)),
                "fix": f"cmds.snapKey('{node}', timeMultiple=1)",
            }
        )
    for node, times in strays.items():
        issues.append(
            {"type": "stray_keys", "node": node, "count": len(times), "first": label(min(times))}
        )
    for (node, name, edge), attrs in unkeyed.items():
        issues.append(
            {"type": "clip_edge", "node": node, "edge": name, "frame": label(edge), "attrs": attrs}
        )
    return issues


def limits(size: float, unit: float) -> dict[str, float | int]:
    return {
        "pop": in_scene(POP_MOVE * size, unit),
        "slide": in_scene(SLIDE_SPEED * size, unit, 1),
        "seam": in_scene(LOOP_MOVE * size, unit, 1),
    }
