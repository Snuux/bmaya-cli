"""The named places of a face, found on a mesh by its shape.

First the plane the head mirrors itself in and the nose on it: they say where the face looks,
where up is and how long the head is, whatever way the mesh is turned. Then the openings of the
eyes and of the mouth, the ears, the root of the nose and the chin, each looked for where a face
has it. What the mesh does not show is not named: an eye without an opening has no corners.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import scipy.sparse as sp
from numpy.typing import NDArray
from scipy import ndimage
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import ConvexHull

from bmaya_bridge.wrapping.ears import ears
from bmaya_bridge.wrapping.figure import figure_of
from bmaya_bridge.wrapping.folds import Cuts, Opening, Rim, Zone
from bmaya_bridge.wrapping.frame import RING, Frame, Seen, alike, seen
from bmaya_bridge.wrapping.halves import Plane, mirror_plane
from bmaya_bridge.wrapping.limbs import graph_of, piece_of
from bmaya_bridge.wrapping.lines import Line
from bmaya_bridge.wrapping.mesh import (
    Index,
    Mesh,
    Points,
    components,
    edges,
    face_areas,
    sample_surface,
)
from bmaya_bridge.wrapping.net import Net
from bmaya_bridge.wrapping.profile import Profile, Tip
from bmaya_bridge.wrapping.shown import SEEN, Through
from bmaya_bridge.wrapping.surface import Surface

ROUGH = 1500
"""A body shows its head with so few nodes."""
HEAD = 0.22
"""The head of a body is what lies within this share of its height from the crown, along the
skin: over the face down to under the chin."""
NOSE = 0.3
"""A profile has a nose when its best place scores this; the noses of the stand score 0.28 to
0.5, their chins and lips under 0.2."""
CLEAR = 0.6
"""And the next best place elsewhere scores at most this share of it, or the nose is doubted."""
NEAR = 0.3
"""The nose of a target lies within this share of the head's length of the nose of its base."""
SKULL = 0.8
"""The head lies within this many of its lengths of a place 0.4 behind the tip of the nose."""
FACE = 0.35
"""The face looks the way the skin within this of the tip looks, on average."""
MOUTH = (-0.5, -0.03)
EYES = (0.03, 0.45)
"""Between these heights from the tip of the nose, in head lengths, the mouth and the eyes are
looked for, and no farther behind the tip than this:"""
BEHIND = -0.45
LIPS = -0.28
"""Lips lie nearer the front than this; the hollow between the chin and the neck lies behind."""
EYE_AT = ((0.08, 0.3), (0.06, 0.34))
"""The middle of an eye lies this far to the side of the nose and this far above its tip."""
MOUTH_WIDE = 0.12
"""A mouth is at least this wide from corner to corner, 2.5 cm, half of a common one; less is a
dent between the lips or a tooth through one."""
DIFFER = 0.1
"""A place lies on two faces at the same spot, each measured from its own nose in its own head
lengths, within this: 2 cm. Farther apart, as the lower lip of an opened mouth, the pair is
left to be checked, and so is a place at an opening that is open on one face and shut on the
other. Heads differ in their proportions too, by the second share of how far the
place is from the nose: an ear lies three times farther than a lip."""
FARTHER = 0.15
DOUBTED = 0.5
UNEVEN = 0.04
"""A place and its twin on the other side mirror each other within this, 9 mm, or neither is
called sure: the plane the head mirrors itself in was found first."""
ON_RIM = 0.02
"""A line is offered when its row of edges stays within this of the rim, 4 mm. Rows on the stand
lie within 0.006 of it, or 0.025 and more off where a lid has no edge loop along its rim; the
rows of a built slit with parallel walls, where the rim is no line, 0.018."""
HUG = 0.01
"""A row of edges along a rim is the shortest one when a way this far off the rim, 2 mm, counts
twice as long, and five times at twice as far: the row that turns into the socket and the edge of
a lash lie a few millimeters beside the rim and run the same way."""
DIVES = 0.5
"""An edge goes into an opening when so much of its length is depth."""
SHUT = 0.01
"""An opening whose rims lie nearer than this over most of its length, 2 mm, is shut."""
VAGUE = 0.8
"""The root of the nose is found within a centimeter on the stand, which is its whole limit: it
is never called sure."""
OFFER = 0.3
"""A place less sure than this is not named at all: it would more likely mislead than help."""
EYE = (0.05, 0.3)
"""An eye is this wide, in head lengths: 3 cm of 21, half as much on a cartoon, twice on another."""
BROW = 0.35
SADDLE = 0.02
"""The root of the nose is the deepest place under a ruler laid on the profile of the nose and
the forehead, of the profile up to the first height above the tip, 7.5 cm: the brow is there.
A hollow shallower than the second length, 4 mm, is no place one can point at, and is doubted."""
CHIN = ((-0.55, -0.15), -0.3)
JAW = 0.1
"""The chin is looked for between these heights and in front of this depth: the place that juts
out most, and more than every place of the profile within the last length of it. The neck at
the lower end of the heights juts out too, but more still below."""


@dataclass(frozen=True)
class Face:
    frame: Frame
    places: dict[str, Seen]
    rims: dict[str, Points]
    """The lids and the lips that have an opening, each as a row of points from corner to corner,
    from the right of the picture to its left: `lid_upper_l`, `lip_lower`."""
    read: dict[str, str]
    """Whether each opening found is `open` or `shut`: `eye_l`, `eye_r` and `mouth`."""


LINES = {
    "lid_upper_l": ("eye_inner_l", "lid_top_l", "eye_outer_l"),
    "lid_lower_l": ("eye_inner_l", "lid_bottom_l", "eye_outer_l"),
    "lid_upper_r": ("eye_outer_r", "lid_top_r", "eye_inner_r"),
    "lid_lower_r": ("eye_outer_r", "lid_bottom_r", "eye_inner_r"),
    "lip_upper": ("mouth_r", "lip_top", "mouth_l"),
    "lip_lower": ("mouth_r", "lip_bottom", "mouth_l"),
}
"""The lines of a face and the places each runs through."""
NAMES = (
    "nose_tip",
    "nose_root",
    "chin",
    "lip_top",
    "lip_bottom",
    *(f"{name}_{side}" for side in "lr" for name in ("mouth", "eye_inner", "eye_outer")),
    *(f"{name}_{side}" for side in "lr" for name in ("lid_top", "lid_bottom")),
    *(f"{name}_{side}" for side in "lr" for name in ("ear_top", "ear_lobe")),
)


def read_face(mesh: Mesh, like: Frame | None = None) -> Face:
    """The face of a mesh. `like` is the frame of a face that stands where this one does: the
    face is then looked for there, which finds it under hair too. A ValueError says what the mesh
    does not read as."""
    skin = _skin(mesh)
    if like is None:
        head = _head_of_body(mesh, skin)
        frame, sure = _frame(mesh, head, None)
    else:
        frame, sure = _frame(mesh, _within(mesh, skin, like), like)
        if sure < OFFER:
            raise ValueError("no nose stands where the nose of the other face is")

    inside = _within(mesh, np.arange(len(mesh.triangles)), frame)
    whole = Mesh(mesh.points, mesh.triangles[inside])
    part = Mesh(mesh.points, mesh.triangles[np.intersect1d(inside, skin)])
    places = {"nose_tip": seen(part, frame.origin, sure)}
    rims: dict[str, Points] = {}
    plane = Plane(frame.left, float(frame.left @ frame.origin))
    profile = Profile(Surface(part), plane)
    places |= _on_profile(profile, part, frame, sure)
    through = Through(mesh, frame, np.intersect1d(inside, skin), np.setdiff1d(inside, skin))
    read: dict[str, str] = {}
    _mouth(part, frame, sure, places, rims, through, read)
    _eyes(part, frame, sure, places, rims, through, read)
    ears(whole, frame, sure, places)
    _doubt_uneven(frame, places)
    places = {name: seen for name, seen in places.items() if seen.sure >= OFFER}
    rims = {name: rim for name, rim in rims.items() if all(end in places for end in LINES[name])}
    return Face(frame, places, rims, read)


def _doubt_uneven(frame: Frame, places: dict[str, Seen]) -> None:
    """A place of the left and its twin of the right that do not mirror each other are both
    left to be checked."""
    for name in [name for name in places if name.endswith("_l")]:
        twin = f"{name[:-2]}_r"
        if twin not in places:
            continue
        mine, other = (frame.local(places[each].point[None])[0] for each in (name, twin))
        if np.linalg.norm(mine - other * [-1.0, 1.0, 1.0]) > UNEVEN:
            for each in (name, twin):
                places[each] = replace(places[each], sure=min(places[each].sure, DOUBTED))


def _skin(mesh: Mesh) -> Index:
    """The triangles of the biggest piece of the mesh."""
    piece = components(mesh)[mesh.triangles[:, 0]]
    biggest = np.argmax(np.bincount(piece, weights=face_areas(mesh)))
    return np.flatnonzero(piece == biggest)


def _head_of_body(mesh: Mesh, skin: Index) -> Index:
    """The triangles of the head when the mesh reads as a whole body, else all of the skin."""
    figure = figure_of(graph_of(mesh, ROUGH))
    if figure is None:
        return skin
    graph = figure.graph
    feet = 0.5 * (graph.points[figure.legs[0].tip] + graph.points[figure.legs[1].tip])
    height = float(np.linalg.norm(graph.points[figure.crown] - feet))
    near = figure.from_crown < HEAD * height
    inside = (graph.node_of >= 0) & near[np.maximum(graph.node_of, 0)]
    return np.flatnonzero(inside[mesh.triangles].all(axis=1))


def _within(mesh: Mesh, triangles: Index, frame: Frame) -> Index:
    """Those of the triangles that lie within the head of a frame."""
    middle = frame.origin - 0.4 * frame.unit * frame.front
    near = np.linalg.norm(mesh.points - middle, axis=1) < SKULL * frame.unit
    return triangles[near[mesh.triangles[triangles]].all(axis=1)]


def _frame(mesh: Mesh, triangles: Index, like: Frame | None) -> tuple[Frame, float]:
    """The frame of the face these triangles show, and how sure the nose is."""
    if not len(triangles):
        raise ValueError("there is no skin where the face of the base is")
    part, _ = piece_of(mesh, _mask(mesh, triangles))
    surface = Surface(part)
    seed = None if like is None else Plane(like.left, float(like.left @ like.origin))
    mirror = mirror_plane(surface, seed)
    profile = Profile(surface, mirror.plane)
    if like is None:
        tips = profile.tips()
    else:
        tips = _tips_near(profile, like)
    if not tips or tips[0].score <= 0:
        raise ValueError("no nose stands out of its profile")

    best = tips[0]
    origin = profile.point(best)
    elsewhere = [
        tip.score
        for tip in tips[1:]
        if np.linalg.norm(profile.point(tip) - origin) > 0.1 * best.unit
    ]
    clear = 1.0 - max(elsewhere, default=0.0) / best.score
    sure = float(np.clip(best.score / NOSE, 0.0, 1.0) * np.clip(clear / (1.0 - CLEAR), 0.0, 1.0))
    if like is None and sure <= 0:
        raise ValueError("no place of its profile is clearly a nose")

    samples, normals, _ = sample_surface(part, 20000)
    near = np.linalg.norm(samples - origin, axis=1) < FACE * best.unit
    left = mirror.plane.normal
    front = normals[near].mean(axis=0)
    front -= (front @ left) * left
    front /= np.linalg.norm(front)
    way = profile.way(best.chain, best.at, best.upward)
    bridge = profile.chains[best.chain].points[way[int(0.15 * best.unit / profile.step)]] - origin
    up = np.cross(left, front)
    if up @ bridge < 0:
        up = -up
    return Frame(origin, np.cross(up, front), up, front, best.unit), sure


def _tips_near(profile: Profile, like: Frame) -> list[Tip]:
    """The candidates for the nose near the nose of `like`, weighed with its up and length."""
    found = []
    for chain, at in profile.candidates():
        points = profile.chains[chain].points
        if np.linalg.norm(points[at] - like.origin) > NEAR * like.unit:
            continue
        ahead, _ = profile.ahead(chain, np.array([at]), 1)
        direction = 1 if (ahead[0] - points[at]) @ like.up > 0 else -1
        found.append(profile.weigh(chain, at, direction, like.unit))
    return sorted(found, key=lambda tip: -tip.score)


def _mask(mesh: Mesh, triangles: Index) -> Points:
    inside = np.zeros(len(mesh.points), dtype=bool)
    inside[mesh.triangles[triangles]] = True
    return inside


def _at_rim(mesh: Mesh, frame: Frame, rim: Rim, sure: float) -> Seen:
    """The place on a rim. An edge that dives into the opening has one end past the rim, inside
    the mouth or the socket: the place is on the other."""
    ends = frame.local(mesh.points[rim.edge])
    along = ends - ends[0]
    depth = ends[:, 2]
    if len(ends) == 2 and np.ptp(depth) > DIVES * np.linalg.norm(along[1]):
        return seen(mesh, rim.point, sure, rim.edge[[int(np.argmax(depth))]])
    return seen(mesh, rim.point, sure, rim.edge)


def _on_profile(profile: Profile, mesh: Mesh, frame: Frame, sure: float) -> dict[str, Seen]:
    """The root of the nose, looked for along the profile from the tip up, and the chin, on
    whichever line of the profile it lies: an open mouth cuts the profile in two."""
    nearest = [
        np.linalg.norm(chain.points - frame.origin, axis=1).min() for chain in profile.chains
    ]
    chain = int(np.argmin(nearest))
    points = profile.chains[chain].points
    tip = int(np.argmin(np.linalg.norm(points - frame.origin, axis=1)))
    way = profile.way(chain, tip, _upward(profile, chain, tip, frame.up))
    out = {}
    root = _root(frame.local(points[way])[:, 1:])
    if root is not None:
        out["nose_root"] = seen(mesh, points[way[root[0]]], VAGUE * RING * sure * root[1])

    chins = []
    for line in profile.chains:
        found = _chin(frame.local(line.points)[:, 1:], profile.step / frame.unit)
        if found is not None:
            chins.append((found[1], line.points[found[0]]))
    if chins:
        out["chin"] = seen(mesh, max(chins, key=lambda each: each[0])[1], RING * sure)
    return out


def _upward(profile: Profile, chain: int, at: int, up: Points) -> int:
    """The direction along a line of the profile that leads up from a place."""
    ahead, _ = profile.ahead(chain, np.array([at]), 1)
    return 1 if (ahead[0] - profile.chains[chain].points[at]) @ up > 0 else -1


def _root(line: Points) -> tuple[int, float] | None:
    """Where the root of the nose is on the profile from the tip up, given as (up, front), and
    how clear it is: the deepest place under a ruler laid on the nose and the forehead."""
    high = line[:, 0] > BROW
    count = int(np.argmax(high)) if high.any() else len(line)
    if count < 3:
        return None
    flat = line[:count]
    hull = ConvexHull(flat)
    best = None
    for (one, other), (*normal, offset) in zip(hull.simplices, hull.equations):  # noqa: B905
        first, last = sorted((int(one), int(other)))
        if normal[1] <= 0 or last - first < 2:
            continue
        under = -(flat[first:last] @ normal + offset)
        deep = int(np.argmax(under))
        if best is None or under[deep] > best[1]:
            best = (first + deep, float(under[deep]))
    if best is None:
        return None
    return best[0], float(np.clip(best[1] / SADDLE, 0.0, 1.0))


def _chin(line: Points, step: float) -> tuple[int, float] | None:
    """Where the chin is on a line of the profile, given as (up, front), and how far it juts
    out: the place that juts out most forward and down, of those nothing near on the line juts
    out more than."""
    (low, high), behind = CHIN
    jut = line[:, 1] - line[:, 0]
    around = 2 * int(round(JAW / step)) + 1
    peak = jut >= ndimage.maximum_filter1d(jut, around, mode="nearest")
    peak[[0, -1]] = False
    there = peak & (line[:, 0] > low) & (line[:, 0] < high) & (line[:, 1] > behind)
    if not there.any():
        return None
    best = int(np.argmax(np.where(there, jut, -np.inf)))
    return best, float(jut[best])


def _zone(frame: Frame, heights: tuple[float, float], behind: float) -> Zone:
    return Zone(frame.origin, frame.up, frame.front, frame.unit, *heights, behind)


def _mouth(
    mesh: Mesh,
    frame: Frame,
    sure: float,
    places: dict[str, Seen],
    rims: dict[str, Points],
    through: Through,
    read: dict[str, str],
) -> None:
    sides = {}
    for side, sign in (("l", 1.0), ("r", -1.0)):
        shown = through.opening(sign, (0.0, SEEN[0]), MOUTH)
        if shown is not None and shown.aside[0] == 0:
            sides[side] = shown
    if len(sides) < 2 or sides["l"].aside[-1] + sides["r"].aside[-1] < MOUTH_WIDE:
        cuts = Cuts(mesh, frame.left, _zone(frame, MOUTH, LIPS))
        for side, sign in (("l", 1.0), ("r", -1.0)):
            passing = [found for found in cuts.openings(sign) if found.aside[0] == 0]
            if not passing:
                return
            sides[side] = max(passing, key=lambda found: found.aside[-1])
    if sides["l"].aside[-1] + sides["r"].aside[-1] < MOUTH_WIDE:
        return

    left, right = sides["l"], sides["r"]
    read["mouth"] = _open_or_shut(frame, left)
    even = alike(left.aside[-1], right.aside[-1])
    middle = left.folds[0]
    places["lip_top"] = _at_rim(mesh, frame, middle.top, RING * sure * even)
    places["lip_bottom"] = _at_rim(mesh, frame, middle.bottom, RING * sure * even)
    for side, found in sides.items():
        places[f"mouth_{side}"] = _corner(mesh, frame, found, sure * even, -1)
    ends = [places["mouth_r"].point[None], places["mouth_l"].point[None]]
    rims["lip_upper"] = np.concatenate([ends[0], right.tops[::-1], left.tops[1:], ends[1]])
    rims["lip_lower"] = np.concatenate([ends[0], right.bottoms[::-1], left.bottoms[1:], ends[1]])


def _eyes(
    mesh: Mesh,
    frame: Frame,
    sure: float,
    places: dict[str, Seen],
    rims: dict[str, Points],
    through: Through,
    read: dict[str, str],
) -> None:
    cuts = Cuts(mesh, frame.left, _zone(frame, EYES, BEHIND))
    found: dict[str, Opening] = {}
    for side, sign in (("l", 1.0), ("r", -1.0)):
        shown = through.opening(sign, (EYE_AT[0][0] - 0.5 * EYE[1], SEEN[0]), EYES)
        if shown is not None and _an_eye(frame, shown):
            found[side] = shown
            continue
        eyes = [eye for eye in cuts.openings(sign) if _an_eye(frame, eye)]
        if eyes:
            found[side] = max(eyes, key=_width)
    wide = {side: _width(eye) for side, eye in found.items()}
    even = alike(*wide.values()) if len(wide) == 2 else 0.5
    for side, eye in found.items():
        mine = sure * even
        read[f"eye_{side}"] = _open_or_shut(frame, eye)
        places[f"eye_inner_{side}"] = _corner(mesh, frame, eye, mine, 0)
        places[f"eye_outer_{side}"] = _corner(mesh, frame, eye, mine, -1)
        half = int(np.argmin(np.abs(eye.aside - 0.5 * (eye.aside[0] + eye.aside[-1]))))
        places[f"lid_top_{side}"] = _at_rim(mesh, frame, eye.folds[half].top, RING * mine)
        places[f"lid_bottom_{side}"] = _at_rim(mesh, frame, eye.folds[half].bottom, RING * mine)
        order = slice(None) if side == "l" else slice(None, None, -1)
        ends = [places[f"eye_{end}_{side}"].point[None] for end in ("inner", "outer")]
        for line, rim in ((f"lid_upper_{side}", eye.tops), (f"lid_lower_{side}", eye.bottoms)):
            rims[line] = np.concatenate([ends[0], rim, ends[1]])[order]


def _open_or_shut(frame: Frame, opening: Opening) -> str:
    gaps = np.linalg.norm(opening.tops - opening.bottoms, axis=1)
    return "open" if float(np.median(gaps)) > SHUT * frame.unit else "shut"


def _width(opening: Opening) -> float:
    return float(opening.aside[-1] - opening.aside[0])


def _an_eye(frame: Frame, opening: Opening) -> bool:
    """Whether an opening is as wide as an eye and lies where an eye does."""
    (near, far), (low, high) = EYE_AT
    middle = frame.local(0.5 * (opening.tops.mean(axis=0) + opening.bottoms.mean(axis=0))[None])[0]
    there = near < abs(middle[0]) < far and low < middle[1] < high
    return bool(EYE[0] < _width(opening) < EYE[1] and there)


def _corner(mesh: Mesh, frame: Frame, opening: Opening, sure: float, end: int) -> Seen:
    """The corner at one end of an opening: between its last two rims, on the nearest vertex of
    the edges they lie on. Rims read off a picture name whole triangles, which on a coarse mesh
    reach far: the nearest vertex of the skin is taken then."""
    last = opening.folds[end]
    point = 0.5 * (last.top.point + last.bottom.point)
    if len(last.top.edge) != 2:
        return seen(mesh, point, sure)
    return seen(mesh, point, sure, np.unique(np.concatenate([last.top.edge, last.bottom.edge])))


def paired(here: Face, there: Face, points: Points) -> dict[str, tuple[int, Points, float]]:
    """The places both faces show: the vertex of the first face, given the points of its mesh,
    near where that vertex belongs on the second, and how sure the pair is. A place on a lid or a
    lip goes as far along the rim of the second face as its vertex lies along the rim of the
    first; any other as far beside the place of the second as the vertex lies beside its own."""
    along = {through[1]: line for line, through in LINES.items()}
    out = {}
    for name, mine in here.places.items():
        if name not in there.places:
            continue
        other = there.places[name]
        mine_at = here.frame.local(points[mine.vertex][None])[0]
        line = along.get(name)
        if line in here.rims and line in there.rims:
            share = _along(here.frame, here.rims[line], points[mine.vertex][None])
            at = _at_share(there.frame, there.rims[line], float(np.clip(share, 0.1, 0.9)))
        else:
            beside = mine_at - here.frame.local(mine.point[None])[0]
            at = there.frame.world(there.frame.local(other.point[None]) + beside)[0]
        apart = float(np.linalg.norm(mine_at - there.frame.local(at[None])[0]))
        doubted = apart > DIFFER + FARTHER * float(np.linalg.norm(mine_at))
        opening = opening_of(name)
        doubted |= here.read.get(opening) != there.read.get(opening)
        sure = min(mine.sure, other.sure)
        out[name] = (mine.vertex, at, min(sure, DOUBTED) if doubted else sure)
    return out


def openings_missing(face: Face) -> list[str]:
    """The openings this face does not show: eyes sculpted into the skin, lips without a slit."""
    return [name for name in ("eye_l", "eye_r", "mouth") if name not in face.read]


def lines_on_rims(face: Face, net: Net) -> list[str]:
    """The lines of a face whose row of edges, from each of their places to the next, stays on
    the rim that was found. On a head whose lid has no edge loop along its rim the shortest row
    cuts across, and a wrap pinned along it is worse than one without."""
    out = []
    for name, rim in face.rims.items():
        row = Line(name, tuple(face.places[place].vertex for place in LINES[name]))
        try:
            on_base = net.points[np.concatenate(row.spans(net))]
        except ValueError:
            continue
        if _off_row(on_base, rim).max() < ON_RIM * face.frame.unit:
            out.append(name)
    return out


def rows(face: Face, mesh: Mesh) -> dict[str, Index]:
    """The lids and the lips of a face that have a rim, each as the row of vertices of the skin
    along it, from one corner to the other. A rim no row of edges stays on is left out, and one
    whose row turns back on its way across the face. A row never goes round a corner of a polygon
    it can cut."""
    out = {}
    for name, row in _rows(face, mesh).items():
        if np.diff(_across(face, mesh, row)).min() > -1.0:
            out[name] = row
    return out


def with_corners_of(face: Face, mesh: Mesh) -> Face:
    """The face with every corner of an eye or a mouth where the rows of edges along its lids or
    lips meet. A lash or a step in the lid hides that place from the front, and the corner was
    read a few millimeters inside: the row went past the true one and came back."""
    places = dict(face.places)
    for name, row in _rows(face, mesh).items():
        across = _across(face, mesh, row)
        past_start, past_end = across[0] - across, across - across[-1]
        for place, past in ((LINES[name][0], past_start), (LINES[name][2], past_end)):
            if past.max() > 1.0:
                vertex = int(row[past.argmax()])
                places[place] = replace(places[place], vertex=vertex, point=mesh.points[vertex])
    return replace(face, places=places)


def _across(face: Face, mesh: Mesh, row: Index) -> NDArray[np.float64]:
    """How far across the face each vertex of a row lies, growing from its start to its end, by
    what the reading of a corner may be off."""
    aside = mesh.points[row] @ face.frame.left
    return np.asarray(aside * np.sign(aside[-1] - aside[0]) / (HUG * face.frame.unit))


def _rows(face: Face, mesh: Mesh) -> dict[str, Index]:
    skin = Mesh(mesh.points, mesh.triangles[_skin(mesh)])
    first, second = edges(skin).T
    middles = 0.5 * (mesh.points[first] + mesh.points[second])
    long = np.linalg.norm(mesh.points[first] - mesh.points[second], axis=1)
    count = len(mesh.points)
    out = {}
    for name, rim in face.rims.items():
        start, _, end = (face.places[place].vertex for place in LINES[name])
        off = _off_row(middles, rim) / (HUG * face.frame.unit)
        near = off < ON_RIM / HUG
        costs = np.maximum(long * (1.0 + off**2), 1e-12)[near]
        graph = sp.coo_matrix((costs, (first[near], second[near])), (count, count)).tocsr()
        _, before = dijkstra(graph, False, start, return_predecessors=True)
        row = [end]
        while row[-1] != start and before[row[-1]] >= 0:
            row.append(int(before[row[-1]]))
        if row[-1] != start:
            continue
        joined = graph[row[:-2], row[2:]].A1 > 0.0
        uncut = np.concatenate([[True], ~joined[::-1], [True]])
        out[name] = np.array(row[::-1], dtype=np.int64)[uncut]
    return out


def _off_row(points: Points, row: Points) -> Points:
    """How far each point is from a row of points joined by straight pieces."""
    start, piece = row[:-1], np.diff(row, axis=0)
    long = np.maximum((piece * piece).sum(axis=1), 1e-30)
    share = np.clip(np.einsum("psd,sd->ps", points[:, None] - start[None], piece) / long, 0.0, 1.0)
    near = start[None] + share[..., None] * piece[None]
    return np.asarray(np.linalg.norm(points[:, None] - near, axis=2).min(axis=1))


def opening_of(name: str) -> str:
    """The opening a place lies at, as `Face.read` names it."""
    if name.startswith(("eye_", "lid_")):
        return f"eye_{name[-1]}"
    return "mouth" if name.startswith(("mouth_", "lip_")) else ""


def _along(frame: Frame, rim: Points, point: Points) -> float:
    """How far along a rim a point lies, from 0 at its first end to 1 at its last, measured
    across the face."""
    aside = (rim - frame.origin) @ frame.left
    mine = float(((point - frame.origin) @ frame.left)[0])
    return (mine - float(aside[0])) / (float(aside[-1] - aside[0]) or 1.0)


def _at_share(frame: Frame, rim: Points, share: float) -> Points:
    aside = (rim - frame.origin) @ frame.left
    wanted = aside[0] + share * (aside[-1] - aside[0])
    order = np.argsort(aside)
    return np.stack([np.interp(wanted, aside[order], rim[order, axis]) for axis in range(3)])
