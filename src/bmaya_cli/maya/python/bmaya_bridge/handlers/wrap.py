"""`bmaya wrap`: a base mesh bent onto the surface of a target, and the points that pin it.

The math is in `bmaya_bridge.wrapping`, which needs scipy; nothing here imports it before
`load_wrapping`, so the bridge starts and works in a Maya without scipy.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import numpy as np
from maya import cmds

from bmaya_bridge import scipypath
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _wrappoints, _wrapscene, _wrapsheet
from bmaya_bridge.handlers._common import bool_param, float_param, leaf, text_param
from bmaya_bridge.handlers._wrapscene import NEUTRAL_HINT
from bmaya_bridge.handlers.mesh import single_mesh, transform_of
from bmaya_bridge.handlers.transfer import first_blend_shape

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.align import Similarity
    from bmaya_bridge.wrapping.engine import Placement
    from bmaya_bridge.wrapping.mesh import Mesh, Points
    from bmaya_bridge.wrapping.points import Spec

KEEPS = ("mesh", "shape", "none")
SHOWS = ("", "pairs", "overview")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
INDICES = re.compile(r"\[(-?\d+)(?::(-?\d+))?\]$")
SPEC_HINT = (
    "A spot is VIEW:U,V on the overview sheet (front, back, left, right, top, bottom; "
    "U left to right, V top to bottom, 0-1), crop:U,V inside the point's own crop, "
    "vtx:ID (of BASE for --add, of TARGET for --set), or X,Y,Z in the base's object space."
)


def load_wrapping() -> None:
    scipypath.add_scipy(cmds.internalVar(userAppDir=True))
    try:
        for name in ("engine", "points"):
            importlib.import_module(f"bmaya_bridge.wrapping.{name}")
    except ImportError as exc:
        if (exc.name or "").partition(".")[0] not in ("scipy", "numpy"):
            raise
        raise BridgeError(
            "`bmaya wrap` needs scipy, and this Maya does not have it.",
            hint="Run `bmaya install`, then the same command again; Maya can stay open.",
        ) from exc


@contextlib.contextmanager
def explaining(target_name: str, hint: str) -> Iterator[None]:
    """A ValueError of the math as a BridgeError with the next step."""
    from bmaya_bridge.wrapping.align import FlatTarget
    from bmaya_bridge.wrapping.parts import ChartError

    try:
        yield
    except ChartError as exc:
        even = f"--layout even does not suit: {exc}."
        raise BridgeError(even, hint=f"{exc.advice} `--layout nearest` wraps anyway.") from exc
    except FlatTarget as exc:
        flat = f"{target_name} is flat: --in-place takes it where it stands, without sizing it."
        raise BridgeError(str(exc), hint=flat) from exc
    except ValueError as exc:
        raise BridgeError(str(exc), hint=hint) from exc


def sheet_failed(done: str, exc: Exception, hint: str) -> BridgeError:
    return BridgeError(f"{done}, but the sheet could not be drawn: {exc}", hint=hint)


def base_and_target(params: dict[str, Any]) -> tuple[str, str]:
    base = single_mesh(text_param(params, "base"))
    target = single_mesh(text_param(params, "target"))
    if base == target:
        raise BridgeError(
            "BASE and TARGET are the same mesh.",
            hint="Name another mesh as TARGET; `bmaya scene --type mesh` lists the meshes.",
        )
    return base, target


def mask_items(params: dict[str, Any], key: str) -> list[str]:
    """The parts a repeated option names, commas split, each one checked."""
    entries = ",".join(str(entry) for entry in params.get(key) or [])
    items = [item.strip() for item in entries.split(",") if item.strip()]
    base = text_param(params, "base")
    hint = (
        f'ITEMS are parts of {base}, "{base}.f[1:5],{base}.f[8]" (vtx, e or f), a set of them, '
        "or the mesh; put commas between them or repeat the option."
    )
    for item in items:
        problem = item_problem(item)
        if problem:
            raise BridgeError(f"--{key}: '{item}' {problem}.", hint=hint)
    return items


def item_problem(item: str) -> str:
    """Why `item` names no part of a mesh, or ""."""
    try:
        found = cmds.ls(item)
    except (RuntimeError, ValueError):
        return "is not a component Maya can read"
    if not found:
        return "is not in the scene"

    # Maya moves an index outside the mesh to the nearest one that exists
    asked, given = INDICES.search(item), INDICES.search(found[0])
    if asked and given and index_ends(asked) != index_ends(given):
        return f"reaches outside the mesh; Maya would take {found[0]} for it"

    if cmds.ls(item, type="objectSet"):
        return ""
    if not cmds.polyListComponentConversion(item, toVertex=True):
        return "names no part of a mesh"
    return ""


def index_ends(found: re.Match[str]) -> tuple[int, int]:
    first, last = found.groups()
    return int(first), int(last or first)


def check_target_name(base: str, name: str) -> None:
    """Refuses a blend shape target name before the wrap runs."""
    node = first_blend_shape(base)
    taken = cmds.listAttr(f"{node}.weight", multi=True) or [] if node else []
    if name in taken:
        raise BridgeError(
            f"{node} already has a target '{name}'.",
            hint="--name OTHER stores this wrap beside it.",
        )
    if not NAME.match(name) or cmds.attributeQuery(name, type="blendShape", exists=True):
        raise BridgeError(
            f"'{name}' cannot name a blend shape target.",
            hint="Pass --name with letters, digits and _, no digit first, "
            "that is not an attribute of a blend shape.",
        )


def wrap_mesh(params: dict[str, Any]) -> dict[str, Any]:
    load_wrapping()
    from bmaya_bridge.wrapping import engine
    from bmaya_bridge.wrapping.align import Similarity

    base, target = base_and_target(params)
    keep = text_param(params, "keep") or "mesh"
    if keep not in KEEPS:
        raise BridgeError(f"--keep must be one of {', '.join(KEEPS)}.", hint="bmaya wrap --help")
    layout = text_param(params, "layout") or "auto"
    if layout not in engine.LAYOUTS:
        known = ", ".join(engine.LAYOUTS)
        raise BridgeError(f"--layout must be one of {known}.", hint="bmaya wrap --help")
    scale = float_param(params, "scale") or 1.0
    hold = mask_items(params, "hold")
    free = mask_items(params, "free")
    region = mask_items(params, "region")
    feather = params.get("feather")
    if feather is not None:
        try:
            feather = float(feather)
        except (TypeError, ValueError) as exc:
            raise BridgeError(f"'feather' must be a number, got {feather!r}.") from exc
    name = text_param(params, "name") or f"{leaf(transform_of(target))}_wrap"
    if keep == "shape":
        check_target_name(base, name)

    base_name, target_name = text_param(params, "base"), text_param(params, "target")
    pair = f"{base_name} {target_name}"
    symmetry = bool_param(params, "symmetry")
    with explaining(target_name, NEUTRAL_HINT):
        base_mesh = _wrapscene.read_base(base)
        target_mesh = _wrapscene.read_target(target, base)
        pairs = _wrappoints.read(base, base_mesh, target, pair)
        marks = _wrappoints.solver_marks(pairs, _wrappoints.Frames(base, target), base_mesh)
        masks = _wrapscene.build_masks(
            base,
            base_mesh,
            pairs.confirmed(),
            hold,
            region,
            free,
            feather,
            symmetry,
            base_name,
            pair,
        )
        result = engine.run(
            base_mesh,
            target_mesh,
            marks=marks,
            masks=masks,
            preset=text_param(params, "preset") or "normal",
            scale=scale,
            flip=bool_param(params, "flip"),
            transform=Similarity.identity() if bool_param(params, "in_place") else None,
            morph=bool_param(params, "morph"),
            layout=layout,
        )

    summary = result.summary()
    if symmetry:
        summary["symmetry"] = True
    with _wrapscene.writing(NEUTRAL_HINT):
        if keep == "mesh":
            summary["mesh"] = _wrapscene.write_mesh(base, result.points, name)
        elif keep == "shape":
            summary["shape"] = _wrapscene.add_target(base, result.points, name)
    summary["base"] = transform_of(base)
    summary["vertices"] = len(base_mesh.points)
    summary["target_triangles"] = len(target_mesh.triangles)
    summary["points"] = {"used": len(pairs.confirmed()), "on_base": len(pairs.base)}

    image = bool_param(params, "image")
    summary["hint"] = next_step(summary, image)
    if image:
        try:
            _wrapsheet.draw(summary, result, base, params)
        except BridgeError as exc:
            if "mesh" in summary:
                kept = f"The wrap is done and kept ({summary['mesh']})"
            elif "shape" in summary:
                kept = (
                    f"The wrap is done and kept (target {summary['shape']['target']} "
                    f"on {summary['shape']['node']})"
                )
            else:
                kept = "The wrap is done"
            raise sheet_failed(kept, exc, "`bmaya views NAME -o FILE` draws it.") from exc
    return summary


def next_step(summary: dict[str, Any], drawn: bool) -> str:
    facing = (
        "Front and back fit alike: if the sheet shows it facing the wrong way, add --flip. "
        if summary["fit"]["ambiguous_facing"]
        else ""
    )
    if summary["ok"]:
        look = "Check the sheet." if drawn else "Look at it before you go on: -o FILE draws it."
        store = "" if "shape" in summary else " --keep shape stores it as a blend shape target."
        return f"{facing}No problems found. {look}{store}"
    kinds = sorted({problem["kind"] for problem in summary["problems"]})
    return (
        f"{facing}Look at: {', '.join(kinds)}. The problems list centers (base object space) and "
        f"vertex ids; zoom there with bmaya shot, or relax the spots in Maya.{bare_step(summary)}"
    )


def bare_step(summary: dict[str, Any]) -> str:
    """What to try when the wrap left some of the target bare, "" when it did not."""
    layout = summary["layout"]
    bare = any(problem["kind"] == "uncovered" for problem in summary["problems"])
    if not bare or layout["method"] == "even":
        return ""
    if "not_even" in layout:
        return f" The parts were not laid evenly: {layout['not_even']}. {layout['advice']}"
    return (
        " If the bare spot is a part that grew (a belly, a chest) and the rest matches, name the "
        "part in --region, or add --morph: it is then spread evenly over the new volume."
    )


def named_specs(params: dict[str, Any], key: str) -> dict[str, str]:
    """NAME=SPEC entries of a repeated option, in order."""
    found: dict[str, str] = {}
    for entry in params.get(key) or []:
        name, sep, spec = str(entry).partition("=")
        name = name.strip()
        if not sep or not spec.strip() or not NAME.match(name):
            raise BridgeError(
                f"--{key} takes NAME=SPEC, a name of letters, digits and _; got '{entry}'.",
                hint=SPEC_HINT,
            )
        found[name] = spec.strip()
    return found


def names(params: dict[str, Any], key: str) -> list[str]:
    return [n.strip() for n in text_param(params, key).split(",") if n.strip()]


def points_step(summary: dict[str, Any], pair: str, drawn: bool) -> str:
    """`pair`: BASE and TARGET as the caller named them, with --in-place when it was given."""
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
    if check:
        return (
            f"Check {', '.join(check)} on the pairs sheet: --set NAME=crop:U,V moves a target "
            "point inside its crop, --accept NAME keeps a proposal as it is."
        )
    if summary["proposed"]:
        return (
            "Proposals look sound. --accept all keeps them; only set points pin the wrap. "
            f"Then `bmaya wrap {pair} -o check.png`."
        )
    return f"Every point is set. `bmaya wrap {pair} -o check.png` wraps with them."


class PointSession:
    """One `wrap --points` call: the two meshes, their stored pairs and the edits on them."""

    def __init__(self, base: str, target: str, params: dict[str, Any]) -> None:
        from bmaya_bridge.wrapping.align import Similarity
        from bmaya_bridge.wrapping.mesh import vertex_normals
        from bmaya_bridge.wrapping.points import CROP

        self.base = base
        self.target = target
        self.pair = f"{text_param(params, 'base')} {text_param(params, 'target')}"
        self.base_mesh: Mesh = _wrapscene.read_base(base)
        self.target_mesh: Mesh = _wrapscene.read_target(target, base)
        self.frames = _wrappoints.Frames(base, target)
        self.pairs = _wrappoints.read(base, self.base_mesh, target, self.pair)
        self.size = CROP * self.base_mesh.diagonal
        self.normals = vertex_normals(self.base_mesh)
        self.notes: list[str] = []
        self.scale = float_param(params, "scale") or 1.0
        self.flip = bool_param(params, "flip")
        self.transform = Similarity.identity() if bool_param(params, "in_place") else None
        self.preset = text_param(params, "preset") or "normal"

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
            spec = parse_spec(text)
            here = None
            if name in self.pairs.base:
                here = crop(self.pairs.base[name].on(self.base_mesh), self.view(name), self.size)
            self.pairs.base[name] = resolve(spec, self.base_mesh, here, self.size, self.notes)
            self.pairs.target.pop(name, None)  # a moved base point needs its landing found again

    def remove_points(self, names: list[str]) -> None:
        for name in names:
            if name not in self.pairs.base:
                raise self.unknown(f"There is no point '{name}' to remove.")
            self.pairs.base.pop(name)
            self.pairs.target.pop(name, None)

    def mirror(self) -> None:
        from bmaya_bridge.wrapping.points import mirror_spot, mirrored_name

        for name in list(self.pairs.base):
            other = mirrored_name(name)
            if other and other not in self.pairs.base:
                self.pairs.base[other] = mirror_spot(self.base_mesh, self.pairs.base[name])

    def place(self) -> Placement:
        from bmaya_bridge.wrapping import engine

        marks = _wrappoints.solver_marks(self.pairs, self.frames, self.base_mesh)
        return engine.place(
            self.base_mesh,
            self.target_mesh,
            scale=self.scale,
            flip=self.flip,
            marks=marks,
            target_marks=None if marks is None else marks.targets,
            transform=self.transform,
        )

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
        if not asked:
            return None, 0.0
        result = engine.run(
            self.base_mesh,
            self.target_mesh,
            marks=_wrappoints.solver_marks(pairs, self.frames, self.base_mesh),
            preset=self.preset,
            scale=self.scale,
            flip=self.flip,
            transform=self.transform,
        )
        sim = result.placement.fit.transform
        surface = Surface(result.placement.target)
        found, confidence = propose(
            self.base_mesh, result.points, surface, [pairs.base[n] for n in asked]
        )
        back = self.frames.base_to_target(sim.inverse().apply(found))
        for k, name in enumerate(asked):
            pairs.target[name] = _wrappoints.Landing(back[k].tolist(), False, float(confidence[k]))
        return result.placement, result.seconds

    def rows(self, placement: Placement) -> list[dict[str, Any]]:
        from bmaya_bridge.wrapping.points import CHECK_BELOW

        sim = placement.fit.transform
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
                    row["check"] = landing.confidence < CHECK_BELOW
            else:
                row["state"] = "missing"
            rows.append(row)
        return rows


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
    add = named_specs(params, "add")
    set_ = named_specs(params, "set")
    hint = SPEC_HINT if params.get("add") or params.get("set") else NEUTRAL_HINT
    if show not in SHOWS:
        raise BridgeError(f"show must be pairs or overview, not '{show}'.", hint=hint)

    plan = None
    with explaining(text_param(params, "target"), hint):
        session = PointSession(base, target, params)
        before = session.stored()
        session.add_points(add)
        session.remove_points(names(params, "remove"))
        if bool_param(params, "mirror"):
            session.mirror()
        placement = session.place()
        if set_:
            placement = session.set_landings(set_, placement)
        session.accept(names(params, "accept"))
        proposal, seconds = session.propose(bool_param(params, "propose"))
        placement = proposal or placement
        if session.stored() != before:
            with _wrapscene.writing(hint):
                _wrappoints.write(base, session.base_mesh, target, session.pairs)

        rows = session.rows(placement)
        summary: dict[str, Any] = {
            "base": transform_of(base),
            "target": transform_of(target),
            "points": rows,
            "set": sum(1 for r in rows if r["state"] == "set"),
            "proposed": sum(1 for r in rows if r["state"] == "proposed"),
            "to_check": [r["name"] for r in rows if r.get("check")],
            "fit": placement.summary(),
            "frame": "the base's object space; the target placed beside the base",
        }
        if seconds:
            summary["seconds"] = round(seconds, 2)
        if session.notes:
            summary["notes"] = session.notes
        only = names(params, "only")
        for name in only:
            if name not in session.pairs.base:
                raise session.unknown(f"There is no point '{name}' to draw.")
        if show:
            plan = _wrapsheet.plan_sheet(
                show if rows else "overview",
                rows,
                session.base_mesh,
                placement,
                base,
                target,
                only,
                session.size,
            )

    placed = " --in-place" if bool_param(params, "in_place") else ""
    summary["hint"] = points_step(summary, session.pair + placed, image)
    if plan:
        try:
            _wrapsheet.draw_points(summary, plan, params)
        except BridgeError as exc:
            drawn = f"`bmaya wrap {session.pair} --points -o pairs.png` draws it."
            raise sheet_failed("The points are done and kept", exc, drawn) from exc
    return summary
