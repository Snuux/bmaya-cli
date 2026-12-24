"""UV islands in the 0-1 square: turned straight, one scale for all, a gap between them.

Pure Python: no maya import. Islands are drawn as rows of cells, and the whole square is one
integer with a bit per cell, so a few shifts test an island at every place at once.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.occlusion import cross
from bmaya_bridge.skeleton import dot
from bmaya_bridge.statespec import number
from bmaya_bridge.uvcheck import UV, Layout, Vec, face_area_3d, shell_faces, signed_area
from bmaya_bridge.uvcheck import cross as corner

# Two UVs, and by how much the ground on one side of the line is covered more often.
Line = tuple[UV, UV, int]
Turns = Sequence[int]

# An area below this share of the squared size is a line, not a surface.
THIN = 1e-6
# Border edges within this many degrees of each other run the same way.
SAME_WAY = 2.0
# The share of its border that has to run one way, or square to it, to set an island's turn.
CLEAR = 0.3
# How steep and how much of one mind an island is, 0 to 1: over FAINT_UP its upper end picks
# the quarter turn, over CLEAR_UP the turn itself.
FAINT_UP = 0.1
CLEAR_UP = 0.3
# An upright island this many degrees off its straight edges takes the straight turn.
UP_SLACK = 5.0

# Cells along the square while the order and the turns are searched, and for the last step.
COARSE = 256
FINE = 512
DROP = 0.93
# Orders tried for one scale: up to MOST_TRIES, fewer when the islands make many runs.
MOST_TRIES = 16
WORK = 30_000
FINE_TRIES = 4
LEAST_SCALE = 0.05


SCALE_HINT = (
    "--scale takes a mesh (head=1.5), a shell number from the `bmaya uv` report (3=2), or a shell "
    "of one of several meshes (head:3=2); the factor is on length, more than 0."
)


class Scale(NamedTuple):
    """`mesh` is empty for the only mesh, `shell` None for all of its shells."""

    mesh: str
    shell: int | None
    factor: float


class Island(NamedTuple):
    """One shell ready to pack: its border at its size on the mesh, turned straight or
    upright, and the quarter turns it may still take."""

    lines: list[Line]
    turns: Turns
    size: float
    angle: float
    collapsed: bool


class Mask(NamedTuple):
    """The cells an island needs with half the gap around it, a row of bits each. `runs` are
    its blocks of filled cells: first row, rows, first cell, cells."""

    rows: list[int]
    width: int
    cells: int
    corner: UV
    runs: list[tuple[int, int, int, int]]


class Place(NamedTuple):
    """An island's quarter turns, and the cell its lower left corner goes to."""

    turns: int
    x: int
    y: int


class Fit(NamedTuple):
    scale: float
    cell: float
    order: list[int]
    masks: list[dict[int, Mask]]
    places: list[Place]


class Packed(NamedTuple):
    """The new UVs of each layout, how much UV a scene unit gets, and the shells that have an
    area on the mesh but none in UV: layout and shell number."""

    uvs: list[list[UV]]
    scale: float
    collapsed: list[tuple[int, int]]


def parse_scale(item: str) -> Scale:
    what, _, text = item.rpartition("=")
    factor = number(text)
    if not what or factor is None or factor <= 0.0:
        raise BridgeError(f"Bad --scale '{item}'.", hint=SCALE_HINT)
    mesh, _, last = what.rpartition(":")
    if last.isdecimal():
        return Scale(mesh, int(last), factor)
    return Scale(what, None, factor)


def outline(uvs: Sequence[UV], faces: Iterable[Sequence[int]]) -> list[Line]:
    """The border of the ground the faces cover. Mirrored faces count as the others do, so a
    fold is part of the border. Faces without UV area only add their edges."""
    depth: dict[tuple[int, int], int] = {}
    lines = []
    for ids in faces:
        area = signed_area([uvs[uv] for uv in ids])
        if not area:
            lines += [(uvs[ids[index - 1]], uvs[uv], 0) for index, uv in enumerate(ids)]
            continue
        up = 1 if area > 0.0 else -1
        for index, uv in enumerate(ids):
            before = ids[index - 1]
            edge = (min(before, uv), max(before, uv))
            depth[edge] = depth.get(edge, 0) + (up if before < uv else -up)
    lines += [(uvs[one], uvs[two], steps) for (one, two), steps in depth.items() if steps]
    return lines


def turned(uv: UV, angle: float) -> UV:
    along, across = math.cos(angle), math.sin(angle)
    return uv[0] * along - uv[1] * across, uv[0] * across + uv[1] * along


def quarter(uv: UV, turns: int) -> UV:
    """Exact, unlike `turned`."""
    u, v = uv
    return ((u, v), (-v, u), (-u, -v), (v, -u))[turns % 4]


def main_direction(lines: Sequence[Line]) -> tuple[float, float]:
    """The direction most of the border runs along or square to, 0 to 90 degrees, and the share
    of the border that does."""
    found = []
    for one, two, _ in lines:
        long = math.dist(one, two)
        if long > 0.0:
            found.append((math.degrees(math.atan2(two[1] - one[1], two[0] - one[0])) % 90, long))
    whole = sum(long for _, long in found)
    if not whole:
        return 0.0, 0.0
    found.sort()
    found += [(angle + 90.0, long) for angle, long in found]
    best = (0.0, 0.0)
    start = 0
    total = moment = 0.0
    for angle, long in found:
        total += long
        moment += long * angle
        while angle - found[start][0] > SAME_WAY:
            total -= found[start][1]
            moment -= found[start][1] * found[start][0]
            start += 1
        if total > best[0] * (1.0 + 1e-9):
            best = (total, moment / total)
    return best[1] % 90.0, min(1.0, best[0] / whole)


def hull(spots: Iterable[UV]) -> list[UV]:
    ordered = sorted(set(spots))
    if len(ordered) < 3:
        return ordered
    sides = []
    for row in (ordered, ordered[::-1]):
        side: list[UV] = []
        for spot in row:
            while len(side) > 1 and corner(side[-2], side[-1], spot) <= 0.0:
                side.pop()
            side.append(spot)
        sides += side[:-1]
    return sides


def smallest_box(lines: Sequence[Line]) -> float:
    """The direction in degrees along which the island's bounding box has the least area."""
    around = hull(spot for line in lines for spot in line[:2])
    best = (math.inf, 0.0)
    for index, spot in enumerate(around):
        before = around[index - 1]
        angle = math.atan2(spot[1] - before[1], spot[0] - before[0])
        corners = [turned(corner, -angle) for corner in around]
        wide = max(u for u, _ in corners) - min(u for u, _ in corners)
        high = max(v for _, v in corners) - min(v for _, v in corners)
        if wide * high < best[0] * (1.0 - 1e-6):
            best = (wide * high, math.degrees(angle) % 90.0)
    return best[1]


def straight_turn(lines: Sequence[Line]) -> float:
    """The turn, in radians, that lays the island's long straight edges along U or V."""
    angle, share = main_direction(lines)
    if share < CLEAR:
        angle = smallest_box(lines)
    # The smaller of the two ways round.
    return -math.radians(angle if angle <= 45.0 else angle - 90.0)


def up_turn(layout: Layout, faces: Sequence[int], up: Vec) -> tuple[float, float]:
    """The turn, in radians, that points the side of the island that is up on the mesh to +V,
    and how clear it is: 0 for an island seen from above or below, or one whose faces do not
    agree, 1 for an upright wall."""
    along = across = 0.0
    area = uv_area = 0.0
    for face in faces:
        corners = [layout.points[point] for point in layout.face_points[face]]
        spots = [layout.uvs[uv] for uv in layout.face_uvs[face]]
        uv_area += abs(signed_area(spots))
        for index in range(1, len(spots) - 1):
            one, two = (
                (
                    corners[at][0] - corners[0][0],
                    corners[at][1] - corners[0][1],
                    corners[at][2] - corners[0][2],
                )
                for at in (index, index + 1)
            )
            normal = cross(one, two)
            doubled = dot(normal, normal)
            if not doubled:
                continue
            # How far one goes along each side to climb straight up the face.
            by_one = dot(cross(up, two), normal) / doubled
            by_two = dot(cross(one, up), normal) / doubled
            weight = math.sqrt(doubled) / 2.0
            area += weight
            for by, spot in ((by_one, spots[index]), (by_two, spots[index + 1])):
                along += weight * by * (spot[0] - spots[0][0])
                across += weight * by * (spot[1] - spots[0][1])
    whole = math.sqrt(area * uv_area)
    clear = math.hypot(along, across) / whole if whole else 0.0
    return math.pi / 2.0 - math.atan2(across, along), clear


def runs_of(bits: int) -> list[tuple[int, int]]:
    """The first cell and the length of each run of ones."""
    found = []
    at = 0
    while bits:
        skip = (bits & -bits).bit_length() - 1
        bits >>= skip
        long = (~bits & (bits + 1)).bit_length() - 1
        found.append((at + skip, long))
        bits >>= long
        at += skip + long
    return found


def filled(first: int, last: int) -> int:
    return ((1 << (last - first)) - 1) << first


def mask_of(lines: Sequence[Line], scale: float, turns: int, reach: float) -> Mask:
    """Every cell that comes within `reach` cells of the island, scaled and turned."""
    ends = [(quarter(one, turns), quarter(two, turns), steps) for one, two, steps in lines]
    spots = [spot for one, two, _ in ends for spot in (one, two)]
    left = min(u for u, _ in spots) * scale - reach
    low = min(v for _, v in spots) * scale - reach
    right = max(u for u, _ in spots) * scale + reach
    high = max(v for _, v in spots) * scale + reach
    width = max(1, math.ceil(right - left - 1e-6))
    height = max(1, math.ceil(high - low - 1e-6))

    rows = [0] * height
    crossed: list[list[tuple[float, int]]] = [[] for _ in rows]
    for one, two, steps in ends:
        if one[1] > two[1]:
            one, two, steps = two, one, -steps
        ax, ay = one[0] * scale - left, one[1] * scale - low
        bx, by = two[0] * scale - left, two[1] * scale - low
        lean = (bx - ax) / (by - ay) if by - ay > 1e-9 else 0.0
        for row in range(max(0, int(ay - reach)), min(height, int(by + reach) + 1)):
            start, end = ax, bx
            if lean:
                start = ax + (max(ay, min(by, row - reach)) - ay) * lean
                end = ax + (max(ay, min(by, row + 1 + reach)) - ay) * lean
            if start > end:
                start, end = end, start
            rows[row] |= filled(max(0, int(start - reach)), min(width, int(end + reach) + 1))
        for row in range(max(0, math.ceil(ay - 0.5)), min(height, math.ceil(by - 0.5))):
            crossed[row].append((ax + (row + 0.5 - ay) * lean, steps))

    for row, line in enumerate(crossed):
        line.sort()
        depth = 0
        for index, (x, steps) in enumerate(line):
            if depth:
                rows[row] |= filled(int(line[index - 1][0]), int(x) + 1)
            depth += steps
    runs = blocks_of(rows)
    cells = sum(high * long for _, high, _, long in runs)
    return Mask(rows, width, cells, (left, low), runs)


def blocks_of(rows: list[int]) -> list[tuple[int, int, int, int]]:
    found = []
    row = 0
    while row < len(rows):
        after = row + 1
        while after < len(rows) and rows[after] == rows[row]:
            after += 1
        found += [(row, after - row, first, long) for first, long in runs_of(rows[row])]
        row = after
    return found


class Square:
    """The square as cells. A row has one bit more than it has cells: no shift by less than a
    row then joins the end of one row to the start of the next."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.row = size + 1
        self.first_cells = sum(1 << (row * self.row) for row in range(size))
        self.starts: dict[int, int] = {}
        self.clear()

    def clear(self) -> None:
        self.taken = 0
        self.top = 0
        # spread[n] marks the cells with a taken one among them and the 2**n - 1 after them.
        self.spread = [0]

    def spread_by(self, step: int) -> int:
        while len(self.spread) <= step:
            last = self.spread[-1]
            self.spread.append(last | last >> (1 << (len(self.spread) - 1)))
        return self.spread[step]

    def blocked(self, mask: Mask) -> int:
        """The cells where the mask's lower left corner cannot go."""
        found = 0
        for row, rows, first, long in mask.runs:
            step = long.bit_length() - 1
            cells = self.spread_by(step)
            low = row * self.row + first
            hit = cells >> low
            if long != 1 << step:
                hit |= cells >> (low + long - (1 << step))
            done = 1
            while done < rows:
                more = min(done, rows - done)
                hit |= hit >> (more * self.row)
                done += more
            found |= hit
        return found

    def lowest(self, mask: Mask) -> tuple[int, int] | None:
        """The lowest free place, and the leftmost of those."""
        height = len(mask.rows)
        if mask.width > self.size or height > self.size:
            return None
        if mask.width not in self.starts:
            self.starts[mask.width] = self.first_cells * filled(0, self.size - mask.width + 1)
        rows = min(self.top, self.size - height) + 1
        starts = self.starts[mask.width] & filled(0, rows * self.row)
        free = starts & ~self.blocked(mask)
        if not free:
            return None
        y, x = divmod((free & -free).bit_length() - 1, self.row)
        return x, y

    def take(self, mask: Mask, x: int, y: int) -> None:
        cells = 0
        for row in reversed(mask.rows):
            cells = cells << self.row | row
        self.taken |= cells << (y * self.row + x)
        self.top = max(self.top, y + len(mask.rows))
        self.spread = [self.taken]


def placed(
    square: Square, masks: list[dict[int, Mask]], order: Sequence[int]
) -> tuple[list[Place], int]:
    """A place for each island, taken in `order`, and the island that found none, or -1."""
    square.clear()
    places = [Place(0, 0, 0)] * len(masks)
    for island in order:
        spots = []
        for turns, mask in masks[island].items():
            spot = square.lowest(mask)
            if spot:
                x, y = spot
                spots.append((y + len(mask.rows), x + mask.width, Place(turns, x, y)))
        if not spots:
            return places, island
        place = min(spots)[2]
        square.take(masks[island][place.turns], place.x, place.y)
        places[island] = place
    return places, -1


def masks_at(islands: Sequence[Island], scale: float, reach: float) -> list[dict[int, Mask]]:
    """Each island's masks by quarter turns, without those that repeat another."""
    found = []
    for island in islands:
        masks: dict[int, Mask] = {}
        for turns in island.turns:
            mask = mask_of(island.lines, scale, turns, reach)
            if all(mask.rows != other.rows for other in masks.values()):
                masks[turns] = mask
        found.append(masks)
    return found


def starting_orders(masks: list[dict[int, Mask]]) -> list[list[int]]:
    """Large islands first, by three measures of large."""
    first = [next(iter(turns.values())) for turns in masks]
    sizes = [(mask.width, len(mask.rows), mask.cells) for mask in first]
    islands = range(len(masks))
    return [
        sorted(islands, key=lambda at: -sizes[at][2]),
        sorted(islands, key=lambda at: (-max(sizes[at][:2]), -sizes[at][2])),
        sorted(islands, key=lambda at: (-sizes[at][0] - sizes[at][1], -sizes[at][2])),
    ]


class Packer:
    """Looks for the largest scale at which every island finds a place."""

    def __init__(self, islands: Sequence[Island], gap: float) -> None:
        self.islands = islands
        self.gap = gap
        # Each island brings half the gap along, so the other half is left at the edge.
        self.room = 1.0 - gap
        self.squares = {size: Square(size) for size in (COARSE, FINE)}

    def largest(self) -> float:
        """No scale above this can work: the longest island, or all of them together."""
        area = 0.0
        longest = 0.0
        for island in self.islands:
            area += sum(steps * (a[0] * b[1] - b[0] * a[1]) for a, b, steps in island.lines) / 2.0
            for axis in (0, 1):
                along = [spot[axis] for line in island.lines for spot in line[:2]]
                longest = max(longest, max(along) - min(along))
        by_length = (self.room - self.gap) / longest if longest else 1.0
        return min(by_length, 1.0 / math.sqrt(area)) if area > 0.0 else by_length

    def fit(self, size: int, scale: float, order: list[int], tries: int) -> Fit | None:
        """Tries `order`, and on the coarse square the starting orders. An island that finds
        no place goes in earlier on the next try."""
        cell = self.room / size
        masks = masks_at(self.islands, scale / cell, self.gap / 2.0 / cell)
        least = sum(min(mask.cells for mask in turns.values()) for turns in masks)
        if least > size * size:
            return None
        starts = [order] if order else []
        if size == COARSE:
            starts += starting_orders(masks)
        for start in starts:
            order = list(start)
            seen: set[tuple[int, ...]] = set()
            while len(seen) < tries and tuple(order) not in seen:
                seen.add(tuple(order))
                places, failed = placed(self.squares[size], masks, order)
                if failed < 0:
                    return Fit(scale, cell, order, masks, places)
                at = order.index(failed)
                order.insert(at // 2, order.pop(at))
        return None

    def descend(self, size: int, scale: float, order: list[int], tries: int) -> Fit | None:
        least = scale * LEAST_SCALE
        while scale > least:
            found = self.fit(size, scale, order, tries)
            if found:
                return found
            scale *= DROP
        return None

    def climb(self, found: Fit, above: float, size: int, tries: int, near: float) -> Fit:
        """Halves the way between a scale that works and one that does not."""
        while above - found.scale > near * above:
            scale = (above + found.scale) / 2.0
            better = self.fit(size, scale, found.order, tries)
            if better:
                found = better
            else:
                above = scale
        return found

    def best(self) -> Fit | None:
        most = self.largest()
        found = self.descend(COARSE, most, [], 2)
        if not found:
            return None
        runs = sum(len(mask.runs) for turns in found.masks for mask in turns.values())
        tries = max(2, min(MOST_TRIES, WORK // runs))
        above = min(most, found.scale / DROP / DROP)
        found = self.climb(found, above, COARSE, tries, 0.012)

        # Finer cells waste less, so the same order and turns leave room for a larger scale.
        self.islands = [
            island._replace(turns=(place.turns,))
            for island, place in zip(self.islands, found.places, strict=True)
        ]
        above = min(most, 1.12 * found.scale)
        fine = self.fit(FINE, above, found.order, 1)
        if fine:
            return fine
        fine = self.descend(FINE, found.scale, found.order, FINE_TRIES)
        return self.climb(fine, above, FINE, FINE_TRIES, 0.004) if fine else None


def span(spots: Sequence[Sequence[float]]) -> float:
    """The diagonal of the box around the spots."""
    return math.hypot(*(max(axis) - min(axis) for axis in zip(*spots, strict=True)))


def tucked(layout: Layout) -> list[UV]:
    """The UVs with the corners of faces that have no area on the mesh pulled in to their
    neighbours: such a face shows nothing, but can stick far out of its island."""
    thin = []
    held = set()
    for face, ids in enumerate(layout.face_uvs):
        corners = [layout.points[point] for point in layout.face_points[face]]
        longest = max(math.dist(corners[index - 1], spot) for index, spot in enumerate(corners))
        if ids and face_area_3d(corners) <= THIN * longest * longest:
            thin.append(ids)
        else:
            held.update(ids)

    uvs = list(layout.uvs)
    while thin:
        reached = [ids for ids in thin if not held.isdisjoint(ids)]
        if not reached:
            break
        for ids in reached:
            near = [uvs[uv] for uv in ids if uv in held]
            for uv in ids:
                if uv not in held:
                    uvs[uv] = min(near, key=lambda spot: math.dist(spot, uvs[uv]))
            held.update(ids)
        thin = [ids for ids in thin if ids not in reached]
    return uvs


def island_of(layout: Layout, faces: Sequence[int], factor: float, up: Vec | None) -> Island:
    spots = [[layout.uvs[uv] for uv in layout.face_uvs[face]] for face in faces]
    corners = [[layout.points[at] for at in layout.face_points[face]] for face in faces]
    uv_area = sum(abs(signed_area(ids)) for ids in spots)
    area = sum(face_area_3d(points) for points in corners)
    uv_span = span([spot for ids in spots for spot in ids])
    wide = span([point for points in corners for point in points])
    flat = uv_area <= THIN * uv_span * uv_span
    solid = area > THIN * wide * wide
    size = factor
    if solid and not flat:
        size *= math.sqrt(area / uv_area)
    elif uv_span:
        size *= wide / uv_span

    lines = outline(layout.uvs, [layout.face_uvs[face] for face in faces])
    angle = straight_turn(lines)
    turns: Turns = (0, 1, 2, 3)
    upright, clear = up_turn(layout, faces, up) if up else (0.0, 0.0)
    if clear > FAINT_UP:
        turns = (0,)
        quarters = round((upright - angle) / (math.pi / 2.0))
        straight = angle + quarters * math.pi / 2.0
        near = abs(upright - straight) <= math.radians(UP_SLACK)
        angle = upright if clear > CLEAR_UP and not near else straight
    laid = [
        (turned(scaled(one, size), angle), turned(scaled(two, size), angle), steps)
        for one, two, steps in lines
    ]
    return Island(laid, turns, size, angle, solid and flat)


def scaled(uv: UV, size: float) -> UV:
    return uv[0] * size, uv[1] * size


def pack(
    layouts: Sequence[Layout],
    gap: float,
    factors: Sequence[Mapping[int, float]] = (),
    up: Vec | None = None,
) -> Packed | None:
    """All islands of all layouts in one 0-1 square, `gap` apart and as far from its edge. The
    points give each island its size; `factors` changes it by layout and shell number. None
    when they do not fit at any useful scale."""
    islands = []
    owners = []
    collapsed = []
    uvs = [tucked(layout) for layout in layouts]
    for at, layout in enumerate(layouts):
        tidy = layout._replace(uvs=uvs[at])
        own = factors[at] if factors else {}
        for shell, faces in enumerate(shell_faces(layout.face_uvs)):
            islands.append(island_of(tidy, faces, own.get(shell, 1.0), up))
            if islands[-1].collapsed:
                collapsed.append((at, shell))
            owners.append((at, {uv for face in faces for uv in layout.face_uvs[face]}))

    fit = Packer(islands, gap).best()
    if not fit:
        return None
    for (at, used), island, masks, place in zip(
        owners, islands, fit.masks, fit.places, strict=True
    ):
        left, low = masks[place.turns].corner
        for uv in used:
            u, v = quarter(turned(scaled(uvs[at][uv], island.size), island.angle), place.turns)
            uvs[at][uv] = (
                gap / 2.0 + u * fit.scale + (place.x - left) * fit.cell,
                gap / 2.0 + v * fit.scale + (place.y - low) * fit.cell,
            )
    return Packed(uvs, fit.scale, collapsed)
