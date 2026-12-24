"""UV layouts as data: shells, areas, stretch, texel density, padding, overlaps, a fingerprint,
how well a texture fits the layout, and baking points into texels.

Pure Python: no maya import. A face's UVs are listed corner by corner, in winding order, as
indices into a list of (u, v); its points the same way, as indices into a list of positions.
A canvas is a square of `size` texels; row 0 is the top of the texture (v = 1).
"""

from __future__ import annotations

import hashlib
import math
import struct
from array import array
from collections.abc import Sequence
from typing import NamedTuple

UV = tuple[float, float]
Vec = tuple[float, float, float]

FINGERPRINT_DIGITS = 4
STRONG_SHARE = 0.03
BAND = 2
FITS = 2.5
MISFITS = 1.5
CROWDED_BAND = 0.5
FEW_EDGES = 0.002
PADDING_CAP = 16.0
OVERLAP_SIZE = 1024
OVERLAP_ROWS = 2_000_000
# A face pulled out more than this counts as this much.
MOST_PULL = 10.0


class Shell(NamedTuple):
    faces: list[int]
    uv_area: float
    area: float
    box: tuple[float, float, float, float]


class Layout(NamedTuple):
    uv_set: str
    uvs: list[UV]
    face_uvs: list[list[int]]
    points: list[Vec]
    face_points: list[list[int]]


class Raster(NamedTuple):
    """Which face covers each texel (-1 for none), and the pairs of shells that share one."""

    owner: array
    pairs: set[tuple[int, int]]


def signed_area(corners: Sequence[UV]) -> float:
    total = 0.0
    count = len(corners)
    for index in range(count):
        u0, v0 = corners[index]
        u1, v1 = corners[(index + 1) % count]
        total += u0 * v1 - u1 * v0
    return total / 2.0


def vector_area(points: Sequence[Vec]) -> Vec:
    """The normal of a polygon in space, as long as its area; concave ones too (Newell)."""
    nx = ny = nz = 0.0
    count = len(points)
    for index in range(count):
        x0, y0, z0 = points[index]
        x1, y1, z1 = points[(index + 1) % count]
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    return nx / 2.0, ny / 2.0, nz / 2.0


def face_area_3d(points: Sequence[Vec]) -> float:
    return math.hypot(*vector_area(points))


def shell_faces(face_uvs: Sequence[Sequence[int]]) -> list[list[int]]:
    """Faces joined into shells where they share a UV, largest shell first."""
    parent: dict[int, int] = {}

    def root(item: int) -> int:
        while parent.setdefault(item, item) != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for ids in face_uvs:
        if not ids:
            continue
        first = root(ids[0])
        for uv in ids[1:]:
            other = root(uv)
            if other != first:
                parent[other] = first
    groups: dict[int, list[int]] = {}
    for face, ids in enumerate(face_uvs):
        if ids:
            groups.setdefault(root(ids[0]), []).append(face)
    return sorted(groups.values(), key=lambda faces: (-len(faces), faces[0]))


def shells(
    uvs: Sequence[UV],
    face_uvs: Sequence[Sequence[int]],
    points: Sequence[Vec],
    face_points: Sequence[Sequence[int]],
) -> list[Shell]:
    """In the order of `shell_faces`: a shell keeps its number however its UVs move."""
    out = []
    for faces in shell_faces(face_uvs):
        uv_area = 0.0
        area = 0.0
        low_u = low_v = math.inf
        high_u = high_v = -math.inf
        for face in faces:
            corners = [uvs[uv] for uv in face_uvs[face]]
            uv_area += abs(signed_area(corners))
            area += face_area_3d([points[point] for point in face_points[face]])
            for u, v in corners:
                low_u, low_v = min(low_u, u), min(low_v, v)
                high_u, high_v = max(high_u, u), max(high_v, v)
        out.append(Shell(faces, uv_area, area, (low_u, low_v, high_u, high_v)))
    return out


def density(uv_area: float, area: float, size: int) -> float:
    """Texels per scene unit of length, for a texture `size` texels wide."""
    if area <= 0.0:
        return 0.0
    return math.sqrt(uv_area / area) * size


def stretch(
    uvs: Sequence[UV],
    face_uvs: Sequence[Sequence[int]],
    points: Sequence[Vec],
    face_points: Sequence[Sequence[int]],
) -> list[float]:
    """For each face, how much more texture it gets than the mesh's average, as a length
    ratio: 2 is twice as many texels along an edge, 0.5 half as many, 0 for a face with no UV
    area. Faces with no area of their own are left out (nan)."""
    ratios = []
    total_uv = 0.0
    total = 0.0
    areas = []
    for face, ids in enumerate(face_uvs):
        uv_area = abs(signed_area([uvs[uv] for uv in ids])) if ids else 0.0
        area = face_area_3d([points[point] for point in face_points[face]])
        areas.append((uv_area, area))
        total_uv += uv_area
        total += area
    if total_uv <= 0.0 or total <= 0.0:
        return [math.nan for _ in areas]
    for uv_area, area in areas:
        if area <= 1e-12 * total:
            ratios.append(math.nan)
        else:
            ratios.append(math.sqrt((uv_area / total_uv) / (area / total)))
    return ratios


def distortion(
    uvs: Sequence[UV],
    face_uvs: Sequence[Sequence[int]],
    points: Sequence[Vec],
    face_points: Sequence[Sequence[int]],
) -> float:
    """How far the faces are pulled out of shape: 1 when every face keeps its shape and its
    share of the area, 2 when lengths are on average doubled or halved in some direction."""
    pulls = []
    total = 0.0
    total_uv = 0.0
    for face, ids in enumerate(face_uvs):
        corners = [points[point] for point in face_points[face]]
        for corner in range(1, len(ids) - 1):
            first, second, third = corners[0], corners[corner], corners[corner + 1]
            along = math.dist(first, second)
            area = face_area_3d((first, second, third))
            if area <= 1e-12 * along * along:
                continue
            a = uvs[ids[0]]
            b = uvs[ids[corner]]
            c = uvs[ids[corner + 1]]
            reach = sum((third[k] - first[k]) * (second[k] - first[k]) for k in range(3)) / along
            high = 2.0 * area / along
            xu = (b[0] - a[0]) / along
            xv = (b[1] - a[1]) / along
            yu = (c[0] - a[0] - xu * reach) / high
            yv = (c[1] - a[1] - xv * reach) / high
            spread = xu * xu + xv * xv + yu * yu + yv * yv
            turned = abs(xu * yv - xv * yu)
            wide = math.sqrt(spread + 2.0 * turned)
            narrow = math.sqrt(max(0.0, spread - 2.0 * turned))
            pulls.append((area, (wide + narrow) / 2.0, (wide - narrow) / 2.0))
            total += area
            total_uv += area * turned
    if not pulls:
        return 1.0
    if total_uv <= 0.0:
        return math.inf
    even = math.sqrt(total_uv / total)
    return (
        sum(
            area * max(longest / even, even / max(shortest, even / MOST_PULL))
            for area, longest, shortest in pulls
        )
        / total
    )


def fingerprint(uvs: Sequence[UV], face_uvs: Sequence[Sequence[int]]) -> str:
    """Eight hex digits of the UVs corner by corner, rounded: equal layouts give equal prints."""
    flat = []
    for ids in face_uvs:
        for uv in ids:
            u, v = uvs[uv]
            flat.append(round(u, FINGERPRINT_DIGITS) + 0.0)
            flat.append(round(v, FINGERPRINT_DIGITS) + 0.0)
    return hashlib.md5(repr(flat).encode()).hexdigest()[:8]


def triangles(spots: Sequence[tuple[float, float]]) -> list[tuple[int, int, int]]:
    """A polygon's corners as triangles: a fan when it is convex, ears clipped off when it
    is not, so no triangle covers ground outside the polygon."""
    count = len(spots)
    if count < 3:
        return []
    fan = [(0, index, index + 1) for index in range(1, count - 1)]
    if count == 3:
        return fan
    turns = [
        cross(spots[index - 1], spots[index], spots[(index + 1) % count]) for index in range(count)
    ]
    if all(turn >= 0.0 for turn in turns) or all(turn <= 0.0 for turn in turns):
        return fan
    return ears(spots)


def cross(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def ears(spots: Sequence[tuple[float, float]]) -> list[tuple[int, int, int]]:
    left = list(range(len(spots)))
    turning = 1.0 if signed_area(spots) >= 0.0 else -1.0
    out = []
    while len(left) > 3:
        for place in range(len(left)):
            a, b, c = left[place - 1], left[place], left[(place + 1) % len(left)]
            if cross(spots[a], spots[b], spots[c]) * turning <= 0.0:
                continue
            if any(
                inside(spots[other], spots[a], spots[b], spots[c], turning)
                for other in left
                if other not in (a, b, c)
            ):
                continue
            out.append((a, b, c))
            left.pop(place)
            break
        else:
            out.extend((left[0], left[k], left[k + 1]) for k in range(1, len(left) - 1))
            return out
    out.append((left[0], left[1], left[2]))
    return out


def inside(
    p: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    turning: float,
) -> bool:
    return (
        cross(a, b, p) * turning >= 0.0
        and cross(b, c, p) * turning >= 0.0
        and cross(c, a, p) * turning >= 0.0
    )


def to_canvas(uv: UV, size: int) -> tuple[float, float]:
    return uv[0] * size, (1.0 - uv[1]) * size


def raster(
    uvs: Sequence[UV],
    face_uvs: Sequence[Sequence[int]],
    shell_of: Sequence[int],
    size: int,
) -> Raster:
    """Paints each face's texels of the 0-1 square with its index. A texel that a second face
    also covers is used twice: by another shell, or by a fold of the same one. Faces side by
    side never both take a texel on their shared edge (`covered` gives it to one)."""
    owner = array("i", [-1]) * (size * size)
    pairs: set[tuple[int, int]] = set()
    for face, ids in enumerate(face_uvs):
        if len(ids) < 3:
            continue
        spots = [to_canvas(uvs[uv], size) for uv in ids]
        texels: set[int] = set()
        for first, second, third in triangles(spots):
            texels.update(covered(spots[first], spots[second], spots[third], size))
        for texel in texels:
            other = owner[texel]
            if other == -1:
                owner[texel] = face
                continue
            pair = (shell_of[other], shell_of[face])
            pairs.add((min(pair), max(pair)))
    return Raster(owner, pairs)


def overlap_share(uvs: Sequence[UV], face_uvs: Sequence[Sequence[int]]) -> float:
    """The texture used twice or more, as a share of one 0-1 square of OVERLAP_SIZE texels a
    side. Every UV tile counts, so tiles side by side (UDIM) do not overlap and the share can
    pass 1. A texel under many faces counts once. `uv` and `audit` both report this."""
    import numpy as np  # Maya ships it; the Python that runs pytest does not.

    faces = [ids for ids in face_uvs if len(ids) >= 3]
    if not faces:
        return 0.0
    sizes = np.array([len(ids) for ids in faces])
    ids = np.fromiter((uv for face in faces for uv in face), np.int64, int(sizes.sum()))
    spots = np.asarray(uvs, dtype=np.float64)[ids]
    heads = np.cumsum(sizes) - sizes
    before = np.arange(len(ids)) - 1
    before[heads] = heads + sizes - 1
    face_of = np.repeat(np.arange(len(faces)), sizes)
    known = np.minimum.reduceat(np.isfinite(spots).all(axis=1), heads)
    spots = np.where(known[face_of][:, None], spots, 0.0)

    size = float(OVERLAP_SIZE)
    rows_high = np.maximum.reduceat(spots[:, 1], heads) - np.minimum.reduceat(spots[:, 1], heads)
    tall = float(rows_high.sum())
    # UVs spread over thousands of tiles are measured with coarser texels, not for minutes.
    if tall * size > OVERLAP_ROWS:
        size = OVERLAP_ROWS / tall
    spots = spots * size
    x0, y0 = spots[before, 0], spots[before, 1]
    x1, y1 = spots[:, 0], spots[:, 1]
    # Lower end first: two faces on one edge then get the very same crossings.
    swap = y1 < y0
    low_x, high_x = np.where(swap, x1, x0), np.where(swap, x0, x1)
    low_y, high_y = np.where(swap, y1, y0), np.where(swap, y0, y1)
    first = np.ceil(low_y - 0.5).astype(np.int64)
    count = np.ceil(high_y - 0.5).astype(np.int64) - first
    edge = np.repeat(np.arange(len(ids)), count)
    if not len(edge):
        return 0.0
    row = np.arange(len(edge)) - np.repeat(np.cumsum(count) - count, count) + first[edge]
    slope = (high_x - low_x) / np.where(count > 0, high_y - low_y, 1.0)
    x = low_x[edge] + (row + 0.5 - low_y[edge]) * slope[edge]
    # A face crosses a row an even number of times, so sorted neighbours pair into spans.
    line = face_of[edge] * (int(row.max() - row.min()) + 1) + (row - row.min())
    order = np.lexsort((x, line))
    column = np.ceil(x[order] - 0.5).astype(np.int64)
    start, end = column[::2], column[1::2]
    row = row[order][::2]
    wide = start < end
    start, end, row = start[wide], end[wide], row[wide]
    if not len(start):
        return 0.0
    # One number per end of a span, by row, then texel, ends before starts on one texel.
    left = start.min()
    width = 2 * int(end.max() - left) + 2
    base = (row - row.min()) * width
    marks = np.concatenate((base + 2 * (start - left) + 1, base + 2 * (end - left)))
    marks.sort()
    depth = np.cumsum(2 * (marks & 1) - 1)
    # Every row ends at depth 0, so a stretch two deep never reaches into the next row.
    twice = np.diff((marks % width) >> 1)[depth[:-1] >= 2].sum()
    return round(float(twice) / (size * size), 4)


def overlap_issue(share: float) -> str:
    return (
        f"UVs overlap: {100.0 * share:.2f}% of the texture is used twice (fine if intended: "
        "mirrored or stacked islands, atlas cards)"
    )


def covered(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], size: int
) -> list[int]:
    """Texels whose centers lie inside the triangle. A center exactly on an edge goes to one
    of the two triangles that share the edge, never both: the one that runs along the edge
    downward (or leftward, for a level edge) when its corners are taken counterclockwise."""
    ax, ay = a
    bx, by = b
    cx, cy = c
    det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
    if abs(det) < 1e-12:
        return []
    sign = 1.0 if det > 0.0 else -1.0
    if det > 0.0:
        own_a, own_b, own_c = owns(cx - bx, cy - by), owns(ax - cx, ay - cy), owns(bx - ax, by - ay)
    else:
        own_a, own_b, own_c = owns(bx - cx, by - cy), owns(cx - ax, cy - ay), owns(ax - bx, ay - by)
    x0 = max(0, int(math.floor(min(ax, bx, cx))))
    x1 = min(size - 1, int(math.ceil(max(ax, bx, cx))))
    y0 = max(0, int(math.floor(min(ay, by, cy))))
    y1 = min(size - 1, int(math.ceil(max(ay, by, cy))))
    out = []
    for y in range(y0, y1 + 1):
        py = y + 0.5
        row_a = (cx - bx) * (py - by)
        row_b = (cx - ax) * (py - ay)
        row_c = (bx - ax) * (py - ay)
        for x in range(x0, x1 + 1):
            px = x + 0.5
            wa = (row_a - (cy - by) * (px - bx)) * sign
            if wa < 0.0 or (wa == 0.0 and not own_a):
                continue
            wb = ((px - ax) * (cy - ay) - row_b) * sign
            if wb < 0.0 or (wb == 0.0 and not own_b):
                continue
            wc = (row_c - (px - ax) * (by - ay)) * sign
            if wc < 0.0 or (wc == 0.0 and not own_c):
                continue
            out.append(y * size + x)
    return out


def owns(dx: float, dy: float) -> bool:
    return dy > 0.0 or (dy == 0.0 and dx < 0.0)


def border_segments(face_uvs: Sequence[Sequence[int]]) -> list[tuple[int, int]]:
    """UV edges with a face on one side only: the outlines of the shells."""
    count: dict[tuple[int, int], int] = {}
    for ids in face_uvs:
        for index in range(len(ids)):
            one, two = ids[index], ids[(index + 1) % len(ids)]
            key = (min(one, two), max(one, two))
            count[key] = count.get(key, 0) + 1
    return [edge for edge, uses in count.items() if uses == 1]


def segment_gap(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: tuple[float, float]
) -> float:
    if segments_cross(a, b, c, d):
        return 0.0
    return min(point_gap(a, c, d), point_gap(b, c, d), point_gap(c, a, b), point_gap(d, a, b))


def point_gap(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    reach = dx * dx + dy * dy
    t = (
        0.0
        if reach <= 0.0
        else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / reach))
    )
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def segments_cross(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: tuple[float, float]
) -> bool:
    def side(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    one, two = side(a, b, c), side(a, b, d)
    three, four = side(c, d, a), side(c, d, b)
    return one * two < 0.0 and three * four < 0.0


def folds(uvs: Sequence[UV], face_uvs: Sequence[Sequence[int]]) -> list[int]:
    """The shells whose outline crosses itself, each named by one of its faces: parts of such
    a shell lie on each other, however thin."""
    shell_of: dict[int, int] = {}
    for faces in shell_faces(face_uvs):
        for face in faces:
            shell_of.update(dict.fromkeys(face_uvs[face], faces[0]))
    segments = border_segments(face_uvs)
    spans = [math.dist(uvs[one], uvs[two]) for one, two in segments]
    cell = max(2.0 * sum(spans) / max(1, len(spans)), max(spans, default=0.0) / 64.0, 1e-9)
    grid: dict[tuple[int, int, int], list[int]] = {}
    found = set()
    for index, (one, two) in enumerate(segments):
        a, b = uvs[one], uvs[two]
        shell = shell_of[one]
        columns = range(math.floor(min(a[0], b[0]) / cell), math.floor(max(a[0], b[0]) / cell) + 1)
        rows = range(math.floor(min(a[1], b[1]) / cell), math.floor(max(a[1], b[1]) / cell) + 1)
        for column in columns:
            for row in rows:
                near = grid.setdefault((shell, column, row), [])
                if shell not in found and any(
                    segments_cross(a, b, uvs[segments[other][0]], uvs[segments[other][1]])
                    for other in near
                ):
                    found.add(shell)
                near.append(index)
    return sorted(found)


def padding(
    uvs: Sequence[UV],
    face_uvs: Sequence[Sequence[int]],
    shell_of_uv: dict[int, int],
    size: int,
    cap: float = PADDING_CAP,
) -> tuple[float | None, float | None]:
    """The narrowest gap between two shells and between a shell and the edge of the 0-1
    square, in texels of a `size` texture. None when every gap is wider than `cap`."""
    segments = border_segments(face_uvs)
    spots = {uv: to_canvas(uvs[uv], size) for edge in segments for uv in edge}
    cell = max(cap, 1.0)
    grid: dict[tuple[int, int], list[int]] = {}
    for index, (one, two) in enumerate(segments):
        (x0, y0), (x1, y1) = spots[one], spots[two]
        low_x = int(math.floor((min(x0, x1) - cap) / cell))
        high_x = int(math.floor((max(x0, x1) + cap) / cell))
        low_y = int(math.floor((min(y0, y1) - cap) / cell))
        high_y = int(math.floor((max(y0, y1) + cap) / cell))
        for gx in range(low_x, high_x + 1):
            for gy in range(low_y, high_y + 1):
                grid.setdefault((gx, gy), []).append(index)
    between = None
    seen: set[tuple[int, int]] = set()
    for members in grid.values():
        for first in range(len(members)):
            for second in range(first + 1, len(members)):
                one, two = members[first], members[second]
                key = (min(one, two), max(one, two))
                if key in seen:
                    continue
                seen.add(key)
                a, b = segments[one]
                c, d = segments[two]
                if shell_of_uv[a] == shell_of_uv[c]:
                    continue
                gap = segment_gap(spots[a], spots[b], spots[c], spots[d])
                if gap <= cap and (between is None or gap < between):
                    between = gap
    edge = None
    for one, two in segments:
        for x, y in (spots[one], spots[two]):
            if not (0.0 <= x <= size and 0.0 <= y <= size):
                continue
            gap = min(x, y, size - x, size - y)
            if gap <= cap and (edge is None or gap < edge):
                edge = gap
    return between, edge


def band_mask(uvs: Sequence[UV], face_uvs: Sequence[Sequence[int]], size: int) -> bytearray:
    """Texels within BAND of a shell outline. The bridge draws this with Qt, which is much
    faster; this is the same thing in plain Python."""
    band = bytearray(size * size)
    reach = BAND + 0.5
    for one, two in border_segments(face_uvs):
        a = to_canvas(uvs[one], size)
        b = to_canvas(uvs[two], size)
        x0 = max(0, int(math.floor(min(a[0], b[0]) - reach)))
        x1 = min(size - 1, int(math.ceil(max(a[0], b[0]) + reach)))
        y0 = max(0, int(math.floor(min(a[1], b[1]) - reach)))
        y1 = min(size - 1, int(math.ceil(max(a[1], b[1]) + reach)))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                if point_gap((x + 0.5, y + 0.5), a, b) <= reach:
                    band[y * size + x] = 1
    return band


def blurred_rows(gray: Sequence[float], size: int) -> list[list[float]]:
    rows = [list(gray[y * size : (y + 1) * size]) for y in range(size)]
    rows = [
        [row[0]]
        + list(map(lambda a, b, c: 0.25 * a + 0.5 * b + 0.25 * c, row[:-2], row[1:-1], row[2:]))
        + [row[-1]]
        for row in rows
    ]
    middle = [
        list(map(lambda a, b, c: 0.25 * a + 0.5 * b + 0.25 * c, rows[y - 1], rows[y], rows[y + 1]))
        for y in range(1, size - 1)
    ]
    return [rows[0]] + middle + [rows[-1]]


def edge_strength(gray: Sequence[float], size: int) -> list[float]:
    """How sharply each texel differs from its neighbours (a Laplacian after a light blur)."""
    rows = blurred_rows(gray, size)
    out = [0.0] * (size * size)
    for y in range(1, size - 1):
        up, here, down = rows[y - 1], rows[y], rows[y + 1]
        out[y * size + 1 : (y + 1) * size - 1] = map(
            lambda left, right, top, bottom, middle: abs(
                left + right + top + bottom - 4.0 * middle
            ),
            here[:-2],
            here[2:],
            up[1:-1],
            down[1:-1],
            here[1:-1],
        )
    return out


class Fit(NamedTuple):
    lift: float | None
    verdict: str
    edges: float


def texture_fit(gray: Sequence[float], size: int, band: bytearray) -> Fit:
    """Whether a texture was painted for a layout: painted textures change sharply along the
    outlines of the UV shells (seams, padding colour, the end of the painted area), so the
    strongest texture edges crowd near them. `band` marks the texels near the outlines
    (`band_mask`); `lift` is how much more of the strong edges lie in it than its share of
    the image would give."""
    strength = edge_strength(gray, size)
    sample = sorted(strength[::7])
    cut = sample[int((1.0 - STRONG_SHARE) * (len(sample) - 1))]
    strong = [index for index, value in enumerate(strength) if value > cut and value > 0.0]
    edges = len(strong) / float(size * size)
    share = sum(band) / float(size * size)
    if not strong or share <= 0.0 or edges < FEW_EDGES:
        return Fit(None, "unclear", round(edges, 4))
    on = sum(1 for index in strong if band[index]) / float(len(strong))
    lift = on / share
    if share > CROWDED_BAND:
        return Fit(lift, "unclear", round(edges, 4))
    most = 1.0 / share - 1.0
    if lift >= min(FITS, 1.0 + 0.5 * most):
        verdict = "fits"
    elif lift <= min(MISFITS, 1.0 + 0.25 * most):
        verdict = "does not fit"
    else:
        verdict = "unclear"
    return Fit(lift, verdict, round(edges, 4))


class Baked(NamedTuple):
    position: array
    normal: array
    mask: bytearray
    covered: int


def bake(
    uvs: Sequence[UV],
    face_uvs: Sequence[Sequence[int]],
    points: Sequence[Vec],
    face_points: Sequence[Sequence[int]],
    normals: Sequence[Vec],
    face_normals: Sequence[Sequence[int]],
    size: int,
) -> Baked:
    """Each texel's point on the surface and its normal, blended across the triangle it falls
    in: the position and normal maps a painter or a shader needs. Texels outside every
    face stay 0 and their mask is 0."""
    position = array("f", [0.0]) * (size * size * 3)
    normal = array("f", [0.0]) * (size * size * 3)
    mask = bytearray(size * size)
    count = 0
    for face, ids in enumerate(face_uvs):
        if len(ids) < 3:
            continue
        spots = [to_canvas(uvs[uv], size) for uv in ids]
        corners = [points[point] for point in face_points[face]]
        turns = [normals[index] for index in face_normals[face]]
        for first, second, third in triangles(spots):
            (ax, ay), (bx, by), (cx, cy) = spots[first], spots[second], spots[third]
            det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
            if abs(det) < 1e-12:
                continue
            inverse = 1.0 / det
            pa, pb, pc = corners[first], corners[second], corners[third]
            na, nb, nc = turns[first], turns[second], turns[third]
            for texel in covered(spots[first], spots[second], spots[third], size):
                x = texel % size + 0.5
                y = texel // size + 0.5
                one = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) * inverse
                two = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) * inverse
                zero = 1.0 - one - two
                at = texel * 3
                for k in range(3):
                    position[at + k] = zero * pa[k] + one * pb[k] + two * pc[k]
                nx = zero * na[0] + one * nb[0] + two * nc[0]
                ny = zero * na[1] + one * nb[1] + two * nc[1]
                nz = zero * na[2] + one * nb[2] + two * nc[2]
                reach = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
                normal[at] = nx / reach
                normal[at + 1] = ny / reach
                normal[at + 2] = nz / reach
                if not mask[texel]:
                    count += 1
                mask[texel] = 1
    return Baked(position, normal, mask, count)


def npy_bytes(values: array, shape: tuple[int, ...]) -> bytes:
    """A float32 array in NumPy's .npy format, so numpy.load reads it."""
    header = "{'descr': '<f4', 'fortran_order': False, 'shape': (%s), }" % (
        "".join(f"{dim}, " for dim in shape) if len(shape) > 1 else f"{shape[0]},"
    )
    head = header.encode("latin1")
    pad = 64 - (10 + len(head) + 1) % 64
    head += b" " * pad + b"\n"
    raw = values.tobytes() if values.itemsize == 4 else array("f", values).tobytes()
    if struct.pack("=f", 1.0) != struct.pack("<f", 1.0):
        swapped = array("f", values)
        swapped.byteswap()
        raw = swapped.tobytes()
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(head)) + head + raw


def unmatched(
    first: Sequence[tuple[float, float]],
    second: Sequence[tuple[float, float]],
    tolerance: float = 1e-4,
) -> int:
    """How many UVs of `first` have no UV of `second` within `tolerance`: the layouts
    compared by position alone, for faces split another way (a triangulated export)."""
    cells: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for u, v in second:
        cells.setdefault((math.floor(u / tolerance), math.floor(v / tolerance)), []).append((u, v))
    missing = 0
    for u, v in first:
        cu = math.floor(u / tolerance)
        cv = math.floor(v / tolerance)
        near = False
        for du in (-1, 0, 1):
            for dv in (-1, 0, 1):
                for ou, ov in cells.get((cu + du, cv + dv), ()):
                    if abs(ou - u) <= tolerance and abs(ov - v) <= tolerance:
                        near = True
                        break
                if near:
                    break
            if near:
                break
        if not near:
            missing += 1
    return missing
