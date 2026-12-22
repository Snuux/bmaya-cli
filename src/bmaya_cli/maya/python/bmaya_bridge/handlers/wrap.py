"""`bmaya wrap`: wraps one mesh onto another with mwrap, a separate Maya tool.

The math, the scene edits and the quality numbers are mwrap's; this handler
only passes the options on, turns mwrap's errors into hints, and draws the
result sheet with the views renderer.
"""

from __future__ import annotations

import importlib
import math
import re
from types import ModuleType
from typing import Any

import numpy as np
from maya import cmds

from bmaya_bridge import skinweights
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _images, _sampling, _state, viewport
from bmaya_bridge.handlers._common import (
    bool_param,
    float_param,
    hex_color,
    int_param,
    scene_kept,
    text_param,
)
from bmaya_bridge.handlers._qt import qt_core, qt_gui
from bmaya_bridge.handlers.mesh import single_mesh
from bmaya_bridge.projection import View, project

INSTALL_HINT = (
    "Install mwrap (https://github.com/Snuux/mwrap) as its README says, then `bmaya stop` "
    "and run the command again so Maya reads the module."
)
PACKAGE_HINT = (
    "Run `mayapy -m pip install --no-deps --target <Documents/maya/VERSION/scripts/site-packages> "
    "{name}`; then `bmaya stop` and run the command again."
)
KEEPS = ("mesh", "shape", "none")
HEAT_FULL = 1.0
"""Distance, in percent of the base diagonal, drawn fully red on the sheet."""
HELD_COLOR = (150, 150, 150)
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SPEC_HINT = (
    "A spot is VIEW:U,V on the overview sheet (front, back, left, right, top, bottom; "
    "U left to right, V top to bottom, 0-1), crop:U,V inside the point's own crop, "
    "vtx:ID (of BASE for --add, of TARGET for --set), or X,Y,Z in the base's object space."
)
POINT_LEGEND = (
    ("point on BASE", (40, 120, 255)),
    ("set", (30, 170, 70)),
    ("proposed", (235, 150, 20)),
    ("proposed, check it", (220, 40, 40)),
)


def mwrap_commands() -> ModuleType:
    try:
        return importlib.import_module("mwrap.maya.commands")
    except ImportError as exc:
        missing = (exc.name or "mwrap").partition(".")[0]
        if missing != "mwrap" and isinstance(exc, ModuleNotFoundError):
            raise BridgeError(
                f"mwrap needs the Python package {missing} and this Maya does not have it ({exc}).",
                hint=PACKAGE_HINT.format(name=missing),
            ) from exc
        raise BridgeError(
            f"mwrap is not installed in this Maya ({exc}).", hint=INSTALL_HINT
        ) from exc


def sheet_failed(done: str, exc: Exception, hint: str) -> BridgeError:
    return BridgeError(f"{done}, but the sheet could not be drawn: {exc}", hint=hint)


def wrap_mesh(params: dict[str, Any]) -> dict[str, Any]:
    commands = mwrap_commands()
    from mwrap.maya.scene import SceneError

    base = single_mesh(text_param(params, "base"))
    target = single_mesh(text_param(params, "target"))
    keep = text_param(params, "keep") or "mesh"
    if keep not in KEEPS:
        raise BridgeError(f"--keep must be one of {', '.join(KEEPS)}.", hint="bmaya wrap --help")
    scale = float_param(params, "scale") or 1.0
    masks: dict[str, Any] = {
        "hold": [str(item) for item in params.get("hold") or []],
        "free": [str(item) for item in params.get("free") or []],
        "region": [str(item) for item in params.get("region") or []],
    }
    feather = params.get("feather")
    if feather is not None:
        try:
            masks["feather"] = float(feather)
        except (TypeError, ValueError) as exc:
            raise BridgeError(f"'feather' must be a number, got {feather!r}.") from exc
    try:
        summary, result = commands.run(
            base=base,
            target=target,
            preset=text_param(params, "preset") or "normal",
            output=keep,
            name=text_param(params, "name"),
            scale=scale,
            flip=bool_param(params, "flip"),
            in_place=bool_param(params, "in_place"),
            morph=bool_param(params, "morph"),
            symmetry=bool_param(params, "symmetry"),
            **masks,
        )
    except SceneError as exc:
        raise BridgeError(str(exc), hint="`bmaya scene --type mesh` lists the meshes.") from exc
    except ValueError as exc:
        raise BridgeError(str(exc), hint="bmaya wrap --help lists the options.") from exc
    summary["hint"] = next_step(summary)
    if bool_param(params, "image"):
        try:
            draw(summary, result, base, params)
        except (SceneError, BridgeError) as exc:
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


def next_step(summary: dict[str, Any]) -> str:
    facing = (
        "Front and back fit alike: if the sheet shows it facing the wrong way, add --flip. "
        if summary["fit"]["ambiguous_facing"]
        else ""
    )
    if summary["ok"]:
        return facing + "No problems found. Check the sheet; --keep shape stores it as a target."
    kinds = sorted({problem["kind"] for problem in summary["problems"]})
    return facing + (
        f"Look at: {', '.join(kinds)}. The problems list centres (base object space) and "
        "vertex ids; zoom there with bmaya shot, or relax the spots in Maya."
    )


def draw(summary: dict[str, Any], result: Any, base: str, params: dict[str, Any]) -> None:  # noqa: ANN401
    """Views of the wrapped mesh, each vertex colored by its distance to the target."""
    from mwrap.maya.scene import mesh_shape, to_world

    from bmaya_bridge.handlers.views import get_model_views

    shape = single_mesh(summary.get("mesh") or base)
    distances = result.quality.distances
    paint = [skinweights.heat(math.sqrt(min(d / HEAT_FULL, 1.0))) for d in distances]
    held = result.held if len(result.held) == len(paint) else np.zeros(len(paint))
    for i in np.flatnonzero(held >= 1.0):
        paint[i] = HELD_COLOR
    unit = cmds.currentUnit(query=True, linear=True)
    diagonal_unit = float(np.linalg.norm(np.ptp(result.points, axis=0))) / 100.0
    legend = [
        {"name": "on the target", "color": hex_color(skinweights.heat(0.0))},
        {
            "name": f"{round(HEAT_FULL * diagonal_unit / 4, 3)} {unit}",
            "color": hex_color(skinweights.heat(0.5)),
        },
        {
            "name": f"{round(HEAT_FULL * diagonal_unit, 3)} {unit} or more",
            "color": hex_color(skinweights.heat(1.0)),
        },
    ]
    if held.any():
        legend.append({"name": "held", "color": hex_color(HELD_COLOR)})
    labels = []
    for number, problem in enumerate(summary["problems"][:12], start=1):
        if "centre" in problem:
            where = to_world(np.asarray([problem["centre"]]), mesh_shape(base))[0]
            labels.append((tuple(where), f"{number} {problem['kind']}", (200, 30, 30)))
    kept = summary.get("shape")
    weight = f"{kept['node']}.weight[{kept['index']}]" if kept else ""
    # the new target sits at weight 0; the sheet must show it at 1, without an undo step
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        if weight:
            cmds.setAttr(weight, 1.0)
        sheet = get_model_views(
            {
                "names": shape,
                "views": text_param(params, "views") or "front,right,back",
                "style": "parts",
                "max_size": int_param(params, "max_size", 0, 0, 4000),
            },
            labels=labels,
            paint={shape: paint},
            paint_legend=legend,
        )
    finally:
        if weight:
            cmds.setAttr(weight, 0.0)
        cmds.undoInfo(stateWithoutFlush=True)
    for key in ("path", "width", "height", "views"):
        summary[key] = sheet[key]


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


def wrap_points(params: dict[str, Any]) -> dict[str, Any]:
    """Edit the point pairs of BASE and TARGET, have mwrap propose the rest, draw the pairs."""
    commands = mwrap_commands()
    from mwrap.maya.scene import SceneError

    base = single_mesh(text_param(params, "base"))
    target = single_mesh(text_param(params, "target"))
    image = bool_param(params, "image")
    try:
        summary: dict[str, Any] = commands.points(
            base=base,
            target=target,
            add=named_specs(params, "add"),
            set_=named_specs(params, "set"),
            remove=names(params, "remove"),
            accept=names(params, "accept"),
            mirror=bool_param(params, "mirror"),
            repropose=bool_param(params, "propose"),
            show=(text_param(params, "show") or "pairs") if image else "",
            only=names(params, "only"),
            scale=float_param(params, "scale") or 1.0,
            flip=bool_param(params, "flip"),
            in_place=bool_param(params, "in_place"),
            preset=text_param(params, "preset") or "normal",
        )
    except SceneError as exc:
        raise BridgeError(str(exc), hint="`bmaya scene --type mesh` lists the meshes.") from exc
    except ValueError as exc:
        raise BridgeError(str(exc), hint=SPEC_HINT) from exc
    summary["hint"] = points_step(
        summary, text_param(params, "base"), text_param(params, "target"), image
    )
    plan = summary.pop("sheet", None)
    if image and plan:
        try:
            draw_points(summary, plan, params)
        except (SceneError, BridgeError) as exc:
            pair = f"{text_param(params, 'base')} {text_param(params, 'target')}"
            hint = f"`bmaya wrap {pair} --points -o pairs.png` draws it."
            raise sheet_failed("The points are done and kept", exc, hint) from exc
    return summary


def points_step(summary: dict[str, Any], base: str, target: str, drawn: bool) -> str:
    rows = summary["points"]
    if not rows:
        sheet = (
            "Read U,V off the base tiles of this sheet"
            if drawn
            else f"`bmaya wrap {base} {target} --points --show overview -o o.png` draws both "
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
            f"Then `bmaya wrap {base} {target} -o check.png`."
        )
    return f"Every point is set. `bmaya wrap {base} {target} -o check.png` wraps with them."


def draw_points(summary: dict[str, Any], plan: dict[str, Any], params: dict[str, Any]) -> None:
    """The sheet mwrap planned: each tile a straight view of one mesh, gridded, points marked."""
    from bmaya_bridge.handlers.views import legend_strip

    tiles = plan["tiles"]
    columns = int(plan["columns"])
    tile = max(240, int_param(params, "max_size", 1600, 400, 4000) // columns)
    light = viewport.parse_light("")
    offscreen = bool(cmds.about(batch=True))
    from bmaya_bridge.handlers.views import others_hidden

    by_mesh: dict[str, list[int]] = {}
    for index, entry in enumerate(tiles):
        by_mesh.setdefault(entry["mesh"], []).append(index)
    drawn: dict[int, Any] = {}
    with scene_kept():
        for mesh, indices in by_mesh.items():
            # hiding the rest of a busy scene takes seconds; once per mesh, not per tile
            with _state.holding(others_hidden([mesh]), None):
                for index in indices:
                    drawn[index] = point_tile(tiles[index], tile, light, offscreen)
    images = [(entry["title"], drawn[index]) for index, entry in enumerate(tiles)]
    legend = [{"name": name, "color": hex_color(color)} for name, color in POINT_LEGEND]
    path = _images.new_image_path("wrap_points")
    footer = legend_strip(legend, columns * tile, tile)
    width, height = _images.compose_sheet(images, columns, (tile, tile), path, footer)
    summary.update({"path": path, "width": width, "height": height})
    if plan.get("more"):
        summary["not_drawn"] = plan["more"]


def point_tile(entry: dict[str, Any], tile: int, light: str, offscreen: bool) -> Any:  # noqa: ANN401
    """One tile through a temporary orthographic camera on the tile's frame."""
    look = np.asarray(entry["look"], dtype=float)
    look /= np.linalg.norm(look)
    right = np.asarray(entry["right"], dtype=float)
    right -= look * (right @ look)
    right /= np.linalg.norm(right)
    up = np.cross(-look, right)
    depth = float(entry["depth"])
    position = np.asarray(entry["centre"], dtype=float) - look * depth
    camera = cmds.ls(cmds.camera(orthographic=True)[0], long=True)[0]
    try:
        shape = cmds.listRelatives(camera, shapes=True, fullPath=True)[0]
        cmds.setAttr(shape + ".renderable", False)
        matrix = [*right, 0.0, *up, 0.0, *(-look), 0.0, *position, 1.0]
        cmds.xform(camera, worldSpace=True, matrix=[float(v) for v in matrix])
        cmds.setAttr(shape + ".orthographicWidth", float(entry["ortho"]))
        cmds.setAttr(shape + ".nearClipPlane", max(depth * 0.01, 0.001))
        cmds.setAttr(shape + ".farClipPlane", depth * 2.0)
        from bmaya_bridge.handlers.views import shaded_tile

        image = shaded_tile(camera, light, tile, offscreen)
        view = _sampling.camera_view(camera, tile, tile, overscan=not offscreen)
        mark_tile(image, view, entry, (right, up), tile)
    finally:
        cmds.delete(camera)
    return image


def mark_tile(
    image: Any,  # noqa: ANN401
    view: View,
    entry: dict[str, Any],
    axes: tuple[Any, Any],
    tile: int,
) -> None:
    """The U,V grid with its numbers, then each point as a dot with a label that dodges others."""
    gui = qt_gui()
    core = qt_core()
    right, up = axes
    centre = np.asarray(entry["centre"], dtype=float)
    width, height, step = float(entry["width"]), float(entry["height"]), float(entry["grid"])

    def pixel(point: Any) -> tuple[float, float] | None:  # noqa: ANN401
        return project(tuple(float(v) for v in point), view, tile, tile)

    def at(u: float, v: float) -> Any:  # noqa: ANN401
        return centre + right * (u - 0.5) * width + up * (0.5 - v) * height

    painter = gui.QPainter(image)
    try:
        painter.setRenderHint(gui.QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(max(10, tile // 34))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        count = round(1.0 / step)
        last_x = last_y = -1e9
        for k in range(count + 1):
            t = k * step
            for a, b in ((at(t, 0.0), at(t, 1.0)), (at(0.0, t), at(1.0, t))):
                pa, pb = pixel(a), pixel(b)
                if pa and pb:
                    painter.setPen(gui.QPen(gui.QColor(255, 255, 255, 80), 1.0))
                    painter.drawLine(core.QPointF(*pa), core.QPointF(*pb))
            painter.setPen(gui.QColor(255, 255, 160))
            text = f"{t:g}"
            top, left = pixel(at(t, 0.0)), pixel(at(0.0, t))
            if top and 0 < k < count:
                x = top[0] - metrics.horizontalAdvance(text) / 2
                if x > last_x + 4:  # a narrow side view has no room for every number
                    painter.drawText(core.QPointF(x, max(top[1] - 3, metrics.ascent() + 22)), text)
                    last_x = x + metrics.horizontalAdvance(text)
            if left and 0 < k < count and left[1] > last_y + metrics.height():
                painter.drawText(core.QPointF(max(left[0] + 3, 2.0), left[1] - 2), text)
                last_y = left[1]

        placed: list[Any] = []
        radius = max(3.0, tile / 110)
        for mark in entry["marks"]:
            where = pixel(mark["at"])
            if where is None:
                continue
            color = gui.QColor(*mark["color"])
            painter.setPen(gui.QPen(gui.QColor(255, 255, 255), 1.5))
            painter.setBrush(color)
            painter.drawEllipse(core.QPointF(*where), radius, radius)
            painter.setBrush(core.Qt.NoBrush)
            label = mark["text"]
            box = core.QRectF(
                where[0] + radius + 3,
                where[1] - metrics.height() / 2,
                metrics.horizontalAdvance(label) + 6,
                metrics.height(),
            )
            for shift in (0, 1, -1, 2, -2, 3, -3, 4, -4):
                moved = box.translated(0, shift * metrics.height())
                if not any(moved.intersects(other) for other in placed):
                    box = moved
                    break
            placed.append(box)
            if abs(box.center().y() - where[1]) > metrics.height() / 2:
                painter.setPen(gui.QPen(color, 1.0))
                painter.drawLine(core.QPointF(*where), core.QPointF(box.left(), box.center().y()))
            painter.fillRect(box, gui.QColor(255, 255, 255, 200))
            painter.setPen(color)
            painter.drawText(core.QPointF(box.left() + 3, box.top() + metrics.ascent()), label)
    finally:
        painter.end()
