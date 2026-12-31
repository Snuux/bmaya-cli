"""Jobs for the wrap built by code, each with the right place of every base vertex.

A target is the same shape as the base, meshed finer and split the other way, and bent by a
known map; the same map on the base vertices is the answer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from bmaya_bridge.wrapping.asked import Marks
from bmaya_bridge.wrapping.mesh import Index, Mesh, Points, vertex_normals

from wrapping.body import (
    BODY_HIGH,
    BODY_LOW,
    Quads,
    Sdf,
    body_sdf,
    lower_arms,
    smooth,
    surface_nets,
    warp,
)
from wrapping.heads_and_hands import (
    FEATURES,
    FINGERS,
    MOUTH,
    arm_sdf,
    between_fingers,
    bust_sdf,
    curl,
    hand_sdf,
    head_sdf,
    mitten_sdf,
    open_mouth,
    other_head,
    press,
)
from wrapping.stand_score import Case, Mask


def split(points: Points, quads: Quads, seed: int = 0) -> Mesh:
    """Triangles with a random diagonal in every quad, in random order."""
    rng = np.random.default_rng(seed)
    q = np.asarray(quads)
    one = rng.random(len(q)) < 0.5
    tris = np.concatenate(
        [
            q[one][:, [0, 1, 2]],
            q[one][:, [0, 2, 3]],
            q[~one][:, [0, 1, 3]],
            q[~one][:, [1, 2, 3]],
        ]
    )
    return Mesh.of(points, tris[rng.permutation(len(tris))])


def _case(
    name: str,
    job: str,
    points: Points,
    quads: Quads,
    target: Mesh,
    answer: Points,
    **options: object,
) -> Case:
    q = np.asarray(quads)
    counts = np.full(len(q), 4)
    return Case(name, job, points, counts, q.ravel(), target, answer, **options)  # type: ignore[arg-type]


def tube(across: int, up: int, close: bool = True, shift: float = 0.0) -> tuple[Points, Quads]:
    """A grid of quads on the unit cylinder, open at both ends: x and z on the circle, y in 0..1.

    x = 0 is a line of vertices and the grid is the same on both sides of it. Without `close` it is
    a sheet that stops at the back. `shift` turns the grid by a share of a cell.
    """
    columns = across if close else across + 1
    turn = 2 * np.pi * (np.arange(columns) - across / 2 + shift) / across
    high, turn = np.meshgrid(np.linspace(0.0, 1.0, up + 1), turn, indexing="ij")
    points = np.stack([np.sin(turn), high, np.cos(turn)], axis=-1).reshape(-1, 3)
    quads = []
    for row in range(up):
        for column in range(across):
            left, right = row * columns + column, row * columns + (column + 1) % columns
            quads.append([left, right, right + columns, left + columns])
    return points, quads


TORSO = np.array([0.17, 0.6, 0.11])
"""Half the width, the height and half the depth, in meters."""


@dataclass(frozen=True)
class Profile:
    """Half the outline of a ball on a neck, lengths in meters."""

    patch: float
    """How far from the middle the skin goes that the volume is made of."""
    neck: float
    ball: float
    lift: float
    """How far the neck stands off the skin."""
    round_off: float = 0.02
    """The crease round the neck is averaged over this much of the curve on either side."""

    def _curve(self, along: Points) -> tuple[Points, Points]:
        """Distance from the axis and height over the skin, by the length from the tip."""
        back = np.pi - np.arcsin(self.neck / self.ball)
        foot = np.hypot(self.patch - self.neck, self.lift)
        angle = np.clip(along / self.ball, -back, back)
        rest = np.clip((along - self.ball * back) / foot, 0.0, 1.0)
        radius = self.ball * np.sin(angle) + rest * (self.patch - self.neck)
        height = self.ball * (np.cos(angle) - np.cos(back)) + (1 - rest) * self.lift
        return radius, height

    def __call__(self, reach: Points) -> tuple[Points, Points, Points]:
        """Distance from the axis, height, and the skin under it as a distance from the axis.

        Equal steps on the skin from the middle of the patch are equal steps along the outline.
        """
        back = np.pi - np.arcsin(self.neck / self.ball)
        length = self.ball * back + np.hypot(self.patch - self.neck, self.lift)
        along = reach / self.patch * length
        window = np.minimum(self.round_off, length - along)
        near = [self._curve(along + step * window) for step in np.linspace(-1, 1, 15)]
        radius, height = np.mean(near, axis=0)
        foot = np.where(along > self.ball * back, radius, np.minimum(radius, self.neck))
        return radius, height, foot

    @property
    def top(self) -> float:
        return float(self._curve(np.zeros(1))[1][0])


@dataclass(frozen=True)
class Sac:
    """A ball on a neck, hanging from the front of the torso; lengths in meters."""

    x: float
    y: float
    profile: Profile
    sag: float
    aside: float = 0.0

    def __call__(self, p: Points) -> Points:
        u, v = p[:, 0] - self.x, p[:, 1] - self.y
        reach = np.hypot(u, v)
        inside = (reach < self.profile.patch) & (p[:, 2] > 0)
        u, v, reach = u[inside], v[inside], np.maximum(reach[inside], 1e-9)
        radius, height, foot = self.profile(reach)
        share = height / self.profile.top

        skin = TORSO[2] * np.sqrt(1.0 - ((self.x + u / reach * foot) / TORSO[0]) ** 2)
        out = p.copy()
        out[inside, 0] = self.x + u / reach * radius + self.aside * share
        out[inside, 1] = self.y + v / reach * radius - self.sag * share**1.5
        out[inside, 2] = skin * (1 - share) + skin.max() * share + height
        return out


@dataclass(frozen=True)
class Roll:
    """A roll all the way round a tube of half the width and depth `size`, thickest in front."""

    size: tuple[float, float]
    y: float
    profile: Profile
    sag: float
    back: float
    """How thick it is at the back, against the front."""

    def __call__(self, p: Points) -> Points:
        reach = np.abs(p[:, 1] - self.y)
        inside = reach < self.profile.patch
        side = np.sign(p[inside, 1] - self.y)
        radius, height, _ = self.profile(reach[inside])
        share = height / self.profile.top

        away = p[inside][:, [0, 2]] / np.square(self.size)
        away /= np.linalg.norm(away, axis=1)[:, None]
        thick = 0.5 * (1 + self.back) + 0.5 * (1 - self.back) * away[:, 1]
        out = p.copy()
        out[np.ix_(inside, [0, 2])] += (thick * height)[:, None] * away
        out[inside, 1] = self.y + side * radius - self.sag * share**1.5
        return out


def _on_a_tube(
    name: str,
    size: Points,
    cells: tuple[int, int],
    finer: tuple[int, int],
    bend: Callable[[Points], Points],
) -> Case:
    """The volume may change, the rest of the tube is held."""
    points, quads = tube(*cells)
    fine, fine_quads = tube(*finer, shift=0.3)
    points, fine = points * size, fine * size
    answer = bend(points)
    keep = (answer == points).all(axis=1)
    target = split(bend(fine), fine_quads)
    options = {"exact": False, "keep": keep, "symmetric": True}
    return _case(name, "volume", points, quads, target, answer, **options)


def _on_a_torso(name: str, bend: Callable[[Points], Points]) -> Case:
    return _on_a_tube(name, TORSO, (80, 54), (200, 140), bend)


def belly() -> Case:
    profile = Profile(patch=0.13, neck=0.1, ball=0.15, lift=0.015)
    return _on_a_torso("belly", Sac(x=0.0, y=0.3, profile=profile, sag=0.07))


def bulges() -> Case:
    profile = Profile(patch=0.077, neck=0.06, ball=0.1, lift=0.012)
    sac = Sac(x=0.08, y=0.36, profile=profile, sag=0.06, aside=0.03)
    other = np.array([-1.0, 1.0, 1.0])
    return _on_a_torso("bulges", lambda p: np.where(p[:, :1] >= 0, sac(p), sac(p * other) * other))


def waist() -> Case:
    """A belly with sides that goes on round the back."""
    profile = Profile(patch=0.13, neck=0.1, ball=0.13, lift=0.015)
    roll = Roll(size=(TORSO[0], TORSO[2]), y=0.3, profile=profile, sag=0.05, back=0.5)
    return _on_a_torso("waist", roll)


def thigh() -> Case:
    profile = Profile(patch=0.12, neck=0.1, ball=0.11, lift=0.01)
    roll = Roll(size=(0.08, 0.08), y=0.24, profile=profile, sag=0.02, back=0.8)
    size = np.array([0.08, 0.45, 0.08])
    return _on_a_tube("thigh", size, (36, 34), (110, 100), roll)


def _bent(
    name: str,
    job: str,
    sdf: Sdf,
    box: tuple[object, object],
    cells: tuple[float, float],
    bend: Callable[[Points], Points],
    target_box: tuple[object, object] | None = None,
    target_sdf: Sdf | None = None,
    **options: object,
) -> Case:
    """The surface in a box as the base; the target comes from a finer grid and is bent."""
    low, high = np.asarray(box)
    points, quads = surface_nets(sdf, cells[0], low, high)
    low, high = np.asarray(target_box or box)
    fine, fine_quads = surface_nets(target_sdf or sdf, cells[1], low, high)
    return _case(name, job, points, quads, split(bend(fine), fine_quads), bend(points), **options)


BODY = (BODY_LOW, BODY_HIGH)


def body() -> Case:
    def bend(p: Points) -> Points:
        return warp(p, legs=0.12, belly=0.45, shoulders=0.12)

    return _bent("body", "body", body_sdf, BODY, (0.017, 0.0115), bend, symmetric=True)


def body_pose() -> Case:
    """The arms hang lower than the base's; an agent has put points on the arms and hands."""

    def bend(p: Points) -> Points:
        return warp(lower_arms(p, 30.0), legs=0.05, belly=0.3)

    case = _bent("body_pose", "body", body_sdf, BODY, (0.017, 0.0115), bend)
    side = np.array([-1.0, 1.0, 1.0])
    spots = [(0.4, 1.2, 0.05), (0.58, 1.0, 0.04), (0.71, 0.84, 0.0), (0.18, 1.45, 0.0)]
    spots += [(0.1, 0.0, 0.1), (0.1, 0.5, 0.06)]
    return marked(case, np.concatenate([np.array(spots), np.array(spots) * side]))


def marked(case: Case, spots: Points) -> Case:
    """The same case with points: the vertices nearest to `spots`, sent to their right places."""
    assert case.answer is not None
    ids = nearest(case, spots)
    return replace(case, marks=Marks.at_vertices(ids, case.answer[ids]))


def nearest(case: Case, spots: Points) -> Index:
    return np.array([np.linalg.norm(case.points - spot, axis=1).argmin() for spot in spots])


def on_a_face(case: Case, features: list[tuple[float, float, float]]) -> Case:
    """The same head: its features on both sides have to land in place, its pocket is loose."""
    side = np.concatenate([np.array(features), np.array(features) * [-1.0, 1.0, 1.0]])
    loose = _inside_mouth(case.points)
    return replace(case, loose=loose, bag=loose, symmetric=True, spots=nearest(case, side))


def finger_spots() -> Points:
    """The knuckle, the middle and the tip of every finger."""
    ends = [(np.array(knuckle), np.array(tip)) for knuckle, tip, _ in FINGERS]
    return np.array([knuckle + t * (tip - knuckle) for knuckle, tip in ends for t in (0, 0.5, 1.1)])


HAND = ((-0.09, -0.15, -0.045), (0.13, 0.12, 0.05))


def hand() -> Case:
    """Every finger bent a little, each by its own angle."""

    def bend(p: Points) -> Points:
        return curl(p, (50.0, 35.0, 20.0, 40.0, 25.0))

    return _bent("hand", "hands", hand_sdf, HAND, (0.004, 0.0026), bend)


def hand_grip() -> Case:
    """A strong bend, too far for a guess: with points in the middle and on the tip of a finger."""

    def bend(p: Points) -> Points:
        return curl(p, (110.0, 95.0, 80.0, 60.0, 40.0))

    case = _bent("hand_grip", "hands", hand_sdf, HAND, (0.004, 0.0026), bend)
    return marked(case, finger_spots())


def hand_fist() -> Case:
    """Every finger rolled in by a right angle, with no points: the wrap finds the tips itself."""

    def bend(p: Points) -> Points:
        return curl(p, (95.0, 100.0, 90.0, 85.0, 80.0))

    return _bent("hand_fist", "hands", hand_sdf, HAND, (0.004, 0.0026), bend)


def hand_point() -> Case:
    """The forefinger straight, the others rolled in."""

    def bend(p: Points) -> Points:
        return curl(p, (95.0, 95.0, 90.0, 1.0, 60.0))

    return _bent("hand_point", "hands", hand_sdf, HAND, (0.004, 0.0026), bend)


def hand_pressed() -> Case:
    """The four fingers lean together until they lie side by side, and bend a little."""

    def bend(p: Points) -> Points:
        return press(curl(p, (20.0, 20.0, 20.0, 20.0, 25.0)))

    return _bent("hand_pressed", "hands", hand_sdf, HAND, (0.004, 0.0026), bend)


MITTEN = (0, 1, 2, 3)


def hand_mitten() -> Case:
    """The target's four fingers are one lump, bent a little. The fingers of the base stay fingers
    inside it; nothing of the target says where the skin between them goes."""

    def bend(p: Points) -> Points:
        return curl(p, (30.0, 30.0, 30.0, 30.0, 20.0))

    lump = mitten_sdf(MITTEN)
    case = _bent("hand_mitten", "hands", hand_sdf, HAND, (0.004, 0.0026), bend, target_sdf=lump)
    return replace(case, loose=between_fingers(case.points, MITTEN))


def hand_of_body() -> Case:
    """A hand alone; the target is a bigger, slightly bent one that still has its arm and torso."""

    def bend(p: Points) -> Points:
        grown = 1.0 + 0.15 * smooth((p[:, 1:2] + 0.12) / 0.05)
        return curl(p, (25.0, 20.0, 15.0, 10.0, 15.0)) * grown

    whole = ((-0.2, -0.95, -0.16), (0.2, 0.12, 0.16))
    case = _bent("hand_of_body", "piece", hand_sdf, HAND, (0.0045, 0.004), bend, whole, arm_sdf)
    return replace(case, spots=nearest(case, finger_spots()))


HEAD = ((-0.12, -0.17, -0.14), (0.12, 0.17, 0.14))


def _inside_mouth(p: Points) -> Mask:
    return head_sdf(p, mouth=False) < -0.0015


def head() -> Case:
    """Other proportions and the mouth wide open; the base's mouth is open by a slit."""

    def bend(p: Points) -> Points:
        return other_head(open_mouth(p, 0.022))

    case = _bent("head", "head", head_sdf, HEAD, (0.005, 0.0032), bend)
    return on_a_face(case, FEATURES + MOUTH)


def head_shut() -> Case:
    """The same proportions on a head whose mouth is closed, the way a scan has it."""

    def shut(p: Points) -> Points:
        return head_sdf(p, mouth=False)

    case = _bent("head_shut", "head", head_sdf, HEAD, (0.005, 0.0032), other_head, target_sdf=shut)
    return on_a_face(case, FEATURES)


def head_of_body() -> Case:
    """A head alone; the target has other proportions and still sits on shoulders and a torso."""
    whole = ((-0.3, -0.75, -0.22), (0.3, 0.17, 0.14))
    case = _bent(
        "head_of_body", "piece", head_sdf, HEAD, (0.006, 0.0045), other_head, whole, bust_sdf
    )
    return on_a_face(case, FEATURES + MOUTH)


def _cloth(t: Points, turn: Points, top: float, hem: float, length: float) -> Points:
    """A cone from the top (t = 0) to the hem (t = 1), flatter front to back."""
    radius = top + (hem - top) * t**1.3
    return np.stack([radius * np.sin(turn), -length * t, 0.8 * radius * np.cos(turn)], axis=1)


def _pleats(p: Points, t: Points, turn: Points, count: int, depth: float) -> Points:
    """Waves round the cone, deeper toward the hem."""
    wave = 1.0 + depth * t * np.cos(count * turn)
    return p * np.stack([wave, np.ones_like(wave), wave], axis=1)


def skirt() -> Case:
    """Two layers joined at the hem, open at the waist; the target is longer, wider and pleated."""

    def layers(grid: Points, bent: bool) -> Points:
        turn = np.arctan2(grid[:, 0], grid[:, 2])
        t = 1.0 - np.abs(2.0 * grid[:, 1] - 1.0)
        gap = np.where(grid[:, 1] > 0.5, 0.0, 0.006 * np.minimum(1.0, 8.0 * (1.0 - t)))
        if not bent:
            return _cloth(t, turn, 0.13 - gap, 0.2 - gap, 0.35)
        return _pleats(_cloth(t, turn, 0.14 - gap, 0.27 - gap, 0.5), t, turn, 9, 0.12)

    grid, quads = tube(72, 48)
    fine, fine_quads = tube(230, 150, shift=0.3)
    target = split(layers(fine, True), fine_quads)
    base, answer = layers(grid, False), layers(grid, True)
    return _case("skirt", "clothes", base, quads, target, answer, symmetric=True)


def cape() -> Case:
    """One sheet with a border all round, on the back; the target is longer and pleated."""

    def sheet(grid: Points, bent: bool) -> Points:
        turn = np.pi + 0.62 * np.arctan2(grid[:, 0], grid[:, 2])
        t = 1.0 - grid[:, 1]
        if not bent:
            return _cloth(t, turn, 0.17, 0.24, 0.6)
        return _pleats(_cloth(t, turn, 0.18, 0.34, 0.85), t, turn, 11, 0.1)

    grid, quads = tube(56, 36, close=False)
    fine, fine_quads = tube(170, 110, close=False)
    target = split(sheet(fine, True), fine_quads)
    base, answer = sheet(grid, False), sheet(grid, True)
    return _case("cape", "clothes", base, quads, target, answer, symmetric=True)


def _locks(sides: int, rows: int, shift: float) -> tuple[Points, Quads]:
    """A cap on the skull and two rows of flat tapering locks that hang from it."""
    grid, quads = tube(4 * sides, 2 * sides, shift=shift)
    high = 0.5 * np.pi * (0.02 + 0.93 * grid[:, 1])
    ring = 0.1 * np.cos(high)
    parts = [np.stack([ring * grid[:, 0], 0.1 * np.sin(high), ring * grid[:, 2]], axis=1)]
    faces = [np.asarray(quads)]
    for row, (count, radius, length) in enumerate(((17, 0.1, 0.2), (13, 0.088, 0.26))):
        for turn in np.linspace(0.6, 2 * np.pi - 0.6, count):
            grid, quads = tube(sides, rows, shift=shift)
            t = 1.0 - grid[:, 1]
            thin = np.sqrt(1.0 - 0.94 * t**2)
            across = (0.016 - 0.003 * row) * thin * grid[:, 0]
            out = radius + 0.02 * np.sin(np.pi * t) + 0.005 * thin * grid[:, 2]
            s, c = np.sin(turn), np.cos(turn)
            lock = [out * s + across * c, 0.01 - length * t, out * c - across * s]
            faces.append(np.asarray(quads) + sum(len(part) for part in parts))
            parts.append(np.stack(lock, axis=1))
    return np.concatenate(parts), np.concatenate(faces).tolist()


def hair() -> Case:
    """A cap and thirty separate locks; the target's are longer, wavy and stand off more."""

    def bend(p: Points) -> Points:
        down = np.maximum(0.02 - p[:, 1], 0.0)
        out = p.copy()
        out[:, [0, 2]] *= (1.05 + 1.2 * down)[:, None]
        out[:, 0] += 0.35 * down * np.sin(22.0 * down)
        out[:, 1] = np.where(p[:, 1] > 0, 1.12 * p[:, 1], p[:, 1]) - 0.4 * down
        return out

    points, quads = _locks(8, 12, 0.0)
    fine, fine_quads = _locks(18, 40, 0.3)
    return _case("hair", "hair", points, quads, split(bend(fine), fine_quads), bend(points))


def _lined(grid: Points, bent: bool, thick: float) -> Points:
    """A cone of cloth `thick` through: the outer side (y over 0.5) and the inner one, joined at
    the hem and open at the waist."""
    turn = np.arctan2(grid[:, 0], grid[:, 2])
    t = 1.0 - np.abs(2.0 * grid[:, 1] - 1.0)
    gap = np.where(grid[:, 1] > 0.5, 0.0, thick * np.minimum(1.0, 8.0 * (1.0 - t)))
    if not bent:
        return _cloth(t, turn, 0.13 - gap, 0.2 - gap, 0.35)
    return _pleats(_cloth(t, turn, 0.15 - gap, 0.25 - gap, 0.45), t, turn, 7, 0.06)


def lining() -> Case:
    """Cloth with thickness onto cloth three times as thick: each side has its own to lie on."""
    grid, quads = tube(48, 32)
    fine, fine_quads = tube(150, 100, shift=0.3)
    target = split(_lined(fine, True, 0.012), fine_quads)
    base, answer = _lined(grid, False, 0.004), _lined(grid, True, 0.012)
    return _case("lining", "clothes", base, quads, target, answer, symmetric=True)


def lining_alone() -> Case:
    """The same cloth onto a target that has the outer side only. The inner side has nothing to
    lie on and is judged by the thickness of the cloth."""
    grid, quads = tube(48, 32)
    fine, fine_quads = tube(150, 50, shift=0.3)
    outside = fine * [1.0, 0.5, 1.0] + [0.0, 0.5, 0.0]
    target = split(_lined(outside, True, 0.004), fine_quads)
    base, answer = _lined(grid, False, 0.004), _lined(grid, True, 0.004)
    inner = grid[:, 1] < 0.5
    return _case("lining_alone", "clothes", base, quads, target, answer, loose=inner)


def lining_strip() -> Case:
    """Cloth given its thickness the way Extrude does it, two sides joined by a strip of faces at
    the hem, onto a target that has the outer side only."""
    thick = 0.004

    def sheet(cells: tuple[int, int], bent: bool, shift: float = 0.0) -> tuple[Points, Quads]:
        grid, quads = tube(*cells, shift=shift)
        turn = np.arctan2(grid[:, 0], grid[:, 2])
        t = 1.0 - grid[:, 1]
        if not bent:
            return _cloth(t, turn, 0.13, 0.2, 0.38), quads
        return _pleats(_cloth(t, turn, 0.16, 0.27, 0.5), t, turn, 5, 0.05), quads

    def sides(bent: bool) -> Points:
        outer, quads = sheet((44, 20), bent)
        return np.concatenate([outer, outer - thick * vertex_normals(split(outer, quads))])

    base = sides(False)
    count = len(base) // 2
    outer_quads = np.asarray(sheet((44, 20), False)[1])
    hem = np.arange(44)
    beside = np.roll(hem, -1)
    strip = np.stack([hem, count + hem, count + beside, beside], axis=1)
    quads = np.concatenate([outer_quads, outer_quads[:, ::-1] + count, strip])
    fine, fine_quads = sheet((150, 70), True, shift=0.3)
    inner = np.arange(len(base)) >= count
    target = split(fine, fine_quads)
    return _case("lining_strip", "clothes", base, quads, target, sides(True), loose=inner)


def loose_cloth(across: int, up: int, folds: float) -> tuple[Points, Quads]:
    """A cape a little wider than the one of `cape`, with eighty folds so deep."""
    grid, quads = tube(across, up, close=False)
    turn = np.pi + 0.62 * np.arctan2(grid[:, 0], grid[:, 2])
    t = 1.0 - grid[:, 1]
    return _pleats(_cloth(t, turn, 0.17, 0.26, 0.62), t, turn, 80, folds), quads


def crinkled() -> Case:
    """The cape onto cloth with folds finer than its polygons, which no wrap can lay it into."""
    target = split(*loose_cloth(500, 60, folds=0.08))
    return replace(cape(), name="crinkled", target=target, answer=None, unfit=("coarse",))


CASES: dict[str, Callable[[], Case]] = {
    case.__name__: case
    for case in (
        belly,
        bulges,
        waist,
        thigh,
        body,
        body_pose,
        hand_of_body,
        head_of_body,
        head,
        head_shut,
        hand,
        hand_grip,
        hand_fist,
        hand_point,
        hand_pressed,
        hand_mitten,
        hair,
        skirt,
        cape,
        lining,
        lining_alone,
        lining_strip,
        crinkled,
    )
}
