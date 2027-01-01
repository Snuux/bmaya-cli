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

from bmaya_bridge.wrapping.align import Similarity, umeyama
from bmaya_bridge.wrapping.asked import Cancelled, Marks, Masks, Progress
from bmaya_bridge.wrapping.belongs import own_part
from bmaya_bridge.wrapping.borders import Borders, hems, partly_moved, rims
from bmaya_bridge.wrapping.cells import Cells
from bmaya_bridge.wrapping.facing import LEAST_COSINE
from bmaya_bridge.wrapping.inside import unfold
from bmaya_bridge.wrapping.layers import lone_side, set_behind, through
from bmaya_bridge.wrapping.levels import fields
from bmaya_bridge.wrapping.lids import Rows
from bmaya_bridge.wrapping.mesh import (
    MIRROR_SHARE,
    Index,
    Mesh,
    Points,
    sample_surface,
    vertex_normals,
)
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.partplace import onto_its_own
from bmaya_bridge.wrapping.passage import Passage, bridged, onto
from bmaya_bridge.wrapping.pulls import REACH_FIRST, REACH_LAST, Pulls
from bmaya_bridge.wrapping.riding import apart, carry, host, mirrored, riders, seated
from bmaya_bridge.wrapping.still import (
    HOLE_SKIN,
    POCKET,
    Mask,
    Values,
    beyond,
    cavities,
    round_holes,
    settled,
)
from bmaya_bridge.wrapping.surface import Surface, without_specks
from bmaya_bridge.wrapping.turnups import turned_in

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
HINT_PULL = 1.5
"""A hint against the same surface. At 3, as a mark, the found fingertips took the palm
of a fist along by 0.31 % of its diagonal, 0.28 % now; at 1 a finger bent by 200 degrees falls
short."""
RIM_PULL = 1.0
"""A lid or a lip against its rim on the target, for the pull of the surface on one vertex 1."""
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

SEAT_STEPS = 8
SEAT_SLOPE = 0.2
SEAT_MET = 0.01
"""The place where a line meets the target is looked for in so many steps, each to the plane of
the closest place; a plane that runs along the line within 12 degrees is not stepped to. The
line has met the target when the place found lies within a hundredth of the way gone."""

Tick = Callable[[str, float, Points], None]


@dataclass(frozen=True)
class Laid:
    points: Points
    pockets: Mask
    """Vertices inside pockets of the base (mouth, eye sockets) and round its eye holes that the
    target does not have, left unpulled."""
    held: Values
    """How much every vertex stayed at the base because of a kept part, 1 fully."""
    riding: list[Index]
    """The small separate parts that the target has nothing for; they ride with the skin."""
    passage: Passage | None = None


@dataclass(frozen=True)
class _Lying:
    """What already lies on the target and a mark may still take along, per vertex."""

    firm: Values
    """How hard it is held in place, against the shape of the net; 0 on every other vertex."""
    move: Values
    """How far that mark goes."""


@dataclass(frozen=True)
class _Seats:
    """Vertices with the place on the target each is held to."""

    vertices: Index
    places: Points


@dataclass(frozen=True)
class _Asked:
    """What is asked of every vertex of the base, in units of its diagonal."""

    keep: Mask
    pulled: Mask
    marks: Marks | None
    hints: Marks | None
    rims: Rows | None
    unseen: Mask
    masks: Masks
    onto: Points
    """The way from a kept border to the target; the net is laid with the border there."""
    lying: _Lying
    same_part: bool
    """The target is this very part and nothing else."""
    ends: list[Index]
    """Where the surface of the base ends, as edges (m, 3)."""
    moved: list[Index]
    """Those of them that a morph moved in part. They go onto their borders on the target, turned
    into a socket or not: left to the closest places a shut eye came out wide open."""


@dataclass(frozen=True)
class _Job:
    """The part of the base that is solved, in units of its diagonal."""

    net: Net
    keep: Mask
    pulled: Mask
    unsampled: Mask
    """No sample of the target pulls here: left free by the caller, not because it is the inside
    of a mouth, or fingers that are one lump on the target."""
    marks: tuple[sp.csr_matrix, Points] | None
    hints: tuple[sp.csr_matrix, Points] | None
    rims: Rows | None
    unseen: Mask
    """On the rim of an opening of the base's face that the target does not show."""
    twins: Masks | None
    borders: list[Index]
    hidden: list[Index]
    """Borders with a vertex in a pocket: the edge of a lid turned into its socket."""
    onto: Points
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
    rims: Rows | None = None,
    unseen: Index | None = None,
    pocket: float = 0.0,
) -> Laid:
    """New positions for the base vertices, lying on the target, which shares their frame and
    comes without its turned-in ends (`turnups.outer`).

    `morph` says the target is the base with some parts changed: what already lies on it stays.
    `counterpart` says it is this very part, with its pockets: they are pulled too.
    `hints` are marks nobody has confirmed: they lead the control nodes, and once every vertex is
    free the target alone decides.
    `rims` are lids and lips of the base with the rims of the target they belong on, found by
    shape as well: they are led there softly at every level.
    `unseen` are vertices on the rims of the eyes and the mouth of the base that the target does
    not show: the skin around such a hole keeps the form the control nodes gave it, and what lies
    behind it, a bag up to `pocket` diagonals deep, is not pulled.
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
    turned = np.empty(0, dtype=np.int64)
    if not (morph or counterpart):
        turned = turned_in(Surface(rest.mesh))
    outer = Mesh(rest.points, np.delete(rest.mesh.triangles, turned, axis=0))

    keep = np.zeros(n, dtype=bool) if masks.keep is None else masks.keep.copy()
    if masks.mirror is None:
        masks = _symmetric(base, surface, marks, masks)
    whole = target.mesh
    parts, owned = apart(rest.mesh, whole, _named(keep, marks, masks.mirror))
    rides = np.zeros(n, dtype=bool)
    rides[np.concatenate([np.empty(0, dtype=np.int64), *parts])] = True
    pockets = np.zeros(n, dtype=bool)
    if not counterpart:
        whole_skin = _without_locks(rest.mesh, parts)
        pockets = cavities(whole_skin)
        if pocket > POCKET:
            pockets |= cavities(whole_skin, pocket)
    pockets[np.setdiff1d(rest.mesh.triangles[turned], outer.triangles)] = True
    pulled = ~pockets if masks.free is None else ~pockets & ~masks.free
    lies = off_it = np.zeros(n, dtype=bool)
    if morph:
        if not counterpart:
            off_it = beyond(rest.mesh, target)
        lies = settled(rest.mesh, target) | off_it
    left = whole
    if taken := [own for own in owned if own is not None]:
        left = Mesh(whole.points, np.delete(whole.triangles, np.concatenate(taken), 0))
    left = without_specks(left)
    if left is not whole:
        target = Surface(left)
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

    named = off_it if masks.keep is None else off_it | masks.keep
    way = np.zeros_like(rest.points)
    if masks.feather != 0:
        way[named] = onto(rest, keep, target)[named]

    def tick(stage: str, share: float, x: Points) -> None:
        if progress is not None and not progress(stage, share, x * unit + center):
            raise Cancelled

    pulled &= ~keep & ~rides
    edges = None if rims is None else rims.moved(center, 1.0 / unit)
    lone = np.zeros(n, dtype=bool)
    if unseen is not None:
        lone[unseen] = True
    ends = _ends(outer)
    moved = partly_moved(ends, rest.points, lies & ~off_it & ~rides, target) if morph else []
    asked = _Asked(
        keep,
        pulled,
        placed,
        hinted,
        edges,
        lone,
        masks,
        way,
        lying,
        counterpart,
        [rim for rim in ends if not any(rim is other for other in moved)],
        moved,
    )
    out, rim = _skin(rest, asked, rides, target, tick)
    out, held, passage = bridged(rest, named, way, out, masks.feather)
    if masks.mirror is not None:
        out = _alike(rest, out, masks)
    pockets |= rim

    skin = np.flatnonzero(~rides)
    alone = []
    small = {part[0] for part in riders(rest.mesh)}
    for k in np.argsort([-len(part) for part in parts], kind="stable"):
        part, own, beside = parts[k], owned[k], parts[k][0] in small
        if lies[part].all():
            continue  # teeth that a morph leaves in place do not follow the lip
        on = host(rest.mesh, part, parts, skin) if beside else skin
        out[part] = carry(rest.mesh, out, part, on)
        if own is None:
            if beside:
                out[part] = seated(rest.mesh, out, part, ~rides)
            alone.append(part)
            continue
        there = Mesh(whole.points, whole.triangles[own])
        if beside:
            net = _part_of(rest, part, rest.points)
            turns = [Similarity.identity(), umeyama(net.points, out[part])]
            out[part] = onto_its_own(net.mesh, there, turns).apply(net.points)
        net = _part_of(rest, part, out)
        out[part] = lay(net, Surface(there), morph=morph, counterpart=True).points
    if taken and masks.mirror is not None:
        out = _alike(rest, out, masks)
    out = out * unit + center
    out[keep] = base.points[keep]
    return Laid(out, pockets, held, alone, passage)


def _without_locks(mesh: Mesh, parts: list[Index]) -> Mesh:
    """The mesh without those of the parts that leave the skin which are the model itself: locks
    round the rim of a cap would make a pocket of it. An eyeball stays, the inner side of a lid is
    a pocket because of it."""
    beside = {part[0] for part in riders(mesh)}
    locks = [part for part in parts if part[0] not in beside]
    if not locks:
        return mesh
    return Mesh(mesh.points, mesh.triangles[~np.isin(mesh.triangles[:, 0], np.concatenate(locks))])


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


def _skin(
    rest: Net, asked: _Asked, rides: Mask, target: Surface, tick: Tick
) -> tuple[Points, Mask]:
    """Solve the polygons that may move; the others only cover the target where they stay. Also
    returns the rims of holes that were left alone."""
    starts = np.cumsum(rest.counts) - rest.counts
    riding = rides[rest.indices[starts]]
    wanted = ~asked.keep
    for rim in asked.moved:
        wanted[rim] = True
    live = np.logical_or.reduceat(wanted[rest.indices], starts) & ~riding
    out, alone = rest.points.copy(), np.zeros(len(rest.points), dtype=bool)
    if not live.any():
        return out, alone
    corners = np.repeat(live, rest.counts)
    ids = np.unique(rest.indices[corners])
    place = np.full(len(out), -1, dtype=np.int64)
    place[ids] = np.arange(len(ids))

    twins = None
    masks = asked.masks
    if masks.mirror is not None:
        twin = place[masks.mirror[ids]]
        outside = twin < 0  # the twin stays, rides or has no polygon: this one moves by itself
        twin[outside] = np.flatnonzero(outside)
        twins = Masks(mirror=twin, mirror_axis=masks.mirror_axis)
    ends = [rim for rim in asked.ends if not (asked.keep | rides)[rim].any()]
    job = _Job(
        Net(rest.points[ids], rest.counts[live], place[rest.indices[corners]]),
        asked.keep[ids],
        asked.pulled[ids],
        _any(len(rest.points), masks.free, masks.lumped)[ids],
        None if asked.marks is None else _rows(asked.marks, place, len(ids)),
        None if asked.hints is None else _rows(asked.hints, place, len(ids)),
        None if asked.rims is None else asked.rims.within(place),
        asked.unseen[ids],
        twins,
        [place[rim] for rim in [*asked.moved, *(rim for rim in ends if asked.pulled[rim].all())]],
        [place[rim] for rim in ends if not asked.pulled[rim].all()],
        asked.onto[ids],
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

    out[ids], alone[ids] = _solve(job, target, still, shown)
    return out, alone


def _any(count: int, *masks: Mask | None) -> Mask:
    return np.logical_or.reduce([np.zeros(count, bool), *(m for m in masks if m is not None)])


def _named(keep: Mask, marks: Marks | None, mirror: Index | None) -> Mask:
    """The vertices the caller holds or has put marks on, and their twins across the middle."""
    asked = keep.copy()
    if marks is not None:
        asked[marks.corners.ravel()] = True
    if mirror is not None:
        asked |= asked[mirror]
    return asked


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


def _solve(
    job: _Job,
    target: Surface,
    still: Surface | None,
    tick: Tick,
    refused: frozenset[int] = frozenset(),
) -> tuple[Points, Mask]:
    """Where the net comes to lie, and the rims of holes that were left alone. The `refused` of its
    borders are known to have no counterpart."""
    asked = job
    net, rest, movable = job.net, job.net.points, ~job.keep
    cells = Cells(net)
    stiff = Cells(net, SHEAR_COST_NODES)
    borders = Borders(job.borders, target, job.same_part, refused)
    borders.pair(rest)

    ends = [*job.borders, *job.hidden]
    around = round_holes(net.mesh, ends, HOLE_SKIN)
    holes = list(zip(ends, round_holes(net.mesh, ends), around))  # noqa: B905
    if job.marks is not None:
        marked = np.unique(job.marks[0].indices)
        holes = [hole for hole in holes if not np.isin(hole[1], marked).any()]

    def alone() -> list[tuple[Index, Index, Index]]:
        """The holes no border of the target leads: border, rim and the skin around."""
        return [hole for hole in holes if not np.isin(hole[1], borders.led()).any()]

    def part_at(x: Points) -> Pulls:
        own = own_part(net.mesh.moved(x), borders.unpaired(), target, REACH_FIRST)
        whole = target.mesh
        part = target if own.all() else Surface(Mesh(whole.points, whole.triangles[own]))
        rim = np.zeros(len(x), dtype=bool)
        for _, hole, _ in alone():
            rim[hole] = True
        return Pulls(net, part, job.pulled & ~rim, movable, still, borders, job.unsampled | rim)

    pulls = part_at(rest)
    weight = np.where(job.pulled, cells.mass, 0.0)
    whole = max(weight.sum(), 1e-30)
    weight /= whole
    rim_pull = None if job.rims is None else RIM_PULL * cells.mass[job.rims.vertices] / whole
    free = np.flatnonzero(movable)

    nodes = []
    while (count := NODES_FIRST * NODES_GROWTH ** len(nodes)) <= min(NODES_MOST, len(free) // 4):
        nodes.append(count)
    levels = [*nodes, *[0] * FREE_LEVELS]

    def descend(steps: range, x: Points, seats: _Seats | None = None) -> Points:
        for level in steps:
            count = levels[level]
            share = level / max(len(levels) - 1, 1)
            strength = PULL_FIRST * (PULL_LAST / PULL_FIRST) ** share
            reach = max(REACH_LAST, REACH_FIRST * 0.5**level)
            basis = fields(net, movable, count, pulls.area) if count else None
            for _ in range(ROUNDS_NODES if count else ROUNDS_FREE):
                before = x
                shape = stiff if count else cells
                x = _round(job, shape, pulls, weight, rim_pull, strength, reach, basis, seats, x)
                tick(f"{count} nodes" if count else "every vertex", share, x)
                step = np.linalg.norm(x - before, axis=1)[free] / net.shortest[free]
                if np.quantile(step, 0.95) < AT_REST:
                    break
        return x

    rough = range(len(nodes))
    x = rest + job.onto
    if borders.far:
        x = _between(job, cells, borders, weight, x)
    x = descend(rough, x)
    if borders.pair(x):
        # a border led to its place vertex by vertex leaves the rows next to it hanging past it
        pulls = part_at(x)
        if borders.far:
            x = _between(job, cells, borders, weight, x)
        x = descend(rough, x)
    if nodes:
        lying = job.lying
        stayed = np.linalg.norm(x - rest, axis=1) < STAYED * lying.move
        firm = np.where((lying.firm > 0) & stayed, FIXED, lying.firm)
        job = replace(job, lying=_Lying(firm, lying.move))
    lone = [(border, skin) for border, rim, skin in alone() if job.unseen[rim].any()]
    seats = _seats(x, lone, target)
    x = descend(range(len(nodes), len(levels)), x, seats)
    if crushed := borders.crushed(net, x):
        past = np.zeros(len(x), dtype=bool)
        past[np.concatenate([job.borders[a][:, :2].ravel() for a in crushed])] = True
        asked = replace(asked, pulled=asked.pulled & ~past, unsampled=asked.unsampled | past)
        return _solve(asked, target, still, tick, refused | crushed)

    x = _snap(net.mesh.moved(x), target, pulls.pulled)
    held = job.keep.copy()
    held[borders.led()] = True
    if job.marks is not None:
        held[job.marks[0].indices] = True
    x = unfold(net, cells, x, target, pulls.pulled, held)
    lone = lone_side(net, x, target, through(net)) & ~held & ~asked.unsampled
    if lone.any():
        x = set_behind(net, x, lone)
    if job.twins is not None:
        x = _alike(net, x, job.twins)
    x[job.keep] = (rest + job.onto)[job.keep]
    return x, job.pulled & ~pulls.pulled


def _seats(x: Points, holes: list[tuple[Index, Index]], target: Surface) -> _Seats | None:
    """Where the skin around each of these holes, eyes the target does not show, comes to lie
    once every vertex is free: where the line through the vertex along the axis of its hole meets
    the target. Seen along that axis the lids keep the form the control nodes gave them.

    Left to the closest places, lids that lie in a socket spread over the bulge of a shut eye and
    slid into the hollows around it: an eye stood 10 degrees aslant, its inner corner beside the
    nose. A vertex whose line misses the target is left to its closest place.
    """
    vertices, places = [np.empty(0, dtype=np.int64)], [np.empty((0, 3))]
    for border, skin in holes:
        corners = np.unique(border[:, :2])
        axis = np.linalg.svd(x[corners] - x[corners].mean(axis=0), full_matrices=False)[2][2]
        at = x[skin].copy()
        for _ in range(SEAT_STEPS):
            hits = target.closest(at)
            normals = target.normals[hits.triangles]
            off = np.einsum("ij,ij->i", hits.points - at, normals)
            slope = normals @ axis
            steep = np.abs(slope) > SEAT_SLOPE
            at[steep] += (off[steep] / slope[steep])[:, None] * axis
        met = target.closest(at).distances <= SEAT_MET * np.linalg.norm(at - x[skin], axis=1)
        vertices.append(skin[met])
        places.append(at[met])
    if len(vertices) == 1:
        return None
    return _Seats(np.concatenate(vertices), np.concatenate(places))


def _between(job: _Job, cells: Cells, borders: Borders, weight: Values, x: Points) -> Points:
    """The net stretched evenly between its borders, each at the border it goes to, before the
    target pulls: found vertex by vertex, a lock twice as long had all of its growth in the last
    rows, the others were already held by the places next to them."""
    x = x.copy()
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
    rim_pull: Values | None,
    strength: float,
    reach: float,
    basis: sp.csr_matrix | None,
    seats: _Seats | None,
    x: Points,
) -> Points:
    """Find the closest points once, then let the net settle between them."""
    sure, front, back = pulls.find(x, reach)
    if seats is not None:
        front.to[seats.vertices] = seats.places
        front.across[seats.vertices] = 1.0
    front_weight = sp.diags(strength * weight * sure)
    back_weight = min(strength, BACK_MOST) * pulls.sample_share
    firm = sp.diags(weight * job.lying.firm)
    matrix = cells.matrix + front_weight + firm + back_weight * (back.rows.T @ back.rows)
    free = np.flatnonzero(~job.keep)
    led = []
    if job.marks is not None:
        led.append((*job.marks, MARK_PULL))
    if job.hints is not None and basis is not None:
        led.append((*job.hints, HINT_PULL))
    if led:
        rows = sp.vstack([some for some, _, _ in led])
        places = np.concatenate([to for _, to, _ in led])
        pull = np.concatenate([np.full(len(to), hard) for _, to, hard in led])
        mark_weight = sp.diags(strength * _mark_share(rows, basis, len(free), pull))
        matrix = matrix + rows.T @ mark_weight @ rows
    if job.rims is not None:
        rims = job.rims.wishes(x)
        rim_weight = sp.diags(strength * rim_pull)
        matrix = matrix + rims.rows.T @ rim_weight @ rims.rows
    matrix = matrix.tocsr()

    if basis is None:
        part = matrix[free][:, free] + 1e-10 * sp.identity(len(free))
        factor = spla.splu(sp.csc_matrix(part))
    else:
        small = (basis.T @ matrix @ basis).toarray()
        small[np.diag_indices_from(small)] += 1e-9 * np.trace(small) / len(small) + 1e-12
        factor = dense.cho_factor(small)

    for _ in range(STEPS):
        right = cells.pull(cells.maps(x)) + front_weight @ front.goal(x)
        right += back_weight * (back.rows.T @ back.goal(x))
        right += firm @ job.net.points
        if led:
            right += rows.T @ (mark_weight @ places)
        if job.rims is not None:
            right += rims.rows.T @ (rim_weight @ rims.goal(x))
        gap = right - matrix @ x
        if basis is None:
            x = x.copy()
            x[free] += factor.solve(gap[free])
        else:
            x = x + basis @ dense.cho_solve(factor, basis.T @ gap)
        if job.twins is not None:
            x = _alike(job.net, x, job.twins)
    return x


def _mark_share(
    rows: sp.csr_matrix, basis: sp.csr_matrix | None, free: int, pull: Values
) -> Values:
    """The weight of each mark against the whole surface, `pull` while the nodes lead. The marks
    of one node share its part."""
    if basis is None:
        return np.full(rows.shape[0], MARK_HOLD / free)
    felt = rows @ basis
    crowd = np.asarray(felt.sum(axis=0)).ravel()
    return pull / basis.shape[1] * np.asarray(felt @ (1.0 / np.maximum(crowd, 1.0)))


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
    twin, found = mirrored(base.mesh)
    named = [mask for mask in (masks.keep, masks.free, masks.lumped) if mask is not None]
    if found.mean() < PAIRED or any(not np.array_equal(mask, mask[twin]) for mask in named):
        return masks
    return replace(masks, mirror=twin)
