"""UV seams as data: the pieces a set of cuts leaves, and the shortest cuts that open the rest.

Pure Python: no maya import. A piece can be laid flat without tearing only when it is a disc:
one border and no handle. Faces are lists of point indices; a cut is an edge, a pair of them.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from bmaya_bridge import zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.occlusion import cross
from bmaya_bridge.skeleton import dot
from bmaya_bridge.topology import Edge, Vec, edge_key
from bmaya_bridge.uvcheck import UV, face_area_3d, signed_area, vector_area

Side = tuple[int, int]
Sides = dict[Edge, list[Side]]
Links = list[list[tuple[int, float]]]

HINT = (
    "--seams takes edge numbers (e:12,15,20-31), hard, auto, or a .json file with a list of "
    "edge numbers or of [vertex, vertex] pairs."
)
EDGES = "e:"
MISSING_SHOWN = 5

# How much of an island's area its faces must still have together, seen from one side.
FLAT = 0.9999


class Pieces(NamedTuple):
    """`corners` gives each face corner its UV index: corners on both sides of an uncut edge
    share one. `vertices` holds the point under each UV index, `islands` the faces of each
    piece."""

    corners: list[list[int]]
    vertices: list[int]
    islands: list[list[int]]


class Sheet(NamedTuple):
    """One island as a surface of its own: faces of UV indices, the borders, the handles."""

    faces: list[list[int]]
    sides: Sides
    borders: list[list[int]]
    handles: int


def is_index(item: object) -> bool:
    return isinstance(item, int) and not isinstance(item, bool)


def pick_edges(spec: str | list[Any], ends: list[Edge]) -> set[Edge]:
    """The edges a `--seams` text or the list from a file names; `ends` by edge number."""
    if isinstance(spec, list):
        items = spec
    elif spec.startswith(EDGES):
        try:
            items = list(zonespec.parse_ids(spec[len(EDGES) :].replace("-", ":")))
        except ValueError as exc:
            raise BridgeError(f"Bad seams '{spec}': {exc}.", hint=HINT) from exc
    else:
        raise BridgeError(f"Bad seams '{spec}'.", hint=HINT)
    if not items:
        raise BridgeError("The list of seams is empty.", hint=HINT)

    known = set(ends)
    found = set()
    missing = []
    for item in items:
        pair = item if isinstance(item, list) else [item]
        if len(pair) > 2 or not pair or not all(is_index(one) for one in pair):
            raise BridgeError(f"Bad seam {item} in the list.", hint=HINT)
        if len(pair) == 2 and edge_key(*pair) in known:
            found.add(edge_key(*pair))
        elif len(pair) == 1 and 0 <= pair[0] < len(ends):
            found.add(ends[pair[0]])
        else:
            missing.append(str(item))
    if missing:
        more = f" and {len(missing) - MISSING_SHOWN} more" if len(missing) > MISSING_SHOWN else ""
        raise BridgeError(
            f"No such edges on the mesh: {', '.join(missing[:MISSING_SHOWN])}{more}.",
            hint=f"It has edges 0 to {len(ends) - 1}; a pair names the two vertices of one edge.",
        )
    return found


def find(parent: list[int], item: int) -> int:
    while parent[item] != item:
        parent[item] = parent[parent[item]]
        item = parent[item]
    return item


def edge_sides(faces: Sequence[Sequence[int]]) -> Sides:
    """The (face, corner) pairs an edge runs from, one per face it borders."""
    found: Sides = {}
    for face, ids in enumerate(faces):
        for corner, vertex in enumerate(ids):
            after = ids[(corner + 1) % len(ids)]
            if vertex != after:
                found.setdefault(edge_key(vertex, after), []).append((face, corner))
    return found


def forced_cuts(faces: Sequence[Sequence[int]], sides: Sides) -> set[Edge]:
    """Edges no flat piece can hold: three faces on one edge, and two faces wound against
    each other, one of which would come out mirrored."""
    forced = set()
    for edge, uses in sides.items():
        starts = {faces[face][corner] for face, corner in uses}
        if len(uses) > 2 or (len(uses) == 2 and len(starts) == 1):
            forced.add(edge)
    return forced


def cut_edges(
    faces: Sequence[Sequence[int]], sides: Sides, corners: Sequence[Sequence[int]]
) -> set[Edge]:
    """The edges between faces that a layout does not join; `corners` as in `Pieces`."""
    found = set()
    for edge, uses in sides.items():
        ends = {
            frozenset((corners[face][at], corners[face][(at + 1) % len(faces[face])]))
            for face, at in uses
        }
        if len(ends) > 1:
            found.add(edge)
    return found


def split(faces: Sequence[Sequence[int]], sides: Sides, cuts: set[Edge]) -> Pieces:
    first = [0]
    for ids in faces:
        first.append(first[-1] + len(ids))
    parent = list(range(first[-1]))
    owner = list(range(len(faces)))
    for edge, uses in sides.items():
        if len(uses) != 2 or edge in cuts:
            continue
        (one, at), (two, on) = uses
        after = (at + 1) % len(faces[one])
        before = (on + 1) % len(faces[two])
        for left, right in ((at, before), (after, on)):
            parent[find(parent, first[one] + left)] = find(parent, first[two] + right)
        owner[find(owner, one)] = find(owner, two)

    numbers: dict[int, int] = {}
    corners = []
    vertices = []
    groups: dict[int, list[int]] = {}
    for face, ids in enumerate(faces):
        row = []
        for corner, vertex in enumerate(ids):
            root = find(parent, first[face] + corner)
            if root not in numbers:
                numbers[root] = len(vertices)
                vertices.append(vertex)
            row.append(numbers[root])
        corners.append(row)
        groups.setdefault(find(owner, face), []).append(face)
    return Pieces(corners, vertices, list(groups.values()))


def renumbered(corners: Sequence[Sequence[int]]) -> tuple[list[int], list[list[int]]]:
    """The ids that some faces use, and the faces by place in that list."""
    used = sorted({item for ids in corners for item in ids})
    place = {item: index for index, item in enumerate(used)}
    return used, [[place[item] for item in ids] for ids in corners]


def sheet_of(faces: list[list[int]]) -> Sheet:
    sides = edge_sides(faces)
    borders = border_loops([edge for edge, uses in sides.items() if len(uses) == 1])
    points = {vertex for ids in faces for vertex in ids}
    around = len(points) - len(sides) + len(faces)
    return Sheet(faces, sides, borders, (2 - len(borders) - around) // 2)


def border_loops(border: Iterable[Edge]) -> list[list[int]]:
    """The points of each closed line of border edges."""
    links: dict[int, list[int]] = {}
    for one, two in border:
        links.setdefault(one, []).append(two)
        links.setdefault(two, []).append(one)
    seen: set[int] = set()
    loops = []
    for start in links:
        if start in seen:
            continue
        seen.add(start)
        loop = [start]
        for here in loop:
            for other in links[here]:
                if other not in seen:
                    seen.add(other)
                    loop.append(other)
        loops.append(loop)
    return loops


def nearest(links: Links, starts: Iterable[int]) -> tuple[list[float], list[int]]:
    """The way along the edges from the nearest start: how far, and through which point."""
    far = [math.inf] * len(links)
    via = [-1] * len(links)
    queue = [(0.0, start) for start in starts]
    for _, start in queue:
        far[start] = 0.0
    heapq.heapify(queue)
    while queue:
        reach, here = heapq.heappop(queue)
        if reach > far[here]:
            continue
        for other, step in links[here]:
            there = reach + step
            if there < far[other]:
                far[other] = there
                via[other] = here
                heapq.heappush(queue, (there, other))
    return far, via


def way_back(via: Sequence[int], start: int) -> list[Edge]:
    found = []
    here = start
    while via[here] >= 0:
        found.append(edge_key(here, via[here]))
        here = via[here]
    return found


def ways(points: Sequence[Vec], sides: Sides) -> tuple[dict[Edge, float], Links]:
    lengths = {(one, two): math.dist(points[one], points[two]) for one, two in sides}
    links: Links = [[] for _ in points]
    for (one, two), size in lengths.items():
        links[one].append((two, size))
        links[two].append((one, size))
    return lengths, links


def openings(
    sheet: Sheet, lengths: dict[Edge, float], far: list[float], via: list[int], capped: bool
) -> list[Edge]:
    """The edges left when the shortest ways from the start and a tree over the faces across
    them are taken out, shortest detour first. Each closes a way that must be cut. `capped`
    counts every border as closed by a face, which leaves only the ways around handles."""
    caps: dict[int, int] = {}
    if capped:
        for index, loop in enumerate(sheet.borders):
            caps.update(dict.fromkeys(loop, len(sheet.faces) + index))
    parent = list(range(len(sheet.faces) + len(sheet.borders)))
    detour = {
        (one, two): far[one] + lengths[one, two] + far[two]
        for one, two in sheet.sides
        if via[one] != two and via[two] != one
    }
    left = []
    for edge in sorted(detour, key=lambda item: (-detour[item], item)):
        uses = sheet.sides[edge]
        if len(uses) == 1 and not capped:
            continue
        one = find(parent, uses[0][0])
        two = find(parent, uses[1][0] if len(uses) == 2 else caps[edge[0]])
        if one == two:
            left.append(edge)
        parent[one] = two
    left.reverse()
    return left


def opening_cuts(points: Sequence[Vec], sheet: Sheet) -> list[Edge]:
    """The next cuts, in UV indices, that bring an island closer to a disc; none for a disc.
    `points` are the places of its UV indices."""
    if len(sheet.borders) == 1 and not sheet.handles:
        return []
    lengths, links = ways(points, sheet.sides)

    if sheet.handles:
        far, via = nearest(links, [0])
        rings = []
        for one, two in openings(sheet, lengths, far, via, True):
            # What both ways back share leads to the ring and is not part of it.
            ring = set(way_back(via, one)) ^ set(way_back(via, two))
            rings.append([(one, two), *sorted(ring)])
        return min(rings, key=lambda ring: sum(lengths[edge] for edge in ring))
    if not sheet.borders:
        far, _ = nearest(links, [0])
        start = far.index(max(far))
        far, via = nearest(links, [start])
        end = far.index(max(far))
        path = way_back(via, end)
        if len(path) == 1:
            # The two sides of a lone edge would share both UVs, so nothing would open.
            path += [edge_key(end, min(set(dict(links[end])) - {start}, key=dict(links[end]).get))]
        return path
    far, via = nearest(links, [vertex for loop in sheet.borders for vertex in loop])
    found = set()
    for one, two in openings(sheet, lengths, far, via, False):
        found |= {(one, two), *way_back(via, one), *way_back(via, two)}
    return sorted(found)


def halving_cuts(points: Sequence[Vec], corners: Sequence[Sequence[int]]) -> list[Edge]:
    """The edges between the faces nearer to one far end of an island and those nearer to the
    other, in UV indices like `corners`."""
    used, faces = renumbered(corners)
    sides = edge_sides(faces)
    _, links = ways([points[uv] for uv in used], sides)
    far, _ = nearest(links, [0])
    from_start, _ = nearest(links, [far.index(max(far))])
    from_end, _ = nearest(links, [from_start.index(max(from_start))])
    first = [sum(from_start[uv] for uv in ids) < sum(from_end[uv] for uv in ids) for ids in faces]
    return [
        (used[one], used[two])
        for (one, two), uses in sides.items()
        if len(uses) == 2 and first[uses[0][0]] != first[uses[1][0]]
    ]


def disc_cuts(points: Sequence[Vec], faces: Sequence[Sequence[int]], cuts: set[Edge]) -> set[Edge]:
    """The cuts to add so that every piece is a disc."""
    sides = edge_sides(faces)
    added = forced_cuts(faces, sides) - cuts
    waiting = split(faces, sides, cuts | added).islands
    while waiting:
        members = waiting.pop()
        own = [list(faces[face]) for face in members]
        own_sides = edge_sides(own)
        pieces = split(own, own_sides, cuts | added)
        if len(pieces.islands) > 1:
            # A cut that opened nothing alone can part the island together with an added one.
            waiting += [[members[face] for face in island] for island in pieces.islands]
            continue
        places = [points[vertex] for vertex in pieces.vertices]
        found = opening_cuts(places, sheet_of(pieces.corners))
        if found:
            edges = {edge_key(pieces.vertices[one], pieces.vertices[two]) for one, two in found}
            new = {edge for edge in edges - cuts - added if len(own_sides[edge]) == 2}
            assert new, "a piece that is not a disc got no cut"
            added |= new
            waiting.append(members)
    return added


def flat_places(points: Sequence[Vec], corners: Sequence[Sequence[int]]) -> dict[int, UV] | None:
    """The UVs of an island that lies in one plane, true to size; None when it bends. One
    with no area is a spot."""
    normal = [0.0, 0.0, 0.0]
    area = 0.0
    for ids in corners:
        turn = vector_area([points[uv] for uv in ids])
        area += math.hypot(*turn)
        normal = [normal[axis] + turn[axis] for axis in range(3)]
    size = math.hypot(*normal)
    if area <= 0.0:
        return {uv: (0.0, 0.0) for ids in corners for uv in ids}
    if size < area * FLAT:
        return None
    x, y, z = (value / size for value in normal)
    across = (-y, x, 0.0) if abs(z) < 0.7 else (z, 0.0, -x)
    reach = math.hypot(*across)
    u_axis = (across[0] / reach, across[1] / reach, across[2] / reach)
    v_axis = cross((x, y, z), u_axis)
    return {uv: (dot(points[uv], u_axis), dot(points[uv], v_axis)) for ids in corners for uv in ids}


def sized_places(
    points: Sequence[Vec], corners: Sequence[Sequence[int]], places: Mapping[int, UV]
) -> dict[int, UV]:
    """The UVs of an unfolded island, face up and as large as it is on the mesh."""
    area = sum(face_area_3d([points[uv] for uv in ids]) for ids in corners)
    covered = sum(signed_area([places[uv] for uv in ids]) for ids in corners)
    size = math.sqrt(area / abs(covered)) if covered else 0.0
    across = math.copysign(size, covered)
    used = {uv for ids in corners for uv in ids}
    return {uv: (places[uv][0] * across, places[uv][1] * size) for uv in used}
