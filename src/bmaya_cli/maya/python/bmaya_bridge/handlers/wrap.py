"""`bmaya wrap`: a base mesh bent onto the surface of a target.

The math is in `bmaya_bridge.wrapping`, which needs scipy; nothing here imports it before
`load_wrapping`, so the bridge starts and works in a Maya without scipy.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import numpy as np
from maya import cmds

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _scipy, _wrapadvice, _wrappoints, _wrapscene, _wrapsheet
from bmaya_bridge.handlers._common import bool_param, float_param, leaf, text_param
from bmaya_bridge.handlers._wrapscene import NEUTRAL_HINT
from bmaya_bridge.handlers.mesh import single_mesh, transform_of
from bmaya_bridge.handlers.transfer import first_blend_shape

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from bmaya_bridge.wrapping.engine import Result
    from bmaya_bridge.wrapping.mesh import Mesh

KEEPS = ("mesh", "shape", "none")
MOVED = 1e-3
"""A target moved by more than this share of the base's size no longer stands on the result."""
END_SIZE, END_TURN = 0.03, 5.0
"""A cut end that came out bigger or smaller by this share, or turned by so many degrees, says that
the height was no measure of the size."""
RESIZED, ON_IT = 0.01, 0.01
"""A target sized by more than this share was changed; a vertex of BASE lies on it when it is this
near, in diagonals of BASE."""
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
INDICES = re.compile(r"\[(-?\d+)(?::(-?\d+))?\]$")


def load_wrapping() -> None:
    _scipy.load(("wrapping.engine", "wrapping.points"), "bmaya wrap")


@contextlib.contextmanager
def explaining(target_name: str, hint: str) -> Iterator[None]:
    """A ValueError of the math as a BridgeError with the next step."""
    from bmaya_bridge.wrapping.align import AsideTarget, FlatTarget

    try:
        yield
    except AsideTarget as exc:
        aside = f"--in-place leaves {target_name} where it is: leave it out and bmaya places it."
        raise BridgeError(str(exc), hint=aside) from exc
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


def mask_items(params: dict[str, Any], key: str, of: str = "base") -> list[str]:
    """The parts of the mesh `of` that a repeated option names, commas split, each one checked."""
    entries = ",".join(str(entry) for entry in params.get(key) or [])
    items = [item.strip() for item in entries.split(",") if item.strip()]
    mesh = text_param(params, of)
    hint = (
        f'ITEMS are parts of {mesh}, "{mesh}.f[1:5],{mesh}.f[8]" (vtx, e or f), a set of them, '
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


def target_part(params: dict[str, Any], target: str) -> NDArray[np.bool_] | None:
    """The vertices of TARGET that --onto names, or None for all of it."""
    items = mask_items(params, "onto", "target")
    if not items:
        return None
    return _wrapscene.vertex_mask(items, target, text_param(params, "target"))


def name_candidates(fit: dict[str, Any], target_mesh: Mesh, base: str) -> None:
    """Each place the base fits gets the target's vertex nearest to it and a world centre."""
    for place in fit.get("candidates", []):
        centre = np.array(place["centre"])
        apart = np.linalg.norm(target_mesh.points - centre, axis=1)
        place["vertex"] = int(apart.argmin())
        place["centre"] = np.round(_wrapscene.to_world(centre[None], base)[0], 4).tolist()


def in_scene_units(summary: dict[str, Any], length: float) -> None:
    """The lengths of `folds` and `passage` as they are in the scene, where 1 in BASE's object
    space is `length`."""

    def told(value: float) -> float:
        return float(f"{value * length:.3g}")

    unit = cmds.currentUnit(query=True, linear=True)
    if "folds" in summary:
        folds = summary["folds"]
        summary["folds"] = {
            **folds,
            "width": told(folds["width"]),
            "polygon": told(folds["polygon"]),
            "unit": unit,
        }
    if "passage" in summary:
        passage = summary["passage"]
        passage |= {name: told(passage[name]) for name in ("step", "lacking")}
        for name in ("used", "wanted"):
            passage[name]["width"] = told(passage[name]["width"])
        if "features" in passage:
            passage["features"] = {name: told(off) for name, off in passage["features"].items()}
        passage["unit"] = unit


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
    from bmaya_bridge.wrapping.landmarks import kind_of

    base, target = base_and_target(params)
    keep = text_param(params, "keep") or "mesh"
    if keep not in KEEPS:
        raise BridgeError(f"--keep must be one of {', '.join(KEEPS)}.", hint="bmaya wrap --help")
    on_target = bool_param(params, "on_target")
    if on_target and keep != "mesh":
        raise BridgeError(
            "--on-target goes with --keep mesh.",
            hint="A blend shape target stays on BASE; leave --on-target or --keep out.",
        )
    scale = float_param(params, "scale") or 1.0
    hold = mask_items(params, "hold")
    free = mask_items(params, "free")
    region = mask_items(params, "region")
    onto = target_part(params, target)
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
        base_net = _wrapscene.read_base(base)
        base_mesh = base_net.mesh
        target_mesh = _wrapscene.read_target(target, base)
        pairs = _wrappoints.read(base, base_mesh, target, pair)
        marks = _wrappoints.solver_marks(pairs, _wrappoints.Frames(base, target), base_mesh)
        masks = _wrapscene.build_masks(
            base,
            base_mesh,
            [*pairs.confirmed(), *pairs.ready_lines()],
            hold,
            region,
            free,
            feather,
            symmetry,
            base_name,
            pair,
        )
        result = engine.run(
            base_net,
            target_mesh,
            marks=marks,
            lines=_wrappoints.solver_lines(pairs, base_mesh),
            masks=masks,
            scale=scale,
            flip=bool_param(params, "flip"),
            transform=Similarity.identity() if bool_param(params, "in_place") else None,
            morph=bool_param(params, "morph"),
            onto=onto,
            same_size=bool_param(params, "same_size"),
        )

    summary = result.summary()
    name_candidates(summary["fit"], target_mesh, base)
    in_scene_units(summary, _wrapscene.scene_length(base))
    if onto is not None:
        summary["onto"] = {"vertices": int(onto.sum())}
    if symmetry:
        summary["symmetry"] = True
    with _wrapscene.writing(NEUTRAL_HINT):
        if keep == "mesh":
            summary["mesh"] = _wrapscene.write_mesh(base, result.points, name)
            _wrappoints.forget(summary["mesh"])
        elif keep == "shape":
            summary["shape"] = _wrapscene.add_target(base, result.points, name)
    moved_by = result.placement.fit.transform
    apart = np.linalg.norm(moved_by.apply(target_mesh.points) - target_mesh.points, axis=1)
    summary["stands_at"] = "target" if on_target else "base"
    summary["target_moved"] = bool(apart.max() > MOVED * base_mesh.diagonal)
    summary["base"] = transform_of(base)
    summary["vertices"] = len(base_mesh.points)
    summary["target_triangles"] = len(target_mesh.triangles)
    summary["points"] = {"used": len(pairs.confirmed()), "on_base": len(pairs.base)}
    if pairs.lines:
        summary["lines"] = {"used": pairs.ready_lines(), "on_base": len(pairs.lines)}

    name_marks(summary["problems"], pairs.confirmed())
    wrapped = base_mesh.moved(result.points)
    spots = {name: pairs.base[name].on(wrapped) for name in pairs.confirmed()}
    _wrapadvice.name_near(summary["problems"], spots, base_mesh.diagonal)
    image = bool_param(params, "image")
    if not summary["ok"]:
        summary["fixes"] = _wrapadvice.fixes(
            summary,
            pair + placing(params),
            bool_param(params, "in_place"),
            shows(base_mesh, summary),
            feather is not None,
        )
    where = _wrapadvice.stands(summary, pair + placing(params))
    end_held = masks is not None and masks.keep is not None and holds_ends(base_mesh, masks.keep)
    head = any(kind_of(name) == "face" for name in [*summary.get("found", []), *pairs.base])
    stood = not placing(params) and stood_there(base_mesh, target_mesh, result)
    doubt = place_doubt(summary["fit"], pair, end_held, head, stood)
    summary["hint"] = f"{doubt}{next_step(summary, image)} {where}".rstrip()
    try:
        if image:
            draw_result(summary, result, base_mesh, base, params)
    finally:
        if on_target:
            _wrapscene.stand_on_target(summary["mesh"], base, moved_by)
    return summary


def draw_result(
    summary: dict[str, Any], result: Result, base_mesh: Mesh, base: str, params: dict[str, Any]
) -> None:
    try:
        _wrapsheet.draw(summary, result, base_mesh, base, params)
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


def placing(params: dict[str, Any]) -> str:
    """The options that placed the target, to repeat in the next command."""
    scale = float_param(params, "scale")
    said = f" --scale {scale:g}" if scale else ""
    if bool_param(params, "flip"):
        said += " --flip"
    if bool_param(params, "in_place"):
        said += " --in-place"
    if bool_param(params, "same_size"):
        said += " --same-size"
    if params.get("onto"):
        said += f' --onto "{",".join(params["onto"])}"'
    return said


def name_marks(problems: list[dict[str, Any]], names: list[str]) -> None:
    """A mark the wrap missed gets the name of its point; the marks of lines come after those."""
    for problem in problems:
        if problem["kind"] == "mark" and problem["mark"] < len(names):
            problem["point"] = names[problem["mark"]]
        problem.pop("mark", None)


def shows(base: Mesh, summary: dict[str, Any]) -> str:
    """What BASE is, when a problem asks for its places; to read it takes a second."""
    from bmaya_bridge.wrapping.landmarks import shows as read

    asks = {"loose", "flipped", "skewed", "uneven"}
    if asks.isdisjoint(problem["kind"] for problem in summary["problems"]):
        return ""
    return read(base)


def holds_ends(base: Mesh, keep: NDArray[np.bool_]) -> bool:
    """Whether most of the open borders of BASE are held, so that no end of it has to match."""
    from bmaya_bridge.wrapping.mesh import on_open_edges

    ends = on_open_edges(base)
    return bool(ends.any() and keep[ends].mean() > 0.5)


def stood_there(base: Mesh, target: Mesh, result: Result) -> bool:
    """Whether the target was made bigger or smaller though it stood right already: as much of the
    base lay on it in the scene as where it was brought."""
    from bmaya_bridge.wrapping.surface import Surface

    if abs(result.placement.fit.transform.scale - 1.0) < RESIZED:
        return False
    near = ON_IT * base.diagonal
    before, after = (
        float((Surface(mesh).closest(base.points).distances < near).mean())
        for mesh in (target, result.placement.target)
    )
    return before >= max(after, 0.5)


def place_doubt(
    fit: dict[str, Any], pair: str, end_held: bool = False, head: bool = False, stood: bool = False
) -> str:
    """What to do when the target could as well lie another way, or "". Necks lean differently from
    `head` to head, so their turn says nothing. `stood` says that it was sized for nothing."""
    places = fit.get("candidates", [])
    if places:
        return (
            f"BASE fits {len(places)} places of TARGET about alike (fit.candidates: centre in "
            "world space, the nearest vertex of TARGET, misfit; the first was taken). Say which "
            f"one: --onto with the faces of the right part, or set a point there (bmaya wrap "
            f"{pair} --points). "
        )
    if stood:
        return (
            f"TARGET stood at BASE already and was sized {fit['scale']:.3g} times to BASE's "
            "height: --in-place keeps TARGET where it is. "
        )
    if fit["ambiguous_facing"]:
        return "Front and back fit alike: if the sheet shows it facing the wrong way, add --flip. "
    end = None if end_held else fit.get("cut_end")
    sized = end and abs(end["size"] - 1.0) > END_SIZE and matches_unsized(end["size"], fit["scale"])
    turned = end and end["degrees"] > END_TURN and not head
    if end and (sized or turned):
        return (
            f"TARGET was sized {fit['scale']:.3g} times to BASE's height, and the end it was cut "
            f"off at does not match BASE's: {end['size']:.2f} times its size, {end['degrees']:.0f} "
            "degrees off. If TARGET is as big as BASE and only stands elsewhere or in another "
            "pose, wrap with --same-size. "
        )
    return ""


def matches_unsized(end_size: float, scale: float) -> bool:
    """Whether the end would match better had the target kept its own size."""
    return abs(end_size / scale - 1.0) < 0.5 * abs(end_size - 1.0)


def passage_told(passage: dict[str, Any]) -> str:
    """What a passage that came out without a kink may still have cost, or ""."""
    if not passage:
        return ""
    unit, lacking = passage["unit"], passage["lacking"]
    used, wanted = passage["used"], passage["wanted"]
    said = ""
    if used["width"] < wanted["width"]:
        said = (
            f"TARGET stands up to {passage['step']:g} {unit} off the held border. The skin beside "
            f"it goes over in {used['width']:g} {unit} (feather {used['feather']:g}), a smooth way "
            f"takes {wanted['width']:g} {unit} ({wanted['feather']:g}): a ridge may show there. "
        )
    features = passage.get("features", {})
    if features:
        off = ", ".join(f"{name} {far:g}" for name, far in features.items())
        said += (
            f"In this passage and not where TARGET has them, in {unit} off: {off}. To bring them "
            "there name a part whose border is farther from them"
            f"{f', about {lacking:g} {unit} all around' if lacking else ''}. "
        )
    return said


def next_step(summary: dict[str, Any], drawn: bool) -> str:
    said = ""
    if summary.get("fused"):
        said = (
            f"The target has one lump for {', '.join(summary['fused'])}: the sides between "
            "these fingers keep the base's shape. "
        )
    folds = summary.get("folds", {})
    if folds.get("stretched"):
        said += (
            f"BASE lies in TARGET's folds. They hold {folds['surface']:g} times its surface, so "
            f"the faces at {folds['stretched']} vertices stretch across them: that is what becomes "
            "of flat cloth, nothing to mend. When it must not, give BASE that much more width "
            "before the wrap. "
        )
    if summary["ok"]:
        passage = passage_told(summary.get("passage", {}))
        look = "Check the sheet." if drawn else "Look at it before you go on: -o FILE draws it."
        store = "" if "shape" in summary else " --keep shape stores it as a blend shape target."
        other = "other " if passage else ""
        return f"{said}{passage}No {other}problems found. {look}{store}"
    kinds = [fix["kind"] for fix in summary["fixes"]]
    look = "red dots on the sheet" if drawn else "-o FILE draws them"
    return (
        f"{said}Problems: {', '.join(kinds)} ({look}); `fixes` says what to do about each. "
        "Fix the first one and wrap again."
    )
