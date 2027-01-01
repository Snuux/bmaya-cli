"""`bmaya audit --inside`: which parts of a mesh have gone into each other, in the pose it
stands in. The math is in `bmaya_bridge.insidecheck`. The fold of a bend is none of them: skin
that bends goes into itself, and mending that would take volume from the bend."""

from __future__ import annotations

import time
from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bodyparts, insiderows, statespec
from bmaya_bridge.handlers._common import dag_path, listing, rnd, rnd_list, unit_per_cm
from bmaya_bridge.handlers._skin import all_verts, clusters_of, skin_fn
from bmaya_bridge.insidecheck import Deep, Surfaces
from bmaya_bridge.insiderows import Entry

PLACES = 10
AT_REST = 3
"""Of what was inside before the pose only so much is told beside what the pose did."""
VERTS_SHOWN = 10
JOINTS_SHOWN = 4
STILL = 1e-5
"""A mesh moved less than this share of its size stands as it was bound."""
ROOM = 3.0
"""The picture of a place reaches this many of its depths round it."""


class Joints(NamedTuple):
    """The influences of a skin and the one that moves each vertex most. `folds` tells for two of
    them whether their skin meets at a bend, as `bodyparts.folds_of` does."""

    paths: list[str]
    names: list[str]
    strongest: np.ndarray
    folds: np.ndarray


class Inside(NamedTuple):
    """What goes into the reply of `audit` for one mesh."""

    row: dict[str, Any]
    issues: list[str]
    next: str
    places: int


def world_points(shape: str, node: str) -> np.ndarray:
    """The points of `node`, the mesh itself or the one under its deformers, where `shape` stands,
    in centimeters."""
    points = om.MFnMesh(dag_path(node)).getPoints()
    matrix = np.array(list(dag_path(shape).inclusiveMatrix())).reshape(4, 4)
    return (np.array(points) @ matrix)[:, :3]


def joints_of(shape: str, count: int) -> Joints | None:
    # `_bend` imports `mesh`, which imports this file.
    from bmaya_bridge.handlers import _bend

    clusters = clusters_of(shape)
    if not clusters:
        return None
    fn = skin_fn(clusters[0])
    flat, width = fn.getWeights(dag_path(shape), all_verts(count))
    weights = np.array(flat)
    if not width or len(weights) != count * width:
        return None
    influences = fn.influenceObjects()
    paths = [path.fullPathName() for path in influences]
    rig = _bend.read_rig(clusters[0])
    columns = [rig.paths.index(path) for path in paths]
    return Joints(
        paths,
        [path.partialPathName() for path in influences],
        weights.reshape(count, width).argmax(axis=1),
        bodyparts.folds_of(_bend.find_body(rig, ""))[np.ix_(columns, columns)],
    )


def rest_node(shape: str, count: int) -> str:
    """The mesh under the deformers; "" when later history gave the mesh other vertices."""
    found = (cmds.deformableShape(shape, originalGeometry=True) or [""])[0].split(".")[0]
    if not found or om.MFnMesh(dag_path(found)).numVertices != count:
        return ""
    return cmds.ls(found, long=True)[0]


def check(shape: str, name: str, deformed: bool, state: dict[str, Any]) -> Inside:
    started = time.perf_counter()
    mesh = om.MFnMesh(dag_path(shape))
    count = mesh.numVertices
    triangles = np.array(mesh.getTriangles()[1]).reshape(-1, 3)
    shown = world_points(shape, shape)
    under = rest_node(shape, count) if deformed else ""
    rest = world_points(shape, under) if under else shown

    surfaces = Surfaces(rest, triangles)
    joints = joints_of(shape, count)
    names = [joints.names[index] for index in joints.strongest] if joints else None
    before = surfaces.look(rest)
    met, folds = apart(surfaces, before, rest, joints)
    posed = float(np.abs(shown - rest).max(initial=0.0)) > STILL * surfaces.size
    if posed:
        now = insiderows.news(surfaces, before, surfaces.look(shown))
        news, folds = apart(surfaces, now, shown, joints)
        came = insiderows.entries(surfaces, news, shown, names)
    else:
        came = []
    old = insiderows.entries(surfaces, met, rest, names)

    teller = Teller(name, joints, state)
    row: dict[str, Any] = {}
    issues = []
    if under:
        row["ok"] = not came
        row["worst"] = listing(list(map(teller.told, came)), PLACES)
        if came:
            issues.append(sentence(row["worst"], "the pose brought that in"))
        if old:
            row["at_rest"] = listing(list(map(teller.told, old)), AT_REST if came else PLACES)
        listed = came or old
        follow = teller.for_pose(came) if came else teller.for_rest(old)
    else:
        torn = [entry for entry in old if entry.shells[0] == entry.shells[1]]
        row["ok"] = not torn
        row["worst"] = listing(list(map(teller.told, old)), PLACES)
        if torn:
            told = {"items": [teller.told(torn[0])], "total": len(torn)}
            issues.append(sentence(told, "one surface goes through itself"))
        listed = old
        follow = teller.for_rest(old)
    if folds:
        row["folds"] = folds
    notes = notes_of(surfaces, deformed and not under, posed, bool(under), old)
    if notes:
        row["note"] = " ".join(notes)
    row["touch"] = rnd(surfaces.least * unit_per_cm())
    row["seconds"] = rnd(time.perf_counter() - started, 1)
    return Inside(row, issues, follow if listed else "", len(came) if under else len(old))


def apart(
    surfaces: Surfaces, found: Deep, points: np.ndarray, joints: Joints | None
) -> tuple[Deep, int]:
    """What met without being the fold of a bend, and in how many pairs of joints there are
    folds."""
    if joints is None:
        return found, 0
    own = joints.strongest[found.verts]
    other = joints.strongest[insiderows.far_ends(surfaces, found, points)]
    same = surfaces.shell_at[found.verts] == surfaces.shells[found.triangles]
    folded = same & joints.folds[own, other]
    bends = np.unique(np.sort(np.stack([own, other], axis=1)[folded], axis=1), axis=0)
    return Deep._make(column[~folded] for column in found), len(bends)


def sentence(listed: dict[str, Any], why: str) -> str:
    first = listed["items"][0]
    one, other = first["parts"]
    more = listed["total"] - 1
    places = f", and {more} more {'places' if more > 1 else 'place'}" if more else ""
    return f"{one} is {first['depth']} inside {other}{places}: {why}"


def notes_of(
    surfaces: Surfaces, no_rest: bool, posed: bool, bound: bool, old: list[Entry]
) -> list[str]:
    out = []
    if no_rest:
        out.append(
            "History after the deformers gave the mesh other vertices, so what was inside before "
            "the pose cannot be told from what the pose did."
        )
    if bound and not posed:
        out.append("The mesh stands at its bind shape: hold a pose with --with or --at.")
    if any(entry.shells[0] != entry.shells[1] for entry in old):
        out.append(
            "Separate pieces stuck into each other are often meant: an eye in a head, a handle in "
            "a door."
        )
    if len(surfaces.sheets):
        out.append(
            f"{len(surfaces.sheets)} open pieces (cloth, cards) have no inside: it is told where "
            "they go through something, not what lies under them."
        )
    return out


class Teller:
    """Rows and advice for one mesh."""

    def __init__(self, name: str, joints: Joints | None, state: dict[str, Any]) -> None:
        self.name = f'"{name}"' if "|" in name else name
        self.joints = joints
        self.sets = [str(item) for item in state.get("set") or []]
        self.at = str(state.get("at") or "").strip()

    def told(self, entry: Entry) -> dict[str, Any]:
        scale = unit_per_cm()
        row: dict[str, Any] = {
            "parts": list(entry.parts),
            "depth": rnd(entry.depth * scale),
            "vertex": entry.vertex,
            "at": rnd_list(entry.at * scale),
            "under": entry.under,
            "out": rnd_list(entry.out * scale),
            "verts": {"verts": entry.verts[:VERTS_SHOWN].tolist(), "total": len(entry.verts)},
        }
        if entry.whole:
            row["whole"] = True
        if entry.at_least:
            row["at_least"] = True
        return row

    def path_of(self, vertex: int) -> str:
        return self.joints.paths[self.joints.strongest[vertex]] if self.joints else ""

    def flags(self) -> str:
        """The state of this call again, for the next one."""
        words = [f"--at {self.at}"] if self.at else []
        words += [f'--with "{item}"' if " " in item else f"--with {item}" for item in self.sets]
        return "".join(f" {word}" for word in words)

    def look(self, entry: Entry) -> str:
        """The cut that shows both sides: across the axis along which the way out goes least."""
        scale = unit_per_cm()
        at = entry.at * scale
        axis = int(np.abs(entry.out - entry.at).argmin())
        x, y, z = (rnd(value, 3) for value in at)
        radius = rnd(max(ROOM * entry.depth * scale, 1e-3), 3)
        return (
            f"`bmaya views {self.name} --section {'xyz'[axis]}={rnd(at[axis], 3)} --views "
            f"persp --fit "
            f"vtx:{entry.vertex},{entry.under}+near:{x},{y},{z}:{radius}{self.flags()} "
            "-o inside.png` shows the deepest place cut open"
        )

    def turning(self, entry: Entry) -> str:
        """The joints that move one part against the other, and which of them --with holds."""
        one, other = self.path_of(entry.vertex), self.path_of(entry.under)
        if one == other and self.joints:
            # A piece and the skin it met are on one joint: it bends against those beside.
            near = [self.path_of(vertex) for vertex in entry.verts.tolist()]
            other = next((path for path in near if path != one), one.rpartition("|")[0])
        chains = chain_between(one, other) + chain_between(other, one)
        joints = [path for path in chains if cmds.nodeType(path) == "joint"]
        if not joints:
            return "take the pose back a little"
        listed = ", ".join(path.rpartition("|")[2] for path in joints[:JOINTS_SHOWN])
        held = [
            plug
            for plug, _ in statespec.parse_sets(self.sets)
            if set(cmds.ls(plug.partition(".")[0], long=True)) & set(joints)
        ]
        if held:
            return f"turn {listed} less: make {', '.join(held[:JOINTS_SHOWN])} in --with smaller"
        return f"turn {listed} less, or the controls that drive them"

    def for_pose(self, came: list[Entry]) -> str:
        first = came[0]
        again = f"then `bmaya audit {self.name} --inside{self.flags()}` with the new values"
        verts = ",".join(map(str, first.verts[:VERTS_SHOWN].tolist()))
        if self.joints is None:
            mend = f"take the pose or the shape that does it back a little, {again}"
        elif first.shells[0] != first.shells[1]:
            mend = (
                f"{self.turning(first)}, {again}; if it is cloth that should go along with the "
                f"skin, `bmaya skin {self.name} --fix vtx:{verts} --grow D --bones J,J` with the "
                "joints of the skin there mends its weights"
            )
        else:
            mend = f"{self.turning(first)}, {again}"
        return f"{self.look(first)}; {mend}"

    def for_rest(self, old: list[Entry]) -> str:
        if not old:
            return ""
        return (
            f"{self.look(old[0])}; leave what is modelled so on purpose, move the vertices of the "
            f"rest in `bmaya exec` with `bm.points` and `bm.set_points` toward `out`"
        )


def chain_between(path: str, other: str) -> list[str]:
    """The nodes from `path` up to the first one that `other` hangs under or is."""
    out = []
    while path and path != other and not other.startswith(path + "|"):
        out.append(path)
        path = path.rpartition("|")[0]
    return out
