"""Lay the base onto the target: one energy from the first step to the last.

The cells of the rest shape (`cells.py`) hold the net together, the target pulls it both ways
(`pulls.py`), harder with every level. The first levels move a few control nodes (`levels.py`), so
the big proportions settle first; then every vertex is free. Lengths inside are in units of the
base's bounding-box diagonal.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import scipy.linalg as dense
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.spatial import cKDTree

from bmaya_bridge.wrapping.asked import Cancelled, Marks, Masks, Progress
from bmaya_bridge.wrapping.belongs import own_part
from bmaya_bridge.wrapping.borders import Borders, hems, rims
from bmaya_bridge.wrapping.cells import Cells
from bmaya_bridge.wrapping.facing import LEAST_COSINE
from bmaya_bridge.wrapping.levels import fields
from bmaya_bridge.wrapping.mesh import (
    MIRROR_SHARE,
    Index,
    Mesh,
    Points,
    mirror_twins,
    sample_surface,
    vertex_normals,
)
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.pulls import REACH_FIRST, REACH_LAST, Pulls
from bmaya_bridge.wrapping.riding import carry, counterparts, loose, riders, twins
from bmaya_bridge.wrapping.still import Mask, Values, aside, cavities, settled
from bmaya_bridge.wrapping.surface import Surface

NODES_FIRST = 24
NODES_GROWTH = 4
NODES_MOST = 1600
FREE_LEVELS = 5
"""Levels after the control nodes, where every vertex moves on its own."""
PULL_FIRST = 30.0
PULL_LAST = 3.0e5
"""The target against the shape of the net, first level and last. Softer at the start than
at 1000, or the net is caught before it has found its place."""
BACK_MOST = 1000.0
"""The samples of the target pull no harder than this. They find the big volumes; at full strength
they dragged a coarse face into the fringe, the brows and the nostrils of a scan."""
SHEAR_COST_NODES = 2.0
"""The price of shear while the control nodes lead, eight times the price after them: the big moves
want a net that goes as a whole. With the later price a finger led round by a mark at its tip
lagged behind (9 % of its length off, 4 % now) and a skirt slid along itself."""
ROUNDS_NODES = 6
ROUNDS_FREE = 3
"""At most so many times the closest points are found again at one level. Three rounds at the
nodes instead of six tripled the error on a whole body."""
STEPS = 3
"""Steps of the net between two searches."""
AT_REST = 0.05
"""A level is over when 95 % of the vertices moved less than this share of their edges."""
MARK_PULL = 3.0
MARK_HOLD = 100.0
"""A mark against the surface that its node answers for, and that its free vertex does. A node is
asked softly: a hand that can only move as a whole must not follow its curled fingertips."""
MARK_SPREAD = 4.0
"""In a morph a mark takes along the skin within so many times its own move."""
MARK_FIRM = 1000.0
"""How hard that skin holds on to its place at the end of the reach, against the shape of the net.
It fades to nothing at the mark. Let go at once, the eyes slid when a mouth was opened."""
STAYED = 0.1
"""What the control nodes moved less than this share of the move of the mark stays where it was:
left free, the rim of a lid takes the skin beside it for its place and jumps there."""
FIXED = 1000.0 * PULL_LAST
ALIKE = 1e-3
"""A target is symmetric when its mirror image lies within this many diagonals of it."""
PAIRED = 0.99
"""A base is symmetric when at least this share of its vertices have a twin: teeth and tongues
are seldom modeled alike."""

Tick = Callable[[str, float, Points], None]


@dataclass(frozen=True)
class Laid:
    points: Points
    pockets: Mask
    """Vertices inside pockets of the base (mouth, eye sockets), left unpulled."""
    held: Values
    """How much every vertex stayed at the base because of a kept part, 1 fully."""
    riding: list[Index]
    """The small separate parts that the target has nothing for; they ride with the skin."""


@dataclass(frozen=True)
class _Lying:
    """What already lies on the target and a mark may still take along, per vertex."""

    firm: Values
    """How hard it is held in place, against the shape of the net; 0 on every other vertex."""
    move: Values
    """How far that mark goes."""


@dataclass(frozen=True)
class _Asked:
    """What is asked of every vertex of the base, in units of its diagonal."""

    keep: Mask
    pulled: Mask
    marks: Marks | None
    hints: Marks | None
    masks: Masks
    aside: Points
    """Where each vertex should lie, seen from the target: off it next to a kept border."""
    lying: _Lying
    same_part: bool
    """The target is this very part and nothing else."""


@dataclass(frozen=True)
class _Job:
    """The part of the base that is solved, in units of its diagonal."""

    net: Net
    keep: Mask
    pulled: Mask
    marks: tuple[sp.csr_matrix, Points] | None
    hints: tuple[sp.csr_matrix, Points] | None
    twins: Masks | None
    borders: list[Index]
    aside: Points
    lying: _Lying
    same_part: bool


def lay(
    base: Net,
    surface: Surface,
    marks: Marks | None = None,
    masks: Masks | None = None,
    morph: bool = False,
    progress: Progress | None = None,
    counterpart: bool = False,
    hints: Marks | None = None,
) -> Laid:
    """New positions for the base vertices, lying on the target, which shares their frame.

    `morph` says the target is the base with some parts changed: what already lies on it stays.
    `counterpart` says it is this very part, with its pockets: they are pulled too.
    `hints` are marks nobody has confirmed: they lead the control nodes, and once every vertex is
    free the target alone decides.
    A symmetric base on a symmetric target is laid symmetrically without being asked.
    """
    masks = masks or Masks()
    n = len(base.points)
    unit = base.mesh.diagonal
    if unit <= 0:
        raise ValueError("the base mesh has no size")
    center = 0.5 * (base.points.min(axis=0) + base.points.max(axis=0))
    rest = Net((base.points - center) / unit, base.counts, base.indices)
    target = Surface(surface.mesh.moved((surface.mesh.points - center) / unit))

    pockets = np.zeros(n, dtype=bool) if counterpart else cavities(rest.mesh)
    pulled = ~pockets if masks.free is None else ~pockets & ~masks.free
    keep = np.zeros(n, dtype=bool) if masks.keep is None else masks.keep.copy()
    if masks.mirror is None:
        masks = _symmetric(base, surface, marks, masks)
    whole = target.mesh
    parts, owned = _apart(rest.mesh, whole, keep, marks, masks.mirror)
    rides = np.zeros(n, dtype=bool)
    rides[np.concatenate([np.empty(0, dtype=np.int64), *parts])] = True
    lies = settled(rest.mesh, target) if morph else np.zeros(n, dtype=bool)
    if taken := [own for own in owned if own is not None]:
        target = Surface(Mesh(whole.points, np.delete(whole.triangles, np.concatenate(taken), 0)))
    placed, hinted = (
        None if some is None else replace(some, targets=(some.targets - center) / unit)
        for some in (marks, hints)
    )
    stays = lies & ~rides
    lying = _Lying(np.zeros(n), np.zeros(n))
    if placed is not None:
        away, move = _led_away(rest.points, placed)
        led = stays & (away < 1.0)
        stays &= ~led
        lying = _Lying(np.where(led, MARK_FIRM * away**2, 0.0), move)
    keep |= stays if masks.mirror is None else stays & stays[masks.mirror]

    off, held = np.zeros_like(rest.points), np.zeros(n)
    if masks.keep is not None:
        off, held = aside(rest.mesh, masks.keep, masks.feather, target)

    def tick(stage: str, share: float, x: Points) -> None:
        if progress is not None and not progress(stage, share, x * unit + center):
            raise Cancelled

    asked = _Asked(keep, pulled & ~keep & ~rides, placed, hinted, masks, off, lying, counterpart)
    out = _skin(rest, asked, rides, target, tick)

    skin = np.flatnonzero(~rides)
    alone = []
    for part, own in zip(parts, owned):  # noqa: B905
        if lies[part].all():
            continue  # teeth that a morph leaves in place do not follow the lip
        out[part] = carry(rest.mesh, out, part, skin)
        if own is None:
            alone.append(part)
        else:
            there = Surface(Mesh(whole.points, whole.triangles[own]))
            out[part] = lay(_part_of(rest, part, out), there, morph=morph, counterpart=True).points
    if taken and masks.mirror is not None:
        out = _alike(rest, out, masks)
    out = out * unit + center
    out[keep] = base.points[keep]
    return Laid(out, pockets, held, alone)


def _led_away(points: Points, marks: Marks) -> tuple[Values, Values]:
    """How far each vertex is from the marks of a morph, 1 at the end of their reach, and the move
    of the mark it is within the reach of."""
    start = marks.on(points)
    move = np.linalg.norm(marks.targets - start, axis=1)
    led = np.flatnonzero(move > 0)
    if not len(led):
        return np.ones(len(points)), np.zeros(len(points))
    ends = [np.linalg.norm(points[:, None] - at[led], axis=2) for at in (start, marks.targets)]
    away = np.minimum(*ends) / (MARK_SPREAD * move[led])
    nearest = away.argmin(axis=1)
    return away[np.arange(len(points)), nearest], move[led][nearest]


def _skin(rest: Net, asked: _Asked, rides: Mask, target: Surface, tick: Tick) -> Points:
    """Solve the polygons that may move; the others only cover the target where they stay."""
    starts = np.cumsum(rest.counts) - rest.counts
    riding = rides[rest.indices[starts]]
    live = np.logical_or.reduceat(~asked.keep[rest.indices], starts) & ~riding
    out = rest.points.copy()
    if not live.any():
        return out
    corners = np.repeat(live, rest.counts)
    ids = np.unique(rest.indices[corners])
    place = np.full(len(out), -1, dtype=np.int64)
    place[ids] = np.arange(len(ids))

    twins = None
    masks = asked.masks
    if masks.mirror is not None:
        twin = place[masks.mirror[ids]]
        outside = twin < 0
        assert asked.keep[ids[outside]].all(), "mirror needs keep to name both twins"
        twin[outside] = np.flatnonzero(outside)
        twins = Masks(mirror=twin, mirror_axis=masks.mirror_axis)
    job = _Job(
        Net(rest.points[ids], rest.counts[live], place[rest.indices[corners]]),
        asked.keep[ids],
        asked.pulled[ids],
        None if asked.marks is None else _rows(asked.marks, place, len(ids)),
        None if asked.hints is None else _rows(asked.hints, place, len(ids)),
        twins,
        [place[rim] for rim in _ends(rest.mesh) if asked.pulled[rim].all()],
        asked.aside[ids],
        _Lying(asked.lying.firm[ids], asked.lying.move[ids]),
        asked.same_part,
    )
    still = None
    stays = ~live & ~riding
    if stays.any():
        staying = Net(rest.points, rest.counts[stays], rest.indices[np.repeat(stays, rest.counts)])
        still = Surface(staying.mesh)

    def shown(stage: str, share: float, x: Points) -> None:
        out[ids] = x
        tick(stage, share, out)

    out[ids] = _solve(job, target, still, shown)
    return out


def _ends(mesh: Mesh) -> list[Index]:
    """Where the surface of the base ends: its open borders and the hems of cloth with two sides."""
    surface = Surface(mesh)
    return [*rims(surface), *hems(surface)]


def _part_of(net: Net, vertices: Index, points: Points) -> Net:
    """A separate part of the net on its own, at `points`."""
    place = np.full(len(points), -1, dtype=np.int64)
    place[vertices] = np.arange(len(vertices))
    own = place[net.indices[np.cumsum(net.counts) - net.counts]] >= 0
    corners = net.indices[np.repeat(own, net.counts)]
    return Net(points[vertices], net.counts[own], place[corners])


def _apart(
    mesh: Mesh, target: Mesh, keep: Mask, marks: Marks | None, mirror: Index | None
) -> tuple[list[Index], list[Index | None]]:
    """The parts that leave the solve of the skin, and the triangles of the target each has for
    itself: not the ones the caller holds or has put marks on.

    Small parts beside the skin ride with it or go onto their counterpart. Any other separate part
    with a twin on the target is laid onto that twin alone; when most have one, the target is
    made of the same parts, and those without a twin ride instead of looking for a place on it.
    """
    asked = keep.copy()
    if marks is not None:
        asked[marks.corners.ravel()] = True
    if mirror is not None:
        asked |= asked[mirror]
    hanging = [part for part in loose(mesh) if not asked[part].any()]
    theirs = dict(zip([part[0] for part in hanging], twins(mesh, hanging, target)))  # noqa: B905
    small = [part for part in riders(mesh) if not asked[part].any()]
    beside = [part for part in small if theirs[part[0]] is None]
    owned = dict(zip([part[0] for part in beside], counterparts(mesh, beside, target)))  # noqa: B905
    taken = {own[0] for own in theirs.values() if own is not None}
    owned = {first: None if own is None or own[0] in taken else own for first, own in owned.items()}

    paired = sum(own is not None for own in theirs.values())
    parts, own_of = [], []
    for part in hanging:
        own = theirs[part[0]] if theirs[part[0]] is not None else owned.get(part[0])
        if own is not None or part[0] in owned or 2 * paired > len(hanging):
            parts.append(part)
            own_of.append(own)
    return parts, own_of


def _solve(
    job: _Job,
    target: Surface,
    still: Surface | None,
    tick: Tick,
) -> Points:
    net, rest, movable = job.net, job.net.points, ~job.keep
    cells = Cells(net)
    stiff = Cells(net, SHEAR_COST_NODES)
    borders = Borders(job.borders, target, job.same_part)
    borders.pair(rest)

    def part_at(x: Points) -> Pulls:
        own = own_part(net.mesh.moved(x), borders.unpaired(), target, REACH_FIRST)
        whole = target.mesh
        part = target if own.all() else Surface(Mesh(whole.points, whole.triangles[own]))
        return Pulls(net, part, job.pulled, movable, still, borders)

    pulls = part_at(rest)
    weight = np.where(job.pulled, cells.mass, 0.0)
    weight /= max(weight.sum(), 1e-30)
    free = np.flatnonzero(movable)

    nodes = []
    while (count := NODES_FIRST * NODES_GROWTH ** len(nodes)) <= min(NODES_MOST, len(free) // 4):
        nodes.append(count)
    levels = [*nodes, *[0] * FREE_LEVELS]

    def descend(steps: range, x: Points) -> Points:
        for level in steps:
            count = levels[level]
            share = level / max(len(levels) - 1, 1)
            strength = PULL_FIRST * (PULL_LAST / PULL_FIRST) ** share
            reach = max(REACH_LAST, REACH_FIRST * 0.5**level)
            basis = fields(net, movable, count, pulls.area) if count else None
            for _ in range(ROUNDS_NODES if count else ROUNDS_FREE):
                before = x
                x = _round(job, stiff if count else cells, pulls, weight, strength, reach, basis, x)
                tick(f"{count} nodes" if count else "every vertex", share, x)
                step = np.linalg.norm(x - before, axis=1)[free] / net.shortest[free]
                if np.quantile(step, 0.95) < AT_REST:
                    break
        return x

    rough = range(len(nodes))
    x = _between(job, cells, borders, weight) if job.same_part else rest.copy()
    x = descend(rough, x)
    if borders.pair(x):
        # a border led to its place vertex by vertex leaves the rows next to it hanging past it
        pulls = part_at(x)
        x = descend(rough, x)
    if nodes:
        lying = job.lying
        stayed = np.linalg.norm(x - rest, axis=1) < STAYED * lying.move
        firm = np.where((lying.firm > 0) & stayed, FIXED, lying.firm)
        job = replace(job, lying=_Lying(firm, lying.move))
    x = descend(range(len(nodes), len(levels)), x)

    x = _snap(net.mesh.moved(x - job.aside), target, job.pulled) + job.aside
    if job.twins is not None:
        x = _alike(net, x, job.twins)
    x[job.keep] = rest[job.keep]
    return x


def _between(job: _Job, cells: Cells, borders: Borders, weight: Values) -> Points:
    """The net stretched evenly between its borders, each at the border it goes to, before the
    target pulls: found vertex by vertex, a lock twice as long had all of its growth in the last
    rows, the others were already held by the places next to them."""
    x = job.net.points.copy()
    free = np.flatnonzero(~job.keep)
    if not len(borders.find(x).vertices):
        return x
    for _ in range(ROUNDS_NODES):
        led = borders.find(x)
        hold = np.zeros(len(x))
        hold[led.vertices] = PULL_LAST * weight[led.vertices]
        places = x.copy()
        places[led.vertices] = led.places
        matrix = (cells.matrix + sp.diags(hold)).tocsr()
        factor = spla.splu(sp.csc_matrix(matrix[free][:, free] + 1e-10 * sp.identity(len(free))))
        for _ in range(STEPS):
            gap = cells.pull(cells.maps(x)) + hold[:, None] * places - matrix @ x
            x = x.copy()
            x[free] += factor.solve(gap[free])
    return x


def _round(
    job: _Job,
    cells: Cells,
    pulls: Pulls,
    weight: Values,
    strength: float,
    reach: float,
    basis: sp.csr_matrix | None,
    x: Points,
) -> Points:
    """Find the closest points once, then let the net settle between them."""
    sure, front, back = pulls.find(x - job.aside, reach)
    back_aside = back.rows @ job.aside
    front_weight = sp.diags(strength * weight * sure)
    back_weight = min(strength, BACK_MOST) * pulls.sample_share
    firm = sp.diags(weight * job.lying.firm)
    matrix = cells.matrix + front_weight + firm + back_weight * (back.rows.T @ back.rows)
    free = np.flatnonzero(~job.keep)
    led = [some for some in (job.marks, job.hints if basis is not None else None) if some]
    if led:
        rows, places = (
            sp.vstack([some[0] for some in led]),
            np.concatenate([some[1] for some in led]),
        )
        mark_weight = sp.diags(strength * _mark_share(rows, basis, len(free)))
        matrix = matrix + rows.T @ mark_weight @ rows
    matrix = matrix.tocsr()

    if basis is None:
        part = matrix[free][:, free] + 1e-10 * sp.identity(len(free))
        factor = spla.splu(sp.csc_matrix(part))
    else:
        small = (basis.T @ matrix @ basis).toarray()
        small[np.diag_indices_from(small)] += 1e-9 * np.trace(small) / len(small) + 1e-12
        factor = dense.cho_factor(small)

    for _ in range(STEPS):
        on_target = x - job.aside
        right = cells.pull(cells.maps(x)) + front_weight @ (front.goal(on_target) + job.aside)
        right += back_weight * (back.rows.T @ (back.goal(on_target) + back_aside))
        right += firm @ job.net.points
        if led:
            right += rows.T @ (mark_weight @ places)
        gap = right - matrix @ x
        if basis is None:
            x = x.copy()
            x[free] += factor.solve(gap[free])
        else:
            x = x + basis @ dense.cho_solve(factor, basis.T @ gap)
        if job.twins is not None:
            x = _alike(job.net, x, job.twins)
    return x


def _mark_share(rows: sp.csr_matrix, basis: sp.csr_matrix | None, free: int) -> Values:
    """The weight of each mark against the whole surface. The marks of one node share its part."""
    if basis is None:
        return np.full(rows.shape[0], MARK_HOLD / free)
    felt = rows @ basis
    crowd = np.asarray(felt.sum(axis=0)).ravel()
    return MARK_PULL / basis.shape[1] * np.asarray(felt @ (1.0 / np.maximum(crowd, 1.0)))


def _alike(net: Net, x: Points, twins: Masks) -> Points:
    """Both twins of every pair moved by the mean of their two moves; a vertex without a twin
    keeps its own."""
    axis, twin = twins.mirror_axis, twins.mirror
    flip = np.ones(3)
    flip[axis] = -1.0
    move = x - net.points
    mean = 0.5 * (move + move[twin] * flip)
    aside = 2.0 * np.abs(net.points[:, axis]) > MIRROR_SHARE * net.shortest
    lone = aside & (twin == np.arange(len(x)))
    mean[lone] = move[lone]
    return np.asarray(net.points + mean)


def _snap(mesh: Mesh, target: Surface, pulled: Mask) -> Points:
    """Set every pulled vertex with a trustworthy place next to it onto that place."""
    hits = target.closest(mesh.points, facing=vertex_normals(mesh), least=LEAST_COSINE)
    near = pulled & (hits.distances <= REACH_LAST) & ~target.on_open_border(hits)
    return np.where(near[:, None], hits.points, mesh.points)


def _rows(marks: Marks, place: Index, count: int) -> tuple[sp.csr_matrix, Points] | None:
    inside = (place[marks.corners] >= 0).all(axis=1)
    if not inside.any():
        return None
    corners = place[marks.corners[inside]]
    row = np.repeat(np.arange(len(corners)), corners.shape[1])
    entries = (marks.weights[inside].ravel(), (row, corners.ravel()))
    rows = sp.csr_matrix(entries, (len(corners), count))
    return rows, marks.targets[inside]


def _symmetric(base: Net, surface: Surface, marks: Marks | None, masks: Masks) -> Masks:
    """`masks` with the twins of a base, a target and marks that are symmetric across x = 0."""
    flip = np.array([-1.0, 1.0, 1.0])
    slack = ALIKE * base.mesh.diagonal
    samples, _, _ = sample_surface(surface.mesh, 2000)
    if np.quantile(surface.closest(samples * flip).distances, 0.99) > slack:
        return masks
    if marks is not None:
        pairs = np.hstack([marks.on(base.points), marks.targets])
        apart, _ = cKDTree(pairs).query(pairs * np.tile(flip, 2))
        if apart.max() > slack:
            return masks
    twin, found = mirror_twins(base.mesh)
    named = [mask for mask in (masks.keep, masks.free) if mask is not None]
    if found.mean() < PAIRED or any(not np.array_equal(mask, mask[twin]) for mask in named):
        return masks
    return Masks(masks.free, masks.keep, masks.feather, twin)
