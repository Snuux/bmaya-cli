"""What the sheet of `bmaya skin --bend` shows and from where: which troubles get a picture, and the
side each of them is seen from with nothing in front of it. No maya import. Lengths are cm.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from itertools import combinations
from typing import Any, NamedTuple

import numpy as np

from bmaya_bridge import bendheat
from bmaya_bridge.bendcheck import Cell, Skin, normals_of
from bmaya_bridge.bendreport import measure_of
from bmaya_bridge.bodyroles import Body, unit
from bmaya_bridge.projection import View

HOT = 0.55
"""Skin with this share of a trouble's worst belongs to it."""
SAMPLES = 40
AROUND = 24
CLOSE_TILTS = (-50.0, -25.0, 0.0, 25.0, 50.0)
FIGURE_TILTS = (8.0,)
FULLY = 0.6
"""Skin turned to the eye by this cosine or more is seen as well as it can be."""
SURROUNDINGS = 2e-3
"""Skin in front of a vertex by less than this share of the body is the vertex's own."""
LIMB = 2.4
WIDTH_OF_LIMB = 1.4
"""A close-up reaches so many radii of the limb up and down, and to the sides."""
HAND = 0.45
"""Of a hand a close-up reaches this share of its fingers."""
HIDDEN = 0.45
GAIN = 1.25
"""Of a trouble seen less than `HIDDEN` from any side the skin of other limbs is cut away, when
that shows so many times more of it: a hand stuck in a thigh, a waist behind a hanging arm."""
BURIED = 0.2
"""Skin seen less than this lies in a fold or a fist, and the whole place is shown instead."""
AROUND_HOT = 1.25
APART = 0.4
"""Bones this share of a close-up away from each other are told apart easily."""
BENT = 0.2
WORTH_A_LOOK = 0.5
"""A second place of a pose is shown when it comes this near to what is usual."""
NEARBY = 1.3


class Eye(NamedTuple):
    """A camera without perspective: the ways across the picture, up it and to the viewer."""

    across: np.ndarray
    up: np.ndarray
    toward: np.ndarray

    @property
    def axes(self) -> np.ndarray:
        """A point times this is where the eye sees it: across, up, and nearer."""
        return np.stack(self, axis=1)


class Shot(NamedTuple):
    """A place in one pose, and the troubles seen there: their indices in the list."""

    place: str
    pose: str
    rows: list[int]


class Bone(NamedTuple):
    joint: int
    start: np.ndarray
    end: np.ndarray


class Stage(NamedTuple):
    """The body in one pose. `heat` is how many times worse than usual each vertex is."""

    pose: str
    skin: Skin
    sight: Sight
    heat: np.ndarray
    joints: np.ndarray
    bones: list[Bone]


class Trouble(NamedTuple):
    """The skin a trouble is about: vertices and how bad each is."""

    verts: np.ndarray
    weights: np.ndarray


class Close(NamedTuple):
    """A close-up: the skin on it, all of it or, `cut`, only that round the place; its middle, how
    far it has to reach to the sides and up and down, a visible vertex of the trouble to point at,
    and the share of the trouble that is seen."""

    sight: Sight
    cut: bool
    eye: Eye
    middle: np.ndarray
    wide: float
    high: float
    spot: np.ndarray
    seen: float
    bones: list[Bone]


class Figure(NamedTuple):
    """The whole body in a pose: the box it takes as the eye sees it, and a point for each of
    its troubles."""

    stage: Stage
    eye: Eye
    low: np.ndarray
    high: np.ndarray
    spots: list[np.ndarray]


def pick_shots(rows: list[dict[str, Any]], limit: int) -> list[Shot]:
    """The worst troubles, first of all at different places. What else is wrong at a place in the
    same pose is seen in the same picture."""
    shots: list[Shot] = []

    def sides(row: dict[str, Any]) -> set[str]:
        return {row["place"], row.get("also", row["place"])}

    def joins(row: dict[str, Any], index: int) -> bool:
        for shot in shots:
            if row["pose"] == shot.pose and shot.place in sides(row):
                if row["score"] > 1.0:
                    shot.rows.append(index)
                return True
        return False

    left = []
    for index, row in enumerate(rows):
        if joins(row, index):
            continue
        known = {place for shot in shots for place in sides(rows[shot.rows[0]])}
        if len(shots) < limit and row["place"] not in known:
            shots.append(Shot(row["place"], row["pose"], [index]))
        else:
            left.append(index)
    for index in left:
        row = rows[index]
        if len(shots) < limit and row["score"] > 1.0 and not joins(row, index):
            shots.append(Shot(row["place"], row["pose"], [index]))

    poses = list(dict.fromkeys(shot.pose for shot in shots))
    return sorted(shots, key=lambda shot: (poses.index(shot.pose), shot.rows[0]))


def shots_of(
    rows: list[dict[str, Any]], by_pose: dict[str, list[dict[str, Any]]], limit: int
) -> tuple[list[dict[str, Any]], list[Shot]]:
    """Close-ups for poses that are given: the places each is hardest on, in `by_pose` the worst
    first. Returns the rows with those added that are no trouble of the list: worse than usual in
    another pose, or in none."""
    rows = list(rows)
    index_of = {
        (row["place"], row["issue"], row["pose"]): at
        for at, row in enumerate(rows)
        if row["score"] > 1.0
    }
    shots = []
    for pose, hardest in by_pose.items():
        more = hardest[1 : max(limit // len(by_pose), 1)]
        for row in [*hardest[:1], *(row for row in more if row["score"] >= WORTH_A_LOOK)]:
            key = (row["place"], row["issue"], pose)
            if key not in index_of:
                index_of[key] = len(rows)
                rows.append(row)
            shots.append(Shot(row["place"], pose, [index_of[key]]))
    return rows, shots


def eye_from(toward: np.ndarray, up: np.ndarray, front: np.ndarray) -> Eye:
    toward = unit(toward)
    across = np.cross(up, toward)
    if np.linalg.norm(across) < 1e-3:
        across = np.cross(-front, toward)
    across = unit(across)
    return Eye(across, np.cross(toward, across), toward)


def eyes_round(body: Body, tilts: tuple[float, ...]) -> list[Eye]:
    """Cameras all round the body, by these degrees above its level."""
    up, front = body.up, body.front
    side = np.cross(up, front)
    found = []
    for tilt in np.radians(tilts):
        for turn in np.arange(AROUND) * (2.0 * math.pi / AROUND):
            level = math.cos(turn) * front + math.sin(turn) * side
            found.append(eye_from(math.cos(tilt) * level + math.sin(tilt) * up, up, front))
    return found


def view_of(eye: Eye, middle: np.ndarray, half: float) -> View:
    """A square picture that reaches `half` to each side of a point."""
    inverse = np.eye(4)
    inverse[:3, :3] = eye.axes
    inverse[3, :3] = -middle @ eye.axes
    return View(tuple(inverse.ravel().tolist()), -half, half, -half, half, True, -1e9)


class Sight:
    """A posed body looked at from many sides."""

    def __init__(self, skin: Skin, points: np.ndarray) -> None:
        self.body = skin.body
        self.points = points
        self.triangles = skin.triangles[:, :: int(skin.facing)]
        normals, areas = normals_of(points, self.triangles)
        self.ways = normals
        self.closed = len(skin.folds) == len(skin.edges)
        whole = np.zeros_like(points)
        for corner in range(3):
            np.add.at(whole, self.triangles[:, corner], normals * areas[:, None])
        self.normals = whole / np.linalg.norm(whole, axis=1).clip(1e-12)[:, None]
        self.surroundings = SURROUNDINGS * float(np.ptp(points, axis=0).max())

    def only(self, verts: np.ndarray) -> Sight:
        """The same body with nothing on it but the skin of these vertices, a mask."""
        kept = verts[self.triangles].all(axis=1)
        cut = copy.copy(self)
        cut.triangles, cut.ways, cut.closed = self.triangles[kept], self.ways[kept], False
        return cut

    def visible(self, verts: np.ndarray, eye: Eye) -> np.ndarray:
        """Which of the vertices are turned to this eye with nothing in front of them."""
        out = self.normals[verts] @ eye.toward > 0.05
        asked = np.flatnonzero(out)
        if not len(asked):
            return out

        x, y, z = (self.points @ eye.axes).T
        spots = verts[asked]
        px, py, pz = x[spots], y[spots], z[spots] + self.surroundings
        turned = self.ways @ eye.toward
        # Through a hole the inner side of the skin is seen, and it hides what is behind it too.
        a, b, c = self.triangles[turned > 0.0 if self.closed else turned != 0.0].T
        close = np.ones(len(a), bool)
        for flat, wanted in ((x, px), (y, py)):
            one, two, three = flat[a], flat[b], flat[c]
            close &= np.maximum(np.maximum(one, two), three) >= wanted.min()
            close &= np.minimum(np.minimum(one, two), three) <= wanted.max()
        close &= np.maximum(np.maximum(z[a], z[b]), z[c]) > pz.min()
        corners = [each[close] for each in (a, b, c)]

        areas = []
        for start, end in ((1, 2), (2, 0), (0, 1)):
            first, last = corners[start], corners[end]
            along, down = x[last] - x[first], y[last] - y[first]
            areas.append(along * (py[:, None] - y[first]) - down * (px[:, None] - x[first]))
        whole = areas[0] + areas[1] + areas[2]
        side = np.sign(whole)
        areas, whole = [area * side for area in areas], whole * side
        inside = (np.minimum(np.minimum(*areas[:2]), areas[2]) >= 0.0) & (whole > 0.0)
        over = sum(area * z[corner] for area, corner in zip(areas, corners, strict=True))
        hidden = (inside & (over > whole * pz[:, None])).any(axis=1)
        out[asked[hidden]] = False
        return out

    def turned(self, trouble: Trouble, eye: Eye) -> np.ndarray:
        """How much each vertex of a trouble counts for this eye if nothing hides it."""
        facing = (self.normals[trouble.verts] @ eye.toward / FULLY).clip(0.0, 1.0)
        return facing * trouble.weights / trouble.weights.sum()

    def seen(self, trouble: Trouble, eye: Eye) -> float:
        """The share of the trouble this eye sees, less where the skin turns away."""
        return float(self.turned(trouble, eye) @ self.visible(trouble.verts, eye))

    def best(
        self, eyes: list[Eye], troubles: list[Trouble], liked: Callable[[Eye], float]
    ) -> tuple[Eye, float]:
        """The eye that sees most of all the troubles, and the share of the one it sees least."""

        def worth(shares: list[float], eye: Eye) -> float:
            return sum(shares) / len(shares) + min(shares) + liked(eye)

        hopes = [
            worth([float(self.turned(trouble, eye).sum()) for trouble in troubles], eye)
            for eye in eyes
        ]
        found, least, most = eyes[0], 0.0, -math.inf
        for index in sorted(range(len(eyes)), key=lambda index: -hopes[index]):
            if hopes[index] <= most:
                break
            shares = [self.seen(trouble, eyes[index]) for trouble in troubles]
            value = worth(shares, eyes[index])
            if value > most:
                found, least, most = eyes[index], min(shares), value
        return found, least

    def spot(self, trouble: Trouble, eye: Eye) -> np.ndarray:
        """A vertex in the middle of what is seen of a trouble."""
        shown = self.visible(trouble.verts, eye)
        verts = trouble.verts[shown] if shown.any() else trouble.verts
        weights = trouble.weights[shown] if shown.any() else trouble.weights
        points = self.points[verts]
        middle = weights @ points / weights.sum()
        return points[np.linalg.norm(points - middle, axis=1).argmin()]


def stage_of(
    skin: Skin, pose: str, cells: list[Cell], posed: np.ndarray, moves: np.ndarray
) -> Stage:
    """`posed` and `moves` are those of the pose, `cells` those of all poses."""

    def carried(at: np.ndarray, joint: int) -> np.ndarray:
        return (np.append(at, 1.0) @ moves[joint])[:3]

    damage = skin.damage(posed, moves)
    heat = bendheat.heat_of(skin, [cell for cell in cells if cell.pose == pose], damage)
    joints = np.array(
        [carried(np.array(joint.at), index) for index, joint in enumerate(skin.body.joints)]
    )
    bones = []
    for segment in skin.segments:
        carrier = segment.end if segment.end >= 0 else segment.start
        bones.append(Bone(segment.start, joints[segment.start], carried(segment.tip, carrier)))
    return Stage(pose, skin, Sight(skin, posed), heat, joints, bones)


def trouble_of(
    skin: Skin, row: dict[str, Any], cells: list[Cell], posed: np.ndarray, moves: np.ndarray
) -> Trouble:
    """`row` is one of `bendreport.problem_rows`. Of much skin some is taken."""
    cell = next(each for each in cells if (each.place, each.pose) == (row["place"], row["pose"]))
    heat = bendheat.spread(skin, cell, skin.damage(posed, moves), measure_of(row))
    hot = np.flatnonzero(heat >= HOT * heat.max())
    if len(hot) > SAMPLES:
        hot = hot[np.linspace(0, len(hot) - 1, SAMPLES).astype(int)]
    verts = np.union1d(hot, row["verts"])
    return Trouble(verts, np.maximum(heat[verts], 0.1 * heat.max()))


def close_up(stage: Stage, row: dict[str, Any], trouble: Trouble) -> Close:
    """`trouble` is the skin that `row`, one of `bendreport.problem_rows`, is about."""
    skin, whole = stage.skin, stage.sight
    place = row["place"]
    hot = whole.points[trouble.verts]
    own = whole.points[skin.places[place]]
    joint = skin.joint(place)
    fingers = place.startswith("fingers")
    middle = hot.mean(axis=0)
    reach = LIMB * skin.radius[place]
    if fingers:
        middle = (middle + (own.min(axis=0) + own.max(axis=0)) / 2.0) / 2.0
        reach = HAND * float(np.ptp(own, axis=0).max())
    elif joint is not None:
        middle = (middle + stage.joints[joint]) / 2.0

    names = [each.name for each in skin.body.joints]
    pulling = [names.index(name) for name in row["bones"]]
    liked = side_on(stage, place, [middle_of(stage, bone, middle) for bone in pulling], reach)
    alone = whole.only(skin_round(skin, place))
    sight, eye, seen = clearest(whole, alone, trouble, liked)
    # What a thin limb lost is told by its outline, while its worst skin lies in the fold.
    if measure_of(row) == "volume" or seen < BURIED:
        every = skin.places[place]
        some = every[:: max(len(every) // SAMPLES, 1)]
        trouble = Trouble(some, np.ones(len(some)))
        sight, eye, seen = clearest(whole, alone, trouble, liked)

    wide, high, _ = AROUND_HOT * np.abs((hot - middle) @ eye.axes).max(axis=0)
    wide = max(float(wide), WIDTH_OF_LIMB / LIMB * reach)
    high = max(float(high), reach)
    # Of a fist only the bones that pull: all of them hide it.
    near = 0.0 if fingers else NEARBY * max(high, wide)
    bones = [
        bone
        for bone in stage.bones
        if bone.joint in pulling or away(middle, bone) + away_deep(middle, bone, eye) < near
    ]
    spot = sight.spot(trouble, eye)
    return Close(sight, sight is alone, eye, middle, wide, high, spot, seen, bones)


def side_on(
    stage: Stage, place: str, pulling: list[np.ndarray], reach: float
) -> Callable[[Eye], float]:
    """How well a side suits a close-up when all sides see the same: a bend is read from its side,
    a limb along its length, and the bones that pull it, by their middles, when they are apart."""
    body = stage.skin.body
    ways = [
        unit(bone.end - bone.start)
        for bone, segment in zip(stage.bones, stage.skin.segments, strict=True)
        if place in segment.places
    ]
    hinge = np.zeros(3)
    if stage.skin.joint(place) is not None and len(ways) > 1:
        across = np.cross(ways[0], ways[1])
        hinge = unit(across) if np.linalg.norm(across) > BENT else hinge
    pairs = [one - two for one, two in combinations(pulling, 2)]

    def liked(eye: Eye) -> float:
        along = max((abs(float(eye.toward @ way)) for way in ways), default=0.0)
        gaps = [float(np.linalg.norm((pair @ eye.axes)[:2])) for pair in pairs]
        apart = min(min(gaps, default=reach) / (APART * reach), 1.0)
        return (
            0.3 * abs(float(eye.toward @ hinge))
            - 0.3 * along
            + 0.3 * apart
            - 0.15 * abs(float(eye.toward @ body.up))
            + 0.15 * float(eye.toward @ body.front)
        )

    return liked


def clearest(
    whole: Sight, alone: Sight, trouble: Trouble, liked: Callable[[Eye], float]
) -> tuple[Sight, Eye, float]:
    """The side that shows a trouble best, on the whole body or, when other limbs are in the way,
    on the skin round the place `alone`, and the share it shows."""
    eyes = eyes_round(whole.body, CLOSE_TILTS)
    eye, seen = whole.best(eyes, [trouble], liked)
    if seen < HIDDEN:
        its_eye, its_seen = alone.best(eyes, [trouble], liked)
        if its_seen > GAIN * seen:
            return alone, its_eye, its_seen
    return whole, eye, seen


def skin_round(skin: Skin, place: str) -> np.ndarray:
    """A mask of the skin on the bones of a place and on those they touch."""
    bones = {
        near
        for segment, touching in zip(skin.segments, skin.touching, strict=True)
        if place in segment.places
        for near in touching
    }
    kept = np.zeros(len(skin.points), bool)
    for name in {name for bone in bones for name in skin.segments[bone].places}:
        kept[skin.places.get(name, [])] = True
    return kept


def middle_of(stage: Stage, joint: int, near: np.ndarray) -> np.ndarray:
    """The middle of a joint's bone, of the nearest one when it has several, or the joint."""
    middles = [(bone.start + bone.end) / 2.0 for bone in stage.bones if bone.joint == joint]
    return min(
        middles, key=lambda at: float(np.linalg.norm(at - near)), default=stage.joints[joint]
    )


def away(point: np.ndarray, bone: Bone) -> float:
    line = bone.end - bone.start
    share = float((point - bone.start) @ line / max(float(line @ line), 1e-12))
    return float(np.linalg.norm(point - bone.start - min(max(share, 0.0), 1.0) * line))


def away_deep(point: np.ndarray, bone: Bone, eye: Eye) -> float:
    """How far behind or before a point a bone lies as the eye sees it."""
    return abs(float(((bone.start + bone.end) / 2.0 - point) @ eye.toward))


def figure_of(stage: Stage, troubles: list[Trouble]) -> Figure:
    """The body from a side that shows its troubles, its front rather than its back."""
    front = stage.skin.body.front

    def liked(eye: Eye) -> float:
        facing = float(eye.toward @ front)
        # Straight from the front a leg that goes forward is not seen to.
        return 0.6 * facing - 2.0 * max(0.0, facing - 0.9)

    eye, _ = stage.sight.best(eyes_round(stage.skin.body, FIGURE_TILTS), troubles, liked)
    seen = stage.sight.points @ eye.axes
    spots = [stage.sight.spot(trouble, eye) for trouble in troubles]
    return Figure(stage, eye, seen.min(axis=0), seen.max(axis=0), spots)
