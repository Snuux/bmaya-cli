"""`bmaya wrap --points`: the named pairs of BASE and TARGET that pin a wrap, and its lines."""

from __future__ import annotations

import functools
import json
from typing import TYPE_CHECKING, Any

import numpy as np

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _wrappoints, _wrapscene, _wrapsheet
from bmaya_bridge.handlers._common import bool_param, float_param, text_param
from bmaya_bridge.handlers._wrapscene import NEUTRAL_HINT
from bmaya_bridge.handlers._wrapsheet import Trace
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.wrap import (
    NAME,
    base_and_target,
    explaining,
    load_wrapping,
    name_candidates,
    place_doubt,
    placing,
    sheet_failed,
    target_part,
)

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.align import Similarity
    from bmaya_bridge.wrapping.engine import Placement
    from bmaya_bridge.wrapping.landmarks import Reading
    from bmaya_bridge.wrapping.mesh import Mesh, Points
    from bmaya_bridge.wrapping.net import Net
    from bmaya_bridge.wrapping.points import Spec

ZIGZAG = 2
"""A line that goes round so many corners of polygons is said to zigzag; one is a step from a loop
to the next."""
SHOWS = ("", "pairs", "overview")
KINDS = ("body", "hands", "face")
"""What `--add` finds by itself; the math has the same list, read only once scipy is there."""
SPEC_HINT = (
    "A spot is VIEW:U,V on the overview sheet (front, back, left, right, top, bottom; "
    "U left to right, V top to bottom, 0-1), crop:U,V inside the point's own crop, "
    "vtx:ID (of BASE for --add, of TARGET for --set), or X,Y,Z in the base's object space. "
    "--add body, --add hands and --add face find the points themselves."
)
LINE_HINT = (
    "A line goes along the edges of BASE through its points, in order: "
    "--line lid_l=inner_l,top_l,outer_l. The same point first and last closes it."
)


def named_specs(params: dict[str, Any], key: str, form: str, hint: str) -> dict[str, str]:
    """NAME=SPEC entries of a repeated option, in order; `form` is what stands after the =."""
    found: dict[str, str] = {}
    for entry in params.get(key) or []:
        name, sep, spec = str(entry).partition("=")
        name = name.strip()
        if not sep or not spec.strip() or not NAME.match(name):
            raise BridgeError(
                f"--{key} takes NAME={form}, a name of letters, digits and _; got '{entry}'.",
                hint=hint,
            )
        found[name] = spec.strip()
    return found


def split_names(text: str) -> list[str]:
    return [name.strip() for name in text.split(",") if name.strip()]


def points_step(summary: dict[str, Any], pair: str, drawn: bool) -> str:
    """`pair`: BASE and TARGET as the caller named them, with the options of `placing`."""
    rows = summary["points"]
    if not rows:
        sheet = (
            "Read U,V off the base tiles of this sheet"
            if drawn
            else f"`bmaya wrap {pair} --points --show overview -o o.png` draws both "
            "meshes with grids; read U,V off its base tiles"
        )
        return f"No points yet. {sheet} and add them with --add NAME=front:U,V."
    check = summary["to_check"]
    fused = summary.get("fused")
    if fused:
        grown = (
            f"{summary['target']} has one lump for {', '.join(fused)}: their points have no "
            "landing, and a wrap leaves the sides between these fingers in the base's shape. "
        )
    else:
        grown = ""
    unseen = summary.get("unseen")
    if unseen:
        grown += (
            f"{summary['target']} shows no such place for {', '.join(unseen)}: an eye or a mouth "
            "without an opening has none. They have no landing; --set NAME=crop:U,V gives one "
            "by hand, --remove takes the point and its line away. "
        )
    shut = summary.get("no_opening")
    if shut:
        grown += (
            f"{summary['base']} has no opening at {', '.join(shut)}, sculpted into the skin or "
            "shut, so no points there: the wrap lays it as skin. "
        )
    behind = [row["name"] for row in rows if row.get("other_side")]
    if behind:
        grown += (
            f"{', '.join(behind)} lands on the other side of the limb than on BASE, which a crop "
            "does not show: --set it with an X,Y,Z on the right side, or --remove it. "
        )
    bent = [line["name"] for line in summary["lines"] if line.get("zigzag")]
    if bent:
        grown += (
            f"{', '.join(bent)} zigzags: BASE has no loop of edges through these points, and the "
            "wrap pulls the faces along it crooked. --remove it, or move its points onto one loop "
            "(`bmaya topo BASE --ids`). "
        )
    if check:
        return grown + (
            f"Check {', '.join(check)} on the pairs sheet: --set NAME=crop:U,V moves a target "
            "point inside its crop, --accept NAME keeps a proposal as it is."
        )
    waiting = [line["name"] for line in summary["lines"] if line["state"] == "waits"]
    if summary["proposed"]:
        return grown + (
            "Proposals look sound. --accept all keeps them; only set points pin the wrap"
            f"{', and a line once all its points are set' if waiting else ''}. "
            f"Then `bmaya wrap {pair} -o check.png`."
        )
    return f"{grown}Every point is set. `bmaya wrap {pair} -o check.png` wraps with them."


class PointSession:
    """One `wrap --points` call: the two meshes, their stored pairs and the edits on them."""

    def __init__(self, base: str, target: str, params: dict[str, Any]) -> None:
        from bmaya_bridge.wrapping.align import Similarity
        from bmaya_bridge.wrapping.mesh import vertex_normals
        from bmaya_bridge.wrapping.points import CROP

        self.base = base
        self.target = target
        self.pair = f"{text_param(params, 'base')} {text_param(params, 'target')}"
        self.base_net: Net = _wrapscene.read_base(base)
        self.base_mesh: Mesh = self.base_net.mesh
        self.target_mesh: Mesh = _wrapscene.read_target(target, base)
        self.frames = _wrappoints.Frames(base, target)
        self.pairs = _wrappoints.read(base, self.base_mesh, target, self.pair)
        self.size = CROP * self.base_mesh.diagonal
        self.normals = vertex_normals(self.base_mesh)
        self.notes: list[str] = []
        self.scale = float_param(params, "scale") or 1.0
        self.flip = bool_param(params, "flip")
        self.transform = Similarity.identity() if bool_param(params, "in_place") else None
        self.onto = target_part(params, target)
        self.placed: tuple[tuple[bytes, ...], Placement] | None = None
        self.params = params
        self.fused: list[str] = []
        self.alone: list[str] = []
        self.unseen: list[str] = []
        self.no_opening: list[str] = []

    @functools.cached_property
    def reading(self) -> Reading:
        from bmaya_bridge.wrapping.landmarks import Reading

        return Reading(self.base_mesh)

    def stored(self) -> str:
        return json.dumps(_wrappoints.dump(self.base_mesh, self.pairs), sort_keys=True)

    def unknown(self, problem: str) -> BridgeError:
        return BridgeError(problem, hint=f"`bmaya wrap {self.pair} --points` lists the points.")

    def view(self, name: str) -> str:
        from bmaya_bridge.wrapping.points import facing_view

        spot = self.pairs.base[name]
        return facing_view(spot.weights @ self.normals[spot.vertices(self.base_mesh)])

    def add_points(self, specs: dict[str, str]) -> None:
        from bmaya_bridge.wrapping.points import crop, parse_spec, resolve

        for name, text in specs.items():
            if name in self.pairs.lines:
                raise BridgeError(
                    f"'{name}' is a line already.",
                    hint=f"Give the point another name, or --remove {name} first.",
                )
            spec = parse_spec(text)
            here = None
            if name in self.pairs.base:
                here = crop(self.pairs.base[name].on(self.base_mesh), self.view(name), self.size)
            self.pairs.base[name] = resolve(spec, self.base_mesh, here, self.size, self.notes)
            self.pairs.target.pop(name, None)  # a moved base point needs its landing found again

    def find(self, kinds: list[str]) -> None:
        """Points at the places the base shows by its shape; a name that is taken keeps its."""
        from bmaya_bridge.wrapping.points import Spot, parse_spec, resolve

        for kind in kinds:
            try:
                places = self.reading.find(kind).places
            except ValueError as exc:
                raise BridgeError(
                    f"--add {kind}: {text_param(self.params, 'base')} has none to find, {exc}.",
                    hint=f"Put the points by hand. {SPEC_HINT}",
                ) from exc
            taken = [name for name in places if name in self.pairs.lines]
            if taken:
                raise BridgeError(
                    f"--add {kind}: {', '.join(taken)} are lines already.",
                    hint=f"--remove {','.join(taken)} first.",
                )
            for name, place in places.items():
                if name in self.pairs.base:
                    continue
                spec = parse_spec(f"vtx:{place.vertex}")
                found: Spot = resolve(spec, self.base_mesh, None, self.size, self.notes)
                self.pairs.base[name] = found
            if kind == "face":
                self.find_face_lines()

    def find_face_lines(self) -> None:
        """The lids and the lips of the base that have an opening and a row of edges along it,
        each as a line through its points; a name that is taken keeps what it has."""
        from bmaya_bridge.wrapping.face import LINES, lines_on_rims, openings_missing

        face = self.reading.seen_face
        self.no_opening = openings_missing(face)
        on_rims = lines_on_rims(face, self.base_net)
        off = [name for name in face.rims if name not in on_rims]
        if off:
            self.notes.append(
                f"No line for {', '.join(off)}: BASE has no row of edges along that rim, and a "
                "line across the rows pulls the faces into a zigzag."
            )
        for name in on_rims:
            taken = name in self.pairs.lines or name in self.pairs.base
            if not taken and all(point in self.pairs.base for point in LINES[name]):
                self.pairs.lines[name] = list(LINES[name])

    def land_by_shape(self, placement: Placement, again: bool) -> None:
        """Landings for the points that stand where the shape of the base puts them, where the
        target shows the same place. A point moved by hand is left to the wrap to propose."""
        from bmaya_bridge.wrapping.landmarks import KINDS, Reading, kind_of, match

        pairs = self.pairs
        missing = [
            name
            for name in pairs.base
            if name not in pairs.target or (again and not pairs.target[name].set)
        ]
        kinds = [kind for kind in KINDS if any(kind_of(name) == kind for name in missing)]
        if not kinds:
            return
        sim = placement.fit.transform
        other = Reading(placement.whole)
        for kind in kinds:
            try:
                found = match(self.reading, other, kind)
            except ValueError:
                if kind == "face":
                    self.unseen += [name for name in missing if kind_of(name) == kind]
                    self.alone += self.unseen
                continue
            self.fused += found.fused
            self.alone += found.alone
            if kind == "face":
                self.unseen += [name for name in found.alone if name in missing]
            for name, pair in found.pairs.items():
                if name not in missing or pairs.base[name].corner(self.base_mesh) != pair.base:
                    continue
                at = self.frames.base_to_target(sim.inverse().apply(pair.target[None]))[0]
                pairs.target[name] = _wrappoints.Landing(at.tolist(), False, pair.sure)

    def add_lines(self, specs: dict[str, str]) -> None:
        for name, text in specs.items():
            if name in self.pairs.base:
                raise BridgeError(
                    f"'{name}' is a point already.", hint=f"Give the line another name. {LINE_HINT}"
                )
            through = split_names(text)
            if len(through) < 2:
                raise BridgeError(f"Line '{name}' needs two points or more.", hint=LINE_HINT)
            for point in through:
                if point not in self.pairs.base:
                    raise self.unknown(f"There is no point '{point}' for the line; --add it first.")
            self.pairs.lines[name] = through

    def remove(self, names: list[str]) -> None:
        """Takes away points and lines, the lines first: a point on one is refused."""
        for name in names:
            if name not in self.pairs.base and name not in self.pairs.lines:
                raise self.unknown(f"There is no point or line '{name}' to remove.")
            self.pairs.lines.pop(name, None)
        for name in names:
            held = [line for line, through in self.pairs.lines.items() if name in through]
            if held:
                raise BridgeError(
                    f"Point '{name}' is on line {', '.join(held)}.",
                    hint=f"--remove {','.join([name, *held])} takes both away.",
                )
            self.pairs.base.pop(name, None)
            self.pairs.target.pop(name, None)

    def mirror(self) -> None:
        from bmaya_bridge.wrapping.points import mirror_spot, mirrored_name

        for name in list(self.pairs.base):
            other = mirrored_name(name)
            if other and other not in self.pairs.base:
                self.pairs.base[other] = mirror_spot(self.base_mesh, self.pairs.base[name])
        for name, through in list(self.pairs.lines.items()):
            other = mirrored_name(name)
            if other and other not in self.pairs.lines:
                self.pairs.lines[other] = [mirrored_name(point) or point for point in through]

    def settle_lines(self) -> None:
        """The points of a line stand on vertices, and edges lead from each to the next."""
        for name, through in self.pairs.lines.items():
            for point in through:
                spot = self.pairs.base[point]
                if spot.weights.max() < 1.0:
                    self.pairs.base[point] = spot.at_corner()
                    vertex = spot.corner(self.base_mesh)
                    self.notes.append(f"{point} moved onto vtx:{vertex}, for the line {name}.")
            _wrappoints.base_line(self.pairs, name, self.base_mesh).spans(self.base_net)

    def place(self) -> Placement:
        """The target placed by the points set so far; found once for the same points."""
        from bmaya_bridge.wrapping import engine

        marks = _wrappoints.solver_marks(self.pairs, self.frames, self.base_mesh)
        parts = () if marks is None else (marks.corners, marks.weights, marks.targets)
        key = tuple(part.tobytes() for part in parts)
        if self.placed is None or self.placed[0] != key:
            placement = engine.place(
                self.base_mesh,
                self.target_mesh,
                scale=self.scale,
                flip=self.flip,
                marks=marks,
                target_marks=None if marks is None else marks.targets,
                transform=self.transform,
                onto=self.onto,
                same_size=bool_param(self.params, "same_size"),
            )
            self.placed = (key, placement)
        return self.placed[1]

    def set_landings(self, specs: dict[str, str], placement: Placement) -> Placement:
        from bmaya_bridge.wrapping.points import crop, parse_spec, resolve

        sim = placement.fit.transform
        for name, text in specs.items():
            if name not in self.pairs.base:
                raise self.unknown(f"There is no base point '{name}'; add it first with --add.")
            here = None
            if name in self.pairs.target:
                landing = np.array(self.pairs.target[name].at)
                now = sim.apply(self.frames.target_to_base(landing))[0]
                here = crop(now, self.view(name), self.size)
            spec = parse_spec(text)
            if spec.kind == "vertex":
                spec = scene_vertex(spec.vertex, self.target_mesh, sim)
            spot = resolve(spec, placement.target, here, self.size, self.notes)
            placed = spot.on(placement.target)[None]
            at = self.frames.base_to_target(sim.inverse().apply(placed))[0]
            self.pairs.target[name] = _wrappoints.Landing(at.tolist(), True, 1.0)
        return self.place()

    def accept(self, names: list[str]) -> None:
        targets = self.pairs.target
        for name in names:
            chosen = [n for n in targets if not targets[n].set] if name == "all" else [name]
            for each in chosen:
                if each not in targets:
                    raise self.unknown(f"'{each}' has no target point to accept.")
                targets[each].set = True

    def propose(self, again: bool) -> tuple[Placement | None, float]:
        """Landings for the points without one; `again` redoes every proposal.

        Returns the placement of the wrap that proposed them and its seconds.
        """
        from bmaya_bridge.wrapping import engine
        from bmaya_bridge.wrapping.points import propose
        from bmaya_bridge.wrapping.surface import Surface

        pairs = self.pairs
        open_names = [n for n in pairs.base if n not in pairs.target or not pairs.target[n].set]
        asked = [n for n in open_names if again or n not in pairs.target]
        asked = [n for n in asked if n not in self.alone]
        if not asked:
            return None, 0.0
        placement = self.place()
        result = engine.run(
            self.base_net,
            self.target_mesh,
            marks=_wrappoints.solver_marks(pairs, self.frames, self.base_mesh),
            lines=_wrappoints.solver_lines(pairs, self.base_mesh),
            transform=placement.fit.transform,
            onto=self.onto,
        )
        sim = placement.fit.transform
        surface = Surface(placement.target)
        found, confidence = propose(
            self.base_mesh, result.points, surface, [pairs.base[n] for n in asked]
        )
        back = self.frames.base_to_target(sim.inverse().apply(found))
        for k, name in enumerate(asked):
            pairs.target[name] = _wrappoints.Landing(back[k].tolist(), False, float(confidence[k]))
        return placement, result.seconds

    def rows(self, placement: Placement) -> list[dict[str, Any]]:
        from bmaya_bridge.wrapping.points import CHECK_BELOW

        sim = placement.fit.transform
        behind = self.other_side(placement)
        rows = []
        for name, spot in self.pairs.base.items():
            landing = self.pairs.target.get(name)
            row: dict[str, Any] = {
                "name": name,
                "base": np.round(spot.on(self.base_mesh), 3).tolist(),
                "view": self.view(name),
            }
            if landing is not None:
                where = sim.apply(self.frames.target_to_base(np.array(landing.at)))[0]
                row["target"] = np.round(where, 3).tolist()
                row["state"] = "set" if landing.set else "proposed"
                if not landing.set:
                    row["confidence"] = round(landing.confidence, 2)
                    row["check"] = landing.confidence < CHECK_BELOW or name in behind
                if name in behind:
                    row["other_side"] = True
            else:
                row["state"] = "missing"
            rows.append(row)
        return rows

    def other_side(self, placement: Placement) -> list[str]:
        """The points whose landing looks the other way than their place on the base: the inner
        side of an arm instead of the outer. A crop looks along that depth and does not show it.
        The skin of a curled finger turns right round, so the points of hands are left out."""
        from bmaya_bridge.wrapping.landmarks import kind_of
        from bmaya_bridge.wrapping.surface import Surface

        names = [n for n in self.pairs.base if n in self.pairs.target and kind_of(n) != "hands"]
        if not names:
            return []
        surface = Surface(placement.target)
        at = np.array([self.pairs.target[name].at for name in names])
        landed = surface.closest(placement.fit.transform.apply(self.frames.target_to_base(at)))
        spots = [self.pairs.base[name] for name in names]
        mine = [spot.weights @ self.normals[spot.vertices(self.base_mesh)] for spot in spots]
        alike = np.einsum("ij,ij->i", np.array(mine), surface.normals[landed.triangles])
        return [name for name, cosine in zip(names, alike) if cosine < 0]  # noqa: B905

    def line_rows(self) -> list[dict[str, Any]]:
        rows = []
        for name, through in self.pairs.lines.items():
            line = _wrappoints.base_line(self.pairs, name, self.base_mesh)
            edges = sum(len(span) - 1 for span in line.spans(self.base_net))
            row: dict[str, Any] = {"name": name, "through": through, "edges": edges}
            corners = line.around_corners(self.base_net)
            if corners >= ZIGZAG:
                row["zigzag"] = corners
            waits = self.pairs.waits_for(name)
            row["state"] = "waits" if waits else "set"
            if waits:
                row["waits_for"] = waits
            rows.append(row)
        return rows

    def traces(self, placement: Placement) -> list[Trace]:
        """Every line whose points all have a landing, as it runs on the base and on the placed
        target, for the sheet."""
        from bmaya_bridge.wrapping.points import facing_view
        from bmaya_bridge.wrapping.surface import Surface

        if not self.pairs.lines:
            return []
        surface = Surface(placement.target)
        traces = []
        for name, through in self.pairs.lines.items():
            if any(point not in self.pairs.target for point in through):
                continue
            line = _wrappoints.base_line(self.pairs, name, self.base_mesh)
            spans = line.spans(self.base_net)
            row = np.concatenate([spans[0][:1], *(span[1:] for span in spans)])
            view = facing_view(self.normals[row].mean(axis=0))
            at = np.array([self.pairs.target[point].at for point in through])
            landings = placement.fit.transform.apply(self.frames.target_to_base(at))
            spots = line.places(self.base_net, spans, landings, surface)
            way = np.concatenate([spots[0][:1], *(spot[1:] for spot in spots)])
            traces.append(Trace(name, view, through, self.base_mesh.points[row], way))
        return traces


def scene_vertex(vertex: int, target: Mesh, sim: Similarity) -> Spec:
    """A target vertex numbered as in the scene, as a point on the placed target.

    The placed target is cleaned (welded, shells dropped), so its numbering differs."""
    from bmaya_bridge.wrapping.points import Spec

    if not 0 <= vertex < len(target.points):
        raise ValueError(f"vtx:{vertex} is not a vertex; the target has {len(target.points)}.")
    moved: Points = sim.apply(target.points[vertex][None])
    x, y, z = (float(v) for v in moved[0])
    return Spec("point", point=(x, y, z))


def wrap_points(params: dict[str, Any]) -> dict[str, Any]:
    """Edit the point pairs of BASE and TARGET, propose the missing landings, draw the pairs."""
    load_wrapping()
    base, target = base_and_target(params)
    image = bool_param(params, "image")
    show = (text_param(params, "show") or "pairs") if image else ""
    entries = [str(entry).strip() for entry in params.get("add") or []]
    kinds = [entry for entry in entries if entry in KINDS]
    named = [entry for entry in entries if entry not in KINDS]
    add = named_specs({"add": named}, "add", "SPEC", SPEC_HINT)
    set_ = named_specs(params, "set", "SPEC", SPEC_HINT)
    lines = named_specs(params, "line", "A,B,C", LINE_HINT)
    hint = SPEC_HINT if add or set_ else LINE_HINT if lines else NEUTRAL_HINT
    if show not in SHOWS:
        raise BridgeError(f"show must be pairs or overview, not '{show}'.", hint=hint)

    plan = None
    with explaining(text_param(params, "target"), hint):
        session = PointSession(base, target, params)
        before = session.stored()
        session.add_points(add)
        session.find(kinds)
        session.add_lines(lines)
        session.remove(split_names(text_param(params, "remove")))
        if bool_param(params, "mirror"):
            session.mirror()
        session.settle_lines()
        placement = session.place()
        if set_:
            placement = session.set_landings(set_, placement)
        session.accept(split_names(text_param(params, "accept")))
        again = bool_param(params, "propose")
        session.land_by_shape(placement, again)
        proposal, seconds = session.propose(again)
        placement = proposal or placement
        if session.stored() != before:
            with _wrapscene.writing(hint):
                _wrappoints.write(base, session.base_mesh, target, session.pairs)

        rows = session.rows(placement)
        summary: dict[str, Any] = {
            "base": transform_of(base),
            "target": transform_of(target),
            "points": rows,
            "lines": session.line_rows(),
            "set": sum(1 for r in rows if r["state"] == "set"),
            "proposed": sum(1 for r in rows if r["state"] == "proposed"),
            "to_check": [r["name"] for r in rows if r.get("check")],
            "fit": placement.summary(),
            "frame": "the base's object space; the target placed beside the base",
        }
        name_candidates(summary["fit"], session.target_mesh, base)
        if session.fused:
            summary["fused"] = session.fused
        if session.unseen:
            summary["unseen"] = session.unseen
        if session.no_opening:
            summary["no_opening"] = session.no_opening
        if seconds:
            summary["seconds"] = round(seconds, 2)
        if session.notes:
            summary["notes"] = session.notes
        only = split_names(text_param(params, "only"))
        for name in only:
            if name not in session.pairs.base and name not in session.pairs.lines:
                raise session.unknown(f"There is no point or line '{name}' to draw.")
        if only:
            summary["only"] = only
        if show:
            plan = _wrapsheet.plan_sheet(
                show if rows else "overview",
                rows,
                session.traces(placement),
                session.base_mesh,
                placement,
                base,
                target,
                only,
                session.size,
            )

    doubt = place_doubt(summary["fit"], session.pair)
    summary["hint"] = doubt + points_step(summary, session.pair + placing(params), image)
    if plan:
        try:
            _wrapsheet.draw_points(summary, plan, params)
        except BridgeError as exc:
            drawn = f"`bmaya wrap {session.pair} --points -o pairs.png` draws it."
            raise sheet_failed("The points are done and kept", exc, drawn) from exc
    summary["points"] = summary.pop("points")  # last: forty rows hide what comes after them
    return summary
